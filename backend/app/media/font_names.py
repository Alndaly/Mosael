"""一个字体文件叫什么 —— 同一个文件有两个族名,两处各认各的。

- **显示用的族名**(name 表 16 号,没有就用 1 号):一家字体的各种粗细共用一个名字。界面上列它,预览和导出的网页用它登记
  `@font-face`(那里名字是我们自己起的,叫什么都行);
- **libass 认的族名**(1 号):每种粗细各有一个,如 "Smiley Sans Oblique"。把 16 号的 "Smiley Sans" 给它,它找不到,不报错,
  悄悄换成系统字体。
"""

from __future__ import annotations

import functools
import logging
from pathlib import Path

logger = logging.getLogger(__name__)


def display_family(path: Path) -> str | None:
    return _first_name(path, (16, 1, 4))


@functools.lru_cache(maxsize=256)
def libass_family(path: Path) -> str | None:
    return _first_name(path, (1, 4))


def _first_name(path: Path, name_ids: tuple[int, ...]) -> str | None:
    """name 表里按先后找到的第一个不空的名字;读不了回 None。"""
    try:
        from fontTools.ttLib import TTFont

        # Open the file here rather than handing TTFont a path: a mid-constructor failure on a
        # bogus upload otherwise leaves TTFont's own handle to the GC, and on Windows the still
        # open file blocks deletion. The with-block closes it either way.
        with open(path, "rb") as fh, TTFont(fh, fontNumber=0, lazy=True) as font:
            for name_id in name_ids:
                for record in font["name"].names:
                    value = record.toUnicode().strip() if record.nameID == name_id else ""
                    if value:
                        return value
    except Exception as exc:  # noqa: BLE001 — 坏字体在 fontTools 里什么错都可能抛
        logger.warning("Could not read family name from %s: %s", path, exc)
    return None
