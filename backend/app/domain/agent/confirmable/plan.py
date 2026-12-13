"""`propose_plan`:「先计划」档里唯一开得出来的卡(ADR 0125 决定 6,见 domain/agent/plan_mode)。

卡上是模型写的计划(Markdown);人批了,这次对话回到进 `plan` 之前的那一档(`_leave_plan_mode`),回给模型
`{approved, permission_mode, plan}` —— 它照着做。人拒了就还在 `plan` 里,模型按拒绝的理由改了再提。

每次都问(`always_asks`):这张卡批的是「从现在起可以改东西了」,自动放行它等于没有这一档。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.db.models import AgentSession, User
from app.domain.agent import autopilot, plan_mode
from app.domain.agent.confirmable.registry import CardRequest, ConfirmableTool, Summary, confirmable_tool
from app.domain.agent.errors import ConfirmationError

#: 计划正文的上限(字符)。一份计划写到这么长,该拆成几步分别提了。
PLAN_CHARS_CAP = 20_000


class ProposePlanRequest(CardRequest):
    """`propose_plan` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    plan: str


def _validate(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    text = str(payload.get("plan") or "").strip()
    if not text:
        raise ConfirmationError("planErr_empty")
    if len(text) > PLAN_CHARS_CAP:
        raise ConfirmationError("planErr_tooLong", limit=PLAN_CHARS_CAP)
    payload["plan"] = text


def _summarize(db: Session, payload: dict[str, Any]) -> Summary:
    first = next((line.strip("# ").strip() for line in str(payload.get("plan") or "").splitlines() if line.strip()), "")
    return "confirm_proposePlan", {"head": first[:80]}


def _leave_plan_mode(db: Session, approver: User, session: AgentSession) -> str:
    """回到进这一档之前的那一档,回它的名字。会话已经不在这一档(人自己切走了)就不动。

    回去也走 `set_permission_mode` —— 回到 bypass 照样要 admin(进计划档之后角色可能变了),过不了就让这张卡失败、
    把原因写在卡上,不悄悄退回别的档。
    """
    if not plan_mode.in_plan_mode(session):
        return session.permission_mode
    target = session.plan_return_mode or "manual"
    autopilot.set_permission_mode(db, approver, session, target)
    return target


def _execute(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    session = db.get(AgentSession, confirmation.session_id) if confirmation.session_id else None
    approver = db.get(User, actor) if actor else None
    if session is None or approver is None:
        raise ConfirmationError("planErr_noSession")
    return {
        "approved": True,
        "permission_mode": _leave_plan_mode(db, approver, session),
        "plan": (confirmation.payload or {}).get("plan") or "",
    }


confirmable_tool(ConfirmableTool(
    name=plan_mode.PLAN_TOOL,
    request=ProposePlanRequest,
    permission="edit",
    cost="none",
    writes=("agent_sessions",),
    validate=_validate,
    summarize=_summarize,
    execute=_execute,
    always_asks=True,
))
