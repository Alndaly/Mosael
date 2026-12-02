"""远程通道里的帧(ADR 0115「通道里的帧」):`[类型 1 字节][流号 4 字节大端][载荷]`,一帧就是一条 Noise 明文。

一条通道上并发跑多条请求:设备给每条请求一个流号,请求头 / 请求体 / 请求结束依次发;主机按流号回响应头 /
响应体 / 响应结束。iOS 端(`MosaelCore/RemoteFrames.swift`)是同一份定义。
"""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from enum import IntEnum

from app.core.noise import MAX_PLAINTEXT

HEADER = struct.Struct(">BI")
#: 一帧载荷最多这么多:Noise 明文上限扣掉帧头。响应体按它切块。
MAX_PAYLOAD = MAX_PLAINTEXT - HEADER.size


class FrameType(IntEnum):
    REQUEST_HEAD = 1
    REQUEST_BODY = 2
    REQUEST_END = 3
    RESPONSE_HEAD = 4
    RESPONSE_BODY = 5
    RESPONSE_END = 6
    RESET = 7


class FrameError(ValueError):
    """帧的形状不对(太短、类型不认识、头不是 JSON):对面不是同一个协议,整条通道该断。"""


@dataclass(frozen=True)
class Frame:
    type: FrameType
    stream: int
    payload: bytes = b""

    def encode(self) -> bytes:
        return HEADER.pack(self.type, self.stream) + self.payload

    @classmethod
    def decode(cls, data: bytes) -> Frame:
        if len(data) < HEADER.size:
            raise FrameError("short frame")
        kind, stream = HEADER.unpack_from(data)
        try:
            frame_type = FrameType(kind)
        except ValueError as error:
            raise FrameError(f"unknown frame type {kind}") from error
        return cls(frame_type, stream, data[HEADER.size:])

    def json(self) -> dict:
        try:
            value = json.loads(self.payload)
        except ValueError as error:
            raise FrameError("frame payload is not JSON") from error
        if not isinstance(value, dict):
            raise FrameError("frame payload is not a JSON object")
        return value


def json_frame(frame_type: FrameType, stream: int, value: dict) -> Frame:
    return Frame(frame_type, stream, json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())
