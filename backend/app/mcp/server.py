"""装配:SDK 的低层 `Server` 加两个处理函数(列工具、调工具)。

用低层而不是 SDK 的 `MCPServer`:我们的工具清单是**按人、按令牌动态算的**(对外清单、作用域),参数 schema 来自登记处,
而 `MCPServer` 的工具是按 Python 函数签名静态登记的。低层这一层正好只要两件事:给清单、跑一次。

每个处理函数先认出「这一次是谁」(HTTP 那一层认过的,见 auth),再把这次调用限定在应用的工作区里(`acting_for`)。
领域错误(没权限、参数说不通、找不到……)是一次工具调用的**结果**,不是协议错误:模型读到这句话,改了再来。
"""

from __future__ import annotations

import logging
from typing import Any

import anyio.to_thread
import mcp_types as types
from mcp.server.context import ServerRequestContext
from mcp.server.lowlevel import Server

from app.core.config import app_version
from app.core.i18n import LocalizedError
from app.mcp import agent, results, tools
from app.mcp.auth import acting_for, caller_of

logger = logging.getLogger(__name__)

INSTRUCTIONS = (
    "Mosael is a local-first creative studio (assets, timelines, boards, workflows, generation). "
    "Call its tools directly for one step, or hand a whole task to Mosael's own agent with `mosael_agent`. "
    "Steps with consequences open a confirmation card: you may be asked to approve it here; "
    "cards you can't approve wait in Mosael for the user."
)


def build() -> Server[Any]:
    return Server("mosael", version=app_version(), instructions=INSTRUCTIONS, on_list_tools=_list_tools, on_call_tool=_call_tool)


async def _list_tools(
    ctx: ServerRequestContext[Any, Any], _params: types.PaginatedRequestParams | None
) -> types.ListToolsResult:
    caller = caller_of(ctx.request)
    with acting_for(caller):
        listed = await anyio.to_thread.run_sync(tools.listing, caller)
    if caller.app.may("agent:run"):
        listed.append(agent.definition())
    return types.ListToolsResult(tools=listed)


async def _call_tool(
    ctx: ServerRequestContext[Any, Any], params: types.CallToolRequestParams
) -> types.CallToolResult | types.InputRequiredResult:
    caller = caller_of(ctx.request)
    try:
        with acting_for(caller):
            if params.name == agent.AGENT_TOOL:
                return await agent.call(ctx, caller, params)
            return await tools.call(ctx, caller, params)
    except LocalizedError as exc:
        return results.failure(str(exc))
    except Exception as exc:  # noqa: BLE001 — 一次失败的调用是结果,不该把这条 MCP 会话打断
        logger.exception("mcp tool %s failed", params.name)
        return results.failure(str(exc)[:500])
