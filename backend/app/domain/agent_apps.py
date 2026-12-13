"""外部应用(ADR 0125 决定 1):建、列、改、吊销,以及「这一次是哪个应用、它被允许做什么」。

一个外部宿主(Claude Code、Codex、一段脚本)要调 Mosael 的智能体,先由**坐在电脑前的人**在设置里建一个应用:
起个名字、选一个工作区、勾作用域、勾能替他确认哪几档确认卡。建好拿到一个令牌(只显示这一次),之后:

- 能走哪些路由由作用域定(core/app_scopes);
- 能碰哪个工作区由应用定(core/credential_scope,工作区闸只此一处);
- 能替他确认哪几档卡由 `approves` 定(domain/agent/confirmations.approve_via_host)。

## 为什么「能确认哪几档」是一组勾选而不是一个上限

ADR 0125 起初写的是「档位 ≤ 上限」。五档里前三档(改内容 / 花渲染 / 花模型调用)确实一档比一档重,但「对外发请求」
和「删东西」之间没有谁大谁小 —— 想让脚本能代批删除、却不能代批往外发,一个上限表达不了。所以存一组:
缺省勾前三档,另两档要人自己勾上。

## 「最近在用」不另存

凭据行上已经有 `last_seen_at`,由鉴权收口点按分钟记(api/deps/auth.record_client)。一个应用只有一行凭据,
在这里再记一份就是同一个事实的两份记录。凭据九十天没人用自己过期之后,列表里这个应用显示「已过期」,删了重建。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import get_args

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.app_scopes import APP_SCOPES, AppScope
from app.core.i18n import LocalizedError
from app.core.security import mint_app_session
from app.db.models import AgentApp, AuthSession, User, now
from app.domain.agent.tools.catalog import Permission
from app.domain.permissions import NotVisible, ensure_workspace_perm

#: 能勾的档位(全部五档),和缺省勾上的那三档。
APPROVABLE: tuple[Permission, ...] = get_args(Permission)
DEFAULT_APPROVES: tuple[Permission, ...] = ("edit", "render-cost", "ai-cost")

NAME_LIMIT = 80


class AgentAppError(LocalizedError):
    """建应用时填的东西说不通。api 翻成 422。"""


@dataclass(frozen=True)
class AppWithCredential:
    app: AgentApp
    #: 它的凭据行;None = 九十天没人用、已经过期清掉了。
    credential: AuthSession | None


def live_app(db: Session, credential: AuthSession) -> AgentApp | None:
    """这份凭据代表的那个应用 —— 吊销了(或凭据根本不是应用的)就是 None。

    两个鉴权入口都按它认:HTTP 的收口点(api/deps/auth)和 MCP 服务端(app/mcp/auth)。吊销时凭据行一起删了,
    走到「行还在、应用已吊销」只可能是同一瞬间的竞态,答案也一样:不认。
    """
    app = db.get(AgentApp, credential.app_id) if credential.kind == "app" and credential.app_id else None
    return app if app is not None and app.revoked_at is None else None


def create(
    db: Session,
    user: User,
    *,
    name: str,
    workspace_id: str,
    scopes: list[AppScope],
    approves: list[Permission],
) -> tuple[AppWithCredential, str]:
    """建一个应用,连同它的凭据。返回 (应用与凭据, 令牌原文) —— 原文只在这里出现一次,库里只存摘要。

    调用方负责「只认坐在电脑前的人」(路由挂 `require_local_login`);这里只管他在那个工作区能不能用智能体。
    """
    ensure_workspace_perm(db, user, workspace_id, "ai")
    grant = _checked(name, scopes, approves)
    app = AgentApp(user_id=user.id, workspace_id=workspace_id, name=grant.name, scopes=grant.scopes, approves=grant.approves)
    db.add(app)
    db.flush()
    token = mint_app_session(db, user.id, app.id)
    db.flush()
    credential = db.scalar(select(AuthSession).where(AuthSession.app_id == app.id))
    return AppWithCredential(app=app, credential=credential), token


def update(
    db: Session, user: User, app_id: str, *, name: str, scopes: list[AppScope], approves: list[Permission]
) -> AppWithCredential:
    """改名字、作用域、能替他确认的档位。令牌不变,改动在它的**下一次请求**就生效(两个鉴权入口每次都现读应用行)。

    工作区不能改:令牌就是「这个工作区的钥匙」,换工作区等于换一把钥匙 —— 那是吊销重建,不是编辑。
    """
    app = _own_live_app(db, user, app_id)
    ensure_workspace_perm(db, user, app.workspace_id, "ai")
    grant = _checked(name, scopes, approves)
    app.name, app.scopes, app.approves = grant.name, grant.scopes, grant.approves
    db.flush()
    credential = db.scalar(select(AuthSession).where(AuthSession.app_id == app.id, AuthSession.expires_at > now()))
    return AppWithCredential(app=app, credential=credential)


def listing(db: Session, user: User, workspace_id: str) -> list[AppWithCredential]:
    """他在这个工作区建过、还没吊销的应用,新的在前。"""
    rows = db.execute(
        select(AgentApp, AuthSession)
        .outerjoin(AuthSession, AuthSession.app_id == AgentApp.id)
        .where(AgentApp.user_id == user.id, AgentApp.workspace_id == workspace_id, AgentApp.revoked_at.is_(None))
        .order_by(AgentApp.created_at.desc())
    ).all()
    moment = now()
    return [
        AppWithCredential(app=app, credential=credential if credential is not None and credential.expires_at > moment else None)
        for app, credential in rows
    ]


def revoke(db: Session, user: User, app_id: str) -> None:
    """吊销:写上吊销时刻、删掉凭据 —— 下一次请求就是 401。行留着,批过的卡上 `decided_via` 还指着它。"""
    app = _own_live_app(db, user, app_id)
    app.revoked_at = now()
    db.execute(delete(AuthSession).where(AuthSession.app_id == app.id))
    db.flush()


@dataclass(frozen=True)
class _Grant:
    name: str
    scopes: list[AppScope]
    approves: list[Permission]


def _checked(name: str, scopes: list[AppScope], approves: list[Permission]) -> _Grant:
    """建和改共用的那几条:名字不空不超长、至少一个作用域、「替我确认」和档位同进同出。顺序按声明排,存下来稳定。"""
    cleaned = name.strip()
    if not cleaned or len(cleaned) > NAME_LIMIT:
        raise AgentAppError("agentAppErr_name", limit=NAME_LIMIT)
    chosen = [scope for scope in APP_SCOPES if scope in scopes]
    if not chosen:
        raise AgentAppError("agentAppErr_noScope")
    tiers = [tier for tier in APPROVABLE if tier in approves]
    if ("cards:approve" in chosen) != bool(tiers):
        # 勾了「替我确认」却一档都没勾,或者没勾却带了档位 —— 两种都说明界面和意图对不上,不猜。
        raise AgentAppError("agentAppErr_approvesNeedScope")
    return _Grant(name=cleaned, scopes=chosen, approves=tiers)


def _own_live_app(db: Session, user: User, app_id: str) -> AgentApp:
    """他自己建的、还没吊销的那个应用;别人的、吊销了的一律「找不到」。"""
    app = db.get(AgentApp, app_id)
    if app is None or app.user_id != user.id or app.revoked_at is not None:
        raise NotVisible("Not found")
    return app
