"""从当前会话实际可用的能力和官方工作流模板推导节点的执行途径。此处不创建或执行任务。"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from app.db.models import AgentSession
from app.domain.agent.confirmable.registry import tool_spec
from app.domain.agent.tools import catalog
from app.domain.agent.tools.manifest import ToolSpec, agent_tool_name, all_agent_tool_specs
from app.domain.agent.tools.workflow_mapping import GENERATION_TOOLS, NODE_TO_TOOL, NOT_A_TOOL, WORKFLOW_STEPS
from app.domain.plugins.nodes import instances_for_node, parse_node_type
from app.domain.workflows.templates.catalog import blank_template_graphs


def _contained_types(graph: dict[str, Any]) -> set[str]:
    found = set()
    for node in graph.get("nodes", []):
        found.add(node["type"])
        body = node.get("config", {}).get("body")
        if isinstance(body, dict) and "nodes" in body:
            found.update(_contained_types(body))
    return found


@lru_cache(maxsize=4)
def _template_types(locale: str) -> dict[str, set[str]]:
    """只从官方空白图建索引。没有用户的模型、音色或连接，循环中的子图也计入。"""
    return {key: _contained_types(graph) for key, graph in blank_template_graphs(locale).items()}


def _brief(spec: ToolSpec, **extra: str) -> dict[str, Any]:
    row = {"name": spec.name, "confirmation": spec.confirmation, "read_only": spec.read_only, **extra}
    # 公共目录没有判断插件代价所需的每次调用参数，不给插件臆测一个费用或权限等级。
    if builtin := catalog.get(spec.name):
        policy = tool_spec(spec.name) if spec.confirmation else builtin
        if policy is not None:
            row.update(cost=policy.cost, permission=policy.permission)
    return row


def routes_for(db, user, node_type: str, *, session_id: str, locale: str) -> dict[str, Any]:
    session = db.get(AgentSession, session_id) if session_id else None
    if session_id and session is None:
        raise ValueError("The agent session no longer exists")
    specs = {one.name: one for one in all_agent_tool_specs(db, user.id, session)}
    direct = []
    if plugin := parse_node_type(node_type):
        # 同一插件在两个实例中可以指向完全不同的账号，禁止按裸工具名模糊匹配。
        for instance in instances_for_node(db, node_type, user.id):
            name = agent_tool_name(instance["id"], plugin[1])
            if name in specs:
                direct.append(_brief(specs[name], connection=instance["name"], instance_id=instance["id"]))
    elif node_type == "ai_generate":
        direct = [_brief(specs[name], kind=kind) for kind, name in GENERATION_TOOLS.items() if name in specs]
    elif (name := NODE_TO_TOOL.get(node_type)) in specs:
        direct = [_brief(specs[name])]
    return {
        "agent_tools": direct,
        "workflow": [_brief(specs[name]) for name in WORKFLOW_STEPS if name in specs],
        "template_ids": [
            key for key, types in _template_types(locale).items()
            if node_type in types and "create_workflow" in specs
        ],
        **({"workflow_only_reason": NOT_A_TOOL[node_type]} if node_type in NOT_A_TOOL else {}),
    }
