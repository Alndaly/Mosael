from __future__ import annotations

import json
import re
import logging
import threading
import os
import shutil
import subprocess
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypedDict
from pathlib import Path

import httpx

"""
Agent CLI adapters: Mosael hosts a specialized external coding-agent (pi — the
instead of a homegrown loop. The agent gets
Mosael's MCP server (with a session token) as its tool surface; mutations still
flow through the confirmation cards.
"""

from app.core import abort, outbound_guard
from app.core.child_process import ChildProcess, popen_text
from app.core.i18n import LocalizedError, fragment, tr

logger = logging.getLogger(__name__)

#: 一轮里连续这么久**没有任何进展**才终止。名字还是旧的(测试、注释都按它找),语义已经换了:
#: 以前它量的是总时长(一直在调工具的轮次照样在 600 秒到点被杀),现在正文 / 思考的每个分片、
#: 每次工具调用(开始与结束)、子智能体的每一步都会把它往后推。600 这个数字没变。
#: 手动压缩那条旁路仍拿它当总时长 —— 那是一次有界操作,不是智能体运行循环。
TURN_TIMEOUT_SECONDS = 600
#: 防跑飞的硬上限:有进展也算,只有它才该说"运行超过 N 小时"。单次工具调用最长不到五分钟
#: (agent-sidecar/src/tools.ts 的 TOOL_CALL_TIMEOUT_MS),等人批卡另有停表,所以正常的轮次
#: 不该接近这个数;两小时留给"真的在连续干活"的长任务,再长就是在跑飞。
TURN_HARD_CAP_HOURS = 2
TURN_HARD_CAP_SECONDS = TURN_HARD_CAP_HOURS * 60 * 60
#: 一轮里等人(批确认卡、答选择卡)的时候停掉**两把**表 —— 这一段停多久的上限。人慢慢看卡不该把一轮判成超时
#: (此前 600 秒里包括等人的时间:先干两分钟活再开卡,人八分钟后回来,整轮已经被杀、卡还亮着)。上限要比 sidecar
#: 等一张卡的上限(CARD_WAIT_CEILING_MS)长,由 contracts/shared-constants.json 的 budgets 钉着;它只防 sidecar 卡死在
#: 「等人中」永远不说等完了。
AWAITING_USER_PAUSE_CAP_SECONDS = 900



class SidecarError(LocalizedError, RuntimeError):
    """一次调用失败。

    带文案 key(`aiErr_*`,见 core/i18n),`str(exc)` 按读的人的语言翻;sidecar / 供应商回的原话
    作为参数(`detail`)放进翻好的句子里,或者原样当 message(不在文案表里的就原样显示)。

    `adapter_state` 是**失败时 sidecar 已经产出的那份记忆**。pi 的一轮跑完了才带 errorMessage
    (它不抛异常,把失败记在最后一条 assistant 消息上),所以失败点之前的工具调用是真的发生过、
    副作用是真的落库了。不把这份记忆交回去,下一轮模型的记忆会回滚到上一次成功 —— 它不知道
    自己已经改过那些东西,于是会再做一遍。

    拿不到就是 None(sidecar 整个进程没了、协议出错),那时候确实无从补起。

    `human` 是**这次失败能对用户说的那句话**,有就用它当气泡正文。原因往往就在手边(超过 600 秒
    没返回、模型一个字都没回),而气泡上却是一句「请稍后重试」—— 对一次超时来说,那还是**错的
    建议**:同一个慢模型再跑一遍仍然会超时。拿不到人话时(比如只有 sidecar 的 stderr)才退回常量。

    `usage` 与 `context` 也属于失败现场。供应商已经完成的推理照样产生用量；丢掉它们会让失败气泡
    显示成按用户输入字符估出来的几百 Token，并让计费记录与上下文水位同时失真。

    `compaction` 同理：失败的那一轮可能**在开始前就压缩过**（水位到了 / 用户点了「立即压缩」）。
    `sessionState` 回存的是压缩后的消息，而 `compaction` 不交出去，用户就永远不会被告知早期消息
    已经被摘要掉了 —— 成功路径靠 `turn_done.compaction` 说这句话，失败路径只有这里。
    """

    def __init__(
        self,
        message: str,
        adapter_state: object | None = None,
        *,
        human: str = "",
        usage: dict | None = None,
        context: dict | None = None,
        compaction: dict | None = None,
        code: str = "",
        subagent_usage: dict | None = None,
        **params: object,
    ) -> None:
        super().__init__(message, **params)
        self.adapter_state = adapter_state
        self.human = human
        self.usage = usage
        self.context = context
        self.compaction = compaction
        self.code = code
        #: 失败前子智能体已经花掉的(见 TurnResult.subagent_usage)—— 主轮失败,它们的调用照样是真的。
        self.subagent_usage = subagent_usage


@dataclass(frozen=True)
class TurnResult:
    text: str
    adapter_state: object | None = None  # pi: 序列化的消息数组,用于下一轮多轮记忆
    usage: dict | None = None
    #: 本轮结束时的上下文水位 {tokens, window}。窗口按**当前模型**给 —— 换模型上限就变,
    #: 用一个全局常量会在小窗口模型上把界面显示成"还早得很"。
    context: dict | None = None
    #: 本轮开始前发生的压缩;没发生为 None。必须一路带到前端 —— 压缩静默进行的话,
    #: 用户不会知道早期消息已经不在上下文里了。
    compaction: dict | None = None
    #: 这一轮是被用户「停止」的(不是自己跑完的)。宿主据此把这一轮留下的待决确认卡记成「停止时作废」。
    aborted: bool = False
    #: 这一轮里子智能体花掉的(全部子智能体加总);一个都没派、或供应商没报用量为 None。
    #: 和 `usage` 分开:子智能体可能用的是另一个模型(ADR 0126 决定 1),账要记在它实际用的那个上。
    subagent_usage: dict | None = None


class SubagentChoice(TypedDict):
    """子智能体用哪个模型、思考到哪一档(ADR 0126 决定 1,由 domain/agent/subagent_model 解析)。

    `provider` 为 None = 跟随这一轮的模型(那时 `model` 为空)。
    """

    provider: dict | None
    model: str
    thinking_level: str


@dataclass(frozen=True)
class GatewayResult:
    text: str
    usage: dict | None = None


