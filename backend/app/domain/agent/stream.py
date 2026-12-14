"""一轮对话在**进行中**的样子:正在流出来的文字、思考、工具调用。

前端每 1.5 秒来问一次「这一轮到哪儿了」,答案就从这里取。它是**进程内的**、只属于当前这一轮:
后端一重启,线程即死、`finally` 执行不到,会话会永远卡在「思考中」——所以启动时由
`host.reconcile_orphaned_agent_sessions()` 统一拨回(见 docs/PROCESS_STATE.md)。

从 host.py 里分出来:那边是**一轮怎么跑**(派线程、排队、计费、令牌),这边是**跑到哪儿了**。
两件事共用一个 1500 行的文件时,读的人得先分辨手里这段是哪一件。
"""

from __future__ import annotations

import logging
import threading
import time

from app.db.agent_turn_events import record_turn_event
from app.core.i18n import tr
from app.db.models import new_id, now
from app.domain.agent.textclean import decode_byte_fallback

logger = logging.getLogger(__name__)

_streams_lock = threading.Lock()


#: 收尾后的流状态还给前端留多久。前端每 1.5 秒轮询一次,一轮结束后最多再读几次;留 60 秒足够
#: 慢页面看到 done,又不会让长驻应用的 `_streams` 按「用过的会话数」无限增长。
STREAM_RETENTION_SECONDS = 60.0


_streams: dict[str, dict] = {}


def _prune_locked(now: float | None = None) -> None:
    """在持锁状态下清掉收尾太久的流。**只清 finished,不清正在跑的。**

    没有任何收尾项时不读钟:测试会替换模块的 `time` 来精确控制思考时长,多读一次就把它用完了。
    """
    if not any(state.get("done") for state in _streams.values()):
        return
    moment = time.monotonic() if now is None else now
    stale = [
        session_id
        for session_id, state in _streams.items()
        if state.get("done") and moment - float(state.get("finished_at") or moment) >= STREAM_RETENTION_SECONDS
    ]
    for session_id in stale:
        _streams.pop(session_id, None)


def get_stream_state(session_id: str) -> dict:
    with _streams_lock:
        state = _streams.get(session_id)
        #: 只在**被读的这一条已经收尾**时才看钟回收;正在跑的读取路径不碰时钟(测试会替换它)。
        if state is not None and state.get("done"):
            _prune_locked()
            state = _streams.get(session_id)
        if not state:
            return {"text": "", "done": True, "seq": 0, "timeline": []}
        snapshot = dict(state)
        snapshot["timeline"] = [dict(item) for item in state.get("timeline", [])]
        return snapshot


def _stream_turn_id(session_id: str) -> str | None:
    """这一轮落在库里的 id(见 `app.db.agent_turn_events`)。收尾后由调用方删掉它的行。"""
    with _streams_lock:
        state = _streams.get(session_id)
        if not state:
            return None
        return str(state.get("turn_id") or "") or None


def _stream_segment_boundary(session_id: str) -> tuple[str, int] | None:
    """当前段的 `(turn_id, seq)`；冻结这一段时用来删掉已经写进消息的旧事件。"""
    with _streams_lock:
        state = _streams.get(session_id)
        if not state or not state.get("turn_id"):
            return None
        return str(state["turn_id"]), int(state.get("seq") or 0)


def _stream_reset(session_id: str) -> None:
    with _streams_lock:
        # first_token_at:这一轮**第一个** token(正文或思考,谁先算谁)到达的 monotonic 时刻。
        # 它和轮总时长一起,才把「等模型」拆成了「等第一个字」和「后面一路吐完」——只有总时长的话,
        # 一轮 30 秒既可能是模型想了 29 秒,也可能是它稳稳吐了 30 秒的长文,而这两件事该做的
        # 优化正好相反。None 表示这一轮还没吐过任何 token(或者根本没跑起来)。
        _streams[session_id] = {
            "text": "",
            "done": False,
            "finished_at": None,
            "seq": 0,
            "segment": 0,
            "timeline": [],
            "tool_starts": {},
            "first_token_at": None,
            #: 这一轮在库里叫什么(见 `app.db.agent_turn_events`)。事件按 (turn_id, seq) 落库,
            #: 重启收尾时靠它把「做到哪一步」找回来。
            "turn_id": new_id(),
            #: 这一轮开始的时刻(UTC,和库里其它时间同一种形状),界面的「已用 …」从它算。
            "started_at": now(),
        }


