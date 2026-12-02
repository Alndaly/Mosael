"""STUN 的 Binding 询问(RFC 5389 的最小子集):「我从外面看是哪个 `ip:端口`」。打洞直连用(ADR 0115 第 5 步)。

只做客户端这一半、只认 IPv4:发一个不带属性的 Binding 请求,从成功回复里读 XOR-MAPPED-ADDRESS(老服务器只回
MAPPED-ADDRESS 也认)。不做认证、不做 FINGERPRINT —— 问的是自己的 Cloud,答错了的后果只是这一次打不穿。

收发不在这里:询问必须从打洞的那个 UDP 口发出(NAT 给那个口开的映射才是要的答案),这里只管编码和解码。
"""

from __future__ import annotations

import ipaddress
import os
import struct

MAGIC_COOKIE = 0x2112A442
_BINDING_REQUEST = 0x0001
_BINDING_SUCCESS = 0x0101
_XOR_MAPPED_ADDRESS = 0x0020
_MAPPED_ADDRESS = 0x0001
_FAMILY_IPV4 = 0x01
_HEADER = struct.Struct("!HHI12s")


def binding_request() -> tuple[bytes, bytes]:
    """(事务号, 请求报文)。事务号用来认出回的是哪一次。"""
    transaction = os.urandom(12)
    return transaction, _HEADER.pack(_BINDING_REQUEST, 0, MAGIC_COOKIE, transaction)


def is_stun(datagram: bytes) -> bool:
    """这个数据报是不是 STUN(RFC 7983:第一个字节 0–3,且带魔数)。和 QUIC、打洞包共用一个口时靠它分开。"""
    return len(datagram) >= _HEADER.size and datagram[0] < 4 and datagram[4:8] == MAGIC_COOKIE.to_bytes(4, "big")


def transaction_of(datagram: bytes) -> bytes:
    return datagram[8:20]


def mapped_address(datagram: bytes) -> str | None:
    """成功回复里的 `ip:端口`;不是成功回复、或没带 IPv4 地址,回 None。"""
    if not is_stun(datagram):
        return None
    kind, length, _cookie, _transaction = _HEADER.unpack_from(datagram)
    if kind != _BINDING_SUCCESS:
        return None
    body = datagram[_HEADER.size:_HEADER.size + length]
    plain: str | None = None
    offset = 0
    while offset + 4 <= len(body):
        attribute, size = struct.unpack_from("!HH", body, offset)
        value = body[offset + 4:offset + 4 + size]
        offset += 4 + size + (-size % 4)  # 属性按 4 字节对齐
        if len(value) < 8 or value[1] != _FAMILY_IPV4:
            continue
        port, raw = struct.unpack_from("!H4s", value, 2)
        if attribute == _XOR_MAPPED_ADDRESS:
            port ^= MAGIC_COOKIE >> 16
            raw = (int.from_bytes(raw, "big") ^ MAGIC_COOKIE).to_bytes(4, "big")
            return f"{ipaddress.IPv4Address(raw)}:{port}"
        if attribute == _MAPPED_ADDRESS:
            plain = f"{ipaddress.IPv4Address(raw)}:{port}"
    return plain