def _provider_frame(provider: dict) -> dict:
    """`sidecar_provider` 那份供应商描述 → sidecar 协议里的 `provider`(见 agent-sidecar/src/protocol.ts)。

    **三种帧共用这一份**(一轮对话、网关单次补全、手动压缩)。此前三处各拼一遍,压缩那份少了思考档位表等几格:
    手动压缩时摘要请求按「不知道这个模型怎么思考」发 —— 对关不掉思考的 Gemini 2.5 Pro,那是一次 `thinkingBudget: 0`,
    直接 400。

    **交出去之前,地址先过一遍出站检查**:sidecar(Node)自己连供应商,不经后端那道装在 httpx 上的闸,所以在交接这一处按
    「部署配的地址」判(core/outbound_guard)—— 多人共用的部署里,成员连接填的内网地址在这里就拦下,说清为什么、怎么放行。
    """
    base_url = str(provider.get("base_url") or "")
    if base_url:
        try:
            outbound_guard.check(base_url, origin=outbound_guard.Origin.CONFIGURED)
        except httpx.ConnectError:
            pass  # 解析不了不归这里说:sidecar 连的时候会报连不上
    return {
        "baseUrl": provider.get("base_url", ""),
        "apiKey": provider.get("api_key", ""),
        # 供应商目录给了才带上;没有就不传,由 sidecar 用保守回退而不是硬编一个大数。
        "contextWindow": provider.get("context_window"),
        "maxOutputTokens": provider.get("max_output_tokens"),
        # 按模型的手动覆盖。都对应 pi 里真实生效的开关(thinking 格式、图片输入、
        # reasoning_effort、developer 角色),没填就不传,由 sidecar 保持保守默认。
        "reasoning": provider.get("reasoning"),
        "vision": provider.get("vision"),
        "reasoningEffort": provider.get("reasoning_effort"),
        # 某一档发什么值、发不发得出去 —— 各家不是同一套词,见 domain/providers/thinking。
        "thinkingLevelMap": provider.get("thinking_level_map"),
        "developerRole": provider.get("developer_role"),
        # 提示缓存留多久(ADR 0126 决定 2)。没设就不传,pi 按它的缺省(short)。
        "promptCache": provider.get("prompt_cache"),
        # 由 pi 的原生 Provider 承载时它的 id(订阅计划,或 Gemini 这类 API Key 连接);订阅的另带当前 OAuth 凭据,
        # 刷新后由 sidecar 写回后端。
        "piProvider": provider.get("pi_provider", ""),
        "credential": provider.get("credential"),
        "profileId": provider.get("profile_id", ""),
    }


def _subagent_frame(choice: SubagentChoice) -> dict:
    """`SubagentChoice` → sidecar 协议里的 `subagent`(见 agent-sidecar/src/protocol.ts 的 SubagentFrame)。

    另一个模型的供应商描述走 `_provider_frame` —— 和主对话同一份,出站检查、思考档位表、提示缓存一样不少。
    """
    provider = choice["provider"]
    return {
        "provider": _provider_frame(provider) if provider is not None else None,
        "model": choice["model"] or None,
        "thinkingLevel": choice["thinking_level"],
    }


def gateway_complete(
    *,
    system_prompt: str,
    prompt: str,
    images: list[dict[str, str]] | None,
    provider: dict,
    model: str,
    api_base: str,
    token: str,
    options: dict | None = None,
    timeout: float = 180,
) -> GatewayResult:
    """Run one stateless, tool-free completion through pi's provider/OAuth machinery."""
    frame = {
        "type": "gateway_complete",
        "turnId": "gateway",
        "systemPrompt": system_prompt,
        "prompt": prompt,
        "images": images or [],
        "provider": _provider_frame(provider),
        "model": model,
        "apiBase": api_base,
        "token": token,
        "options": options or {},
    }
    process = spawn_pi()
    assert process.stdin is not None and process.stdout is not None
    process.stdin.write(json.dumps(frame) + "\n")
    process.stdin.flush()
    process.stdin.close()
    child = ChildProcess(process, timeout)
    #: 这次补全所属的活被取消(core/abort):掐掉这个一次性的 sidecar —— 它对供应商的那条连接随进程一起断,
    #: 而不是答完、计完费才停。
    stop = abort.current()
    detach = stop.on_abort(child.kill) if stop is not None else (lambda: None)
    try:
        for line in child.lines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                #: 解不出来的行不能无声丢:sidecar 协议漂移或往 stdout 打了非 JSON 行时,
                #: 事件(含 credential_refreshed / gateway_done)就这么丢了,只能靠超时兜底。
                logger.debug("sidecar 交来一行解不出 JSON 的输出,跳过: %.200r", line)
                continue
            if event.get("type") == "gateway_done":
                child.finish()
                usage = event.get("usage")
                return GatewayResult(
                    text=str(event.get("text", "")).strip(),
                    usage=usage if isinstance(usage, dict) else None,
                )
            if event.get("type") == "error":
                child.finish()
                raise _reported(event, "aiErr_gatewayFailed")
        stderr = _tail(child.finish())
    finally:
        detach()
    if stop is not None and stop.aborted:
        raise SidecarError("aiErr_gatewayCancelled")
    if child.timed_out:
        raise SidecarError("aiErr_gatewayTimeout", seconds=f"{timeout:g}")
    raise SidecarError(stderr or "aiErr_gatewayNoResult")

def run_turn(
    adapter: str,
    *,
    session_key: str = "",
    prompt: str,
    system_prompt: str,
    api_base: str,
    token: str,
    on_delta: "Callable[[str], None] | None" = None,
    provider: dict | None = None,
    model: str | None = None,
    workspace_id: str = "",
    adapter_state: object | None = None,
    force_compact: bool = False,
    on_tool: "Callable[[dict], None] | None" = None,
    on_thinking: "Callable[[dict], None] | None" = None,
    on_awaiting_user: "Callable[[bool], None] | None" = None,
    on_steer_applied: "Callable[[str], None] | None" = None,
    thinking_level: str = "off",
    images: list[dict[str, str]] | None = None,
    subagent: SubagentChoice | None = None,
) -> TurnResult:
    if adapter == "pi":
        return _run_pi(
            prompt,
            system_prompt,
            api_base,
            token,
            workspace_id,
            provider,
            model,
            adapter_state,
            on_delta,
            on_tool,
            on_thinking,
            session_id=session_key,
            force_compact=force_compact,
            thinking_level=thinking_level,
            images=images,
            on_awaiting_user=on_awaiting_user,
            on_steer_applied=on_steer_applied,
            subagent=subagent,
        )
    raise SidecarError(f"Unknown agent adapter: {adapter}")


#: 等 sidecar 回一句「接住了没有」的上限。本地管道一个来回,对面收到帧就立刻回 ——
#: 给到 3 秒是留给"stdin 循环正忙着处理上一帧"这种情况,不是留给网络。
ACK_TIMEOUT_SECONDS = 3.0

