"""外部应用的作用域 → 能走哪些路由(ADR 0125 决定 1)。叶子模块,只认路径。

和 `core/security.service_request_allowed` 同一个形状(表驱动、按方法 + 路径),但**是另一张表** ——
服务令牌故意不能批卡,它的表一个字都不改;应用能不能批卡,看它有没有 `cards:approve`。

作用域只有三个,够用再加:

- `agent:run`     —— 把一件事交给 Mosael 的智能体:建会话、发一轮、收事件流、停止;看这段对话里开的确认卡;
- `tools:call`    —— 不经智能体,直接调一个工具(调用开了卡就等卡)。清单是**对外清单**(domain/agent/tools/exposure),
                     一次给全;Mosael 智能体按需搜工具的能力目录(`/api/agent/capabilities`)不对外 —— 那里有插件工具和只给内部的工具;
- `cards:approve` —— 替用户确认确认卡。能确认哪几档由应用自己的 `approves` 定,判据在 domain/agent/confirmations.approve_via_host。

这里也放「这一次是哪个应用、它被允许做什么」的快照(`AppGrant`):鉴权收口点、批卡入口、以后的 MCP 入口都读它,
放在叶子里,谁读都不会和建应用的领域包(domain/agent_apps)绕成环。

**表里没有的路由一律不给**:工作区、素材、设置、建令牌(建应用只认本机登录态)…… 应用拿到的是一件事的钥匙,不是这个人的全部。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, Protocol

AppScope = Literal["agent:run", "tools:call", "cards:approve"]
APP_SCOPES: tuple[AppScope, ...] = ("agent:run", "tools:call", "cards:approve")

_SESSION = r"/api/agent/sessions/[^/]+"
_CARD = r"/api/confirmations/[^/]+"

#: (方法, 路径)。路径是整段匹配。
_ROUTES: dict[AppScope, tuple[tuple[str, re.Pattern[str]], ...]] = {
    "agent:run": (
        ("POST", re.compile(r"/api/agent/sessions")),
        ("GET", re.compile(r"/api/agent/sessions")),
        ("GET", re.compile(_SESSION)),
        ("GET", re.compile(_SESSION + r"/messages")),
        ("POST", re.compile(_SESSION + r"/messages")),
        ("GET", re.compile(_SESSION + r"/stream")),
        ("POST", re.compile(_SESSION + r"/stop")),
        ("GET", re.compile(r"/api/confirmations")),
        ("GET", re.compile(_CARD)),
    ),
    "tools:call": (
        ("GET", re.compile(r"/api/agent/tools")),
        ("POST", re.compile(r"/api/agent/tools/[^/]+")),
        ("GET", re.compile(r"/api/confirmations")),
        ("GET", re.compile(_CARD)),
    ),
    "cards:approve": (
        ("GET", re.compile(r"/api/confirmations")),
        ("GET", re.compile(_CARD)),
        ("POST", re.compile(_CARD + r"/approve")),
        ("POST", re.compile(_CARD + r"/reject")),
    ),
}


#: 不论勾了哪项作用域都能走的:「我是谁」—— 应用自己的名字、工作区、作用域与能代批的档位(命令行据此知道建对话建在哪、
#: 一张卡要不要在终端里问)。只读、只关于它自己。
_EVERY_APP: tuple[tuple[str, re.Pattern[str]], ...] = (("GET", re.compile(r"/api/agent-apps/current")),)


def app_request_allowed(scopes: list[str], method: str, path: str) -> bool:
    """带着这几个作用域的应用能不能走这一条。认不出的作用域名不给任何路由。"""
    verb = "GET" if method.upper() in ("GET", "HEAD") else method.upper()
    known = [scope for scope in scopes if scope in _ROUTES]
    routes = [*(_EVERY_APP if known else ()), *(route for scope in known for route in _ROUTES[scope])]  # type: ignore[index]
    return any(verb == allowed and pattern.fullmatch(path) for allowed, pattern in routes)


class _AppRow(Protocol):
    id: str
    name: str
    workspace_id: str
    scopes: list[str]
    approves: list[str]


@dataclass(frozen=True)
class AppGrant:
    """一个外部应用此刻被允许做什么 —— 鉴权收口点认出它之后,往下传的是这份快照,不是 ORM 行。

    快照而不是行:收口点在认出它之后还会提交(续期、记「最近在用」),提交让 ORM 行的属性全部过期,往后谁读一下就是
    再查一次库 —— 那时读到的已经不是鉴权那一刻查过的东西了。查过什么就传什么。
    """

    id: str
    #: 用户起的名字(「Claude Code」)。它开出来的卡上「谁请求的」写这个。
    name: str
    workspace_id: str
    scopes: frozenset[str]
    approves: frozenset[str]

    @classmethod
    def of(cls, app: _AppRow) -> AppGrant:
        return cls(
            id=app.id, name=app.name, workspace_id=app.workspace_id,
            scopes=frozenset(app.scopes), approves=frozenset(app.approves),
        )

    def may(self, scope: AppScope) -> bool:
        return scope in self.scopes

    def approves_tier(self, permission: str) -> bool:
        return self.may("cards:approve") and permission in self.approves
