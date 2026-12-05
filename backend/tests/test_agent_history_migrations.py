"""清理智能体历史的一次性迁移:落了库的 DSML 标记、能力目录取代的 `run_plugin_tool` 卡,和时间线上只写着转手名
`run_capability` 的工具卡(ADR 0119)。

都只动该动的:用户自己贴进来的 DSML 是他说的话,原样留着;没有指着插件工具的旧卡不猜;模型自己的历史不改。重复跑结果不变。
"""

from __future__ import annotations

from sqlalchemy import select

from app.core.db import SessionLocal
from app.db.agent_turn_events import TURN_EVENTS
from app.db.migrations import (
    _migrate_agent_history_drops_dsml_markup,
    _migrate_agent_timelines_name_the_invoked_tool,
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


def test_经能力目录转手的工具卡改成实际执行的工具_子智能体存档和进行中的快照一并改() -> None:
    _workspace, session = _session()
    run = {"name": "run_capability", "args": {"name": "plugin__conn__wf_portrait", "arguments": {"steps": 30}}}
    subagent = {"name": "run_subagent", "args": {"task": "查一下"}, "result": {"details": {"subagent": {"trace": [
        {"type": "text", "text": "先看页面"},
        {"type": "tool", "name": "run_read_capability", "args": {"name": "browser_snapshot", "arguments": {"tab": 1}}}]}}}}
    broken = {"name": "run_capability", "args": {"name": "capability_search", "arguments": {}}}
    model_said = [{"role": "assistant", "content": [{"type": "toolCall", "name": "run_capability",
                                                     "arguments": run["args"]}]}]
    with SessionLocal() as db:
        message = AgentMessage(session_id=session, role="assistant", content="好", payload={"timeline": [
            {"type": "tool", "tool": dict(run, id="t1")},
            {"type": "subtool", "parent_id": "t2", "tool": {"id": "s1", "name": "run_read_capability",
                                                            "args": {"name": "web_fetch", "arguments": {}}}},
            {"type": "tool", "tool": dict(subagent, id="t2")},
            {"type": "tool", "tool": dict(broken, id="t3")}]})
        old = AgentMessage(session_id=session, role="assistant", content="好", payload={"tools": [dict(run)]})
        db.add_all([message, old])
        db.get(AgentSession, session).adapter_state = model_said
        db.commit()
        db.execute(TURN_EVENTS.insert().values(id="e1", session_id=session, turn_id="turn", seq=1, kind="tool_start",
                                               payload={"type": "tool", "tool": dict(run, id="t9")},
                                               created_at=message.created_at))
        db.commit()
        ids = message.id, old.id

    _migrate_agent_timelines_name_the_invoked_tool()
    _migrate_agent_timelines_name_the_invoked_tool()

    with SessionLocal() as db:
        timeline = db.get(AgentMessage, ids[0]).payload["timeline"]
        assert timeline[0]["tool"] == {"id": "t1", "name": "plugin__conn__wf_portrait", "args": {"steps": 30}}
        assert timeline[1]["tool"]["name"] == "web_fetch" and timeline[1]["tool"]["args"] == {}
        trace = timeline[2]["tool"]["result"]["details"]["subagent"]["trace"]
        assert trace[1] == {"type": "tool", "name": "browser_snapshot", "args": {"tab": 1}}, "子智能体存档里的步骤"
        assert timeline[2]["tool"]["name"] == "run_subagent"
        assert timeline[3]["tool"]["name"] == "run_capability", "指回能力目录自己的那次转手会被拒,如实留着"
        assert db.get(AgentMessage, ids[1]).payload["tools"][0]["name"] == "plugin__conn__wf_portrait", "老消息的 tools"
        assert db.get(AgentSession, session).adapter_state == model_said, "模型自己的历史不改"
        snapshot = db.execute(select(TURN_EVENTS.c.payload).where(TURN_EVENTS.c.id == "e1")).scalar_one()
        assert snapshot["tool"]["name"] == "plugin__conn__wf_portrait", "进行中那一轮的过程快照"