class _LiveTurn:
    """The stdin of a sidecar whose turn is still running.

    Steering only exists if a running turn can still be written to. The sidecar used to have
    its stdin closed the moment the request was sent, which made the channel one-way for the
    entire turn — the only window in which a correction is worth anything.
    """

    def __init__(self, stdin, turn_id: str) -> None:
        self._stdin = stdin
        self._lock = threading.Lock()
        self.turn_id = turn_id
        self.closed = False
        # 每一帧都有独立 requestId：类型相同的迟到回执不能替下一次请求作答。
        self._ack_lock = threading.Lock()
        self._ack = threading.Event()
        self._ack_type: str | None = None
        self._ack_request_id = ""
        # 回执的原样负载，**不是一个布尔**：steer 答 `pending`，queue 答 `kept`（还剩几条），
        # abort 答 `accepted`。压成一个 bool 会让「声明后为空」和「没有在跑的轮次」变成同一个 false。
        self._ack_value: dict | None = None

    def send(self, frame: dict) -> bool:
        """Write one frame. False when the turn already ended, so callers can fall back."""
        with self._lock:
            if self.closed:
                return False
            try:
                self._stdin.write(json.dumps(frame) + "\n")
                self._stdin.flush()
                return True
            except (BrokenPipeError, ValueError):
                # The turn finished between the lookup and this write. Not an error: the
                # caller sends the message as an ordinary next turn instead.
                self.closed = True
                return False

    def send_awaiting_ack(self, frame: dict, *, ack_type: str, timeout: float = ACK_TIMEOUT_SECONDS) -> dict | None:
        """Write one frame and wait for the sidecar's reply payload. None when there is none.

        **「字节写出去了吗」和「对面接住了吗」是两个问题**,而这一层原先只答得上第一个。
        99% 的情况下答案相同,所以它一直看着是对的 —— 命中那 1% 时,用户丢的是自己刚打的
        一句话:后端把「写成功」当成「插进去了」,于是把那条消息的 `queued` 标摘掉,
        而它既没进正在跑的那一轮,也不会再被排队执行。

        sidecar 一侧**早就把答案发出来了**(`steer_queued{pending}`,注释写着"说出来是为了让后端
        把它当成普通的下一轮发过去而不是丢掉"),只是后端的事件循环里没有它的分支。

        返回的是回执帧里那几个字段的原样字典（`{"pending": …}` / `{"kept": …}` / `{"accepted": …}`），
        每个调用方读自己那一个。**None 才是「没有回执」**：没有在跑的轮次、写不出去、或超时。
        """
        with self._ack_lock:
            self._ack_request_id = uuid.uuid4().hex
            self._ack_type = ack_type
            self._ack_value = None
            self._ack.clear()
            if not self.send({**frame, "requestId": self._ack_request_id}):
                return None
            if not self._ack.wait(timeout):
                logger.warning("sidecar 未在 %.1f 秒内回执 %s,按「没接住」处理", timeout, ack_type)
                return None
            return self._ack_value

    def ack(self, ack_type: str, value: dict | None, request_id: str) -> None:
        """读流的线程读到一条回执事件时调这里；类型与请求 id 都必须对应。"""
        if self._ack_type != ack_type or not request_id or self._ack_request_id != request_id:
            return
        self._ack_value = value
        self._ack.set()

    def close(self) -> None:
        with self._lock:
            self.closed = True
            try:
                self._stdin.close()
            except Exception:  # noqa: BLE001 — the process may already be gone
                pass
        # 这一轮没了,任何还在等回执的调用方应当立刻拿到「没接住」,而不是干等满超时。
        self._ack_value = None
        self._ack.set()


#: Running turns by session id. An API request arrives on a different thread from the one
#: awaiting the turn, so this is how the two meet.
_LIVE: dict[str, _LiveTurn] = {}
_LIVE_LOCK = threading.Lock()


def steer_turn(session_id: str, prompt: str, mode: str = "steer", steer_id: str = "") -> bool:
    """Inject a message into the running turn. False when there is no turn to inject into."""
    with _LIVE_LOCK:
        live = _LIVE.get(session_id)
    if live is None:
        return False
    ack = live.send_awaiting_ack(
        {"type": "steer", "turnId": live.turn_id, "prompt": prompt, "mode": mode,
         **({"steerId": steer_id} if steer_id else {})},
        ack_type="steer_queued",
    )
    return bool(ack and ack.get("pending"))


def set_turn_queue(session_id: str, items: list[dict[str, str]]) -> int | None:
    """Replace the running turn's steering queue. Returns how many entries are still pending.

    None means there is **no turn to talk to** — the frame could not be written, so the queue went
    away with the turn and nothing can be said about it. An int (including 0) is the sidecar's own
    answer to "声明这份队列之后还剩几条"; 0 is an ordinary outcome (the user cancelled the last
    pending message), and the sidecar also answers 0 once the turn is already tearing down — that
    last step is why this returns a count instead of a "did it work" bool.

    Declaring the whole queue rather than deleting one entry is what makes per-message cancel
    possible at all: pi can clear its queue but cannot remove a single item from it.
    """
    with _LIVE_LOCK:
        live = _LIVE.get(session_id)
    if live is None:
        return None
    ack = live.send_awaiting_ack(
        {"type": "queue", "turnId": live.turn_id, "items": items}, ack_type="queue_declared"
    )
    if ack is None:
        return None
    kept = ack.get("kept")
    # 回执照理总有这个数;没有就是协议漂了 —— 那时说「不知道」,别编一个 0.
    return int(kept) if isinstance(kept, (int, float)) else None


def abort_turn(session_id: str) -> bool:
    """Stop the running turn, keeping whatever it produced. False when nothing is running.

    同样等一句回执:一轮刚开始的那几百毫秒里,sidecar 的 `active` 表还是空的
    (它在 `await buildAllTools(...)` 之后才写),原先那条 abort 落进空里**一声不吭**,
    而这一层返回 true —— 界面显示已停止,那一轮继续跑到底。
    """
    with _LIVE_LOCK:
        live = _LIVE.get(session_id)
    if live is None:
        return False
    ack = live.send_awaiting_ack({"type": "abort", "turnId": live.turn_id}, ack_type="aborted_ack")
    return bool(ack and ack.get("accepted"))


#: 谁来补代理设置。**默认原样返回** —— 这一层是基础设施,不认识"网络配置"存在哪张表。
#: 组合层(app/main.py 的启动装配)把领域那份装上;没装时 sidecar 照样起得来,只是不带代理。
_proxy_source: "Callable[[dict[str, str]], dict[str, str]]" = lambda base: base


def use_proxy_source(fn: "Callable[[dict[str, str]], dict[str, str]]") -> None:
    """装上"怎么给子进程算代理环境"。见 domain/network.subprocess_env_for_child。"""
    global _proxy_source
    _proxy_source = fn


