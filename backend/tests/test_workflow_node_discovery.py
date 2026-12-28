"""工作流节点可在当前连接下发现并查规则，检查本身绝不建图、提交或执行。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.agent_tools import registry, workflows
from app.core.db import SessionLocal
from app.domain.agent.tools import catalog
from app.domain.agent.tools.capabilities import search_capabilities
from app.domain.agent.tools.manifest import ToolSpec, agent_tool_name
from app.domain.plugins.nodes import node_type_id
from tests.util import fresh_client


@pytest.fixture
def caller():
    client = fresh_client()
    user_id = client.get("/api/auth/me").json()["id"]
    with registry.calling_as(user_id=user_id):
        yield user_id


def test_search_can_find_workflow_only_operations_and_exact_schema(caller, monkeypatch):
    monkeypatch.setattr(workflows, "open_card", lambda *args: pytest.fail("inspection must not execute"))
    tool = catalog.get("list_workflow_node_types")
    assert tool.effect == "reads" and tool.cost == "none"
    assert set(tool.parameters["properties"]) == {"node_type", "query"}
    with SessionLocal() as db:
        for term in ("video_cost_estimate", "feishu_reaction", "拆镜头"):
            assert tool.name in {card.name for card in search_capabilities(db, caller, None, term)}
    results = tool.function(query="max_spend")
    assert "video_cost_estimate" in {row["type"] for row in results}
    assert all("config" not in row and "routes" not in row for row in results)
    assert tool.function(query="no_such_42_node") == []
    details = tool.function("video_cost_estimate")
    assert "max_spend" in details["config"]
    assert details["routes"]["agent_tools"] == []
    assert details["routes"]["workflow_only_reason"]
    actions = {row["name"]: row for row in details["routes"]["workflow"]}
    assert actions["run_workflow"]["confirmation"] is True
    assert actions["run_workflow"]["cost"] == "ai"
    assert actions["create_workflow"]["confirmation"] is True
    assert actions["get_workflow"]["read_only"] is True
    assert "reference_video_shots" in tool.function("describe_shots")["routes"]["template_ids"]
    assert "timeout_hours" in tool.function("await_approval")["config"]
    assert "body_scope" in tool.function("loop_foreach")
    with pytest.raises(ValueError, match="Unknown workflow node"):
        tool.function("not_a_node")


def test_generation_lists_matching_agent_tools_and_real_confirmation(caller):
    result = workflows.list_workflow_node_types("ai_generate")
    by_kind = {row["kind"]: row for row in result["routes"]["agent_tools"]}
    assert {kind: row["name"] for kind, row in by_kind.items()} == {
        "video": "generate_video", "image": "generate_image", "audio": "generate_sound",
    }
    assert all(row["confirmation"] and row["cost"] == "ai" for row in by_kind.values())
    assert "model" in result["required_fields"]
    assert "workflow_only_reason" not in result["routes"]


def test_routes_only_return_plugin_connections_in_both_catalogs(monkeypatch):
    from app.domain.agent.tools import workflow_nodes

    db = SimpleNamespace(get=lambda cls, session_id: SimpleNamespace(id=session_id))
    user = SimpleNamespace(id="caller")
    node = node_type_id("dev.test.video", "mix")
    own = agent_tool_name("my-instance", "mix")
    forbidden = agent_tool_name("other-instance", "mix")

    def visible(db, user_id, session):
        assert session.id == "current" and user_id == "caller"
        return [ToolSpec(name=name, parameters={}, description="", confirmation=True) for name in [own, forbidden]]

    monkeypatch.setattr(workflow_nodes, "all_agent_tool_specs", visible)
    monkeypatch.setattr(workflow_nodes, "instances_for_node", lambda db, kind, uid: [
        {"id": "my-instance", "name": "My connection"}, {"id": "disabled", "name": "Disabled"},
    ] if uid == user.id and kind == node else [])
    routes = workflow_nodes.routes_for(db, user, node, session_id="current", locale="zh")
    assert [row["name"] for row in routes["agent_tools"]] == [own]
    assert routes["agent_tools"][0]["confirmation"] and routes["agent_tools"][0]["connection"] == "My connection"
    assert routes["workflow"] == []
    assert "other-instance" not in str(routes) and "disabled" not in str(routes)


def test_each_workflow_only_node_can_be_inspected_without_approval(caller, monkeypatch):
    from app.domain.agent.tools.workflow_mapping import NOT_A_TOOL

    monkeypatch.setattr(workflows, "open_card", lambda *args: pytest.fail("inspection must stay read only"))
    available = {row["type"] for row in workflows.list_workflow_node_types()}
    assert available.issuperset(NOT_A_TOOL)
    for name, reason in NOT_A_TOOL.items():
        detail = workflows.list_workflow_node_types(name)
        assert detail["routes"]["workflow_only_reason"] == reason and reason
        assert detail["routes"]["agent_tools"] == []
        assert {"config", "outputs", "body_scope", "port_maps", "required_fields"} <= detail.keys()
        run = next(action for action in detail["routes"]["workflow"] if action["name"] == "run_workflow")
        assert run["permission"] == "ai-cost" and run["confirmation"] and not run["read_only"]
