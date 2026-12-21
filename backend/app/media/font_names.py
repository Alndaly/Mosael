"""一个字体文件叫什么。界面上列它,预览和导出的网页用它登记 `@font-face`。"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

#: name 表里依次找:一家字体各种粗细共用的族名、单个文件的族名、全名。
_NAME_IDS = (16, 1, 4)


def display_family(path: Path) -> str | None:
    """字族名;读不了回 None。"""
    try:
        from fontTools.ttLib import TTFont

        # Open the file here rather than handing TTFont a path: a mid-constructor failure on a
        # bogus upload otherwise leaves TTFont's own handle to the GC, and on Windows the still
        # open file blocks deletion. The with-block closes it either way.
        with open(path, "rb") as fh, TTFont(fh, fontNumber=0, lazy=True) as font:
            for name_id in _NAME_IDS:
                for record in font["name"].names:
                    value = record.toUnicode().strip() if record.nameID == name_id else ""
                    if value:
                        return value
    except Exception as exc:  # noqa: BLE001 — 坏字体在 fontTools 里什么错都可能抛
        logger.warning("Could not read family name from %s: %s", path, exc)
    return None
