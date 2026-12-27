"""Dependency-free line protocol shared by the TTS worker and its host.

This file runs under both the application interpreter and the engine's isolated
interpreter.  It must therefore stay standard-library-only and must not import
``app.*``.

帧格式住在 ``line_protocol``。这里声明 TTS 的进程协议，包括引擎标识与环境变量前缀。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

if __package__:
    from .line_protocol import LineProtocol, text_field
else:
    # Executed directly by the engine's isolated interpreter; its sys.path only
    # contains this directory, not the application package.
    from line_protocol import LineProtocol, text_field

_WHAT = "TTS worker"


@dataclass(frozen=True)
class QwenRuntime:
    """宿主与独立解释器共享的分发信息。文件清单、版本和校验只在宿主维护。"""

    engine_id: str
    env_prefix: str
    label: str
    clones_voices: bool


# 原有 qwen-clone 的语义固定为 0.6B，回放旧任务时不能因安装了另一规格而换声。
QWEN_BASE_06B = QwenRuntime("qwen-clone", "MOSAEL_QWEN_CLONE", "Qwen3-TTS Base 0.6B", clones_voices=True)
QWEN_BASE_17B = QwenRuntime("qwen-clone-1.7b", "MOSAEL_QWEN_CLONE_17B", "Qwen3-TTS Base 1.7B", clones_voices=True)
QWEN_CUSTOM = QwenRuntime("qwen-tts", "MOSAEL_QWEN", "Qwen3-TTS CustomVoice", clones_voices=False)
QWEN_RUNTIMES = {runtime.engine_id: runtime for runtime in (QWEN_BASE_06B, QWEN_BASE_17B, QWEN_CUSTOM)}


def _validate_done(event: dict[str, Any]) -> None:
    text_field(event, "engine", what=_WHAT)
    text_field(event, "output", what=_WHAT, allow_empty=True)


_PROTOCOL = LineProtocol(prefix="@@MOSAEL-TTS ", what=_WHAT, validate_done=_validate_done)

EVENT_PREFIX = _PROTOCOL.prefix
EVENT_KINDS = _PROTOCOL.kinds
validate_event = _PROTOCOL.validate
encode_event_line = _PROTOCOL.encode
decode_event_line = _PROTOCOL.decode

__all__ = [
    "EVENT_KINDS",
    "EVENT_PREFIX",
    "QWEN_BASE_06B",
    "QWEN_BASE_17B",
    "QWEN_CUSTOM",
    "QWEN_RUNTIMES",
    "QwenRuntime",
    "decode_event_line",
    "encode_event_line",
    "validate_event",
]
