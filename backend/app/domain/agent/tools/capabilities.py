"""能力目录:这一轮没进工具表的工具,模型还能搜到、拿到完整定义并调用。

**为什么不是第二份工具清单**:条目全部由 `manifest.all_agent_tool_specs` 派生 —— 也就是同一份工具注册表 +
同一个插件暴露规则。这里只把完整定义压成一张轻卡(名字、一句话、来源、是否已在工具表),并负责搜索与按名取详情。
工具表的预算与作用域仍在 manifest;目录不绕过它,只把被预算挡下的那些留在可发现的位置。
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel

from app.domain.agent import plugin_lookup
from app.domain.agent.tools.manifest import (
    PLUGIN_TOOL_PREFIX,
    ToolSpec,
    agent_tool_specs,
    all_agent_tool_specs,
    visible_tool_specs,
)

_SEARCH_SPLIT = re.compile(r"[\s,，、/]+")
_SUMMARY_CHARS = 180
#: 桌面 / 浏览器工具的描述是英文;中文用户说「截图」「点击」时也要搜得到。和 sidecar 的旧检索词同一组,
#: 现在只留在这里 —— 目录是唯一搜索入口。
_SEARCH_HINTS = {
    "computer_": "桌面 电脑 鼠标 键盘 点击 输入 截图 窗口 应用 desktop computer mouse keyboard click screenshot window",
    "browser_": "浏览器 网页 页面 链接 点击 输入 截图 browser web page link click type screenshot",
}


class CapabilityCard(BaseModel):
    """目录里的一行。完整 JSON Schema 只在按名取详情时给 —— 100 个工具的入参不能每轮都背。"""

    name: str
    #: 给人看的名字(插件工具的 `label`);内置工具没有,空着。
    title: str = ""
    summary: str
    source: str
    connection: str = ""
    #: 这一轮已经在工具表里(有完整定义),不需要再搜。
    exposed: bool
    confirmation: bool = False
    read_only: bool = False
    awaits_answer: bool = False


def _summary(description: str) -> str:
    line = description.split("\n", 1)[0].strip()
    if line.startswith("[插件·") and "]" in line:
        line = line.split("]", 1)[1].strip()
    return line[:_SUMMARY_CHARS]


def _connection(spec: ToolSpec) -> str:
    if not spec.name.startswith(PLUGIN_TOOL_PREFIX):
        return ""
    match = re.match(r"\[插件·([^\]]+)\]", spec.description)
    return match.group(1) if match else ""


def _cards(db: Any, user_id: str | None, session: Any) -> tuple[list[CapabilityCard], list[ToolSpec]]:
    all_specs = all_agent_tool_specs(db, user_id, session)
    exposed = {spec.name for spec in visible_tool_specs(agent_tool_specs(db, user_id, session))}
    cards = [
        CapabilityCard(
            name=spec.name,
            title=spec.title,
            summary=_summary(spec.description),
            source="plugin" if spec.name.startswith(PLUGIN_TOOL_PREFIX) else "builtin",
            connection=_connection(spec),
            exposed=spec.name in exposed,
            confirmation=spec.confirmation,
            read_only=spec.read_only,
            awaits_answer=spec.awaits_answer,
        )
        for spec in all_specs
    ]
    return cards, all_specs


def capability_cards(db: Any, user_id: str | None, session: Any) -> list[CapabilityCard]:
    """这一处够得着的全部能力(含未暴露);按名字排序,给目录接口与「还有多少可以搜」。"""
    return sorted(_cards(db, user_id, session)[0], key=lambda card: card.name)


def search_capabilities(
    db: Any, user_id: str | None, session: Any, query: str, *, limit: int = 8, connection: str = ""
) -> list[CapabilityCard]:
    """按关键词/连接名搜目录。空 query 列出前 `limit` 条 —— 模型还没想好具体词时的入口。"""
    words = [word for word in _SEARCH_SPLIT.split(query.strip().lower()) if word]
    cards, _ = _cards(db, user_id, session)
    scored: list[tuple[int, CapabilityCard]] = []
    for card in cards:
        if connection and connection.lower() not in f"{card.connection} {card.name}".lower():
            continue
        hint = next((words for prefix, words in _SEARCH_HINTS.items() if card.name.startswith(prefix)), "")
        named = f"{card.name} {card.title}".lower()
        haystack = f"{named} {card.summary} {card.connection} {hint}".lower()
        score = 2 * sum(word in named for word in words) + sum(word in haystack for word in words)
        if words and score == 0:
            continue
        scored.append((score, card))
    scored.sort(key=lambda item: (-item[0], item[1].exposed, item[1].name))
    return [card for _, card in scored[: max(1, min(50, limit))]]


def capability_spec(db: Any, user: Any, session: Any, name: str) -> ToolSpec | None:
    """按名字取完整定义(含被预算挡下的插件工具 / 桌面与浏览器工具)。

    插件工具和 `capability_inputs` 一样认三种写法:完整名字、插件里的工具名(`list_workflows` 回的就是它)、工作流路径 ——
    回的总是规范的那一份,sidecar 据此按完整名字去调。认不出的回 None。
    """
    specs = _cards(db, user.id if user is not None else None, session)[1]
    exact = next((spec for spec in specs if spec.name == name), None)
    if exact is not None or user is None:
        return exact
    try:
        _tool, canonical = plugin_lookup.resolve(db, user, name, session.id if session is not None else "")
    except plugin_lookup.PluginLookupError:
        return None
    return next((spec for spec in specs if spec.name == canonical), None)


def capability_inputs(
    db: Any, user: Any, session: Any, name: str, *, input_name: str = "", query: str = ""
) -> dict[str, Any]:
    """插件工具的完整说明 / 全部入参 / 某一格的可选值 —— 目录按名取详情之外的深一层。"""
    return plugin_lookup.tool_details(
        db, user, name, input=input_name, query=query, session_id=session.id if session is not None else ""
    )
