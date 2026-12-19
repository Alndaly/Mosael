"""写进 ffmpeg 滤镜图里的路径怎么转义。"""

from __future__ import annotations

from pathlib import Path


def escape_filter_path(path: Path) -> str:
    # Inside filter_complex, colons separate options and backslashes escape.
    return str(path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
