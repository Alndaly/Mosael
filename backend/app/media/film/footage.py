"""把时间线上用到的素材摆成导出页解得开的样子。

页面按样本表直接取帧(WebCodecs),只认「样本表在最前面的 mp4」。多数素材换个封装就行,不重新编码;浏览器解不开的
(ProRes、10 位、带旋转标记的手机竖拍……)才转一遍。两种都**只做用到的那一截**:一小时的原片里用了十秒,就只搬十秒。
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.child_process import run_logged
from app.core.config import settings
from app.media.film.work import FilmWork, RenderExecutionError
from app.media.image_preview import browser_compatible_image
from app.media.picture_color import FILM, SCALER_FLAGS, UNMARKED
from app.media.render_plan import PictureSource, clip_timing
from app.media.transparency import decoder_args, is_transparent, stacked_filter

#: 浏览器可能直接解得开的画面编码 → 问它时用的编码串(8 位 4:2:0)。真解不解得开每台机器不一样,见 page.decodable_codecs。
BROWSER_CODECS = {
    "h264": "avc1.640033", "hevc": "hvc1.1.6.L153.B0", "vp9": "vp09.00.51.08", "av1": "av01.0.13M.08",
}
_PLAIN_PIXELS = {"yuv420p", "yuvj420p"}
#: 4:2:0 的画面宽高都得是偶数;像素不是方的(老式 DV、变形宽银幕)顺手摊平,浏览器那头只认方像素。
_EVEN_SIZE = f"scale='ceil(iw*sar/2)*2':'ceil(ih/2)*2':flags={SCALER_FLAGS},setsar=1"

#: 两段之间隔着这么多秒以内就一起搬:再分开,多出来的是一次重复的快进。
_JOIN_GAP = 20.0
#: 每一截前后多留一点(秒):取帧按「不晚于这一刻的最后一帧」,边上差一帧不能缺。
_MARGIN = 0.5


@dataclass(frozen=True)
class Footage:
    """一个片段的画面:文件,和文件开头是素材的第几秒。"""

    file: Path
    starts_at: float = 0.0
    #: 上半张是颜色、下半张是透明度(见 media/transparency)。
    matted: bool = False


@dataclass(frozen=True)
class _Span:
    """素材里要用到的一截(素材时间),和用它的那几个片段。"""

    start: float
    end: float
    clips: tuple[str, ...]


def prepare_footage(
    picture: PictureSource, resolve: Callable[[str], Path], work: FilmWork, codecs: Collection[str],
    *, times: list[float] | None = None,
) -> dict[str, Footage]:
    """片段 id → 它的画面。`codecs` 是这个浏览器解得开的编码;给了 `times` 就只准备那几个时刻用得上的。"""
    used: dict[str, list[dict[str, Any]]] = {}
    for clip in picture.clips():
        used.setdefault(clip["asset_id"], []).append(clip)
    ready: dict[str, Footage] = {}
    for asset_id, clips in used.items():
        asset = picture.assets[asset_id]
        file = resolve(asset.file_key)
        if asset.kind == "image":
            still = Footage(_readable_image(file))
            ready.update({clip["id"]: still for clip in clips})
            continue
        spans = list(_spans(clips, times))
        if not spans:
            continue
        stream = _picture_stream(file)
        for span in spans:
            footage = _cut(file, stream, span, work, codecs, work.workdir / f"footage-{len(ready)}.mp4")
            ready.update({clip: footage for clip in span.clips})
    return ready


def _spans(clips: Iterable[dict[str, Any]], times: list[float] | None) -> Iterable[_Span]:
    needed = sorted((one for clip in clips if (one := _needed(clip, times))), key=lambda span: span.start)
    joined: list[_Span] = []
    for span in needed:
        if joined and span.start - joined[-1].end <= _JOIN_GAP:
            last = joined.pop()
            span = _Span(last.start, max(last.end, span.end), (*last.clips, *span.clips))
        joined.append(span)
    return joined


def _needed(clip: dict[str, Any], times: list[float] | None) -> _Span | None:
    """这个片段要用到素材的哪一截;`times` 里没有一刻落在它身上就是 None。"""
    start, end = float(clip["src_in"]), float(clip["src_out"])
    if times is not None:
        speed, duration = clip_timing(clip)
        begins = float(clip["timeline_start"])
        shown = [start + (at - begins) * speed for at in times if begins - _MARGIN <= at <= begins + duration + _MARGIN]
        if not shown:
            return None
        start, end = max(start, min(shown)), min(end, max(shown))
    return _Span(max(0.0, start - _MARGIN), max(start, end) + _MARGIN, (clip["id"],))


def _cut(file: Path, stream: dict[str, Any], span: _Span, work: FilmWork, codecs: Collection[str], target: Path) -> Footage:
    """搬出一截:能直接解的原样搬(从关键帧开始),不能的转成浏览器认的。"""
    whole = ["-an", "-sn", "-dn", "-movflags", "+faststart", str(target)]
    if _plays_as_is(stream, codecs):
        start = _keyframe_before(file, span.start)
        kept = ["-c:v", "copy", *_spelled_out_color(stream)]
        #: 关键帧的时刻是量出来的,写成小数会舍一点点:多给半毫秒,别让它又退回前一个关键帧。
        work.run(_reading(file, start + 0.0005, span.end) + kept + whole)
        return Footage(target, start)
    steps = [_EVEN_SIZE] if stream.get("color_space", "unknown") != "unknown" else [UNMARKED, _EVEN_SIZE]
    matted = is_transparent(stream)
    work.run([
        *_reading(file, span.start, span.end, decoder_args(stream) if matted else []),
        "-vf", stacked_filter(*steps) if matted else ",".join([*steps, FILM]), "-fps_mode", "passthrough",
        *_intermediate(codecs), *whole,
    ])
    return Footage(target, span.start, matted)


def _reading(file: Path, start: float, end: float, decoder: Sequence[str] = ()) -> list[str]:
    return [
        settings.ffmpeg, "-y", "-v", "error", *(["-ss", f"{start:.6f}"] if start > 0.001 else []), "-t", f"{end - start:.6f}",
        *decoder, "-i", str(file), "-map", "0:V:0",
    ]


def _intermediate(codecs: Collection[str]) -> list[str]:
    """转出来的中间产物,之后还要再编一次:画质给足。浏览器不带 H.264 的机器(某些 Linux)上用 VP9。"""
    if "h264" in codecs:
        return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "12"]
    return ["-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-row-mt", "1", "-crf", "12", "-b:v", "0"]


def _plays_as_is(stream: dict[str, Any], codecs: Collection[str]) -> bool:
    turned = any(side.get("rotation") for side in stream.get("side_data_list", []))
    square = stream.get("sample_aspect_ratio", "1:1") in {"1:1", "0:1", "N/A"}
    return (
        stream.get("codec_name") in codecs and stream.get("pix_fmt") in _PLAIN_PIXELS
        and square and not turned and not is_transparent(stream)
    )


def _spelled_out_color(stream: dict[str, Any]) -> list[str]:
    """把画面流的颜色标记补齐。缺一项,浏览器就整套不认、自己去猜 —— 标着 BT.601 的片子按 BT.709 解,红色偏橙。

    没写系数的按 BT.709(和 picture_color.UNMARKED 同一条规则);写了的原样留着。"""
    told = {name: stream.get(name, "unknown") != "unknown" for name in ("color_primaries", "color_transfer", "color_space")}
    if all(told.values()):
        return []
    codec = stream["codec_name"]
    if codec == "vp9":
        return [] if told["color_space"] else ["-bsf:v", "vp9_metadata=color_space=bt709"]
    primaries = "color_primaries" if codec == "av1" else "colour_primaries"
    options = {"color_primaries": primaries, "color_transfer": "transfer_characteristics", "color_space": "matrix_coefficients"}
    missing = ":".join(f"{options[name]}=1" for name, known in told.items() if not known)
    return ["-bsf:v", f"{codec}_metadata={missing}"]


def _picture_stream(file: Path) -> dict[str, Any]:
    streams = _probe(file, "-select_streams", "V:0", "-show_streams")["streams"]
    if not streams:
        raise RenderExecutionError("renderErr_unreadableSource", name=file.name)
    return streams[0]


def _keyframe_before(file: Path, at: float) -> float:
    """不晚于 `at` 的最后一个关键帧在第几秒(从素材开头算)。"""
    if at <= 0.001:
        return 0.0
    found = _probe(
        file, "-select_streams", "V:0", "-show_entries", "format=start_time:packet=pts_time", "-read_intervals", f"{at:.6f}%+#1",
    )
    begins = float(found["format"].get("start_time") or 0.0)
    packets = found.get("packets") or [{}]
    return max(0.0, float(packets[0].get("pts_time") or begins) - begins)


def _probe(file: Path, *asking: str) -> dict[str, Any]:
    told = run_logged(
        [settings.ffprobe, "-v", "error", *asking, "-of", "json", str(file)],
        what="读素材信息", level=logging.DEBUG, capture_output=True, text=True, check=False,
    )
    if told.returncode != 0:
        raise RenderExecutionError("renderErr_unreadableSource", name=file.name, stderr_tail=told.stderr)
    return json.loads(told.stdout)


def _readable_image(file: Path) -> Path:
    found = browser_compatible_image(file, file.parent) if file.is_file() else None
    if found is None:
        raise RenderExecutionError("renderErr_unreadableSource", name=file.name)
    return found[0]
