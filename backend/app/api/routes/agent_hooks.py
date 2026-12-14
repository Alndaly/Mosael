"""hooks(ADR 0126 决定 4):设置 → 智能体 → Hooks 的增删改查,以及 sidecar 在工具前后触发的口子。

- 设置页:看 = 工作区成员;建、开关、删 = 工作区 `ai` 权限;本机命令那一种另要本机桌面版 + 部署管理员(见 domain/agent/hooks/use_cases);
- 运行时:`GET /agent/hooks/moments`、`POST /agent/hooks/fire` 只认**对话进程的凭据** —— 哪段对话、哪个工作区由凭据说了算,
  sidecar 不转述。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from app.api.deps import CurrentUser, DbSession, PresentedToken, Tx
from app.api.schemas.agent_hooks import (
    AgentHookCreate,
    AgentHookEnable,
    AgentHookOut,
    HookFire,
    HookFireOut,
    HookMomentsOut,
)
from app.core.i18n import tr
from app.domain.agent.hooks import firing, use_cases
from app.domain.agent.hooks.catalog import HookEvent, moments_in_use
from app.domain.agent.sessions import session_of_token, writable_session

router = APIRouter(tags=["agent-hooks"])


@router.get("/workspaces/{workspace_id}/agent-hooks", response_model=list[AgentHookOut])
def list_hooks(workspace_id: str, db: DbSession, user: CurrentUser) -> list[dict]:
    hooks = use_cases.list_hooks(db, user, workspace_id)
    names = use_cases.workflow_names(db, hooks)
    return [use_cases.describe(hook, names) for hook in hooks]


@router.post("/workspaces/{workspace_id}/agent-hooks", response_model=AgentHookOut, status_code=201)
def create_hook(workspace_id: str, body: AgentHookCreate, db: Tx, user: CurrentUser) -> dict:
    hook = use_cases.create_hook(
        db, user, workspace_id,
        label=body.label, moment=body.moment, tool_pattern=body.tool_pattern, places=body.places,
        action=body.action, command=body.command, cwd=body.cwd, workflow_id=body.workflow_id,
    )
    return use_cases.describe(hook, use_cases.workflow_names(db, [hook]))


@router.put("/workspaces/{workspace_id}/agent-hooks/{hook_id}/enabled", response_model=AgentHookOut)
def set_hook_enabled(workspace_id: str, hook_id: str, body: AgentHookEnable, db: Tx, user: CurrentUser) -> dict:
    hook = use_cases.set_enabled(db, user, workspace_id, hook_id, body.enabled)
    return use_cases.describe(hook, use_cases.workflow_names(db, [hook]))


@router.delete("/workspaces/{workspace_id}/agent-hooks/{hook_id}", status_code=204)
def delete_hook(workspace_id: str, hook_id: str, db: Tx, user: CurrentUser) -> Response:
    use_cases.delete_hook(db, user, workspace_id, hook_id)
    return Response(status_code=204)


@router.get("/agent/hooks/moments", response_model=HookMomentsOut)
def hook_moments(db: DbSession, user: CurrentUser, token: PresentedToken) -> HookMomentsOut:
    """这段对话有 hook 的时刻。没有凭据所属的对话(登录令牌、外部应用)就是没有。"""
    session = session_of_token(db, token)
    if session is None:
        return HookMomentsOut(moments=[])
    writable_session(db, user, session.id)
    return HookMomentsOut(moments=moments_in_use(db, workspace_id=session.workspace_id, place=session.home_kind))


@router.post("/agent/hooks/fire", response_model=HookFireOut)
def fire_tool_hooks(body: HookFire, db: DbSession, user: CurrentUser, token: PresentedToken) -> HookFireOut:
    """一次工具调用前 / 后的 hooks。`before_tool` 拦下时 `blocked`,sidecar 把 `reason` 当这次调用的错误交给模型。"""
    session = session_of_token(db, token)
    if session is None:
        raise HTTPException(status_code=403, detail=tr("hookErr_fireNeedsSession"))
    writable_session(db, user, session.id)
    event = HookEvent(
        moment=body.moment, session_id=session.id, workspace_id=session.workspace_id, place=session.home_kind,
        tool_name=body.tool_name, tool_call_id=body.tool_call_id, tool_input=body.tool_input,
        tool_response=body.tool_response, tool_failed=body.tool_failed,
    )
    #: hooks 最多各跑 30 秒,不占着这个请求的连接(firing 自己按需开短会话)。
    db.close()
    verdict = firing.fire(event)
    return HookFireOut(blocked=verdict.blocked, reason=verdict.reason)
