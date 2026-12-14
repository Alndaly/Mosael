"""四个时刻、一次触发带的事实、哪几条 hook 认这一次。

## 时刻

| 时刻 | 什么时候 | 能做什么 |
| --- | --- | --- |
| `turn_start` | 用户发出消息之后、模型看到之前 | 输出作为一段附加说明进这一轮 |
| `before_tool` | 模型调一个工具、工具真正执行之前 | 本机命令退出码 2 = 拦下,stderr 交给模型 |
| `after_tool` | 工具交回结果之后 | 只做事,不改结果 |
| `turn_end` | 这一轮正常答完 | 只做事 |

## 交给动作的 JSON

字段名照 Claude Code 的 hooks(`hook_event_name`、`tool_name`、`tool_input`、`tool_response`、`prompt`……),
那边现成的脚本读得懂;只是 `hook_event_name` 写的是这里的时刻名。每个时刻只带和它有关的字段。
"""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Any, Literal, get_args

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AgentHook

Moment = Literal["turn_start", "before_tool", "after_tool", "turn_end"]
MOMENTS: tuple[Moment, ...] = get_args(Moment)
#: 这两个时刻和某一次工具调用绑在一起,条件里才有「工具名」。
TOOL_MOMENTS: frozenset[str] = frozenset({"before_tool", "after_tool"})

Action = Literal["command", "workflow"]
ACTIONS: tuple[Action, ...] = get_args(Action)

#: 一条 hook 最多跑多久。超时 = 不拦、记一条失败(ADR 0126 决定 4)。
TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True)
class HookEvent:
    """一次触发:哪段对话、哪个时刻,以及这个时刻特有的事实。"""

    moment: Moment
    session_id: str
    workspace_id: str
    #: 这段对话的出处(ADR 0044 的地方种类:`studio`、`project`……)。
    place: str
    tool_name: str = ""
    tool_call_id: str = ""
    tool_input: Any = None
    tool_response: Any = None
    tool_failed: bool = False
    prompt: str = ""
    last_assistant_message: str = ""

    def as_input(self, *, cwd: str = "") -> dict[str, Any]:
        """交给动作的那份 JSON。"""
        data: dict[str, Any] = {
            "hook_event_name": self.moment,
            "session_id": self.session_id,
            "workspace_id": self.workspace_id,
            "place": self.place,
        }
        if cwd:
            data["cwd"] = cwd
        if self.moment in TOOL_MOMENTS:
            data["tool_name"] = self.tool_name
            data["tool_use_id"] = self.tool_call_id
            data["tool_input"] = self.tool_input if self.tool_input is not None else {}
        if self.moment == "after_tool":
            data["tool_response"] = self.tool_response
            data["tool_failed"] = self.tool_failed
        if self.moment == "turn_start":
            data["prompt"] = self.prompt
        if self.moment == "turn_end":
            data["last_assistant_message"] = self.last_assistant_message
        return data


def applies(hook: AgentHook, event: HookEvent) -> bool:
    """这条 hook 认不认这一次:时刻对、出处在列(空 = 不限)、工具名合通配(空 = 任何工具)。"""
    if not hook.enabled or hook.moment != event.moment or hook.workspace_id != event.workspace_id:
        return False
    if hook.places and event.place not in hook.places:
        return False
    if event.moment in TOOL_MOMENTS and hook.tool_pattern:
        return fnmatchcase(event.tool_name, hook.tool_pattern)
    return True


def hooks_for(db: Session, event: HookEvent) -> list[AgentHook]:
    """认这一次的 hook,按建的先后。"""
    rows = db.scalars(
        select(AgentHook)
        .where(AgentHook.workspace_id == event.workspace_id, AgentHook.moment == event.moment, AgentHook.enabled.is_(True))
        .order_by(AgentHook.created_at, AgentHook.id)
    )
    return [hook for hook in rows if applies(hook, event)]


def moments_in_use(db: Session, *, workspace_id: str, place: str) -> list[Moment]:
    """这段对话有 hook 的那几个时刻。sidecar 开轮时问一次:没有工具时刻的 hook,就一个请求都不发。"""
    rows = db.execute(
        select(AgentHook.moment, AgentHook.places)
        .where(AgentHook.workspace_id == workspace_id, AgentHook.enabled.is_(True))
    )
    used = {moment for moment, places in rows if not places or place in places}
    return [moment for moment in MOMENTS if moment in used]
