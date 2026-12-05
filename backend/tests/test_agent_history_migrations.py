"""两条清理智能体历史的一次性迁移:落了库的 DSML 标记,和能力目录取代的 `run_plugin_tool` 卡(ADR 0119)。

两条都只动该动的:用户自己贴进来的 DSML 是他说的话,原样留着;没有指着插件工具的旧卡不猜。重复跑结果不变。
"""

from __future__ import annotations

from app.core.db import SessionLocal
from app.db.migrations import (
    _migrate_agent_history_drops_dsml_markup,
    _migrate_run_plugin_tool_cards_name_their_tool,
    _without_dsml,
)
from app.db.models import AgentMessage, AgentSession, ToolConfirmation
from tests.util import fresh_client

#: 真库里见过的那几种形状:完整调用块、带零宽字符的竖线、被打断的半截开头。
DSML_BLOCK = (
    "<｜｜​DSML｜｜ calls>\n<｜｜​DSML｜｜ invoke name=\"analyze_asset\">\n"
    "<｜｜​DSML｜｜ parameter name=\"asset_id\" string=\"true\">a1</｜｜​DSML｜｜ parameter>\n"
    "</｜｜​DSML｜｜ invoke>\n</｜｜​DSML｜｜ calls>"
)


def _session() -> tuple[str, str]:
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    session = client.post("/api/agent/sessions", json={"workspace_id": workspace, "home": {"kind": "studio"}}).json()["id"]
    return workspace, session


def test_扣掉完整调用块_孤立标记和半截开头_别的空白不动() -> None:
    assert _without_dsml(f"先看一下素材。\n\n{DSML_BLOCK}") == "先看一下素材。"
    assert _without_dsml("同时读取时间线现状。\n\n<｜｜DSML｜｜ calls\n\n<｜｜DSML｜｜ calls") == "同时读取时间线现状。"
    assert _without_dsml("没有标记的正文\n\n\n原样") == "没有标记的正文\n\n\n原样"


def test_助手写的正文_时间线和运行快照清掉_用户贴的原样留着() -> None:
    _workspace, session = _session()
    with SessionLocal() as db:
        assistant = AgentMessage(session_id=session, role="assistant", content=f"先看一下素材。\n\n{DSML_BLOCK}", payload={
            "timeline": [{"type": "text", "text": f"先看一下素材。\n\n{DSML_BLOCK}"},
                         {"type": "tool", "tool": {"name": "analyze_asset", "args": {}}}]})
        user = AgentMessage(session_id=session, role="user", content=f"{DSML_BLOCK} 你不应该回复这种东西的")
        db.add_all([assistant, user])
        state = [{"role": "user", "content": [{"type": "text", "text": DSML_BLOCK}]},
                 {"role": "assistant", "content": [{"type": "text", "text": f"好的。{DSML_BLOCK}"}]}]
        db.get(AgentSession, session).adapter_state = state
        db.commit()
        ids = assistant.id, user.id

    _migrate_agent_history_drops_dsml_markup()
    _migrate_agent_history_drops_dsml_markup()

    with SessionLocal() as db:
        cleaned, kept = db.get(AgentMessage, ids[0]), db.get(AgentMessage, ids[1])
        assert cleaned.content == "先看一下素材。"
        assert cleaned.payload["timeline"][0]["text"] == "先看一下素材。"
        assert cleaned.payload["timeline"][1]["tool"]["name"] == "analyze_asset", "工具卡不动"
        assert "DSML" in kept.content, "用户自己说的话不改"
        snapshot = db.get(AgentSession, session).adapter_state
        assert "DSML" in snapshot[0]["content"][0]["text"] and snapshot[1]["content"][0]["text"] == "好的。"


def test_run_plugin_tool_的卡改成以那个插件工具命名_白名单里的元工具名去掉() -> None:
    workspace, session = _session()
    plugin = "plugin__conn__wf_portrait"
    with SessionLocal() as db:
        old = ToolConfirmation(workspace_id=workspace, session_id=session, tool="run_plugin_tool", permission="ai-cost",
                               payload={"arguments": {"steps": 30}, "tool_name": "wf_portrait", "tool": plugin})
        orphan = ToolConfirmation(workspace_id=workspace, session_id=session, tool="run_plugin_tool", permission="edit",
                                  payload={"arguments": {}})
        db.add_all([old, orphan])
        db.get(AgentSession, session).auto_allow_tools = [
            {"tool": "run_plugin_tool", "permission": "edit"}, {"tool": plugin, "permission": "ai-cost"}]
        db.commit()
        ids = old.id, orphan.id

    _migrate_run_plugin_tool_cards_name_their_tool()
    _migrate_run_plugin_tool_cards_name_their_tool()

    with SessionLocal() as db:
        card = db.get(ToolConfirmation, ids[0])
        assert card.tool == plugin and card.payload == {"arguments": {"steps": 30}, "tool_name": "wf_portrait"}
        assert db.get(ToolConfirmation, ids[1]).tool == "run_plugin_tool", "指不出是哪个插件工具的不猜"
        assert db.get(AgentSession, session).auto_allow_tools == [{"tool": plugin, "permission": "ai-cost"}]
