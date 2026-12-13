"""`mosael mcp`:MCP 的 stdio 入口(ADR 0125 决定 4 + 5)。给只会起子进程、走 stdin/stdout 的宿主用。

它不是第二个 MCP 服务端,只是**一座桥**:stdin 上来的每条 JSON-RPC 原样发到后端的 `/mcp`(Streamable HTTP),
回来的原样写回 stdout。工具清单、调用、确认卡(elicitation)全在后端那一份(app/mcp),这里一行业务都没有 ——
所以两条入口的行为不会分叉。两端的传输都用官方 SDK 的(`stdio_server`、`streamable_http_client`),会话 id、SSE、
重连由它们管。

唯一要桥自己做的:**2026-07-28 起的协议,每个请求都要带路由头**(`MCP-Protocol-Version`、`Mcp-Method`、`Mcp-Name`),
而 stdio 上没有头 —— 版本写在请求的 `params._meta` 里。桥把它抄到 HTTP 头上(`_routed`),和 SDK 的客户端发 HTTP 时一样。
握手年代(≤ 2025-11-25)的请求不带这个键,原样过去,会话由 `initialize` 的回应定。
"""

from __future__ import annotations

import argparse
from typing import Any

import anyio
import httpx2
import mcp_types as types
from mcp.client.streamable_http import streamable_http_client
from mcp.server.stdio import stdio_server
from mcp.shared.inbound import (
    MCP_METHOD_HEADER,
    MCP_NAME_HEADER,
    MCP_PROTOCOL_VERSION_HEADER,
    NAME_BEARING_METHODS,
    PROTOCOL_VERSION_META_KEY,
    encode_header_value,
)
from mcp.shared.message import ClientMessageMetadata, SessionMessage

from app.cli.connection import REQUEST_TIMEOUT, Connection

#: 后端上 MCP 挂在哪(app/mcp/transport_http.MCP_PATH;这里不 import 它 —— 那会把整个后端拉进这个小进程)。
MCP_PATH = "/mcp"


def register(sub: argparse._SubParsersAction) -> None:
    bridge = sub.add_parser(
        "mcp",
        help="MCP 的 stdio 入口(给只会起子进程的宿主) / MCP over stdio, bridged to the backend",
        description=(
            "把 stdio 上的 MCP 转发到本机后端的 /mcp。钥匙从环境变量 MOSAEL_TOKEN 取(设置 → 外部应用)。"
            " 能直接连 HTTP 的宿主(Claude Code 等)不需要它,填 /mcp 的地址即可。"
        ),
    )
    bridge.add_argument("--url", help="后端地址(缺省 MOSAEL_BACKEND_URL 或本机 8800) / backend address")
    bridge.set_defaults(handler=_bridge)


def _bridge(args: argparse.Namespace) -> int:
    anyio.run(serve, Connection.from_env(args.url))
    return 0


async def serve(connection: Connection) -> None:
    """两头接上,各自一个方向地搬,直到宿主关掉 stdin。"""
    # 读不设超时:一次调用可能等人点确认卡、等智能体做完一轮。
    http = httpx2.AsyncClient(headers=connection.headers, timeout=httpx2.Timeout(REQUEST_TIMEOUT, read=None), trust_env=False)
    async with (
        http,
        stdio_server() as (from_host, to_host),
        streamable_http_client(connection.base_url + MCP_PATH, http_client=http) as (from_backend, to_backend),
    ):

        async def upstream() -> None:
            async with to_backend:
                async for message in from_host:
                    if isinstance(message, SessionMessage):
                        await to_backend.send(_routed(message))

        async def downstream() -> None:
            async for message in from_backend:
                if isinstance(message, SessionMessage):
                    await to_host.send(message)

        async with anyio.create_task_group() as group:
            group.start_soon(downstream)
            await upstream()
            group.cancel_scope.cancel()


def _routed(message: SessionMessage) -> SessionMessage:
    """新协议的请求:把 `params._meta` 里的版本、方法名、对象名抄成 HTTP 路由头。别的消息原样。"""
    body = message.message
    if not isinstance(body, (types.JSONRPCRequest, types.JSONRPCNotification)):
        return message
    params: dict[str, Any] = body.params or {}
    version = (params.get("_meta") or {}).get(PROTOCOL_VERSION_META_KEY)
    if not isinstance(version, str):
        return message
    headers = {MCP_PROTOCOL_VERSION_HEADER: version, MCP_METHOD_HEADER: body.method}
    name_key = NAME_BEARING_METHODS.get(body.method)
    if name_key is not None and isinstance(name := params.get(name_key), str):
        headers[MCP_NAME_HEADER] = encode_header_value(name)
    return SessionMessage(body, metadata=ClientMessageMetadata(headers=headers))
