"""Computer Use 的动手那一半(ADR 0123):一张卡 `computer_act`,在一帧上按顺序做几步。

档位按**这一次**落在哪儿定:

- 只在 Mosael 自己的窗口里点、输、滚 —— `edit`(和改时间线同一级:本会话始终允许、auto、bypass 都对它生效);
- 落在别的应用上，或带 ⌘/⌃/⌥ 的组合键(能退出、提交、删东西)—— 升到 `external`(`escalate`);
- 智能体标了 `consequential`(发送、删除、付款这类撤不回的一步)或碰剪贴板 —— **每一张都问**(`always_asks` 按载荷判)。

P2 授权(拍板 2026-12-12):卡上有一个开关「这件事做完之前，允许继续操作『某应用』」(默认开)。人批过一张
开着它的卡之后，同一轮里同一个应用上的下一张卡直接放行(`grant`,decision_mode=grant);授权就记在那张被批过的
卡上，不另起表 —— 这一轮结束就自然失效。上面「每一张都问」的那几种不受它覆盖(decide 先判那一条)。

受保护应用(密码管理器、系统设置、终端……)开卡前就拒;名单只在 Electron 一侧(`computer_apps` 的 `protected`)。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.i18n import fragment
from app.db.models import ToolConfirmation
from app.domain import host_files
from app.domain.agent import computer_use
from app.domain.agent import replay as replay_store
from app.domain.agent import result_images
from app.domain.agent.computer_use import COMMAND_MODIFIERS, DESKTOP_ONLY_STEPS, MOSAEL, ComputerUseError
from app.domain.agent.confirmable.registry import CardRequest, ConfirmableTool, Summary, confirmable_tool
from app.domain.agent.errors import ConfirmationError

TOOL = "computer_act"
#: 卡上那个开关在 payload 里的名字(也是 ConfirmableTool.choices 里声明的那一个)。
KEEP_APP = "keep_app"


class ComputerActRequest(CardRequest):
    """`computer_act` 这张卡收的参数(和 agent_tools/computer.computer_act 拼的一致,见 tests/test_card_requests)。"""

    target: Any
    frame_id: str | None = None
    steps: list[dict[str, Any]]
    consequential: bool | None = None
    keep_app: bool | None = None


def _whole_machine_guard(db: Session, actor: str | None) -> None:
    """动别的应用 = 这台电脑上的副作用:和跑本机代码同一道闸(部署管理员才行)。"""
    try:
        host_files.ensure_whole_machine(db, actor=actor)
    except host_files.HostFileNotAllowed as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc


def _validate(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    """形状说不通、帧没给、目标受保护，都在开卡之前拒。顺手把卡上要用的事实写回 payload(`_` 开头)。"""
    try:
        target = computer_use.parse_target(payload.get("target"))
        steps = computer_use.parse_steps(payload.get("steps"))
        opening = steps[0]["do"] == "open"
        app = computer_use.app_of(target) if not opening or target == MOSAEL else {"app": target.get("app", ""), "protected": False}
    except ComputerUseError as error:
        raise ConfirmationError(str(error)) from None
    frame_id = str(payload.get("frame_id") or "")
    if not opening and not frame_id:
        raise ConfirmationError("confirmErr_computerActFrame")
    if opening and "window_id" in (target if isinstance(target, dict) else {}):
        raise ConfirmationError("confirmErr_computerActOpenTarget")
    if target == MOSAEL:
        for step in steps:
            if step["do"] in DESKTOP_ONLY_STEPS:
                raise ConfirmationError("confirmErr_computerActMosaelStep", step=step["do"])
    if app["protected"]:
        raise ConfirmationError("confirmErr_computerProtectedApp", app=app["app"])
    if target != MOSAEL:
        _whole_machine_guard(db, actor)
    payload["target"] = target
    payload["steps"] = steps
    payload["frame_id"] = frame_id
    payload["consequential"] = bool(payload.get("consequential"))
    payload[KEEP_APP] = payload.get(KEEP_APP) is not False
    payload["_app"] = app["app"]
    payload["_labels"] = {
        str(index): label
        for index, step in enumerate(steps)
        for label in [_label_of(frame_id, step)]
        if label
    }


def _label_of(frame_id: str, step: dict[str, Any]) -> str:
    refs = [step.get("ref")] + [(step.get(end) or {}).get("ref") for end in ("from", "to")]
    names = [computer_use.element_label(frame_id, ref) for ref in refs if ref]
    return " → ".join(name for name in names if name)


# ---------------------------------------------------------------- 卡上那一句


def _keys(modifiers: list[str], last: str) -> str:
    return "+".join([*modifiers, last])


def _mods(step: dict[str, Any]) -> str:
    """按着的修饰键(⌘ 这类键名各语言通用),后面接手势。"""
    return "".join(f"{one}+" for one in step.get("modifiers") or [])


def _gesture(step: dict[str, Any]) -> Any:
    """左键按次数说(点 / 双击 / 三击);右键、中键说是哪个键,连点再标次数。"""
    button, count = step.get("button", "left"), int(step.get("count", 1))
    if button == "left":
        return fragment({1: "confirmGesture_click", 2: "confirmGesture_doubleClick", 3: "confirmGesture_tripleClick"}[count])
    return fragment(f"confirmGesture_{button}Click", times=f" ×{count}" if count > 1 else "")


def _spot(step: dict[str, Any], label: str, text_key: str = "text") -> Any:
    """一步落在哪儿，按人读得懂的说法:元素名 > 那行文字 > 像素。"""
    if step.get("ref"):
        return fragment("confirmAt_element", name=label or step["ref"])
    if step.get(text_key):
        return fragment("confirmAt_text", text=str(step[text_key])[:80])
    if step.get("x") is not None:
        return fragment("confirmAt_point", x=step["x"], y=step["y"])
    return ""


def _step_phrase(step: dict[str, Any], label: str) -> Any:
    kind = step["do"]
    if kind == "click":
        return fragment("confirmStep_click", mods=_mods(step), gesture=_gesture(step), at=_spot(step, label))
    if kind == "hover":
        return fragment("confirmStep_hover", at=_spot(step, label))
    if kind == "type":
        at = _spot(step, label, "at_text")
        text = str(step["text"])[:120]
        #: 经剪贴板粘贴会短暂覆盖用户的剪贴板(粘完还原):模型点名要这样做时,卡上写明。
        if step.get("via") == "paste":
            return fragment("confirmStep_typePasteAt", at=at, text=text) if at else fragment("confirmStep_typePaste", text=text)
        return fragment("confirmStep_typeAt", at=at, text=text) if at else fragment("confirmStep_type", text=text)
    if kind == "set_value":
        return fragment("confirmStep_setValue", at=_spot(step, label), value=str(step.get("value") or "")[:120])
    if kind == "menu":
        return fragment("confirmStep_menu", path=" › ".join(str(title)[:60] for title in step["path"]))
    if kind == "press":
        keys = _keys(step.get("modifiers") or [], step["key"])
        hold = int(step.get("hold_ms") or 0)
        return fragment("confirmStep_pressHold", keys=keys, ms=hold) if hold else fragment("confirmStep_press", keys=keys)
    if kind == "scroll":
        at = _spot(step, label, "at_text")
        return fragment("confirmStep_scroll", dx=step.get("dx", 0), dy=step.get("dy", 0), at=at or fragment("confirmAt_middle"))
    if kind == "drag":
        start, end = (label.split(" → ") + ["", ""])[:2] if label else ("", "")
        return fragment("confirmStep_drag", start=_spot(step["from"], start), end=_spot(step["to"], end))
    if kind == "wait":
        if step.get("text"):
            return fragment("confirmStep_waitText", text=str(step["text"])[:80])
        return fragment("confirmStep_waitMs", ms=step.get("ms", 0))
    if kind == "verify":
        return fragment("confirmStep_verifyAbsent" if step.get("absent") else "confirmStep_verify", text=str(step["text"])[:80])
    if kind == "clipboard_read":
        return fragment("confirmStep_clipboardRead")
    if kind == "clipboard_write":
        return fragment("confirmStep_clipboardWrite", chars=len(step.get("text") or ""))
    raise ValueError(f"no phrase for step {kind}")


def _summarize(db: Session, payload: dict[str, Any]) -> Summary:
    app = str(payload.get("_app") or "")
    steps = payload.get("steps") or []
    warning = fragment("confirm_effectConsequential") if payload.get("consequential") else ""
    if steps and steps[0]["do"] == "open":
        path = str(steps[0].get("path_or_url") or "")
        if path:
            return "confirm_computerActOpenPath", {"app": app, "path": path[:200], "warning": warning}
        return "confirm_computerActOpen", {"app": app, "warning": warning}
    labels = payload.get("_labels") or {}
    phrases = [_step_phrase(step, str(labels.get(str(index), ""))) for index, step in enumerate(steps)]
    return "confirm_computerAct", {"app": app, "count": len(phrases), "steps": phrases, "warning": warning}


# ---------------------------------------------------------------- 档位、每次都问、此前的授权


def _escalate(db: Session, workspace_id: str, payload: dict[str, Any]) -> str | None:
    """落在别的应用上、或带命令修饰键的组合键 → external。"""
    if payload.get("target") != MOSAEL:
        return "external"
    for step in payload.get("steps") or []:
        if step.get("do") in {"press", "click"} and COMMAND_MODIFIERS & set(step.get("modifiers") or []):
            return "external"
    return None


def _asks_every_time(payload: dict[str, Any]) -> bool:
    """智能体标了撤不回的一步，或碰剪贴板(读可能拿到密码，写会覆盖用户刚复制的东西):每一张都问。"""
    steps = payload.get("steps") or []
    return bool(payload.get("consequential")) or any(str(step.get("do", "")).startswith("clipboard_") for step in steps)


def _earlier_grant(db: Session, confirmation: Any, user_id: str) -> dict[str, Any] | None:
    """同一轮里，这个人亲手批过的一张、开着「做完之前允许继续」、同一个应用的卡 → 覆盖这一次。"""
    app = str((confirmation.payload or {}).get("_app") or "").casefold()
    if not app or not confirmation.session_id or not confirmation.turn_id:
        return None
    earlier = db.scalars(
        select(ToolConfirmation)
        .where(
            ToolConfirmation.session_id == confirmation.session_id,
            ToolConfirmation.turn_id == confirmation.turn_id,
            ToolConfirmation.tool == TOOL,
            ToolConfirmation.decision_mode == "manual",
            ToolConfirmation.decided_by == user_id,
            ToolConfirmation.status.in_(("approved", "executed")),
            ToolConfirmation.id != confirmation.id,
        )
        .order_by(ToolConfirmation.created_at.desc())
    ).all()
    for card in earlier:
        payload = card.payload or {}
        if payload.get(KEEP_APP) and str(payload.get("_app") or "").casefold() == app:
            return {"granted_by": card.id, "app": payload.get("_app")}
    return None


# ---------------------------------------------------------------- 批准之后


def _execute(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload
    if payload["target"] != MOSAEL:
        _whole_machine_guard(db, actor)
    try:
        result = computer_use.act(payload["target"], payload.get("frame_id"), payload["steps"], replay=True)
    except ComputerUseError as error:
        raise ConfirmationError(str(error)) from None
    return _with_replay(confirmation, _frame_picture_as_asset(confirmation, result))


def _frame_picture_as_asset(confirmation: Any, result: dict[str, Any]) -> dict[str, Any]:
    """动作之后那一帧的图存成素材，结果里只记它的 id(大图不进卡的结果、不进数据库)。

    交回模型时由 domain/agent/result_images 读出来当视觉输入 —— 模型直接看见做完之后的样子，不必再 observe 一次。
    入库不成就只少了这张图：文字那部分(frame_id、控件树、OCR)照常在。
    """
    frame = result.get("frame")
    if not (isinstance(frame, dict) and "image" in frame):
        return result
    frame = dict(frame)
    image = frame.pop("image")
    app = str((frame.get("target") or {}).get("app") or "") if isinstance(frame.get("target"), dict) else ""
    asset_id = result_images.keep_screenshot(str(confirmation.workspace_id), image, name=f"{app} 截图".strip())
    return {**result, "frame": frame, **({result_images.SCREENSHOT_KEY: asset_id} if asset_id else {})}


def _with_replay(confirmation: Any, result: dict[str, Any]) -> dict[str, Any]:
    """动作前后的两张小图落到会话目录，结果里只留它们的地址(见 domain/agent/replay)。"""
    evidence = result.get("replay")
    if not isinstance(evidence, dict):
        return result
    clean = {key: value for key, value in result.items() if key != "replay"}
    session_id = getattr(confirmation, "session_id", None)
    if not session_id:
        return clean
    try:
        return replay_store.store_action_replay(
            session_id=str(session_id),
            replay_id=str(getattr(confirmation, "id", "")),
            replay={**evidence, "action": {"kind": TOOL, "steps": len(confirmation.payload.get("steps") or [])}},
            result=clean,
        )
    except (OSError, ValueError) as error:
        return {**clean, "replay": {"version": 1, "error": str(error)}}


confirmable_tool(ConfirmableTool(
    name=TOOL,
    request=ComputerActRequest,
    permission="edit",
    cost="none",
    writes=(),
    validate=_validate,
    summarize=_summarize,
    execute=_execute,
    escalate=_escalate,
    always_asks=_asks_every_time,
    grant=_earlier_grant,
    choices=(KEEP_APP,),
))
