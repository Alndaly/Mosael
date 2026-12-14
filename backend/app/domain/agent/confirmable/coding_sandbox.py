"""编码沙箱的两张卡(ADR 0126 决定 5):落回真目录(`edit`)、让容器联网(`external`)。

**落回**:开卡时把整份改动算好放进 payload(`_files`:每个文件的 unified diff、冲突标记、副本里那一份的哈希),
人批的就是卡上这一份 —— 批准那一刻逐个文件再对一次哈希(`coding_sandbox.changes.land`):开卡之后副本里又改过的不落、
真目录里拷出来之后又被改过的不覆盖,两样都列在结果里。写回之前按**批的人**再判一次真目录还在不在他的信任目录里。

**联网**:一个副本批一次,之后这个副本里 `sandbox_run(network=true)` 不再问 —— 装依赖往往要连着跑好几条。
卡上写明从哪个目录拷的、为什么要联网(模型交来的理由)。

**副本是谁的**:开卡的校验拿不到会话(`ConfirmableTool.validate` 只有工作区和开卡的人),所以按 id 找到副本,
核对它所在的那段对话归开卡的人;执行时卡上的会话(凭据认出来的)还得就是副本所在的那一段。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.db.models import AgentSession
from app.domain import host_files
from app.domain.agent.confirmable.registry import CardRequest, ConfirmableTool, Summary, confirmable_tool
from app.domain.agent.errors import ConfirmationError
from app.domain.coding_sandbox import changes, copies
from app.domain.coding_sandbox.errors import CodingSandboxError

#: 一张卡上的 diff 最多这么多字。再多人也读不完 —— 让模型按 `paths` 分几次落。
MAX_CARD_DIFF_CHARS = 400_000


def _owned(db: Session, sandbox_id: str, actor: str | None, session_id: str | None = None) -> copies.Sandbox:
    """这个副本,且它所在的那段对话归 `actor`(给了 `session_id` 还得就是那一段)。说不通一律当作「没有这个副本」。"""
    try:
        sandbox = copies.locate(sandbox_id)
    except CodingSandboxError as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc
    session = db.get(AgentSession, sandbox.session_id)
    if session is None or not actor or session.owner_user_id != actor or (session_id and session_id != sandbox.session_id):
        raise ConfirmationError("codingSandboxErr_missing", sandbox_id=sandbox_id)
    return sandbox


def _still_trusted(db: Session, sandbox: copies.Sandbox, actor: str | None) -> None:
    try:
        host_files.ensure_trusted_path(db, sandbox.source, actor=actor, must_exist=True, directory=True)
    except (host_files.HostFileError, host_files.HostFileNotAllowed) as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc


# ---------- 落回 ----------


def _validate_apply(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    sandbox = _owned(db, str(payload.get("sandbox_id") or ""), actor)
    _still_trusted(db, sandbox, actor)
    try:
        found = changes.changes(sandbox, payload.get("paths") or ())
    except CodingSandboxError as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc
    if not found:
        raise ConfirmationError("codingSandboxErr_nothingToApply")
    chars = sum(len(change.diff) for change in found)
    if chars > MAX_CARD_DIFF_CHARS:
        raise ConfirmationError("codingSandboxErr_diffTooLarge", chars=chars, limit=MAX_CARD_DIFF_CHARS)
    payload["_source"] = sandbox.source
    payload["_files"] = [change.as_dict() for change in found]


def _summarize_apply(db: Session, payload: dict[str, Any]) -> Summary:
    return "confirm_sandboxApply", {"count": len(payload.get("_files") or []), "source": payload.get("_source") or ""}


def _execute_apply(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload or {}
    sandbox = _owned(db, str(payload.get("sandbox_id") or ""), actor, confirmation.session_id)
    _still_trusted(db, sandbox, actor)
    expected = {str(one["path"]): one.get("after") for one in payload.get("_files") or []}
    try:
        landing = changes.land(sandbox, expected)
    except CodingSandboxError as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc
    copies.settle(sandbox.session_id, sandbox.id, landing.landed)
    return {
        "source": sandbox.source,
        "applied": landing.applied,
        "conflicts": landing.conflicts,
        "changed_since_card": landing.changed_since_card,
    }


class SandboxApplyRequest(CardRequest):
    """`sandbox_apply` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    sandbox_id: str
    paths: list[str] = []


confirmable_tool(ConfirmableTool(
    name="sandbox_apply",
    request=SandboxApplyRequest,
    permission="edit",
    cost="none",
    writes=(),
    validate=_validate_apply,
    summarize=_summarize_apply,
    execute=_execute_apply,
))


# ---------- 联网 ----------


def _validate_network(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    sandbox = _owned(db, str(payload.get("sandbox_id") or ""), actor)
    if sandbox.network:
        raise ConfirmationError("codingSandboxErr_networkAlready")
    payload["_source"] = sandbox.source


def _summarize_network(db: Session, payload: dict[str, Any]) -> Summary:
    return "confirm_sandboxAllowNetwork", {"source": payload.get("_source") or "", "reason": payload.get("reason") or ""}


def _execute_network(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload or {}
    sandbox = _owned(db, str(payload.get("sandbox_id") or ""), actor, confirmation.session_id)
    copies.allow_network(sandbox.session_id, sandbox.id)
    return {"sandbox_id": sandbox.id, "network": True}


class SandboxAllowNetworkRequest(CardRequest):
    """`sandbox_allow_network` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    sandbox_id: str
    reason: str


confirmable_tool(ConfirmableTool(
    name="sandbox_allow_network",
    request=SandboxAllowNetworkRequest,
    permission="external",
    cost="none",
    writes=(),
    validate=_validate_network,
    summarize=_summarize_network,
    execute=_execute_network,
))

