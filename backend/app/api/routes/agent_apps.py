"""外部应用的设置接口(ADR 0125 决定 1):列、建、改、吊销。

**建、改、列、吊销只认坐在电脑前的人**(`require_local_login`):手机、服务令牌、应用令牌自己都不能再发令牌 ——
否则一把被限定在一个工作区、只能跑智能体的钥匙,可以给自己再配一把更大的。
唯一给应用自己的是 `GET /current`:「我是谁」,只读、只关于它自己(路由表见 core/app_scopes._EVERY_APP)。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.api.deps import CallingApp, DbSession, Tx
from app.api.deps.auth import require_local_login
from app.api.schemas.agent_apps import AgentAppCreated, AgentAppEdit, AgentAppIn, AgentAppOut, AgentAppSelf
from app.core.app_scopes import APP_SCOPES
from app.db.models import AgentApp, AuthSession, User
from app.domain import agent_apps
from app.domain.permissions import NotVisible

router = APIRouter(prefix="/agent-apps", tags=["agent-apps"])

LocalUser = Annotated[User, Depends(require_local_login)]


def _out(app: AgentApp, credential: AuthSession | None) -> dict:
    return {
        "id": app.id,
        "name": app.name,
        "workspace_id": app.workspace_id,
        "scopes": app.scopes,
        "approves": app.approves,
        "created_at": app.created_at,
        "last_used_at": credential.last_seen_at if credential is not None else None,
        "expires_at": credential.expires_at if credential is not None else None,
    }


@router.get("", response_model=list[AgentAppOut])
def list_agent_apps(workspace_id: str, user: LocalUser, db: DbSession) -> list[dict]:
    """他在这个工作区建过、还没吊销的应用。"""
    return [_out(one.app, one.credential) for one in agent_apps.listing(db, user, workspace_id)]


@router.get("/current", response_model=AgentAppSelf)
def current_agent_app(app: CallingApp) -> dict:
    """拿着应用令牌问「我是谁」。命令行(app/cli)据此知道对话建在哪个工作区、一张卡能不能由它在终端里问人。

    别的凭据(登录、回合令牌)没有「当前应用」,404。
    """
    if app is None:
        raise NotVisible("Not found")
    return {
        "id": app.id, "name": app.name, "workspace_id": app.workspace_id,
        # 按声明的顺序,和建 / 改时存下的一样。
        "scopes": [scope for scope in APP_SCOPES if scope in app.scopes],
        "approves": [tier for tier in agent_apps.APPROVABLE if tier in app.approves],
    }


@router.post("", response_model=AgentAppCreated, status_code=201)
def create_agent_app(body: AgentAppIn, user: LocalUser, db: Tx) -> dict:
    """建一个应用。响应里的 `token` 只出现这一次。"""
    created, token = agent_apps.create(
        db, user, name=body.name, workspace_id=body.workspace_id, scopes=body.scopes, approves=body.approves
    )
    return {**_out(created.app, created.credential), "token": token}


@router.put("/{app_id}", response_model=AgentAppOut)
def edit_agent_app(app_id: str, body: AgentAppEdit, user: LocalUser, db: Tx) -> dict:
    """改名字、作用域、能替他确认的档位。令牌不变,下一次请求就按新的放行。"""
    edited = agent_apps.update(db, user, app_id, name=body.name, scopes=body.scopes, approves=body.approves)
    return _out(edited.app, edited.credential)


@router.delete("/{app_id}", status_code=204)
def revoke_agent_app(app_id: str, user: LocalUser, db: Tx) -> Response:
    """吊销:它的令牌下一次请求就是 401。"""
    agent_apps.revoke(db, user, app_id)
    return Response(status_code=204)
