"""这次请求的凭据被限定在哪个工作区。叶子模块,只依赖 contextvars。

外部应用(ADR 0125 决定 1)建的时候就选定了一个工作区:它的令牌只能碰那一个。最直接的写法是在每条路由里
比一次 —— 几十条路由,漏一条就是越权。这里换个地方守:**工作区闸只有一处**(domain/permissions 的成员查询),
凭据限定在 A 的请求问到 B 时,闸门答「不是成员」(404),和真不是成员同一个回答。

## 为什么是一个可变的盒子,而不是直接 set 一个值

鉴权依赖(`api/deps/auth.get_current_user`)和路由函数都是同步函数,FastAPI 把它们各自扔进线程池跑,每次都
**复制**一份当前上下文 —— 依赖里 `ContextVar.set` 的值,路由里看不到。所以中间件在请求一开始(异步那一侧)放进
一个盒子,依赖往盒子里写,路由和领域层从同一个盒子里读:上下文复制的是引用,盒子是同一个。

没有请求的入口(worker、定时任务、测试里直接调领域函数)没有盒子,不限定 —— 它们本来就不经凭据进来。
但**想限定却找不到盒子**是装配错误,当场报错:悄悄不限定等于把门开着。
"""

from __future__ import annotations

import contextvars
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass


@dataclass
class CredentialScope:
    #: 只能碰这个工作区;None = 不限定(本机登录、手机、服务令牌)。
    workspace_id: str | None = None


_scope: contextvars.ContextVar[CredentialScope | None] = contextvars.ContextVar("mosael_credential_scope", default=None)


@contextmanager
def request_scope() -> Generator[CredentialScope]:
    """给一次请求放一个盒子。由 ASGI 中间件调用(见 api/middleware.ScopeCredentials)。"""
    box = CredentialScope()
    token = _scope.set(box)
    try:
        yield box
    finally:
        _scope.reset(token)


def confine_to_workspace(workspace_id: str) -> None:
    """这次请求的凭据只能碰这个工作区。由鉴权收口点在认出外部应用时调用。"""
    box = _scope.get()
    if box is None:
        raise RuntimeError("confine_to_workspace called outside a request scope; is ScopeCredentials installed?")
    box.workspace_id = workspace_id


def within_scope(workspace_id: str) -> bool:
    """这次请求的凭据能不能碰这个工作区。没限定的一律能。"""
    box = _scope.get()
    return box is None or box.workspace_id is None or box.workspace_id == workspace_id
