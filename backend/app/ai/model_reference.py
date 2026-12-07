"""模型参考表：端点不报、用户没设时，按型号名查「这个模型能不能看图」。

表在同目录的 `model_reference.json`,由 `scripts/sync-model-reference.mjs` 从 pi 自带的模型目录生成:
同一个型号 id 在各家供应商目录里**说法一致**才收，有分歧的不收(宁可不说，也不说错)。

**为什么需要**:OpenAI 兼容端点(CommandCode、各家中转)的 `GET /models` 只报 id 和窗口。用户没在模型设置里
打开「看图」时，运行时只能按保守值当成纯文本 —— 收图的模型的截图全被换成一句占位(ADR 0123)。

优先级(见 `domain/providers/models.runtime_limits`):用户在模型行上显式设的 > 这张参考表 > 保守默认(不看图)。
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

REFERENCE_PATH = Path(__file__).resolve().with_name("model_reference.json")


@cache
def _reference() -> dict[str, dict]:
    return json.loads(REFERENCE_PATH.read_text(encoding="utf-8"))["models"]


def reference_vision(model_id: str) -> bool | None:
    """参考表里这个型号收不收图;表里没有(或各家说法不一)是 None。"""

    entry = _reference().get((model_id or "").strip())
    return entry["vision"] if entry is not None else None