def proxy_env(base: dict[str, str]) -> dict[str, str]:
    """子进程的环境变量加上当前的出网代理。起 sidecar 的地方(对话、登录)都走它。"""
    return _proxy_source(base)


def pi_sidecar_command() -> tuple[str, str]:
    """跑 sidecar 用的 (node, 脚本路径)。登录流程也起同一个 sidecar,所以这里是公开的。"""
    node = os.environ.get("MOSAEL_AGENT_BIN_NODE") or shutil.which("node") or "node"
    repo_root = Path(__file__).resolve().parents[4]
    sidecar = os.environ.get("MOSAEL_PI_SIDECAR") or str(repo_root / "agent-sidecar" / "dist" / "sidecar.cjs")
    return node, sidecar


#: sidecar 允许看到的 `MOSAEL_*` 业务开关。**其余 `MOSAEL_*` 一律不继承** ——
#: `MOSAEL_SECRET_KEY`(部署时解开库里全部密文的那把钥匙)不该躺在一个跑模型输出、跑工具调用、
#: 跑第三方 Node 依赖的子进程环境里。feishu 长连接子进程早就是这个理由。
_SIDECAR_ENV_ALLOW = frozenset({"MOSAEL_CARD_WAIT_MS"})

#: 非 `MOSAEL_*` 的密钥类变量也按名字挡掉。这里不是穷举秘密的清单,而是一道防手滑的网:
#: 真正的不变式是「MOSAEL 命名空间默认不继承」,这些只是常见的供应商 / CI 变量。
_SECRET_ENV_MARKERS = (
    "SECRET", "TOKEN", "PASSWORD", "API_KEY", "PRIVATE_KEY",
    "ACCESS_KEY", "CREDENTIAL", "AUTH_KEY",
)


def sidecar_env(base: dict[str, str] | None = None) -> dict[str, str]:
    """给 sidecar 的环境:**保留 Node / 代理 / 测试工具需要的普通变量,挡掉 MOSAEL 与密钥**。

    早前的 `{**os.environ}` 把主密钥一起交了出去。过窄的白名单也不行:它会挡掉
    `FRAME_LOG`、`SSL_CERT_FILE`、平台路径、代理等 Node 真正需要的东西,于是测试和打包版
    在另一条路上坏掉。所以这里按**命名空间 + 密钥形状**挡:
    `MOSAEL_*` 只有明确列出的业务开关能过;名字像密钥的一律不过;其余原样保留。
    """
    source = os.environ if base is None else base
    out: dict[str, str] = {}
    for key, value in source.items():
        upper = key.upper()
        if upper.startswith("MOSAEL_") and key not in _SIDECAR_ENV_ALLOW:
            continue
        # Bedrock 和 Vertex 只接受本轮用户配置，环境里的区域、端点或身份可能覆盖连接。
        if upper.startswith(("AWS_", "GOOGLE_", "GCLOUD_")):
            continue
        if any(marker in upper for marker in _SECRET_ENV_MARKERS):
            continue
        out[key] = value
    out["AWS_EC2_METADATA_DISABLED"] = "true"
    out["AWS_IGNORE_CONFIGURED_ENDPOINT_URLS"] = "true"
    return out


def spawn_pi(*, stderr: int = subprocess.PIPE) -> subprocess.Popen:
    """起一个 pi sidecar 进程,stdin / stdout 走 JSONL。一轮对话、压缩、无工具补全、刷新令牌、订阅登录都从这里起。

    此前这段「找 node 和脚本 → 查构建产物在不在 → 拼环境变量 → 起进程」写了五份,其中环境变量那两条
    (打包版的 ELECTRON_RUN_AS_NODE、出网代理)漏一条就是一类只在打包版或只在代理后面才出现的故障。
    """
    node, sidecar = pi_sidecar_command()
    if not Path(sidecar).exists():
        raise SidecarError("aiErr_sidecarNotBuilt", path=sidecar)
    env = sidecar_env()
    # 打包版把 Electron 二进制当 node 用(MOSAEL_AGENT_BIN_NODE),需 ELECTRON_RUN_AS_NODE=1;
    # 真 node(dev)会忽略该变量,所以仅在显式指定 node 时加,最稳妥。
    if os.environ.get("MOSAEL_AGENT_BIN_NODE"):
        env["ELECTRON_RUN_AS_NODE"] = "1"
    # 出站代理:Node 默认不认这几个变量,sidecar 自己会装 EnvHttpProxyAgent 来读(见 proxy.ts)。
    env = proxy_env(env)
    return popen_text([node, sidecar], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr, text=True, env=env)


@dataclass
class _LastStep:
    """这一轮最后一件**真的发生过**的事,用于超时卡片上的「最后一步」。

    只记协议里可靠的进展信号:正文 / 思考分片、工具调用的开始与结束、子智能体的每一步。
    `queued` / `aborted_ack` 是用户那边打字的回执,不是智能体做了什么,不覆盖它。
    """

    kind: str = "none"
    name: str = ""
    text: str = ""


def _is_progress(event: dict) -> bool:
    """这条 sidecar 事件算不算「智能体还在干活」。

    正文 / 思考的空分片不算;工具调用(含子智能体内部的 subtool)的开始与结束都算 —— 一次
    工具调用最长不到五分钟(TOOL_CALL_TIMEOUT_MS),所以有工具在跑时,真实事件间隔远小于 600 秒。
    """
    kind = event.get("type")
    if kind in ("text_delta", "thinking_delta"):
        return bool(str(event.get("delta") or "").strip())
    return kind in ("thinking_end", "tool_start", "tool_end", "subtool", "subagent_result")


#: 失败卡上「最后一步」里回答片段的长度 / 累积缓冲。**这不是子进程的报错原因**,是模型自己
#: 最后说到的那句话 —— 取尾部正是要它停在哪一句上,所以不走 `blame_line`。
_REPLY_BUFFER_CHARS = 160
_REPLY_SNIPPET_CHARS = 60


def _reply_tail(text: str, limit: int = _REPLY_SNIPPET_CHARS) -> str:
    clean = " ".join(text.split())
    return clean if len(clean) <= limit else clean[-limit:]


