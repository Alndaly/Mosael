"""设置 → 智能体 → Hooks:列、建、开关、删。

**本机命令这一行,建它就是批它。** ADR 0126 决定 4 说「建这一行时过一张 `external` 档的卡,批过之后每次跑不再问」。
hook 只能由人在设置里建(智能体没有建 hook 的工具 —— 「规则是人亲手定的」),所以那张卡就是设置里的那一步确认:
界面把命令、目录、「以后每次自动跑、不再问」摆在人面前,人按下「批准并保存」才发这个请求。这里守的是**谁能批**:
和批一张 `host_run_command` 卡同一组条件 —— 本机桌面版、部署管理员、目录在他的信任目录里。

**动作建好就不改。** 能改的只有开 / 关;改命令、改目录、换工作流都是新的一行、重新批。
"""

from __future__ import annotations

import os
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.i18n import LocalizedError
from app.db.models import AgentHook, User, Workflow
from app.domain import host_files
from app.domain.agent.places import KINDS as PLACE_KINDS
from app.domain.agent.hooks.actions import COMMAND_CHARS, argv_of
from app.domain.agent.hooks.catalog import ACTIONS, MOMENTS, TOOL_MOMENTS
from app.domain.permissions import ensure_workspace_access, ensure_workspace_perm

LABEL_CHARS = 120
TOOL_PATTERN_CHARS = 200


class HookError(LocalizedError, ValueError):
    """建 / 改一条 hook 时不合规矩。带 HTTP 状态(由 main 的异常处理翻)。"""

    def __init__(self, key: str, status: int = 422, **params: object) -> None:
        super().__init__(key, **params)
        self.status = status


def list_hooks(db: Session, user: User, workspace_id: str) -> list[AgentHook]:
    ensure_workspace_access(db, user, workspace_id)
    return list(db.scalars(
        select(AgentHook).where(AgentHook.workspace_id == workspace_id).order_by(AgentHook.created_at, AgentHook.id)
    ))


def create_hook(
    db: Session,
    user: User,
    workspace_id: str,
    *,
    label: str,
    moment: str,
    tool_pattern: str = "",
    places: list[str] | None = None,
    action: str,
    command: str = "",
    cwd: str = "",
    workflow_id: str | None = None,
) -> AgentHook:
    ensure_workspace_perm(db, user, workspace_id, "ai")
    label = label.strip()
    if not label or len(label) > LABEL_CHARS:
        raise HookError("hookErr_label", limit=LABEL_CHARS)
    if moment not in MOMENTS:
        raise HookError("hookErr_moment", moment=moment)
    tool_pattern = tool_pattern.strip()
    if tool_pattern and moment not in TOOL_MOMENTS:
        raise HookError("hookErr_toolPatternNeedsToolMoment")
    if len(tool_pattern) > TOOL_PATTERN_CHARS:
        raise HookError("hookErr_toolPatternTooLong", limit=TOOL_PATTERN_CHARS)
    kinds = sorted(set(places or []))
    unknown = [kind for kind in kinds if kind not in PLACE_KINDS]
    if unknown:
        raise HookError("hookErr_place", place=", ".join(unknown))
    if action not in ACTIONS:
        raise HookError("hookErr_action", action=action)
    hook = AgentHook(
        workspace_id=workspace_id, label=label, moment=moment, tool_pattern=tool_pattern, places=kinds,
        action=action, created_by=user.id,
    )
    if action == "command":
        hook.command, hook.cwd = _approved_command(db, user, command, cwd)
    else:
        hook.workflow_id = _workflow_in(db, workspace_id, workflow_id)
    db.add(hook)
    db.flush()
    return hook


def set_enabled(db: Session, user: User, workspace_id: str, hook_id: str, enabled: bool) -> AgentHook:
    hook = _hook(db, user, workspace_id, hook_id)
    hook.enabled = enabled
    return hook


def delete_hook(db: Session, user: User, workspace_id: str, hook_id: str) -> None:
    db.delete(_hook(db, user, workspace_id, hook_id))


def describe(hook: AgentHook, workflow_names: dict[str, str]) -> dict[str, Any]:
    """一行 hook 给设置页的样子。工作流名字现查(删了的那一行跟着工作流一起没了,见外键)。"""
    return {
        "id": hook.id,
        "label": hook.label,
        "moment": hook.moment,
        "tool_pattern": hook.tool_pattern,
        "places": list(hook.places or []),
        "action": hook.action,
        "command": hook.command,
        "cwd": hook.cwd,
        "workflow_id": hook.workflow_id,
        "workflow_name": workflow_names.get(hook.workflow_id or "", ""),
        "enabled": hook.enabled,
        "created_at": hook.created_at,
    }


def workflow_names(db: Session, hooks: list[AgentHook]) -> dict[str, str]:
    ids = {hook.workflow_id for hook in hooks if hook.workflow_id}
    if not ids:
        return {}
    return {workflow_id: name for workflow_id, name in db.execute(select(Workflow.id, Workflow.name).where(Workflow.id.in_(ids)))}


def _hook(db: Session, user: User, workspace_id: str, hook_id: str) -> AgentHook:
    ensure_workspace_perm(db, user, workspace_id, "ai")
    hook = db.get(AgentHook, hook_id)
    if hook is None or hook.workspace_id != workspace_id:
        raise HookError("hookErr_notFound", status=404)
    return hook


def _approved_command(db: Session, user: User, command: str, cwd: str) -> tuple[str, str]:
    """本机命令这一行能不能由他批:和批一张 `host_run_command` 卡同一组条件。目录存批的那一刻的真实路径。"""
    if not settings.local_desktop:
        raise HookError("hookErr_commandNeedsDesktop", status=403)
    if not user.is_deployment_admin:
        raise HookError("hookErr_commandNeedsAdmin", status=403)
    command = command.strip()
    if not command or len(command) > COMMAND_CHARS or "\n" in command:
        raise HookError("hookErr_command", limit=COMMAND_CHARS)
    try:
        argv_of(command)
    except ValueError as exc:
        raise HookError("hookErr_commandUnparsable", detail=str(exc)) from exc
    if not cwd.strip():
        raise HookError("hookErr_cwdRequired")
    target = host_files.ensure_trusted_path(db, os.path.expanduser(cwd.strip()), actor=user.id, must_exist=True, directory=True)
    return command, str(target.path)


def _workflow_in(db: Session, workspace_id: str, workflow_id: str | None) -> str:
    workflow = db.get(Workflow, workflow_id) if workflow_id else None
    if workflow is None or workflow.workspace_id != workspace_id:
        raise HookError("hookErr_workflow")
    return workflow.id