def _close_open_thinking(state: dict) -> None:
    """把最后一块还开着的思考标记为结束。

    **不能只靠 `thinking_end`**:它取决于供应商发不发那个事件,而有的(如 k3 这条链路)思考完
    直接开始吐正文,一个 end 都没有。于是那张卡顶着一个永远转不完的「思考中…」,底下正文却已经
    写完了 —— 用户看到的是矛盾的两句话。

    正文开始、或者开始调工具,本身就是思考已经结束的确凿证据,不需要供应商再宣布一次。

    只看末尾一项:任何往时间线追加的路径都会先调这个函数,所以还开着的思考块只可能在最后。

    收起时记下这段思考用了多久(`duration_seconds`),界面在「已思考」右侧显示,和工具卡一样。
    起点记在流状态里(`thinking_started`)而不是块上 —— 单调时钟的读数对前端没有意义。
    """
    timeline: list[dict] = state.setdefault("timeline", [])
    if timeline and timeline[-1].get("type") == "thinking" and not timeline[-1].get("done"):
        timeline[-1]["done"] = True
        started = state.pop("thinking_started", None)
        if started is not None:
            timeline[-1]["duration_seconds"] = round(max(0.0, time.monotonic() - started), 1)


def _checkpoint_text(state: dict) -> tuple[int, dict] | None:
    """把当前这段已经说出的正文写成一个事件，**只在它被工具/思考切开时**。

    不写逐 token：检查点只为了重启后还能把「说明 → 工具 → 说明」按原位置排回去。
    """
    timeline = state.get("timeline") or []
    if not timeline or timeline[-1].get("type") != "text":
        return None
    text = str(timeline[-1].get("text") or "")
    if not text.strip():
        return None
    state["seq"] = int(state.get("seq") or 0) + 1
    return state["seq"], {"type": "text", "text": text}


def _stream_tool_event(session_id: str, event: dict) -> None:
    """pi 工具事件 → 流里的工具卡:tool_start 建卡(running),tool_end 更新(done/error)。

    subtool 是子智能体内部的一步,同样建卡/收卡,条目带 parent_id(发起它的
    run_subagent 调用)。父流只是实时运输载体:界面会把它归入对应子会话,父对话不渲染。

    **每改一次时间线,同步往库里写一份这张卡的完整快照**(见 `app.db.agent_turn_events`):
    后端重启时内存没了,库里那一份就是「做到哪一步」的全部来源。数据库写放在锁**外面** ——
    拿锁的时候只改内存,SSE 的读不该排在 SQLite 的提交后面。
    """
    with _streams_lock:
        state = _streams.get(session_id)
        if state is None:
            return
        starts = event.get("type") in {"tool_start", "subagent_result"} or (
            event.get("type") == "subtool" and event.get("phase") == "start"
        )
        checkpoint = _checkpoint_text(state) if starts else None
        snapshot = _apply_tool_event(state, event)
        state["seq"] += 1
        turn_id = str(state.get("turn_id") or "")
        seq = int(state["seq"])
    if checkpoint is not None:
        _record_turn_event(session_id=session_id, turn_id=turn_id, seq=checkpoint[0], kind="text", payload=checkpoint[1])
    if snapshot is None:
        return
    _record_turn_event(
        session_id=session_id,
        turn_id=turn_id,
        seq=seq,
        kind=str(event.get("type") or snapshot["type"]),
        payload=snapshot,
    )


