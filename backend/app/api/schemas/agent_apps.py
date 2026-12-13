"""外部应用(ADR 0125 决定 1)的出入参:设置里「外部应用」那一页。领域在 domain/agent_apps。"""

from __future__ import annotations

from datetime import datetime

from pydantic import Field

from app.api.schemas.base import ApiModel
from app.core.app_scopes import AppScope
from app.domain.agent.tools.catalog import Permission


class AgentAppIn(ApiModel):
    name: str = Field(min_length=1, max_length=80)
    workspace_id: str
    scopes: list[AppScope] = Field(min_length=1)
    #: 能替他确认哪几档卡;只在 `scopes` 里有 `cards:approve` 时给。
    approves: list[Permission] = Field(default_factory=list)


class AgentAppEdit(ApiModel):
    """改一个应用:三样整份给。工作区不在里面 —— 令牌就是那个工作区的钥匙,换工作区是吊销重建。"""

    name: str = Field(min_length=1, max_length=80)
    scopes: list[AppScope] = Field(min_length=1)
    approves: list[Permission] = Field(default_factory=list)


class AgentAppOut(ApiModel):
    id: str
    name: str
    workspace_id: str
    scopes: list[AppScope]
    approves: list[Permission]
    created_at: datetime
    #: 凭据最近一次被用到的时刻(按分钟记);从没用过是空的。
    last_used_at: datetime | None = None
    #: 凭据什么时候过期(被用着就往后续);None = 已经过期,删了重建。
    expires_at: datetime | None = None


class AgentAppSelf(ApiModel):
    """外部应用问「我是谁」时拿到的:它自己的名字、工作区、作用域与能代批的档位。不带凭据的时刻 —— 那是给建它的人看的。"""

    id: str
    name: str
    workspace_id: str
    scopes: list[AppScope]
    approves: list[Permission]


class AgentAppCreated(AgentAppOut):
    """刚建好的应用,带着令牌原文 —— **只这一次**,之后谁也拿不到。"""

    token: str