def _note_last_step(event: dict, last: _LastStep, tool_names: dict[str, str]) -> None:
    kind = event.get("type")
    if kind == "text_delta":
        delta = str(event.get("delta") or "")
        if delta.strip():
            last.kind = "text"
            last.text = _reply_tail(last.text + delta, _REPLY_BUFFER_CHARS)
    elif kind in ("thinking_delta", "thinking_end"):
        last.kind = "thinking"
    elif kind == "tool_start":
        name = str(event.get("name") or "")
        tool_names[str(event.get("toolCallId") or "")] = name
        last.kind = "tool"
        last.name = name
    elif kind == "tool_end":
        last.kind = "tool_failed" if event.get("isError") else "tool_done"
        last.name = tool_names.get(str(event.get("toolCallId") or ""), last.name)
    elif kind == "subtool":
        last.kind = "tool" if event.get("phase") != "end" else ("tool_failed" if event.get("isError") else "tool_done")
        last.name = str(event.get("toolName") or last.name)
    elif kind == "subagent_result":
        last.kind = "tool_done"
        last.name = tool_names.get(str(event.get("parentCallId") or ""), last.name)


def _last_step_fragment(last: _LastStep) -> dict:
    """落进文案参数的「最后一步」半句(见 core/i18n.fragment:语言到渲染时才定)。"""
    if last.kind in ("tool", "tool_done", "tool_failed"):
        name = last.name or "?"
        key = {
            "tool": "agentTurn_lastStepTool",
            "tool_done": "agentTurn_lastStepToolDone",
            "tool_failed": "agentTurn_lastStepToolFailed",
        }[last.kind]
        return fragment(key, name=name)
    if last.kind == "text":
        text = _reply_tail(last.text)
        if text:
            return fragment("agentTurn_lastStepText", text=text)
    if last.kind == "thinking":
        return fragment("agentTurn_lastStepThinking")
    return fragment("agentTurn_lastStepNone")


class _TurnWatchdog:
    """一轮的两把表:连续多久没有进展(空闲),以及总共跑了多久(硬上限)。

    **为什么不能再用 `ChildProcess(timeout=600)`**:它量的是总时长,而智能体一直在调工具、
    一直在出字也算「超过 600 秒没返回」——真机上就是这么把一轮正常干活的对话掐掉的。这里
    把「在用」定义成「有进展」:每次进展把空闲表推回满格,只有真的 600 秒没动静才终止。

    硬上限是另一把独立的表(默认 2 小时):真的有进展也拦,拦的是跑飞,文案也另说一句。

    等人批卡 / 作答时两把表一起停(sidecar 的 `awaiting_user`),和此前 `pause_deadline` 的
    语义一致;停表本身有上限,对面卡死在「等人中」也不会让看门狗永远失效。

    实现是一个线程 + 单调时钟,而不是每个 token 重开一个 `threading.Timer`:流式输出一秒几十个
    分片,按事件重开定时器等于一秒几十个线程。
    """

    #: 看门狗自己的轮询间隔上限。600 秒的两把表不需要毫秒精度;测试会把时限拨到零点几秒,
    #: 这个粒度仍然够快(空闲 0.4 秒的用例最迟 ~0.65 秒发现)。
    _TICK_SECONDS = 0.25

    def __init__(self, idle_seconds: float, hard_seconds: float, on_expire: Callable[[str], None]) -> None:
        self._idle_seconds = float(idle_seconds)
        self._on_expire = on_expire
        self._lock = threading.Lock()
        self._wake = threading.Event()
        now = time.monotonic()
        self._last = now
        self._idle_left = float(idle_seconds)
        self._hard_left = float(hard_seconds)
        self._pauses = 0
        self._paused_until = 0.0
        self._stopped = False
        self._expired: str | None = None
        self._thread = threading.Thread(target=self._watch, name="agent-turn-watchdog", daemon=True)
        self._thread.start()

    @property
    def expired(self) -> str | None:
        """`"idle"` / `"hard"`;还没到点或已经正常收尾就是 None。"""
        with self._lock:
            return self._expired

    def touch(self) -> None:
        """有进展:把空闲表推回满格。硬上限不动 —— 它量的就是总时长。"""
        with self._lock:
            if self._stopped:
                return
            self._advance_locked()
            self._idle_left = self._idle_seconds
        self._wake.set()

    def pause(self, cap: float) -> None:
        """停表(等人)。可以叠;最后一次 resume 才接着走。`cap` 是停表自身的上限。"""
        with self._lock:
            if self._stopped:
                return
            self._advance_locked()
            self._pauses += 1
            if self._pauses == 1:
                self._paused_until = time.monotonic() + float(cap)
        self._wake.set()

    def resume(self) -> None:
        with self._lock:
            if self._stopped or self._pauses == 0:
                return
            self._advance_locked()
            self._pauses -= 1
            if self._pauses == 0:
                self._paused_until = 0.0
        self._wake.set()

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
        self._wake.set()

    def _advance_locked(self) -> None:
        now = time.monotonic()
        if self._pauses:
            if self._paused_until and now >= self._paused_until:
                logger.warning("一轮在「等人」里停了超过上限,空闲 / 硬上限恢复计时")
                self._pauses = 0
                self._paused_until = 0.0
            else:
                #: 停表期间不扣时间,但把基准拨到当下 —— 恢复时不能把等人那段补扣回来。
                self._last = now
                return
        elapsed = now - self._last
        self._last = now
        self._idle_left -= elapsed
        self._hard_left -= elapsed

    def _watch(self) -> None:
        while True:
            with self._lock:
                if self._stopped:
                    return
                self._advance_locked()
                if self._idle_left <= 0:
                    self._expired = "idle"
                    self._stopped = True
                    break
                if self._hard_left <= 0:
                    self._expired = "hard"
                    self._stopped = True
                    break
                if self._pauses and self._paused_until:
                    wait = min(self._TICK_SECONDS, max(0.01, self._paused_until - time.monotonic()))
                else:
                    wait = min(self._TICK_SECONDS, max(0.01, self._idle_left), max(0.01, self._hard_left))
            self._wake.wait(wait)
            self._wake.clear()
        #: 不在锁里执行回调:它会杀子进程,不该让别的线程等在锁上。
        self._on_expire(self._expired or "idle")


