"""带透明的视频交给浏览器时的样子:一张画面上下两半,**上半是颜色,下半是透明度**。

浏览器的解码器(WebCodecs)不给透明度,H.264 也存不下它。拆成两半就是一条普通视频,画的时候由调色那段着色器合回去
(前端 `grade/gradeShader` 的 `pictureAt`)。预览代理和导出的备料用的是同一种拆法。

颜色先乘过透明度:压缩会把边缘糊开,糊进来的是黑,除回去正好抵消;不乘的话,透明处残留的颜色会在边上露出一圈。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from app.core.child_process import run_logged
from app.core.config import settings
from app.media.picture_color import FILM, SCALER_FLAGS

#: 这些像素格式带着透明度(ffprobe 的叫法,开头几个字母)。
_WITH_ALPHA = ("yuva", "gbrap", "rgba", "bgra", "argb", "abgr", "ya8", "ya16")
#: VP8 / VP9 的透明度存在旁边另一条码流里,ffmpeg 自带的解码器不理它,要点名用 libvpx。
_VPX_DECODERS = {"vp8": "libvpx", "vp9": "libvpx-vp9"}


def is_transparent(stream: dict[str, Any]) -> bool:
    """ffprobe 报出来的这条画面流带不带透明度。"""
    tags = {key.lower(): value for key, value in (stream.get("tags") or {}).items()}
    return str(stream.get("pix_fmt") or "").startswith(_WITH_ALPHA) or str(tags.get("alpha_mode")) == "1"


def transparent_stream(file: Path) -> dict[str, Any] | None:
    """这个视频的画面流,如果它带透明度;不带、读不了都是 None。"""
    told = run_logged(
        [settings.ffprobe, "-v", "error", "-select_streams", "V:0", "-show_entries", "stream=codec_name,pix_fmt:stream_tags=alpha_mode",
         "-of", "json", str(file)],
        what="看素材带不带透明度", level=logging.DEBUG, capture_output=True, text=True, check=False, timeout=60,
    )
    streams = json.loads(told.stdout).get("streams") if told.returncode == 0 else None
    return streams[0] if streams and is_transparent(streams[0]) else None


def decoder_args(stream: dict[str, Any]) -> list[str]:
    """写在 `-i` 前面:用读得出透明度的解码器。"""
    decoder = _VPX_DECODERS.get(str(stream.get("codec_name")))
    return ["-c:v", decoder] if decoder else []


def stacked_filter(*steps: str) -> str:
    """整条 -vf:先做 `steps`,再拆成上下两半。"""
    rgb = f"scale=flags={SCALER_FLAGS},format=gbrap,premultiply=inplace=1"
    return (
        f"{','.join([*steps, rgb])},split[color][matte];"
        f"[color]{FILM}[upper];[matte]alphaextract,{FILM}[lower];[upper][lower]vstack"
    )
