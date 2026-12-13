"""MCP 这条入口上「这一次是谁」:只认外部应用的令牌(ADR 0125 决定 1),认出来的结果随这次 HTTP 请求往下传。

认人发生在 HTTP 那一层(`transport_http`),**每一个 POST 都认一次** —— 一个 MCP 会话跨很多次请求,
令牌被吊销之后,下一次请求就不认了,不用等会话结束。认出来的 `McpCaller` 挂在 ASGI scope 的 `state` 上,
SDK 交给处理函数的 `ctx.request` 就是同一个请求,处理函数从那里取(`caller_of`)。

工作区限定(core/credential_scope)要在**处理函数自己的任务里**再设一次(`acting_for`):SDK 在会话自己的任务组里跑处理函数,
看不到 HTTP 中间件放进请求上下文的那个盒子。
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from starlette.requests import Request

from app.api.deps.auth import presented_token, record_client
from app.core.app_scopes import AppGrant
from app.core.credential_scope import confine_to_workspace, request_scope
from app.core.security import find_session, renew_if_stale
from app.core.unit_of_work import unit_of_work
from app.db.models import now
from app.domain.agent_apps import live_app

#: 认出来的调用方挂在 ASGI scope `state` 上的键。
CALLER_KEY = "mosael_mcp_caller"


@dataclass(frozen=True)
class McpCaller:
    """这一次 MCP 请求是谁:令牌的主人,和他建的那个应用此刻被允许做什么。"""

    user_id: str
    app: AppGrant


def admit(request: Request) -> McpCaller | None:
    """认这次请求带的令牌:有效、没过期、是一个没吊销的外部应用的凭据,才认。认了顺手续期、记「上次使用」。

    登录令牌、回合令牌、远程通道的令牌都不认:MCP 这条入口是给外部应用的,作用域与工作区限定都挂在应用上。
    """
    token = presented_token(request, None)
    if not token:
        return None
    with unit_of_work() as db:
        credential = find_session(db, token)
        if credential is None or credential.expires_at <= now():
            return None
        app = live_app(db, credential)
        if app is None:
            return None
        caller = McpCaller(user_id=credential.user_id, app=AppGrant.of(app))
        renew_if_stale(db, credential)
        record_client(db, credential, request)
        return caller


def remember(scope: dict[str, Any], caller: McpCaller) -> None:
    """把认出来的调用方挂到这次请求上,处理函数据 `caller_of` 取回。"""
    scope.setdefault("state", {})[CALLER_KEY] = caller


def caller_of(request: Request | None) -> McpCaller:
    """处理函数里取「这一次是谁」。HTTP 那一层已经认过;取不到说明装配错了(处理函数没经 `transport_http` 就被调到)。"""
    caller = getattr(request.state, CALLER_KEY, None) if request is not None else None
    if not isinstance(caller, McpCaller):
        raise RuntimeError("MCP handler reached without an admitted caller; is it mounted behind transport_http?")
    return caller


@contextmanager
def acting_for(caller: McpCaller) -> Generator[None]:
    """在这一段里,凭据被限定在应用的工作区:别的工作区对它来说不存在(domain/permissions._member_row)。

    线程里的同步调用(`anyio.to_thread.run_sync`)带着这一段的上下文过去,看到的是同一个盒子。
    """
    with request_scope():
        confine_to_workspace(caller.app.workspace_id)
        yield