def _run_pi(
    prompt: str,
    system_prompt: str,
    api_base: str,
    token: str,
    workspace_id: str,
    provider: dict | None,
    model: str | None,
    adapter_state: object | None,
    on_delta: Callable[[str], None] | None,
    on_tool: Callable[[dict], None] | None = None,
    on_thinking: Callable[[dict], None] | None = None,
    on_awaiting_user: Callable[[bool], None] | None = None,
    on_steer_applied: Callable[[str], None] | None = None,
    session_id: str = "",
    force_compact: bool = False,
    thinking_level: str = "off",
    images: list[dict[str, str]] | None = None,
    subagent: SubagentChoice | None = None,
) -> TurnResult:
    """Spawn the pi sidecar (Node, embeds pi-agent-core) for one turn and stream
    its JSONL events. The sidecar's tools call back into Mosael's REST with the
    service token; mutations still flow through confirmation cards. adapter_state
    carries pi's serialized messages for multi-turn memory (round-tripped)."""
    if not provider or not model:
        # 气泡上直接说原因,并让界面给一个去设置的按钮(code 和 host.NO_CHAT_MODEL 同一个值)。
        raise SidecarError("aiErr_noProvider", human=tr("aiErr_noProvider"), code="no_chat_model")

    frame = {
        "type": "run_turn",
        "turnId": "turn",
        "prompt": prompt,
        "systemPrompt": system_prompt,
        "workspaceId": workspace_id,
        "apiBase": api_base,
        "token": token,
        "provider": _provider_frame(provider),
        "model": model,
        "sessionState": adapter_state,
        # 界面上的「立即压缩」:跳过水位判断,本轮开始前先整理一次上下文。
        "forceCompact": force_compact,
        # 思考档位。off 时 pi 根本不向供应商要思考 —— "模型是推理模型"只决定怎么解析,
        # 与"这一轮要不要思考"是两件事。
        "thinkingLevel": thinking_level,
        # 提示缓存的会话路由键(OpenAI 系据它把同一段对话送到同一台机器上，命中缓存)。
        # 只管路由、不管授权 —— 这次调用属于谁仍由 token 认(见 agent-sidecar/src/tools.ts)。
        "promptCacheKey": session_id,
        # 图片字节只随本轮送入。sidecar 会再按实际所选模型的 input 能力决定是否使用；
        # 文本模型不接收它们，正文里的 asset_id 仍可让智能体回落 analyze_asset。
        "images": images or [],
        # 子智能体用哪个模型、思考到哪一档(ADR 0126 决定 1)。不带 = 跟随这一轮的模型、不思考。
        **({"subagent": _subagent_frame(subagent)} if subagent is not None else {}),
    }
    process = spawn_pi()
    assert process.stdin is not None and process.stdout is not None
    process.stdin.write(json.dumps(frame) + "\n")
    process.stdin.flush()
    # stdin deliberately stays open for the life of the turn — see _LiveTurn. Closing it here
    # is what made steering impossible before.
    live = _LiveTurn(process.stdin, frame["turnId"])
    if session_id:
        with _LIVE_LOCK:
            _LIVE[session_id] = live

    #: 两把表都在 `_TurnWatchdog` 里,`ChildProcess` 自己的总时长表关掉:那个数就是这次要改的东西
    #: (它把「一直在干活」也当成「超时」)。收尾仍然走 `finish()` 的独立 REAP_TIMEOUT。
    child = ChildProcess(process)

    def _timed_out(_kind: str) -> None:
        # 哪把表到点由 `watchdog.expired` 决定;这里只负责真的停下子进程。
        child.kill()

    watchdog = _TurnWatchdog(TURN_TIMEOUT_SECONDS, TURN_HARD_CAP_SECONDS, _timed_out)
    result_text: str | None = None
    result_state: object | None = None
    result_usage: dict | None = None
    result_context: dict | None = None
    result_compaction: dict | None = None
    result_subagent_usage: dict | None = None
    saw_tool = False
    aborted = False
    stderr_tail = ""
    last_step = _LastStep()
    tool_names: dict[str, str] = {}
    try:
        for line in child.lines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                #: 解不出来的行不能无声丢:sidecar 协议漂移或往 stdout 打了非 JSON 行时,
                #: 事件(含 credential_refreshed / gateway_done)就这么丢了,只能靠超时兜底。
                logger.debug("sidecar 交来一行解不出 JSON 的输出,跳过: %.200r", line)
                continue
            if _is_progress(event):
                _note_last_step(event, last_step, tool_names)
                watchdog.touch()
            kind = event.get("type")
            if kind == "text_delta" and on_delta is not None:
                on_delta(str(event.get("delta", "")))
            elif kind in ("thinking_delta", "thinking_end") and on_thinking is not None:
                on_thinking(event)
            elif kind in ("tool_start", "tool_end", "subtool", "subagent_result"):
                # subtool 走同一条工具事件通道:它就是一次工具调用,只是发生在子智能体里、
                # 挂在 run_subagent 那张卡名下(parentCallId)。
                saw_tool = True
                if on_tool is not None:
                    on_tool(event)
            elif kind == "steer_queued":
                # 「这条插进去了吗」的回执。pending=False 意味着那一轮在用户打字和这一帧
                # 到达之间结束了 —— 调用方据此把消息当成普通的下一轮发,而不是摘掉队列标。
                live.ack("steer_queued", {"pending": bool(event.get("pending"))}, str(event.get("requestId") or ""))
            elif kind == "queue_declared":
                # 整队重新声明的回执：**还剩几条**。0 是「声明后为空」，不是「没接住」。
                kept = event.get("kept")
                live.ack(
                    "queue_declared",
                    {"kept": int(kept) if isinstance(kept, (int, float)) else 0},
                    str(event.get("requestId") or ""),
                )
            elif kind == "steer_applied":
                steer_id = str(event.get("steerId") or "")
                if steer_id and on_steer_applied is not None:
                    on_steer_applied(steer_id)
            elif kind == "aborted_ack":
                # 回执原样收下(`accepted`),由 abort_turn 读 —— 这一层不再把负载压成一个布尔。
                live.ack("aborted_ack", {"accepted": bool(event.get("accepted"))}, str(event.get("requestId") or ""))
            elif kind == "awaiting_user":
                # 等人批卡 / 作答的这段不算进任何一把表(见 AWAITING_USER_PAUSE_CAP_SECONDS)。成对来,按计数停表。
                waiting = bool(event.get("waiting"))
                if on_awaiting_user is not None:
                    try:
                        on_awaiting_user(waiting)
                    except Exception:  # noqa: BLE001 —— 状态展示失败不影响这一轮
                        logger.exception("awaiting_user callback failed")
                if waiting:
                    watchdog.pause(AWAITING_USER_PAUSE_CAP_SECONDS)
                else:
                    watchdog.resume()
            elif kind == "turn_done":
                result_text = str(event.get("text", ""))
                result_state = event.get("sessionState")
                usage = event.get("usage")
                result_usage = usage if isinstance(usage, dict) else None
                context = event.get("context")
                result_context = context if isinstance(context, dict) else None
                compaction = event.get("compaction")
                result_compaction = compaction if isinstance(compaction, dict) else None
                result_subagent_usage = _dict_or_none(event.get("subagentUsage"))
                # Stop reading here rather than waiting for the process to exit. stdin now stays
                # open for the whole turn so steering has somewhere to go, which means the sidecar's
                # readline loop no longer ends on its own — waiting for EOF left every turn
                # "running" until the timeout, long after the answer had finished streaming.
                watchdog.stop()
                break
            elif kind == "error":
                detail = _tail(str(event.get("message", "pi sidecar error")))
                # 还没产出任何文本/工具调用就失败,基本都是供应商配置问题(端点不对、模型不存在、
                # 鉴权失败),给一句可操作的提示;已经跑起来后的失败就只报原始错误。
                # 失败也可能带着记忆回来(见 SidecarError 的说明)。
                failed_state = event.get("sessionState")
                failed_usage = event.get("usage")
                failed_context = event.get("context")
                # 失败前那次压缩：这一轮可能压过之后才失败，记忆回存的是压缩后的消息，
                # 而「早期消息已经被摘要掉」这句话只能从这里带到用户面前。
                failed_compaction = event.get("compaction")
                error_code = str(event.get("code") or "")
                error_kwargs = {
                    "usage": failed_usage if isinstance(failed_usage, dict) else None,
                    "context": failed_context if isinstance(failed_context, dict) else None,
                    "compaction": failed_compaction if isinstance(failed_compaction, dict) else None,
                    "code": error_code,
                    "subagent_usage": _dict_or_none(event.get("subagentUsage")),
                }
                if error_code in TURN_CUT_SHORT:
                    raise SidecarError(detail, failed_state, human=detail, **error_kwargs)
                if OAUTH_REFRESH_FAILED in detail and refresh_was_rejected(detail):
                    # 订阅连接的授权失效了(对方拒绝刷新):说清楚、给去处(界面认 code),原文收进详情。凭据已经在 sidecar
                    # 放手时记成要重新授权(见 providers.auth.note_refresh_failure),设置页那一行同时变成「授权过期」。
                    error_kwargs["code"] = "oauth_expired"
                    raise SidecarError(detail, failed_state, human=tr("aiErr_oauthExpired"), **error_kwargs)
                if _connection_lost(detail):
                    raise SidecarError(detail, failed_state, human=tr("aiErr_connectionLost"), **error_kwargs)
                if not saw_tool:
                    raise SidecarError(
                        "aiErr_turnFailedCheckProvider", failed_state, detail=detail,
                        human=tr("aiErr_turnFailedCheckProvider", detail=detail), **error_kwargs,
                    )
                raise SidecarError(detail, failed_state, **error_kwargs)
            elif kind == "aborted":
                # 用户按了停止,但这一轮**跑过**:说过的、做过的、花掉多少都要交回去。
                # 只回一个 turnId 会让后端把记忆回滚到上一次成功,而工具调用的副作用已经落库
                # —— 下一轮模型会以为自己没做过,再做一遍(见 sidecar 的 stopped.ts)。
                aborted = True
                result_text = str(event.get("text", ""))
                result_state = event.get("sessionState")
                usage = event.get("usage")
                result_usage = usage if isinstance(usage, dict) else None
                context = event.get("context")
                result_context = context if isinstance(context, dict) else None
                compaction = event.get("compaction")
                result_compaction = compaction if isinstance(compaction, dict) else None
                result_subagent_usage = _dict_or_none(event.get("subagentUsage"))
                watchdog.stop()
                break
    finally:
        # Every terminal path owns the same cleanup: success, protocol error, callback error,
        # timeout, and user abort. Stop the clocks first — a timer that fires while we are
        # reaping the child would turn a finished turn into a timeout. Close and unregister the
        # steering channel before reaping the child so concurrent requests immediately see that
        # this turn can no longer be steered.
        watchdog.stop()
        live.close()
        if session_id:
            with _LIVE_LOCK:
                if _LIVE.get(session_id) is live:
                    del _LIVE[session_id]
        stderr_tail = _tail(child.finish())
    #: 两把表说的是两件事,文案也必须分开:一个是「连续 N 秒没有进展」,一个是「总时长超过 N 小时」。
    #: 只在**没有 turn_done** 时才算超时:定时器可能正好和收尾擦肩而过,已经拿到结果的一轮不算被杀。
    expired = watchdog.expired
    if expired is not None and result_text is None:
        step = _last_step_fragment(last_step)
        if expired == "hard":
            key = "aiErr_turnHardCap"
            params: dict[str, object] = {"hours": f"{TURN_HARD_CAP_SECONDS / 3600:g}", "last_step": step}
        else:
            key = "aiErr_turnIdleTimeout"
            params = {"seconds": f"{TURN_TIMEOUT_SECONDS:g}", "last_step": step}
        # `human` 是落进对话气泡的那一句(见 domain/agent/host),按**此刻**的语言渲染。
        # 它必须带「最后一步」:用户看到「明明在正常跑」,是因为失败卡此前只说了超时,没说停在哪。
        human = tr(key, **params)
        if stderr_tail:
            raise SidecarError(f"{key}Detail", detail=stderr_tail, human=human, **params)
        raise SidecarError(key, human=human, **params)
    if result_text is None:
        if stderr_tail:
            raise SidecarError(stderr_tail)
        raise SidecarError("aiErr_sidecarExited", exit_code=process.returncode)
    if aborted:
        # A stopped turn is a normal outcome, not a failure: the user asked for it, and the
        # partial text is real output they watched arrive.
        return TurnResult(
            text=result_text, adapter_state=result_state, usage=result_usage, context=result_context,
            compaction=result_compaction, aborted=True, subagent_usage=result_subagent_usage,
        )
    if not result_text.strip() and not saw_tool:
        # A turn that finished with neither text nor tool calls means the model call itself failed
        # (unreachable base_url, wrong model name, bad key) and pi swallowed it. Never let that
        # surface as an empty chat bubble — the user has to be told why nothing came back.
        if stderr_tail:
            raise SidecarError(stderr_tail)
        raise SidecarError("aiErr_emptyReply", human=tr("aiErr_emptyReply"))
    return TurnResult(
        text=result_text.strip(),
        adapter_state=result_state,
        usage=result_usage,
        context=result_context,
        compaction=result_compaction,
        subagent_usage=result_subagent_usage,
    )


