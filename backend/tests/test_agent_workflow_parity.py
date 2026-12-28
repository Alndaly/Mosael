"""工作流有的能力,智能体也要有。

**为什么这是结构约束而不是一句愿望**:同一个能力只在一个界面上存在,用户会撞上"工作流能做
而对话里做不到"。而模型撞上时**不会说"我没有这个工具"**,它会去凑一个 —— 实际发生过:用户
说「打开浏览器,过五秒后关闭」,而智能体没有 sleep,于是它用 browser_wait 去等一段不可能出现
的文本,靠超时充当等待。时间线上留下一条红色的失败,耗时 22 秒,最后模型还报了"完成"。

所以:节点注册表里每加一个类型,要么给它一个对应的智能体工具,要么在 NOT_A_TOOL 里写清楚
为什么它不需要 —— 只减不增,和数据归属那套棘轮同款。
"""

from __future__ import annotations

from app.domain.agent.tools import catalog

# 这条测试是一道**棘轮**:它进 docs/CONVENTIONS.md 的清单,由 scripts/sync-ratchet-docs.py 生成。
RATCHET = True


from app import agent_tools
from app.agent_tools import conversation
from app.domain.workflows.node_types import NODE_TYPES

from app.domain.agent.tools.workflow_mapping import GENERATION_TOOLS, NODE_TO_TOOL, NOT_A_TOOL, WORKFLOW_STEPS


def _agent_tools() -> set[str]:
    return {tool.name for tool in catalog.definitions()}


def test_每个工作流节点要么有对应工具_要么写明为什么不需要() -> None:
    tools = _agent_tools()
    missing: list[str] = []
    for node_type in NODE_TYPES:
        if node_type in NOT_A_TOOL:
            continue
        tool = NODE_TO_TOOL.get(node_type, "")
        if not tool:
            missing.append(f"{node_type}(既没登记工具,也没写在 NOT_A_TOOL 里)")
        elif tool not in tools:
            missing.append(f"{node_type} → {tool}(工具不存在)")
    assert not missing, "工作流有、智能体没有的能力:\n  " + "\n  ".join(missing)


def test_登记表里没有已经删掉的节点或工具() -> None:
    """映射只减不增。留一条指向已删节点的登记,下一个人会以为那个能力还在。"""
    tools = _agent_tools()
    stale_nodes = sorted(set(NODE_TO_TOOL) - set(NODE_TYPES))
    stale_exempt = sorted(set(NOT_A_TOOL) - set(NODE_TYPES))
    mapped = set(NODE_TO_TOOL.values()) | set(GENERATION_TOOLS.values()) | set(WORKFLOW_STEPS)
    stale_tools = sorted(mapped - tools)
    assert set(NODE_TO_TOOL).isdisjoint(NOT_A_TOOL)
    assert set(GENERATION_TOOLS) == set(NODE_TYPES["ai_generate"]["config"]["kind"]["options"])
    assert stale_nodes == [], f"登记了不存在的节点: {stale_nodes}"
    assert stale_exempt == [], f"豁免了不存在的节点: {stale_exempt}"
    assert stale_tools == [], f"登记了不存在的工具: {stale_tools}"


def test_两份确认清单必须一致() -> None:
    """确认门控写在两个地方:mcp_server 的 CONFIRMATION_TOOLS(工具这一侧,决定要不要开卡)
    和后端的确认卡工具登记表(领域这一侧,决定权限档次和批准后干什么)。

    只加一边不会报错,只会在**用户点批准的那一刻**才炸 —— 而那时智能体已经告诉他"正在做了"。
    (这次就是:三个新工具只加进了 CONFIRMATION_TOOLS,开卡直接 422 Unknown mutating tool。)
    """
    from app.domain.agent.confirmable.registry import tool_specs

    assert set(agent_tools.CONFIRMATION_TOOLS) == set(tool_specs())


def test_确认卡的权限档次前端都有文案() -> None:
    """权限档次是用户点批准前唯一会看的那行字。前端按查表取文案,漏掉的档次会原样显示成
    机器名(如 "external"),所以这里守住:每一档都要有 messages.ts 里的键。

    档次 → 文案键那张表**从 PermissionBadge.tsx 里读出来**,不在这里再抄一遍 —— 抄一遍的话
    前端改了键名、这里照旧全绿,而守的就是这两者一致。
    """
    import re
    from pathlib import Path

    from app.domain.agent.confirmable.registry import PERMISSIONS, tool_specs

    frontend = Path(__file__).resolve().parents[2] / "frontend/src"
    badge = (frontend / "features/agent/PermissionBadge.tsx").read_text("utf-8")
    table = re.search(r"export const PERMISSION_LABEL_KEYS = \{(.*?)\} as const;", badge, re.S)
    assert table is not None, "PermissionBadge.tsx 里找不到 PERMISSION_LABEL_KEYS —— 改了形状就回来改这条"
    keys = dict(re.findall(r'"?([\w-]+)"?:\s*"(\w+)"', table.group(1)))
    # 文案表:入口 app/messages.ts,正文按分区放在 app/messages/<语言>/*.ts
    tables = [frontend / "app/messages.ts", *sorted((frontend / "app/messages").rglob("*.ts"))]
    messages = "\n".join(path.read_text("utf-8") for path in tables)
    # 每一档都要有键,**不管现在有没有工具挂在上面** —— 新加的档往往先落在 PERMISSIONS 里,
    # 等第一个工具挂上去才发现文案没写,而那时它已经出现在用户面前了。
    for permission in {*PERMISSIONS, *(one.permission for one in tool_specs().values())}:
        assert permission in keys, f"新权限档次 {permission} 没有前端文案键"
        assert f"{keys[permission]}:" in messages, f"messages.ts 里缺 {keys[permission]}"


def test_改动外面世界的工具都走确认卡() -> None:
    """公开发布、在本机跑代码、向外部发写请求 —— 这三件的后果都不在这个应用里,
    撤不回来。它们必须等用户点头,而不是"跑完了再说"。"""
    assert {"publish_asset", "run_code", "http_request"} <= set(agent_tools.CONFIRMATION_TOOLS)


def test_sleep_有上限() -> None:
    """没有上限的话,模型可以在一轮里睡到用户以为应用挂了 —— 而它并不知道那一端有人在等。

    (这里不真睡满上限:断言的是那个数字本身,以及超限会被夹到上限。)
    """
    assert conversation.SLEEP_CAP_SECONDS == 60.0
    assert conversation.sleep(0)["slept_seconds"] == 0.0
    assert conversation.sleep(-5)["slept_seconds"] == 0.0
