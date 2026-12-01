"""设备互连的信令与转发(ADR 0115):主机的控制通道、一条条中转的配对与对接。

**进程内**:Cloud 现在是单进程 uvicorn(`deploy/cloud/Dockerfile`),主机的控制连接和等待配对的中转都在这一个进程里。
要多进程时换成共享总线(Redis pub/sub 之类),`RelayHub` 的方法签名不变。

中转只搬二进制帧,不解析、不缓存 —— 每帧是两端端到端加密的一条 Noise 消息。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field

from starlette.websockets import WebSocket, WebSocketDisconnect, WebSocketState

logger = logging.getLogger(__name__)

#: 关闭码:两端据此告诉人「为什么断了」。4000–4999 是应用自定义段。
CLOSE_DENIED = 4403
CLOSE_NOT_FOUND = 4404
CLOSE_TIMEOUT = 4408
CLOSE_REPLACED = 4409
CLOSE_QUOTA = 4429
CLOSE_UNAUTHORIZED = 4401

#: 主机收到「有设备要连」之后,这么久内没接上就算超时。等「允许」发生在接上之后(握手里),不占这段时间。
HOST_JOIN_TIMEOUT_SECONDS = 20.0


@dataclass
class _Relay:
    host_id: str
    joined: asyncio.Future[WebSocket]
    #: 中转结束(任一端断开)时置位:主机那一侧的处理协程等它,才知道可以返回了。
    finished: asyncio.Event = field(default_factory=asyncio.Event)


class RelayHub:
    def __init__(self) -> None:
        self._hosts: dict[str, WebSocket] = {}
        self._relays: dict[str, _Relay] = {}

    # ------------------------------------------------------------ 控制通道

    async def attach_host(self, host_id: str, socket: WebSocket) -> None:
        """主机上线。同一台主机再连一次(换了网络、重启)就顶掉旧的那条。"""
        previous = self._hosts.get(host_id)
        self._hosts[host_id] = socket
        if previous is not None and previous is not socket:
            await _close(previous, CLOSE_REPLACED)

    def detach_host(self, host_id: str, socket: WebSocket) -> None:
        if self._hosts.get(host_id) is socket:
            del self._hosts[host_id]

    def online(self, host_id: str) -> bool:
        return host_id in self._hosts

    # ------------------------------------------------------------ 中转

    async def invite(self, host_id: str, device: dict[str, str]) -> str | None:
        """请主机接一条新中转;主机不在线回 None。返回会话号,主机用它接上来。"""
        control = self._hosts.get(host_id)
        if control is None:
            return None
        session = secrets.token_urlsafe(18)
        self._relays[session] = _Relay(host_id=host_id, joined=asyncio.get_running_loop().create_future())
        try:
            await control.send_json({"type": "connect", "session": session, "device": device})
        except (RuntimeError, WebSocketDisconnect):
            self._relays.pop(session, None)
            return None
        return session

    async def wait_for_host(self, session: str, timeout: float = HOST_JOIN_TIMEOUT_SECONDS) -> WebSocket | None:
        relay = self._relays.get(session)
        if relay is None:
            return None
        try:
            return await asyncio.wait_for(asyncio.shield(relay.joined), timeout)
        except TimeoutError:
            self._relays.pop(session, None)
            return None

    def join(self, session: str, host_id: str, socket: WebSocket) -> asyncio.Event | None:
        """主机接上那条中转。会话号不是邀请这台主机的、或已经过期,回 None。"""
        relay = self._relays.get(session)
        if relay is None or relay.host_id != host_id or relay.joined.done():
            return None
        relay.joined.set_result(socket)
        return relay.finished

    async def pipe(self, session: str, device: WebSocket, host: WebSocket, *, budget: int,
                   on_bytes: Callable[[int], None]) -> int:
        """双向转发二进制帧,直到任一端断开或额度用完;另一端用同一个关闭码关掉。返回关闭码。

        `budget`:这条中转最多还能搬多少字节(本月剩余额度)。`on_bytes` 每搬一帧报一次字节数(记账)。
        """
        relay = self._relays.get(session)
        moved = 0

        async def forward(source: WebSocket, target: WebSocket) -> int:
            nonlocal moved
            while True:
                message = await source.receive()
                if message["type"] == "websocket.disconnect":
                    return int(message.get("code") or 1000)
                data = message.get("bytes")
                if not data:
                    continue  # 中转里只有二进制帧;文本帧不转发
                moved += len(data)
                on_bytes(len(data))
                if moved > budget:
                    return CLOSE_QUOTA
                try:
                    await target.send_bytes(data)
                except (RuntimeError, WebSocketDisconnect):
                    return 1000

        tasks = [asyncio.create_task(forward(device, host)), asyncio.create_task(forward(host, device))]
        try:
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            code = next(iter(done)).result()
            for task in pending:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError):
                    await task
        finally:
            self._relays.pop(session, None)
            if relay is not None:
                relay.finished.set()
        forwarded = code if 4000 <= code <= 4999 else 1000
        await _close(device, forwarded)
        await _close(host, forwarded)
        return code


async def _close(socket: WebSocket, code: int) -> None:
    if socket.client_state == WebSocketState.CONNECTED and socket.application_state == WebSocketState.CONNECTED:
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):
            await socket.close(code)
