"""STUN 的 Binding 应答(RFC 5389 的最小子集,ADR 0115 第 5 步):告诉问的人「你从外面看是哪个 `ip:端口`」。

打洞直连的两头(主机的打洞口、手机)各问一次,把答案当候选地址经控制通道交换。**Cloud 自己答**,不借第三方 STUN ——
不让谁顺手记下每台设备的公网地址。

无状态:收到一个 Binding 请求就回一个带 XOR-MAPPED-ADDRESS 的成功回复,别的一概不理(不做认证、不做 FINGERPRINT;
答的只是对方自己的地址,伪造来源地址的请求只会让回复落到那个被伪造的地址上 —— 回复和请求一样大,放大不了)。只答 IPv4。
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import struct

logger = logging.getLogger(__name__)

MAGIC_COOKIE = 0x2112A442
_BINDING_REQUEST = 0x0001
_BINDING_SUCCESS = 0x0101
_XOR_MAPPED_ADDRESS = 0x0020
_FAMILY_IPV4 = 0x01
_HEADER = struct.Struct("!HHI12s")


def binding_response(request: bytes, address: tuple[str, int]) -> bytes | None:
    """对一个 Binding 请求的成功回复;不是 Binding 请求、或来源不是 IPv4,回 None(不回)。"""
    if len(request) < _HEADER.size:
        return None
    kind, _length, cookie, transaction = _HEADER.unpack_from(request)
    if kind != _BINDING_REQUEST or cookie != MAGIC_COOKIE:
        return None
    try:
        ip = ipaddress.IPv4Address(address[0])
    except ValueError:
        return None
    port = address[1] ^ (MAGIC_COOKIE >> 16)
    raw = (int(ip) ^ MAGIC_COOKIE).to_bytes(4, "big")
    attribute = struct.pack("!HHBBH4s", _XOR_MAPPED_ADDRESS, 8, 0, _FAMILY_IPV4, port, raw)
    return _HEADER.pack(_BINDING_SUCCESS, len(attribute), MAGIC_COOKIE, transaction) + attribute


class _Responder(asyncio.DatagramProtocol):
    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self._transport: asyncio.DatagramTransport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        reply = binding_response(data, addr)
        if reply is not None:
            self._transport.sendto(reply, addr)


async def listen(port: int) -> asyncio.DatagramTransport | None:
    """在 `0.0.0.0:port`(UDP)上答 STUN。口被占就记一条日志、回 None:打洞随之关掉,手机和电脑照样走中转。"""
    try:
        transport, _protocol = await asyncio.get_running_loop().create_datagram_endpoint(
            _Responder, local_addr=("0.0.0.0", port))
    except OSError as error:
        logger.warning("STUN responder could not bind UDP %d (%s); hole punching is off", port, error)
        return None
    return transport
