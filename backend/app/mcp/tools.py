"""工具层:对外清单里的内置工具,原样交给外部宿主(ADR 0125 决定 2 + 4)。

清单只在 domain/agent/tools/exposure 算一次(登记处 ∩ `audience == "everyone"` ∩ `tools:call`),参数 schema 就是登记处那一份;
调用走 app/agent_tools/invocation,和 HTTP 通道(`/api/agent/tools/{name}`)是同一份实现。这里只做翻译:
MCP 的请求 → 一次工具调用;开了卡就交给 `approval` 去问宿主的人;结果 → MCP 的 `CallToolResult`。
"""

from __future__ import annotations

from typing import Any

import anyio.to_thread
import mcp_types as types
from mcp.server.context import ServerRequestContext

from app.agent_tools.invocation import Caller, invoke, opened_card_id
from app.core.unit_of_work import unit_of_work
from app.domain.agent.tools import catalog
from app.domain.agent.tools.exposure import ensure_exposed, external_tool_specs
from app.mcp import approval, results
from app.mcp.auth import McpCaller


def listing(caller: McpCaller) -> list[types.Tool]:
    """这个应用此刻能直接调的工具。没有 `tools:call` 是空的(智能体层另算,见 server)。"""
    with unit_of_work() as db:
        specs = external_tool_specs(db, caller.user_id, caller.app)
    return [
        types.Tool(
            name=spec.name,
            description=spec.description,
            input_schema=spec.parameters,
            annotations=types.ToolAnnotations(read_only_hint=spec.read_only),
        )
        for spec in specs
    ]


async def call(
    ctx: ServerRequestContext[Any, Any], caller: McpCaller, params: types.CallToolRequestParams
) -> types.CallToolResult | types.InputRequiredResult:
    """调一个对外的工具。开了卡:能交给宿主的人就问,问不了就回「去 Mosael 里确认」。

    新协议下客户端答完表单会**重发同一个调用**,带着 `request_state`(那张卡的 id)。这时不能再跑一遍工具 ——
    那会开出第二张卡 —— 而是接着处理那张卡。卡还得是这个工具的:拿别的工具名重发一张卡的 id,不认。
    """
    if params.request_state:
        card = await anyio.to_thread.run_sync(approval.look, caller, params.request_state)
        if card.tool != params.name:
            return results.failure(f"request_state does not belong to {params.name}")
    else:
        payload = await anyio.to_thread.run_sync(_run, caller, params.name, dict(params.arguments or {}))
        card_id = opened_card_id(payload)
        if not card_id:
            return results.from_payload(payload)
        card = await anyio.to_thread.run_sync(approval.look, caller, card_id)
    decided = await approval.decide(ctx, caller, card, params, state=card.id)
    if isinstance(decided, types.InputRequiredResult):
        return decided
    return approval.outcome(decided)


def _run(caller: McpCaller, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    ensure_exposed(caller.app, name)
    definition = catalog.get(name)
    if definition is None:
        return {"error": f"Tool {name} not found"}
    # 卡上「谁请求的」写应用的名字;没有 agent_session_id —— 直接调工具不属于哪段对话。
    return invoke(definition, arguments, Caller(user_id=caller.user_id, requested_by=caller.app.name))
