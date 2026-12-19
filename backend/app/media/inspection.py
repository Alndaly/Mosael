"""Cheap, local media inspection: structured ffprobe facts and visual contact sheets.

This module owns ffmpeg/ffprobe details only. Who may inspect a file, and how an asset or
timeline resolves to one, lives in domain/analysis/feedback.
"""

from __future__ import annotations

import io
import json
import logging
import math
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from app.core.child_process import run_logged
from app.core.config import settings
from app.core.i18n import LocalizedError
from app.media.image_preview import browser_compatible_image
from app.media.loudness import measure_loudness
from app.media.picture_color import frame_filter
from app.media.probe import measure_duration, probe_media


class MediaInspectError(LocalizedError, RuntimeError):
    """Local media inspection failed; keys are `mediaFeedbackErr_*`."""


def inspect_media(path: Path, *, loudness: bool = False) -> dict[str, Any]:
    """Return compact, model-readable stream facts for a local media file."""
    try:
        proc = run_logged(
            [settings.ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            check=True, capture_output=True, text=True, timeout=30, what="媒体信息探测", level=logging.DEBUG,
        )
        raw = json.loads(proc.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise MediaInspectError("mediaFeedbackErr_probeFailed", name=path.name) from exc

    fmt = raw.get("format") or {}
    streams = raw.get("streams") or []
    canonical = probe_media(path, measure_missing_duration=False)
    duration = _number(fmt.get("duration"))
    if duration is None:
        duration = _number(canonical.get("duration"))
        if duration is None:
            duration = measure_duration(path)

    video_streams: list[dict[str, Any]] = []
    audio_streams: list[dict[str, Any]] = []
    for stream in streams:
        kind = stream.get("codec_type")
        if kind == "video":
            fps = _stream_fps(stream, canonical.get("fps"))
            video_streams.append(_compact({
                "index": stream.get("index"),
                "codec": stream.get("codec_name"),
                "profile": stream.get("profile"),
                "width": _integer(stream.get("width")),
                "height": _integer(stream.get("height")),
                "fps": fps,
                "pix_fmt": stream.get("pix_fmt"),
                "bit_rate": _integer(stream.get("bit_rate")),
                "duration_seconds": _rounded(stream.get("duration")),
            }))
        elif kind == "audio":
            audio_streams.append(_compact({
                "index": stream.get("index"),
                "codec": stream.get("codec_name"),
                "profile": stream.get("profile"),
                "sample_rate": _integer(stream.get("sample_rate")),
                "channels": _integer(stream.get("channels")),
                "channel_layout": stream.get("channel_layout"),
                "bit_rate": _integer(stream.get("bit_rate")),
                "duration_seconds": _rounded(stream.get("duration")),
            }))

    result: dict[str, Any] = _compact({
        "container": fmt.get("format_name"),
        "duration_seconds": _rounded(duration),
        "size_bytes": _integer(fmt.get("size")),
        "bit_rate": _integer(fmt.get("bit_rate")),
        "has_video": bool(video_streams),
        "has_audio": bool(audio_streams),
        "video_streams": video_streams,
        "audio_streams": audio_streams,
    })
    if loudness:
        result["loudness"] = _loudness(path) if audio_streams else None
    return result


def extract_preview_frames(source: Path, times: list[float], *, width: int) -> list[tuple[float, bytes]]:
    """Grab one JPEG per timestamp. Frames that fail are skipped; an empty result is an error."""
    if not times:
        return []
    with tempfile.TemporaryDirectory(prefix="mosael-preview-frames-") as tmp:
        root = Path(tmp)

        def one(job: tuple[int, float]) -> tuple[float, bytes] | None:
            index, at = job
            target = root / f"frame-{index:02d}.jpg"
            try:
                run_logged(
                    [settings.ffmpeg, "-y", "-v", "error", "-ss", f"{at:.3f}", "-i", str(source),
                     "-frames:v", "1", "-vf", frame_filter(source, target, f"scale={width}:-2"), "-q:v", "4", str(target)],
                    check=True, capture_output=True, timeout=60, what="预览抽帧",
                )
            except (OSError, subprocess.SubprocessError):
                return None
            if not target.is_file() or target.stat().st_size <= 0:
                return None
            return at, target.read_bytes()

        workers = min(4, len(times))
        if workers == 1:
            made = [one((0, times[0]))]
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                made = list(pool.map(one, enumerate(times)))
    return [item for item in made if item is not None]


def make_contact_sheet(frames: list[tuple[float, bytes]], *, width: int, grid: bool = False) -> bytes:
    """Compose labeled frames into one JPEG for the model to see in a single image."""
    if not frames:
        raise MediaInspectError("mediaFeedbackErr_noFrames", name="video")
    with Image.open(io.BytesIO(frames[0][1])) as first:
        aspect = first.width / max(first.height, 1)
    tile_height = max(90, min(720, round(width / max(aspect, 0.2))))
    columns = min(3, len(frames))
    rows = math.ceil(len(frames) / columns)
    sheet = Image.new("RGB", (columns * width, rows * tile_height), (24, 24, 24))
    draw = ImageDraw.Draw(sheet)
    font = _font(max(14, width // 24))
    grid_font = _font(max(11, width // 36))
    for index, (seconds, data) in enumerate(frames):
        x, y = (index % columns) * width, (index // columns) * tile_height
        with Image.open(io.BytesIO(data)) as opened:
            tile = opened.convert("RGB")
            tile.thumbnail((width, tile_height))
            sheet.paste(tile, (x + (width - tile.width) // 2, y + (tile_height - tile.height) // 2))
        if grid:
            _draw_grid(draw, x, y, width, tile_height, grid_font)
        label = timecode(seconds)
        box = draw.textbbox((0, 0), label, font=font)
        draw.rectangle((x, y, x + box[2] - box[0] + 12, y + box[3] - box[1] + 10), fill=(0, 0, 0))
        draw.text((x + 6 - box[0], y + 5 - box[1]), label, fill=(255, 220, 64), font=font)
        draw.rectangle((x, y, x + width - 1, y + tile_height - 1), outline=(64, 64, 64))
    out = io.BytesIO()
    sheet.save(out, format="JPEG", quality=85)
    return out.getvalue()


def _draw_grid(draw: ImageDraw.ImageDraw, x: int, y: int, width: int, height: int, font: ImageFont.ImageFont) -> None:
    """Draw normalized transform coordinates: x/y -1..1 (half-frame units, same as clip.transform)."""
    for index in range(5):
        value = -1 + index * 0.5
        gx = x + round(width * index / 4)
        gy = y + round(height * index / 4)
        draw.line((gx, y, gx, y + height), fill=(190, 224, 255), width=1)
        draw.line((x, gy, x + width, gy), fill=(190, 224, 255), width=1)
        label = f"{value:g}"
        box = draw.textbbox((0, 0), label, font=font)
        draw.rectangle((gx + 2, y + 2, gx + box[2] - box[0] + 8, y + box[3] - box[1] + 7), fill=(0, 0, 0))
        draw.text((gx + 5 - box[0], y + 4 - box[1]), label, fill=(190, 224, 255), font=font)
        draw.rectangle((x + 2, gy + 2, x + box[2] - box[0] + 8, gy + box[3] - box[1] + 7), fill=(0, 0, 0))
        draw.text((x + 5 - box[0], gy + 4 - box[1]), label, fill=(190, 224, 255), font=font)


def image_preview_bytes(path: Path) -> tuple[bytes, str]:
    """Read the asset's browser-compatible image representation (HEIC becomes JPEG)."""
    compatible = browser_compatible_image(path, path.parent)
    if compatible is None:
        raise MediaInspectError("mediaFeedbackErr_noFrames", name=path.name)
    target, mime = compatible
    return target.read_bytes(), mime


def timecode(seconds: float) -> str:
    tenths = int(round(max(0.0, seconds) * 10))
    whole, tenth = divmod(tenths, 10)
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}.{tenth}"
    return f"{minutes}:{secs:02d}.{tenth}"


def _stream_fps(stream: dict[str, Any], fallback: Any) -> float | None:
    for key in ("avg_frame_rate", "r_frame_rate"):
        raw = str(stream.get(key) or "")
        try:
            value = float(Fraction(raw)) if raw else 0.0
        except (ValueError, ZeroDivisionError):
            value = 0.0
        if 0 < value <= 240:
            return round(value, 3)
    if isinstance(fallback, (int, float)) and 0 < fallback <= 240:
        return round(float(fallback), 3)
    return None


def _loudness(path: Path) -> dict[str, Any] | None:
    measured = measure_loudness(path)
    if measured is None or measured.integrated is None:
        return None
    return _compact({
        "integrated_lufs": _rounded(measured.integrated),
        "range_lu": _rounded(measured.range_lu),
        "true_peak_dbtp": _rounded(measured.true_peak),
    })


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _rounded(value: Any) -> float | None:
    number = _number(value)
    return round(number, 3) if number is not None else None


def _integer(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _compact(values: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in values.items() if value not in (None, "")}


def _font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


__all__ = [
    "MediaInspectError", "extract_preview_frames", "image_preview_bytes", "inspect_media",
    "make_contact_sheet", "timecode",
]