def _apply_tool_event(state: dict, event: dict) -> dict | None:
    """把事件应用进内存时间线,返回**改完之后那张卡的快照**(没有卡可改时返回 None)。

    快照而不是「改动」:重启收尾时按 seq 顺序折叠,同一张卡后一份覆盖前一份 —— 工具结束时整张卡
    都变了(状态、结果、用时),只存差分的话收尾那边得把整套状态机再实现一遍。
    """
    timeline: list[dict] = state.setdefault("timeline", [])
    if event.get("type") == "subagent_result":
        # 后台派发的子智能体跑完了:把存档填回发起它的那张 run_subagent 卡。
        # 卡的 content(模型看的那份「已派发」回执)不动 —— 历史不能改;details 是 UI 的。
        parent_id = str(event.get("parentCallId") or "")
        for item in timeline:
            tool = item.get("tool")
            if item.get("type") == "tool" and isinstance(tool, dict) and tool.get("id") == parent_id:
                result = tool.get("result")
                if not isinstance(result, dict):
                    result = {"content": result} if result is not None else {}
                details = result.get("details")
                if not isinstance(details, dict):
                    details = {}
                details["subagent"] = event.get("archive")
                result["details"] = details
                tool["result"] = result
                return {"type": "tool", "tool": dict(tool)}
        return None
    if event.get("type") == "subtool":
        call_id = str(event.get("toolCallId") or "")
        starts = state.setdefault("tool_starts", {})
        if event.get("phase") == "start":
            starts[f"sub:{call_id}"] = time.monotonic()
            card = {
                "type": "subtool",
                "parent_id": str(event.get("parentCallId") or ""),
                "tool": {
                    "id": call_id,
                    "name": event.get("toolName"),
                    "args": event.get("args"),
                    "status": "running",
                    "usage": {"started_at": now().isoformat()},
                },
            }
            timeline.append(card)
            return {"type": "subtool", "parent_id": card["parent_id"], "tool": dict(card["tool"])}
        started = starts.pop(f"sub:{call_id}", None)
        usage = {"finished_at": now().isoformat()}
        if isinstance(started, (int, float)):
            usage["duration_seconds"] = round(max(0.0, time.monotonic() - started), 1)
        for item in timeline:
            tool = item.get("tool")
            if item.get("type") == "subtool" and isinstance(tool, dict) and tool.get("id") == call_id:
                tool["status"] = "error" if event.get("isError") else "done"
                tool["result"] = event.get("result")
                tool["usage"] = {**(tool.get("usage") if isinstance(tool.get("usage"), dict) else {}), **usage}
                return {"type": "subtool", "parent_id": item.get("parent_id"), "tool": dict(tool)}
        return None
    if event.get("type") == "tool_start":
        _close_open_thinking(state)
        tool_call_id = str(event.get("toolCallId") or "")
        started_at = now().isoformat()
        state.setdefault("tool_starts", {})[tool_call_id] = time.monotonic()
        card = {
            "id": tool_call_id,
            "name": event.get("name"),
            "args": event.get("args"),
            "status": "running",
            "usage": {"started_at": started_at},
        }
        timeline.append({"type": "tool", "tool": card})
        return {"type": "tool", "tool": dict(card)}
    if event.get("type") == "tool_end":
        tool_call_id = str(event.get("toolCallId") or "")
        started = state.setdefault("tool_starts", {}).pop(tool_call_id, None)
        usage = {"finished_at": now().isoformat()}
        if isinstance(started, (int, float)):
            usage["duration_seconds"] = round(max(0.0, time.monotonic() - started), 1)
        for item in timeline:
            tool = item.get("tool")
            if item.get("type") == "tool" and isinstance(tool, dict) and tool.get("id") == tool_call_id:
                tool["status"] = "error" if event.get("isError") else "done"
                tool["result"] = event.get("result")
                tool["usage"] = {**(tool.get("usage") if isinstance(tool.get("usage"), dict) else {}), **usage}
                return {"type": "tool", "tool": dict(tool)}
    return None


def stream_hook_run(session_id: str, run: dict) -> None:
    """一条 hook 的一次执行 → 时间线上的一行(ADR 0126 决定 4,见 domain/agent/hooks/firing)。

    开跑时一份「进行中」,跑完同一个 `id` 再来一份结果,后一份盖前一份 —— 和工具卡同一种快照写法,
    重启收尾时按 `id` 折叠(见 app.db.agent_turn_events.collapse_timeline)。这段对话此刻没在跑一轮(没有流)就不记。
    """
    with _streams_lock:
        state = _streams.get(session_id)
        if state is None:
            return
        timeline: list[dict] = state.setdefault("timeline", [])
        entry = {"type": "hook", "hook": dict(run)}
        for index, item in enumerate(timeline):
            hook = item.get("hook")
            if item.get("type") == "hook" and isinstance(hook, dict) and hook.get("id") == run.get("id"):
                timeline[index] = entry
                break
        else:
            _close_open_thinking(state)
            timeline.append(entry)
        state["seq"] = int(state.get("seq") or 0) + 1
        turn_id = str(state.get("turn_id") or "")
        seq = int(state["seq"])
    _record_turn_event(session_id=session_id, turn_id=turn_id, seq=seq, kind="hook", payload=entry)


def _record_turn_event(*, session_id: str, turn_id: str, seq: int, kind: str, payload: dict) -> None:
    """落一个事件。**写失败不能连累这一轮** —— 过程记录是给人回看的,模型那一轮该跑完还得跑完。"""
    if not turn_id:
        return
    try:
        record_turn_event(session_id=session_id, turn_id=turn_id, seq=seq, kind=kind, payload=payload)
    except Exception:  # noqa: BLE001 —— 过程日志写不进去不是这一轮失败的理由
        logger.warning("could not persist a turn event for session %s (seq %s)", session_id, seq, exc_info=True)



