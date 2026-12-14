"""Computer Use 的宿主桥与模型面(ADR 0075 / 0081 / 0123)。

模型只看到三个动词:

    apps     有可见窗口的应用(含 Mosael 自己)—— 纯读;
    observe  拍「一帧」:截图 + 控件树 + OCR 文字框，同一套像素、同一个 frame_id —— 纯读;
    act      在一帧上按顺序做若干步，失败即停，做完再拍一帧 —— 走确认卡(confirmable/computer)。

帧怎么合成、一步的落点怎么换算，都在 Electron 的 `computerUse/computerSession.cjs`;这里定义**步骤的形状**
(给模型的契约，也是开卡前的校验),并经回环桥把请求交过去。

进程边界:

    工具(app/agent_tools/computer) ── 这里 ──127.0.0.1 回环桥──→ Electron 主进程 ── ComputerSession ── 驱动

Electron 的 `ipcMain` 只服务渲染层，后端(Python,另一个进程)够不着它。主进程在启动时开一条只绑回环、
带每进程随机令牌、通道写死的一问一答桥，每一问还要带一张绑定通道与载荷的签名票。壳拉起的后端拿
`MOSAEL_HOST_BRIDGE_*` 环境变量;`pnpm dev:backend` 单独起的后端读同一个数据目录里的 `host-bridge.json`(0600)。
远程团队服务器没有这条桥，工具会回一句人话。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import socket
import time
from typing import Annotated, Any, ClassVar, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, ValidationError, model_validator

from app.core.config import settings

CONNECT_TIMEOUT_SECONDS = 5.0
#: 一次 act 最多 12 步，每步的等待上限 15 秒;再留出做完之后拍一帧的余量。
READ_TIMEOUT_SECONDS = 240.0
#: 一帧的截图(长边 1568)加控件树和 OCR,远小于这个数;超过就是对面出了毛病。
MAX_MESSAGE_BYTES = 20 * 1024 * 1024

BRIDGE_PORT_ENV = "MOSAEL_HOST_BRIDGE_PORT"
BRIDGE_TOKEN_ENV = "MOSAEL_HOST_BRIDGE_TOKEN"
#: 逐动作票的签名密钥:只在环境变量里(打包版不落盘),开发版另写进 host-bridge.json。
BRIDGE_SIGNING_ENV = "MOSAEL_HOST_BRIDGE_SIGNING_KEY"
BRIDGE_TICKET_TTL_SECONDS = 30
BRIDGE_FILE = "host-bridge.json"

#: 桥上只有这四条通道(contracts/host-bridge.json 钉着两边一致)。
APPS_CHANNEL = "computer:apps"
OBSERVE_CHANNEL = "computer:observe"
ACT_CHANNEL = "computer:act"
END_CHANNEL = "computer:end"

MOSAEL = "mosael"
OBSERVE_PARTS = ("screenshot", "tree", "ocr")
MAX_STEPS = 12
#: 带这几个修饰键的组合键能退出、提交、删东西 —— 不跟普通输入同档(见 confirmable/computer)。
COMMAND_MODIFIERS = frozenset({"cmd", "ctrl", "alt", "meta"})


class ComputerUseError(ValueError):
    """给模型看的一句话。不是 traceback,也不是 HTTP 500 —— 模型据此改参数或告诉用户。"""


# ---------------------------------------------------------------- 目标与步骤的形状
#
# 和 Electron 的 ipc-contract.cjs(parseComputerObserve / parseComputerAct)是同一份形状:那边是信任边界，
# 这边是给模型的契约，也让说不通的请求在开卡之前就被拒 —— 一张注定执行不了的卡没有让人去点的道理。


class _Shape(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class AppTarget(_Shape):
    app: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class WindowTarget(_Shape):
    window_id: Annotated[int, Field(gt=0)]


ComputerTarget = Literal["mosael"] | AppTarget | WindowTarget

Modifier = Literal["cmd", "ctrl", "alt", "shift", "meta"]
Pixel = Annotated[int, Field(ge=0, le=20000)]
#: 控件引用跨帧稳定、号只增不减(ADR 0123 P3),所以给到 6 位。
Ref = Annotated[str, StringConstraints(pattern=r"^e\d{1,6}$")]
ShortText = Annotated[str, StringConstraints(min_length=1, max_length=200)]


class _Spot(_Shape):
    """落点:帧像素 `x,y`、元素引用 `ref`(帧里的 e12)、一行 OCR 文字三选一。`_text_key` 是那行文字的字段名。"""

    x: Pixel | None = None
    y: Pixel | None = None
    ref: Ref | None = None

    _text_key: ClassVar[str] = "text"
    _optional: ClassVar[bool] = False

    @model_validator(mode="after")
    def _exactly_one(self) -> _Spot:
        given = [self.x is not None or self.y is not None, self.ref is not None, getattr(self, self._text_key) is not None]
        if self._optional and not any(given):
            return self
        if sum(given) != 1 or ((self.x is None) != (self.y is None)):
            raise ValueError(f"give exactly one of x/y, ref or {self._text_key}")
        return self


class Point(_Spot):
    text: ShortText | None = None


class ClickStep(_Spot):
    do: Literal["click"]
    text: ShortText | None = None
    button: Literal["left", "right", "middle"] = "left"
    count: Annotated[int, Field(ge=1, le=3)] = 1
    modifiers: list[Modifier] = []


class HoverStep(_Spot):
    do: Literal["hover"]
    text: ShortText | None = None
    modifiers: list[Modifier] = []


#: `type` 把字送进去的方式(ADR 0123 P3)。`auto` 由 Electron 按接收者挑:能 AX 插字就 `ax`(后台),
#: 原生文字控件 `unicode`,投屏 / 画布这类只认真实按键的 `keys`,敲不出来的字 `paste`(粘完还原剪贴板)。
TextVia = Literal["auto", "ax", "keys", "unicode", "paste"]


class TypeStep(_Spot):
    do: Literal["type"]
    at_text: ShortText | None = None
    text: Annotated[str, StringConstraints(min_length=1, max_length=2000)]
    via: TextVia = "auto"

    _text_key: ClassVar[str] = "at_text"
    _optional: ClassVar[bool] = True


class SetValueStep(_Shape):
    """整格替换一个控件的值(AXValue):输入框、搜索框、滑块。只对别的应用,只按 ref。"""

    do: Literal["set_value"]
    ref: Ref
    value: Annotated[str, StringConstraints(max_length=2000)] = ""


class MenuStep(_Shape):
    """按标题逐级选应用菜单栏里的一项:["文件", "导出…"]。只对别的应用。"""

    do: Literal["menu"]
    path: Annotated[list[Annotated[str, StringConstraints(min_length=1, max_length=100)]], Field(min_length=1, max_length=6)]


#: 只对别的应用的步骤:Mosael 自己的窗口是 webContents 的可信输入,用点击和输入就够了。
DESKTOP_ONLY_STEPS = frozenset({"set_value", "menu"})


class PressStep(_Shape):
    do: Literal["press"]
    key: Annotated[str, StringConstraints(min_length=1, max_length=32)]
    modifiers: list[Modifier] = []
    hold_ms: Annotated[int, Field(ge=0, le=10000)] = 0


class ScrollStep(_Spot):
    do: Literal["scroll"]
    at_text: ShortText | None = None
    dx: Annotated[int, Field(ge=-30, le=30)] = 0
    dy: Annotated[int, Field(ge=-30, le=30)] = 0

    _text_key: ClassVar[str] = "at_text"
    _optional: ClassVar[bool] = True

    @model_validator(mode="after")
    def _moves(self) -> ScrollStep:
        if not self.dx and not self.dy:
            raise ValueError("scroll needs a non-zero dx or dy")
        return self


class DragStep(_Shape):
    do: Literal["drag"]
    start: Point = Field(alias="from")
    to: Point
    duration_ms: Annotated[int, Field(ge=100, le=2000)] = 300


class WaitStep(_Shape):
    do: Literal["wait"]
    ms: Annotated[int, Field(ge=0, le=15000)] | None = None
    text: ShortText | None = None
    timeout_ms: Annotated[int, Field(ge=100, le=15000)] | None = None

    @model_validator(mode="after")
    def _one_kind(self) -> WaitStep:
        if (self.ms is None) == (self.text is None):
            raise ValueError("wait takes either ms or text")
        if self.timeout_ms is not None and self.text is None:
            raise ValueError("timeout_ms only goes with text")
        return self


class VerifyStep(_Shape):
    do: Literal["verify"]
    text: ShortText
    absent: bool = False


class OpenStep(_Shape):
    do: Literal["open"]
    path_or_url: Annotated[str, StringConstraints(max_length=2000)] = ""


class ClipboardReadStep(_Shape):
    do: Literal["clipboard_read"]


class ClipboardWriteStep(_Shape):
    do: Literal["clipboard_write"]
    text: Annotated[str, StringConstraints(max_length=10000)] = ""


ComputerStep = Annotated[
    ClickStep | HoverStep | TypeStep | SetValueStep | MenuStep | PressStep | ScrollStep | DragStep | WaitStep
    | VerifyStep | OpenStep | ClipboardReadStep | ClipboardWriteStep,
    Field(discriminator="do"),
]

_TARGET = TypeAdapter(ComputerTarget)
_STEPS = TypeAdapter(Annotated[list[ComputerStep], Field(min_length=1, max_length=MAX_STEPS)])


#: 判别联合把选中的那一支(`do` 的值)也写进错误位置:「steps 0.click.ref」。给模型的位置只要「steps 0.ref」。
_STEP_KINDS = frozenset(
    kind for model in get_args(get_args(ComputerStep)[0]) for kind in get_args(model.model_fields["do"].annotation)
)


def _first_error(error: ValidationError, what: str) -> ComputerUseError:
    """pydantic 的错误压成一句:哪一项、为什么。模型据此改参数。"""
    first = error.errors(include_url=False)[0]
    where = ".".join(str(part) for part in first.get("loc", ()) if part not in _STEP_KINDS)
    message = str(first.get("msg", "is invalid")).removeprefix("Value error, ")
    return ComputerUseError(f"{what}{f' {where}' if where else ''}: {message}")


def parse_target(value: object) -> str | dict[str, Any]:
    """`"mosael"` | `{"app": name}` | `{"window_id": id}` → 规范后的那一份(交给 Electron 的就是它)。"""
    try:
        target = _TARGET.validate_python(value)
    except ValidationError as error:
        raise ComputerUseError('target must be "mosael", {"app": "<name>"} or {"window_id": <id>}.') from error
    return target if isinstance(target, str) else target.model_dump()


def parse_steps(value: object) -> list[dict[str, Any]]:
    """一串步骤 → 规范后的那一份(去掉没给的可选项,`from` 用回原名)。`open` 只能单独一步。"""
    try:
        steps = _STEPS.validate_python(value)
    except ValidationError as error:
        raise _first_error(error, "steps") from None
    if len(steps) > 1 and any(isinstance(step, OpenStep) for step in steps):
        raise ComputerUseError("steps: open must be the only step in its call (the app may not have a window yet).")
    return [step.model_dump(by_alias=True, exclude_none=True) for step in steps]


def parse_include(value: object) -> list[str]:
    parts = list(OBSERVE_PARTS) if value in (None, []) else value
    if not isinstance(parts, list) or any(part not in OBSERVE_PARTS for part in parts):
        raise ComputerUseError(f"include must list some of {', '.join(OBSERVE_PARTS)}.")
    return list(dict.fromkeys(parts))


# ---------------------------------------------------------------- 最近几帧里元素叫什么
#
# 模型在步骤里写的是 `ref: "e12"`;确认卡上要让人读懂「点的是『保存』按钮」。帧的控件树只经过这里一次
# (observe / act 的回包),记下最近几帧的 ref → 名字，开卡时查。只为卡上那一句，不参与执行 —— 执行时
# Electron 按它自己那份帧重新解析、复核。

MAX_REMEMBERED_FRAMES = 32
_frame_labels: dict[str, dict[str, str]] = {}


def _remember_frame(frame: object) -> None:
    if not isinstance(frame, dict) or not isinstance(frame.get("frame_id"), str):
        return
    labels: dict[str, str] = {}
    for row in frame.get("tree") or []:
        if isinstance(row, dict) and isinstance(row.get("ref"), str):
            name = str(row.get("name") or row.get("value") or "").strip()
            role = str(row.get("role") or "").strip()
            labels[row["ref"]] = " ".join(part for part in (name[:80], f"({role})" if role else "") if part)
    _frame_labels.pop(frame["frame_id"], None)
    _frame_labels[frame["frame_id"]] = labels
    while len(_frame_labels) > MAX_REMEMBERED_FRAMES:
        _frame_labels.pop(next(iter(_frame_labels)))


def element_label(frame_id: str, ref: str) -> str:
    """一帧里某个 ref 叫什么(「保存 (Button)」);认不出就是空串 —— 卡上退回只写 ref。"""
    return _frame_labels.get(frame_id, {}).get(ref, "")


# ---------------------------------------------------------------- 三个动词


def apps() -> dict[str, Any]:
    """有可见窗口的应用。Mosael 排第一(`target: "mosael"`);`protected` 的应用看不了也动不了。"""
    answer = _host_call(APPS_CHANNEL, {})
    rows = answer.get("apps")
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ComputerUseError("The desktop app answered without an app list.")
    return {"apps": rows}


def app_of(target: str | dict[str, Any]) -> dict[str, Any]:
    """一个目标落在哪个应用上:`{app, protected}`。开卡时用它写卡上的名字、挡受保护应用。"""
    if target == MOSAEL:
        return {"app": "Mosael", "protected": False}
    assert isinstance(target, dict)
    for row in apps()["apps"]:
        windows = row.get("windows") or []
        if "app" in target and str(row.get("app", "")).casefold() == target["app"].casefold():
            return {"app": str(row["app"]), "protected": bool(row.get("protected"))}
        if "window_id" in target and any(one.get("window_id") == target["window_id"] for one in windows):
            return {"app": str(row.get("app", "")), "protected": bool(row.get("protected"))}
    if "app" in target:
        #: 还没开的应用(只有 open 会走到这里):名字就是模型给的那个。受保护的名单在 Electron 那边，执行时再挡。
        return {"app": target["app"], "protected": False}
    raise ComputerUseError(f"Window {target['window_id']} is not visible; call computer_apps to see what is open.")


def observe(target: object, include: object = None) -> dict[str, Any]:
    """拍一帧。返回 `{frame_id, target, width, height, image?, tree?, ocr?, notes}`(image 是 PNG 的 base64)。"""
    payload = {"target": parse_target(target), "include": parse_include(include)}
    frame = _host_call(OBSERVE_CHANNEL, payload)
    if not isinstance(frame.get("frame_id"), str):
        raise ComputerUseError("The desktop app answered without a frame.")
    if "screenshot" in payload["include"] and not isinstance(frame.get("image"), str):
        raise ComputerUseError("The desktop app answered without a screenshot.")
    _remember_frame(frame)
    return frame


def act(target: object, frame_id: object, steps: object, *, replay: bool = True) -> dict[str, Any]:
    """在一帧上做这几步。返回 `{steps, completed, frame, replay?}`;某一步失败不抛错，写在 `steps` 里。"""
    payload = {
        "target": parse_target(target),
        "frame_id": str(frame_id or ""),
        "steps": parse_steps(steps),
        "replay": replay,
    }
    result = _host_call(ACT_CHANNEL, payload)
    _mark_touched()
    if not isinstance(result.get("steps"), list):
        raise ComputerUseError("The desktop app answered without step results.")
    _remember_frame(result.get("frame"))
    return result


#: 这一轮里动过手没有。回合结束时据此决定要不要提醒桌面壳 —— 「没动过」的回合根本不需要问对面。
_touched_this_turn = False


def _mark_touched() -> None:
    global _touched_this_turn
    _touched_this_turn = True


def end_turn() -> None:
    """一次智能体回合结束:如果这一轮动过手，告诉桌面壳「被控制中」可以熄了。

    **不是急停**:不设 stopped,下一轮还能动。桥不在(独立后端 / 远程部署)时静默跳过 ——
    回合收尾不该因为一条提示通道不在而失败。
    """
    global _touched_this_turn
    if not _touched_this_turn:
        return
    _touched_this_turn = False
    try:
        _host_call(END_CHANNEL, {})
    except ComputerUseError:
        pass


# ---------------------------------------------------------------- 回环桥


def _bridge_endpoint() -> tuple[int, str, str]:
    """桥的地址、令牌与 ticket 签名密钥:先看进程环境,再看数据目录里的 `host-bridge.json`。

    两条都要,因为后端的起法有两种:壳拉起的那个可以走环境变量,而 `pnpm dev:backend` 单独起的
    那个只能按**同一个数据目录**找到壳写下的文件。两边都没有 = 这个后端不在桌面壳里跑
    (远程团队服务器),截图能力就不存在 —— 这不是错误配置,是一句要跟模型说清楚的事实。
    """
    port_text = os.environ.get(BRIDGE_PORT_ENV, "").strip()
    token = os.environ.get(BRIDGE_TOKEN_ENV, "").strip()
    signing_key = os.environ.get(BRIDGE_SIGNING_ENV, "").strip()
    if not port_text or not token or not signing_key:

        try:
            saved = json.loads((settings.data_dir / BRIDGE_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = None
        if isinstance(saved, dict):
            port_text = port_text or str(saved.get("port") or "").strip()
            token = token or str(saved.get("token") or "").strip()
            #: 打包版故意不写这一格;开发版才写。没有它 = 这个后端签不出 ticket。
            signing_key = signing_key or str(saved.get("signingKey") or "").strip()
    if not port_text or not token or not signing_key:
        raise ComputerUseError(
            "Computer use only works in the Mosael desktop app: its host bridge isn't running for this backend. "
            "Nothing was done."
        )
    try:
        port = int(port_text)
    except ValueError:
        raise ComputerUseError("The Mosael host bridge address is invalid; nothing was done.") from None
    if not 0 < port < 65536:
        raise ComputerUseError("The Mosael host bridge address is invalid; nothing was done.")
    return port, token, signing_key


def _bridge_ticket(channel: str, payload_raw: str, signing_key: str, *, exp: int, nonce: str) -> str:
    """一张绑定通道与原始载荷的 ticket。Electron 用同一份密钥重算。"""
    try:
        key = bytes.fromhex(signing_key)
    except ValueError:
        raise ComputerUseError("The Mosael host bridge signing key is invalid; nothing was done.") from None
    message = f"{channel}\n{payload_raw}\n{exp}\n{nonce}".encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def _host_call(channel: str, payload: dict[str, Any]) -> dict[str, Any]:
    """经回环桥问 Electron 主进程一次。测试里替换的就是这一个函数。"""
    port, token, signing_key = _bridge_endpoint()
    payload_raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    exp = int(time.time()) + BRIDGE_TICKET_TTL_SECONDS
    nonce = secrets.token_hex(16)
    request = json.dumps(
        {
            "token": token,
            "channel": channel,
            "payload_raw": payload_raw,
            "ticket": {
                "exp": exp,
                "nonce": nonce,
                "sig": _bridge_ticket(channel, payload_raw, signing_key, exp=exp, nonce=nonce),
            },
        },
        ensure_ascii=False,
    )
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=CONNECT_TIMEOUT_SECONDS) as connection:
            connection.settimeout(READ_TIMEOUT_SECONDS)
            connection.sendall(request.encode("utf-8") + b"\n")
            chunks: list[bytes] = []
            total = 0
            while True:
                chunk = connection.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
                if total > MAX_MESSAGE_BYTES:
                    raise ComputerUseError("The Mosael host bridge answered with too much data.")
                if b"\n" in chunk:
                    break
    except ComputerUseError:
        raise
    except OSError:
        raise ComputerUseError(
            "Couldn't reach the Mosael desktop app. Is it still running? Nothing was done."
        ) from None

    payload_bytes = b"".join(chunks).split(b"\n", 1)[0]
    if not payload_bytes:
        raise ComputerUseError("The Mosael host bridge closed without answering; nothing was done.")
    try:
        answer = json.loads(payload_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ComputerUseError("The Mosael host bridge answered with something that isn't JSON.") from None
    if not isinstance(answer, dict) or not answer.get("ok"):
        message = answer.get("error") if isinstance(answer, dict) else ""
        raise ComputerUseError(str(message or "The Mosael desktop app refused that request."))
    result = answer.get("result")
    if not isinstance(result, dict):
        raise ComputerUseError("The Mosael host bridge answered without a result.")
    return result


__all__ = [
    "ACT_CHANNEL",
    "APPS_CHANNEL",
    "COMMAND_MODIFIERS",
    "DESKTOP_ONLY_STEPS",
    "END_CHANNEL",
    "MAX_STEPS",
    "MOSAEL",
    "OBSERVE_CHANNEL",
    "OBSERVE_PARTS",
    "ComputerStep",
    "ComputerTarget",
    "ComputerUseError",
    "act",
    "app_of",
    "apps",
    "element_label",
    "end_turn",
    "observe",
    "parse_include",
    "parse_steps",
    "parse_target",
]
