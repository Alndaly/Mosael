"""「本会话允许 `<前缀>` 在 `<信任目录>` 里运行」:记下、查、撤(ADR 0125 决定 6,修订 ADR 0106)。

**记下**:人在一张 `host_run_command` 卡上勾了 `allow_prefix` 并亲手批准(`decision_mode == "manual"`)。卡上提议的前缀和
信任目录是开卡时就算好、写进 payload 的(`_prefix`、`_root`,见 confirmable/files)—— 批的人看见的就是记下的。
外部宿主代批(`host`)、自动放行都**不**记:这是 `external` 档里唯一能「本会话允许」的口子，只由坐在 Mosael 前的人开。

**查**(`covering`,由 `autopilot.decide` 经工具的 `grant` 调到):三条同时满足 ——

1. 命令 + 参数在前缀之下(`host_command_prefixes.covers`);
2. 工作目录(真实路径)在那个信任目录下，而那个目录**此刻**仍是这个人的信任目录;
3. 仍在这次对话里，且是批它的那个人在跑。

**撤**:删那一行。对话删了，行跟着没。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AgentSession, CommandAllowance, ToolConfirmation
from app.domain import host_command_prefixes, host_files
from app.domain.permissions import NotVisible

TOOL = "host_run_command"
#: 卡上那个开关在 payload 里的名字(也是 ConfirmableTool.choices 里声明的那一个)。
CHOICE = "allow_prefix"
#: 一次对话里最多记多少条。超了就不再记(卡照样执行),人可以先撤几条。
MAX_PER_SESSION = 20


class CommandAllowanceError(NotVisible):
    """要撤的那一条不在这次对话里(api 回 404)。"""


def record_from_card(db: Session, confirmation: ToolConfirmation) -> CommandAllowance | None:
    """批准一张勾了 `allow_prefix` 的卡时记下一条;不该记的(没勾、不是人亲手批、没有可提议的前缀、已经有了)回 None。"""
    payload = confirmation.payload or {}
    prefix = payload.get("_prefix")
    root = str(payload.get("_root") or "")
    if (
        payload.get(CHOICE) is not True
        or confirmation.decision_mode != "manual"
        or not confirmation.session_id
        or not confirmation.decided_by
        or not isinstance(prefix, list)
        or not host_command_prefixes.is_valid_prefix(prefix)
        or not root
    ):
        return None
    existing = _entries(db, confirmation.session_id)
    for entry in existing:
        if entry.granted_by == confirmation.decided_by and entry.prefix == prefix and entry.root == root:
            return None
    if len(existing) >= MAX_PER_SESSION:
        return None
    entry = CommandAllowance(
        session_id=confirmation.session_id,
        tool=TOOL,
        prefix=[str(one) for one in prefix],
        root=root,
        granted_by=confirmation.decided_by,
        confirmation_id=confirmation.id,
    )
    db.add(entry)
    db.flush()
    return entry


def covering(db: Session, confirmation: ToolConfirmation, user_id: str) -> dict[str, Any] | None:
    """此前记下的哪一条覆盖这张卡;回放行依据(进 decision_detail),没有回 None。"""
    payload = confirmation.payload or {}
    cwd = str(payload.get("_cwd") or "")
    if not confirmation.session_id or not cwd:
        return None
    argv = [str(payload.get("command") or ""), *[str(one) for one in payload.get("args") or []]]
    trusted = {str(Path(folder)) for folder in host_files.trusted_folders(db, actor=user_id)}
    for entry in _entries(db, confirmation.session_id):
        if entry.granted_by != user_id or entry.tool != TOOL:
            continue
        if entry.root not in trusted or not _inside(cwd, entry.root):
            continue
        if not host_command_prefixes.covers(entry.prefix, argv):
            continue
        return {"allowance": entry.id, "prefix": entry.prefix, "root": entry.root, "granted_by_card": entry.confirmation_id}
    return None


def revoke(db: Session, session: AgentSession, allowance_id: str) -> None:
    """撤掉一条。只认这次对话里的;撤是安全操作，不看是谁批的(对话的主人能撤他对话里的任何一条)。"""
    entry = db.get(CommandAllowance, allowance_id)
    if entry is None or entry.session_id != session.id:
        raise CommandAllowanceError("agentErr_commandAllowanceMissing")
    db.delete(entry)
    db.flush()
    db.expire(session, ["command_allowances"])


def _entries(db: Session, session_id: str) -> list[CommandAllowance]:
    return list(db.scalars(
        select(CommandAllowance).where(CommandAllowance.session_id == session_id).order_by(CommandAllowance.granted_at)
    ))


def _inside(path: str, root: str) -> bool:
    candidate, base = Path(path), Path(root)
    return candidate == base or candidate.is_relative_to(base)
