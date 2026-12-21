"""`/mcp`:Streamable HTTP 入口。认令牌,然后交给 SDK 的会话管理器。

**每个 POST 都认一次令牌**(`auth.admit`),认不出就 401 —— 一个 MCP 会话跨很多次请求,吊销要在下一次请求就生效。
认出来的调用方挂在这次请求上,处理函数从 `ctx.request` 取(见 auth)。

**会话管理器跟着服务它的那个事件循环走。** 管理器要一个一直开着的任务组(有状态的会话、请求中途发给客户端的
`elicitation/create` 都靠它),而它一个实例只能跑一次。生产里只有一个循环:第一次请求时起、关机时由 lifespan 收(`aclose`)。
测试里每个 uvicorn 是一个新循环、而且不跑 lifespan(tests/test_mcp_server.py)—— 换了循环就起一个新的,不靠 lifespan 才能用。

DNS rebinding 的防护交给应用外层的 `TrustedHostMiddleware`(main.create_app),和其余路由同一道;SDK 自带的那道关掉,
免得两份名单不一致(部署到服务器时 SDK 那份只认 localhost)。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

import anyio.to_thread
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from app.core.i18n import tr
from app.mcp.auth import admit, remember
from app.mcp.server import build

#: 挂在哪。外部宿主配的就是 `http://127.0.0.1:<端口>/mcp`。
MCP_PATH = "/mcp"


@dataclass
class _Running:
    """一个事件循环上正在跑的会话管理器。"""

    loop: asyncio.AbstractEventLoop
    manager: StreamableHTTPSessionManager
    started: asyncio.Event = field(default_factory=asyncio.Event)
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task[None] | None = None


class McpEndpoint:
    """ASGI 应用:`main.create_app` 把它挂在 `MCP_PATH` 上。"""

    def __init__(self, server: Server | None = None) -> None:
        self._server = server or build()
        self._running: _Running | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        caller = await anyio.to_thread.run_sync(admit, Request(scope))
        if caller is None:
            response = JSONResponse(
                {"error": "unauthorized", "message": tr("mcpErr_unauthorized")},
                status_code=401,
                headers={"WWW-Authenticate": 'Bearer realm="mosael"'},
            )
            await response(scope, receive, send)
            return
        remember(scope, caller)
        manager = await self._manager()
        await manager.handle_request(scope, receive, send)

    async def aclose(self) -> None:
        """关机时收掉会话管理器(lifespan 调)。还开着的 MCP 会话随之结束,客户端会重连。"""
        running, self._running = self._running, None
        if running is None or running.task is None:
            return
        # 会话管理器必须跟着服务它的那个事件循环收。测试里每个 live_backend 各自一个循环,上一个循环
        # 关闭时留下的任务已经取消;跨循环 await 会抛 CancelledError,把后面本机服务等收尾整段跳过。
        if running.loop is not asyncio.get_running_loop():
            return
        running.stop.set()
        try:
            await running.task
        except asyncio.CancelledError:
            if not running.task.cancelled():
                raise

    async def _manager(self) -> StreamableHTTPSessionManager:
        loop = asyncio.get_running_loop()
        if self._running is None or self._running.loop is not loop:
            self._running = self._start(loop)
        await self._running.started.wait()
        return self._running.manager

    def _start(self, loop: asyncio.AbstractEventLoop) -> _Running:
        running = _Running(
            loop=loop,
            manager=StreamableHTTPSessionManager(
                app=self._server,
                security_settings=TransportSecuritySettings(enable_dns_rebinding_protection=False),
            ),
        )

        async def serve() -> None:
            async with running.manager.run():
                running.started.set()
                await running.stop.wait()

        running.task = loop.create_task(serve())
        return running