def _dict_or_none(value: object) -> dict | None:
    return value if isinstance(value, dict) else None


#: sidecar 报的「这一轮**跑起来了、但没说完**」(见 agent-sidecar/src/pi.ts 的 stallOf):输出额度用完、
#: 工具调用在路上丢了、供应商暂停,以及窗口装不下下一次请求(context_full,没有发出去)。它们的那句话就是原因,
#: 原样进对话 —— 不能落进下面「还没调过工具就失败 = 检查供应商配置」那条分支:base_url、模型名都没有错。
TURN_CUT_SHORT = frozenset({"output_limit", "tool_call_lost", "paused", "context_full"})


def _tail(text: str, limit: int = 1000) -> str:
    """长错误保留**开头和结尾**:开头才是根因(sidecar 的 describeError 把根因放在最前、stack 在后),
    只留尾部会让用户看到一截调用?、看不到到底为什么失败。根因分到三分之二。"""
    stripped = text.strip()
    if len(stripped) <= limit:
        return stripped
    head = max(1, limit * 2 // 3)
    return f"{stripped[:head]}\n...\n{stripped[-(limit - head):]}"


#: 网络/代理层失败的外形。这类错误不是供应商配置写错,也不该在已调过工具之后只剩一句
#: 「请稍后重试」—— 用户需要知道重试的是连接,而不是去翻 base_url / 模型名。
_CONNECTION_LOST = re.compile(
    r"ECONNRESET|ECONNREFUSED|ETIMEDOUT|ENOTFOUND|EAI_AGAIN|"
    r"network socket disconnected|TLS connection|socket disconnected|fetch failed|Connection error",
    re.IGNORECASE,
)


def _connection_lost(detail: str) -> bool:
    return bool(_CONNECTION_LOST.search(detail))


def _reported(event: dict, fallback_key: str) -> SidecarError:
    """sidecar 回了一条 `error` 事件:它说了原因就原样交出(那是它/供应商的话,我们不翻);
    没说就用 `fallback_key` 那一句。"""
    message = _tail(str(event.get("message") or ""))
    return SidecarError(message or fallback_key)


@dataclass
class CompactionResult:
    """一次手动压缩的结果。`compaction` 为 None 表示没有可压缩的内容(对话还太短)。"""

    adapter_state: object | None
    context: dict | None
    compaction: dict | None
    usage: dict | None = None


def compact_session(
    *,
    api_base: str,
    token: str,
    provider: dict | None,
    model: str | None,
    adapter_state: object | None,
    request_id: str = "",
) -> CompactionResult:
    """只压缩不对话 —— 界面上的「立即压缩」。

    单独走一次 sidecar 而不是"下一轮顺带压":用户点的是"现在把上下文整理掉",要求他先
    再问一句话才生效,和这个动作的语义对不上。摘要仍然会花一次模型调用,所以它是手动的。
    """
    if not provider or not model:
        raise SidecarError("aiErr_noProvider")
    frame = {
        "type": "compact",
        "turnId": request_id or uuid.uuid4().hex,
        "apiBase": api_base,
        "token": token,
        "provider": _provider_frame(provider),
        "model": model,
        "sessionState": adapter_state,
    }
    process = spawn_pi()
    assert process.stdin is not None and process.stdout is not None
    process.stdin.write(json.dumps(frame) + "\n")
    process.stdin.flush()
    process.stdin.close()
    # 摘要要真的调一次模型,给和一轮对话同量级的时限。
    child = ChildProcess(process, TURN_TIMEOUT_SECONDS)
    for line in child.lines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            #: 同上 —— 一行解不出 JSON 的输出不能无声丢(协议漂移时只能靠超时兜底)。
            logger.debug("sidecar 交来一行解不出 JSON 的输出,跳过: %.200r", line)
            continue
        if event.get("type") == "compacted":
            child.finish()
            return CompactionResult(
                adapter_state=event.get("sessionState"),
                context=event.get("context") if isinstance(event.get("context"), dict) else None,
                compaction=event.get("compaction") if isinstance(event.get("compaction"), dict) else None,
                usage=event.get("usage") if isinstance(event.get("usage"), dict) else None,
            )
        if event.get("type") == "error":
            child.finish()
            raise _reported(event, "aiErr_compactFailed")
    raise SidecarError(_tail(child.finish()) or "aiErr_compactNoResult")


#: pi 刷新订阅凭据失败时包的那一层(auth/resolve:`OAuth refresh failed for <provider>`),后面跟着各家自己的原话。
OAUTH_REFRESH_FAILED = "OAuth refresh failed"
_REJECTED = re.compile(
    r"invalid_grant|authorization grant is invalid|unauthori[sz]ed|refresh token (?:is )?(?:invalid|expired|revoked)|revoked",
    re.IGNORECASE,
)
_STATUS = re.compile(r"(?:status|failed|\()\s*(?:code\s*)?:?\s*([1-5]\d\d)\b", re.IGNORECASE)


def refresh_was_rejected(error: str) -> bool:
    """一次订阅凭据的刷新失败,是不是**对方明确不认这份凭据了**(要重新授权)。网络不通、超时、对方 5xx 不算 —— 下次多半就好,
    说成要重新授权是在没坏的时候喊坏。

    各家的错误原文不一样(pi 按供应商各写各的),认的是它们共有的那几样:OAuth 的 invalid_grant、「unauthorized」、
    令牌端点回的 400 / 401 / 403。网络错误(fetch failed、超时)、5xx 里没有这几样,自然不算。
    `error` 是连同 cause 的整句(sidecar 的 describeError)。**判据只有这一份**:
    凭据记成要重新授权(providers.auth.note_refresh_failure)和对话里那句「去重新授权」都用它。
    """
    if not error:
        return False
    statuses = {int(code) for code in _STATUS.findall(error)}
    return bool(_REJECTED.search(error)) or bool(statuses & {400, 401, 403})


def refresh_oauth_credential(*, api_base: str, token: str, pi_provider: str, profile_id: str, credential: dict | None) -> bool:
    """刷新一次订阅计划的 OAuth 凭据。返回 False 表示这个档案根本没登录过。

    **刷新协议不在这边**:各家的 refresh flow 在 pi 的 Provider 定义里,这里只是让 sidecar
    调一次 `models.getAuth` —— 它返回前会刷新并把新凭据经租约写回后端。自己在 Python 里
    实现刷新等于把六家协议再抄一遍,而当初把订阅制交给 pi 就是为了不抄。
    """
    frame = {
        "type": "refresh_credential",
        "turnId": "refresh",
        "piProvider": pi_provider,
        "profileId": profile_id,
        "credential": credential,
        "apiBase": api_base,
        "token": token,
    }
    process = spawn_pi()
    assert process.stdin is not None and process.stdout is not None
    process.stdin.write(json.dumps(frame) + "\n")
    process.stdin.flush()
    process.stdin.close()
    # 刷新是一次 token 交换,不该等到对话那种时限。
    child = ChildProcess(process, 60)
    for line in child.lines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            #: 同上 —— 一行解不出 JSON 的输出不能无声丢(协议漂移时只能靠超时兜底)。
            logger.debug("sidecar 交来一行解不出 JSON 的输出,跳过: %.200r", line)
            continue
        if event.get("type") == "credential_refreshed":
            child.finish()
            return bool(event.get("refreshed"))
        if event.get("type") == "error":
            child.finish()
            raise _reported(event, "aiErr_refreshFailed")
    raise SidecarError(_tail(child.finish()) or "aiErr_refreshNoResult")
