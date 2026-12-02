"""一条「一来一回递整条消息」的管子(ADR 0115 §4):`Channel` 只认它,不管字节走的是哪条路。

- 中转、局域网:一条 WebSocket,一帧就是一条消息(`WebSocketPipe`);
- 打洞直连:一条 QUIC 流,消息自己按长度分开(`punch.QuicPipe`)。

每条消息是一条 Noise 消息(≤ 65535 字节)。关闭码(4403 拒绝……)由管子自己负责送到对面:WebSocket 用它的关闭码,
QUIC 在流里带。
"""

from __future__ import annotations

import contextlib
from typing import Protocol

from websockets.asyncio.connection import Connection
from websockets.exceptions import ConnectionClosed


class PipeClosed(Exception):
    """对面走了(或这条路断了)。"""


class Pipe(Protocol):
    async def recv(self) -> bytes:
        """下一条消息;断了抛 `PipeClosed`。"""
        ...

    async def send(self, message: bytes) -> None:
        """发一条消息;断了抛 `PipeClosed`。"""
        ...

    async def close(self, code: int) -> None:
        """带着关闭码关掉;已经断了也不抛。"""
        ...


class WebSocketPipe:
    """一条 WebSocket(中转、局域网口)。文本帧不是通道里的东西,跳过。"""

    def __init__(self, socket: Connection) -> None:
        self._socket = socket

    async def recv(self) -> bytes:
        while True:
            try:
                message = await self._socket.recv()
            except ConnectionClosed as closed:
                raise PipeClosed from closed
            if isinstance(message, bytes):
                return message

    async def send(self, message: bytes) -> None:
        try:
            await self._socket.send(message)
        except ConnectionClosed as closed:
            raise PipeClosed from closed

    async def close(self, code: int) -> None:
        with contextlib.suppress(ConnectionClosed, OSError):
            await self._socket.close(code)