def _stream_thinking(session_id: str, event: dict) -> None:
    """思考增量 → 时间线上的思考块。

    **和正文分开成条**:思考不是回答,混进 text 会被落库成助手消息的内容,复制按钮也会把它
    一起复制走。单独成块还让"思考发生在哪一步之前"这件事保留下来 —— 一轮里可能思考、调工具、
    再思考,顺序本身就是信息。

    `done` 由 thinking_end 置上,前端据此把这块收起来(思考中展开、结束后折叠)。
    """
    with _streams_lock:
        state = _streams.get(session_id)
        if state is None:
            return
        timeline: list[dict] = state.setdefault("timeline", [])
        if event.get("type") == "thinking_end":
            _close_open_thinking(state)
        else:
            delta = str(event.get("delta", ""))
            if not delta:
                return
            _mark_first_token(state)
            # 未结束的那一块继续追加;已结束的不能再追加 —— 那是下一段思考。
            if timeline and timeline[-1].get("type") == "thinking" and not timeline[-1].get("done"):
                timeline[-1]["text"] = str(timeline[-1].get("text", "")) + delta
            else:
                checkpoint = _checkpoint_text(state)
                timeline.append({"type": "thinking", "text": delta, "done": False})
                state["thinking_started"] = time.monotonic()
                if checkpoint is not None:
                    turn_id = str(state.get("turn_id") or "")
                    _record_turn_event(session_id=session_id, turn_id=turn_id, seq=checkpoint[0], kind="text", payload=checkpoint[1])
        state["seq"] += 1


def _mark_first_token(state: dict) -> None:
    """记下这一轮第一个 token 的时刻。**只记第一次** —— 后面的 delta 不该把它往后推。

    思考也算:对着一个「思考中…」等了八秒的人,不会因为那八秒吐的是思考就觉得自己没在等。
    """
    if state.get("first_token_at") is None:
        state["first_token_at"] = time.monotonic()


def _stream_append(session_id: str, delta: str) -> None:
    with _streams_lock:
        state = _streams.get(session_id)
        if state is not None:
            _mark_first_token(state)
            state["text"] += delta
            timeline: list[dict] = state.setdefault("timeline", [])
            # 正文开始 = 思考结束,不等供应商发 thinking_end(有的根本不发)。
            _close_open_thinking(state)
            if timeline and timeline[-1].get("type") == "text":
                timeline[-1]["text"] = str(timeline[-1].get("text", "")) + delta
            else:
                timeline.append({"type": "text", "text": delta})
            state["seq"] += 1


def _stream_segment_snapshot(session_id: str) -> dict:
    """当前 assistant 段到此为止的正文与 timeline。

    steer 被模型消费时调用：先把已经发生的内容冻结成一个独立段，再让主循环从空状态继续。
    `first_token_at` / `turn_id` 保留在流状态里，仍属于同一个 turn。
    """
    with _streams_lock:
        state = _streams.get(session_id)
        if not state:
            return {"text": "", "timeline": []}
        _close_open_thinking(state)
        return {"text": str(state.get("text") or ""), "timeline": [dict(item) for item in state.get("timeline", [])]}


def _stream_segment_reset(session_id: str) -> None:
    """清空实时正文与 timeline，开始同一回合的下一段；保留 turn_id 与首 token 时刻。"""
    with _streams_lock:
        state = _streams.get(session_id)
        if state is None:
            return
        state["text"] = ""
        state["timeline"] = []
        state["tool_starts"] = {}
        state["segment"] = int(state.get("segment") or 0) + 1
        state["seq"] += 1


def _stream_finish(session_id: str, final_text: str, turn_id: str | None = None) -> None:
    """收尾一条流。`turn_id` 给了就只收尾那一轮；新一轮已经接上时，旧线程晚到的收尾不能把它标成 done。"""
    with _streams_lock:
        state = _streams.get(session_id)
        if turn_id is not None and (state is None or str(state.get("turn_id") or "") != turn_id):
            return
        if state is None:
            state = _streams.setdefault(
                session_id,
                {"text": "", "done": False, "seq": 0, "timeline": [], "turn_id": new_id()},
            )
        state["text"] = final_text
        timeline: list[dict] = state.setdefault("timeline", [])
        # 一轮结束时无论如何都不该再有"思考中"——哪怕这轮只思考没说话。
        _close_open_thinking(state)
        existing_text = "".join(str(item.get("text", "")) for item in timeline if item.get("type") == "text")
        if final_text and not existing_text:
            timeline.append({"type": "text", "text": final_text})
        elif final_text and final_text.startswith(existing_text) and len(final_text) > len(existing_text):
            tail = final_text[len(existing_text) :]
            if timeline and timeline[-1].get("type") == "text":
                timeline[-1]["text"] = str(timeline[-1].get("text", "")) + tail
            else:
                timeline.append({"type": "text", "text": tail})
        state["done"] = True
        state["finished_at"] = time.monotonic()
        state["seq"] += 1
        _prune_locked(state["finished_at"])


