"""hooks 的请求 / 响应(ADR 0126 决定 4):设置页的增删改查,以及 sidecar 在工具前后触发的那两个口子。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from app.api.schemas.base import ApiModel
from app.domain.agent.hooks.actions import COMMAND_CHARS
from app.domain.agent.hooks.catalog import Action, Moment
from app.domain.agent.hooks.use_cases import LABEL_CHARS, TOOL_PATTERN_CHARS


class AgentHookOut(ApiModel):
    id: str
    label: str
    moment: Moment
    #: 工具名的通配;空 = 任何工具。只有 `before_tool` / `after_tool` 有。
    tool_pattern: str
    #: 对话的出处(地方种类);空 = 不限。
    places: list[str]
    action: Action
    #: 本机命令那一行、在哪个目录里跑(批的那一刻的真实路径)。工作流动作是空串。
    command: str
    cwd: str
    workflow_id: str | None
    #: 工作流的名字,现查。
    workflow_name: str
    enabled: bool
    created_at: datetime


class AgentHookCreate(ApiModel):
    """新建一条 hook。本机命令那一种,发这个请求就是人批了它(界面先摆出确认,见 domain/agent/hooks/use_cases)。"""

    label: str = Field(max_length=LABEL_CHARS)
    moment: Moment
    tool_pattern: str = Field("", max_length=TOOL_PATTERN_CHARS)
    places: list[str] = Field(default_factory=list, max_length=16)
    action: Action
    command: str = Field("", max_length=COMMAND_CHARS)
    cwd: str = Field("", max_length=4096)
    workflow_id: str | None = None


class AgentHookEnable(ApiModel):
    enabled: bool


class HookMomentsOut(ApiModel):
    """这段对话有 hook 的时刻。sidecar 开轮时问一次。"""

    moments: list[Moment]


class HookFire(ApiModel):
    """sidecar 在一次工具调用前 / 后触发。`tool_name` 是**真正被调的那个**(经 run_capability 转手的写目标名)。"""

    moment: Literal["before_tool", "after_tool"]
    tool_name: str = Field(max_length=200)
    tool_call_id: str = Field("", max_length=200)
    tool_input: Any = None
    tool_response: Any = None
    tool_failed: bool = False


class HookFireOut(ApiModel):
    blocked: bool
    #: 拦下时交给模型的那句话。
    reason: str = ""
