"""智能体层:`mosael_agent` —— 把一件事交给 Mosael 自己的智能体(ADR 0125 决定 4,作用域 `agent:run`)。

和在 Mosael 里开一段对话是同一件事:对话建在应用的工作区里、AI Studio 里看得见,这一轮用 Mosael 自己的全部工具
(不受对外清单限制 —— 那一轮在 Mosael 里跑,权限模式、确认卡、自动放行都照 Mosael 的规矩)。区别只在等的人:
这个调用一直等到这一轮做完(最多 `WAIT_SECONDS`),回智能体的答复和这一轮开过的卡。

这一轮开出确认卡时,和工具层一样交给宿主的人(见 `approval`):能问就问,问不了的留在 Mosael 里等人点,这边接着等。
回合令牌不带「这是哪个应用发起的」:卡由谁来批,看的是**批的那一刻**拿着哪个应用的令牌(ADR 0125 第 4 步的取舍)。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import anyio
import anyio.to_thread
import mcp_types as types
from mcp.server.context import ServerRequestContext
from sqlalchemy import select

from app.api.schemas import ConfirmationOut
from app.core.i18n import tr
from app.core.unit_of_work import unit_of_work
from app.db.models import AgentMessage, AgentSession, ToolConfirmation, User, now
from app.domain.agent import host, places
from app.domain.agent.sessions import writable_session
from app.domain.agent.use_cases import start_session
from app.mcp import approval, results
from app.mcp.auth import McpCaller

AGENT_TOOL = "mosael_agent"
#: 一次调用最多等这一轮多久。等不完就回「还在跑」和 session_id,宿主带着它再调一次接着等。
WAIT_SECONDS = 600.0
#: 隔多久看一眼这一轮跑完没有、有没有新开的卡。
POLL_SECONDS = 1.0
#: 对话标题里取任务的前多少个字。
TITLE_TASK_CHARS = 40


def definition() -> types.Tool:
    return types.Tool(
        name=AGENT_TOOL,
        description=tr("mcpAgent_toolDescription"),
        input_schema={
            "type": "object",
            "properties": {
                "task": {"type": "string", "description": tr("mcpAgent_task")},
                "session_id": {"type": "string", "description": tr("mcpAgent_session")},
            },
        },
    )


@dataclass(frozen=True)
class _Turn:
    """这一轮(从 `since` 起)此刻的样子。"""

    running: bool
    pending_cards: tuple[str, ...]


async def call(
    ctx: ServerRequestContext[Any, Any], caller: McpCaller, params: types.CallToolRequestParams
) -> types.CallToolResult | types.InputRequiredResult:
    if not caller.app.may("agent:run"):
        return results.failure(tr("mcpAgent_noScope"))
    if params.request_state:
        # 新协议下答完表单的重发:接着等原来那一轮,不再发一遍任务。对话 id 是客户端回传的,照样过对话的闸。
        try:
            session_id, since = _resumed(params.request_state)
        except (ValueError, KeyError, TypeError):
            return results.failure("request_state not recognized")
        await anyio.to_thread.run_sync(_ensure_writable, caller, session_id)
    else:
        arguments = params.arguments or {}
        task = str(arguments.get("task") or "").strip()
        session_id = str(arguments.get("session_id") or "").strip()
        if not task and not session_id:
            return results.failure(tr("mcpAgent_needTask"))
        session_id, since = await anyio.to_thread.run_sync(_start, caller, task, session_id)
    return await _follow(ctx, caller, params, session_id, since)


def _start(caller: McpCaller, task: str, session_id: str) -> tuple[str, datetime]:
    """开一段对话(或接着一段),把任务发出去;返回对话和这一轮从哪一刻算起。只给 session_id 不给任务,就是接着等它最近那一轮。"""
    with unit_of_work() as db:
        user = db.get(User, caller.user_id)
        if session_id:
            session = writable_session(db, user, session_id)
        else:
            title = tr("mcpAgent_title", app=caller.app.name, task=task[:TITLE_TASK_CHARS])
            session = start_session(db, user, caller.app.workspace_id, home=places.checked(places.STUDIO, ""), title=title)
        if not task:
            return session.id, _last_ask(db, session.id)
        since = now()
        host.post_user_message(db, session, task, user)
        return session.id, since


def _ensure_writable(caller: McpCaller, session_id: str) -> None:
    with unit_of_work() as db:
        writable_session(db, db.get(User, caller.user_id), session_id)


async def _follow(
    ctx: ServerRequestContext[Any, Any], caller: McpCaller, params: types.CallToolRequestParams, session_id: str, since: datetime
) -> types.CallToolResult | types.InputRequiredResult:
    """等这一轮做完;中途开出来的卡逐张交给宿主的人(同一次调用里每张只问一次)。"""
    deadline = time.monotonic() + WAIT_SECONDS
    asked: set[str] = set()
    while time.monotonic() < deadline:
        turn = await anyio.to_thread.run_sync(_turn, session_id, since)
        for card_id in turn.pending_cards:
            if card_id in asked:
                continue
            asked.add(card_id)
            card = await anyio.to_thread.run_sync(approval.look, caller, card_id)
            decided = await approval.decide(ctx, caller, card, params, state=_state(session_id, since, card_id))
            if isinstance(decided, types.InputRequiredResult):
                return decided
        if not turn.running:
            return results.data(await anyio.to_thread.run_sync(_conclusion, session_id, since))
        await anyio.sleep(POLL_SECONDS)
    return results.data({"session_id": session_id, "status": "running", "message": tr("mcpAgent_stillRunning")})


def _turn(session_id: str, since: datetime) -> _Turn:
    with unit_of_work() as db:
        session = db.get(AgentSession, session_id)
        pending = db.scalars(
            select(ToolConfirmation.id)
            .where(
                ToolConfirmation.session_id == session_id,
                ToolConfirmation.status == "pending",
                ToolConfirmation.created_at >= since,
            )
            .order_by(ToolConfirmation.created_at)
        ).all()
        return _Turn(running=session is not None and session.status == "running", pending_cards=tuple(pending))


def _conclusion(session_id: str, since: datetime) -> dict[str, Any]:
    """这一轮的结论:智能体最后说的那段话,和这一轮开过的卡(做了什么、结局如何)。"""
    with unit_of_work() as db:
        reply = db.scalars(
            select(AgentMessage.content)
            .where(AgentMessage.session_id == session_id, AgentMessage.role == "assistant", AgentMessage.created_at >= since)
            .order_by(AgentMessage.created_at.desc())
            .limit(1)
        ).first()
        cards = db.scalars(
            select(ToolConfirmation)
            .where(ToolConfirmation.session_id == session_id, ToolConfirmation.created_at >= since)
            .order_by(ToolConfirmation.created_at)
        ).all()
        actions = [
            {"tool": card.tool, "summary": ConfirmationOut.model_validate(card).summary, "status": card.status} for card in cards
        ]
        return {"session_id": session_id, "status": "done", "reply": reply or "", "actions": actions}


def _last_ask(db: Any, session_id: str) -> datetime:
    """这段对话最近一次有人说话的时刻 —— 「接着等」等的就是从那一刻起的这一轮。"""
    last = db.scalars(
        select(AgentMessage.created_at)
        .where(AgentMessage.session_id == session_id, AgentMessage.role == "user")
        .order_by(AgentMessage.created_at.desc())
        .limit(1)
    ).first()
    return last or now()


def _state(session_id: str, since: datetime, card_id: str) -> str:
    """新协议下这一问写进 `request_state` 的话:哪段对话、这一轮从哪一刻算起、问的是哪张卡。客户端原样回传,不可信 ——
    对话照样经 `writable_session` 的闸,卡照样经 `approval` 的闸。"""
    return json.dumps({"session": session_id, "since": since.isoformat(), "card": card_id})


def _resumed(state: str) -> tuple[str, datetime]:
    data = json.loads(state)
    return str(data["session"]), datetime.fromisoformat(str(data["since"]))