def settled_tool(tool: dict) -> dict:
    """落库那一刻还在 `running` 的工具卡 → 一张收了尾的卡(`error`,说明这一步没等到结果)。

    **落库的时间线里不能有还在跑的工具。** 落库就是这一轮(或这一段)结束了:之后不会再有 `tool_end`
    来改这张卡 —— 线程死了(后端重启)、用户停了、模型调用失败了,或者一段被插话截断、流已经换了一段。
    留着 `running`,界面上那一行就**永远转圈**,而对话其实早往下走了(维护者截图:ask_user 等人回答时
    后端重启,答完之后新的一轮都跑了十几分钟,上面那行还在转)。和思考块「落库一律标 done」同一条规矩。

    不改成 `done`:没拿到结果就说做完了,是在替工具编一个结局。已经挂上去的东西(后台子智能体回填的
    存档)留着,只补一句为什么没有结果。
    """
    card = dict(tool)
    if card.get("status") != "running":
        return card
    card["status"] = "error"
    result = card.get("result")
    result = dict(result) if isinstance(result, dict) else {}
    result.setdefault("content", [{"type": "text", "text": tr("agentTurn_toolNeverFinished")}])
    card["result"] = result
    return card


def settled_hook(run: dict) -> dict:
    """落库时还写着「进行中」的那一行 hook:这一轮已经收尾,它不会再跑完了 —— 和没跑完的工具卡同一个处理。"""
    if run.get("status") != "running":
        return run
    return {**run, "status": "failed", "output": tr("agentTurn_toolNeverFinished")}


def _timeline_for_payload(stream_state: dict, final_text: str) -> list[dict]:
    """Return the persisted, display-ready event order for one assistant turn.

    The live stream stores a denormalized text snapshot plus an ordered timeline. The snapshot
    is for quick SSE consumers; the timeline is what the chat UI needs after refresh so tool
    cards stay where they actually happened.
    """
    timeline: list[dict] = []
    for item in stream_state.get("timeline") or []:
        if item.get("type") == "text":
            text = decode_byte_fallback(str(item.get("text", "")))
            if text:
                timeline.append({"type": "text", "text": text})
        elif item.get("type") == "tool" and isinstance(item.get("tool"), dict):
            timeline.append({"type": "tool", "tool": settled_tool(item["tool"])})
        elif item.get("type") == "subtool" and isinstance(item.get("tool"), dict):
            # 子智能体的步骤要活过刷新 —— 这里此前只认三种类型,subtool 落库时被静默丢掉,
            # 于是流式期间嵌套卡都在,一刷新全没了。
            timeline.append({"type": "subtool", "parent_id": item.get("parent_id"), "tool": settled_tool(item["tool"])})
        elif item.get("type") == "hook" and isinstance(item.get("hook"), dict):
            timeline.append({"type": "hook", "hook": settled_hook(item["hook"])})
        elif item.get("type") == "thinking":
            text = decode_byte_fallback(str(item.get("text", "")))
            if text:
                # 落库时一律标 done:重新打开会话时那段思考早就结束了,留 False 会让它
                # 顶着一个永远转不完的"思考中"。
                block: dict = {"type": "thinking", "text": text, "done": True}
                if isinstance(item.get("duration_seconds"), (int, float)):
                    block["duration_seconds"] = item["duration_seconds"]
                timeline.append(block)
    existing_text = "".join(str(item.get("text", "")) for item in timeline if item.get("type") == "text")
    if final_text and not existing_text:
        timeline.append({"type": "text", "text": final_text})
    elif final_text and final_text.startswith(existing_text) and len(final_text) > len(existing_text):
        tail = final_text[len(existing_text) :]
        if timeline and timeline[-1].get("type") == "text":
            timeline[-1]["text"] = str(timeline[-1].get("text", "")) + tail
        else:
            timeline.append({"type": "text", "text": tail})
    return timeline
