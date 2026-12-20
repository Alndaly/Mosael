"""Cheap visual/technical feedback for media assets and timelines.

Unlike analyze_asset, these calls spend no model budget and open no confirmation card: they
return local technical facts or a small contact sheet produced by ffmpeg. They live in the
analysis domain because they are read-only observations of a user's media, sharing the same
gate as listening to audio.
"""

from __future__ import annotations

import base64
import math
import tempfile
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat
from sqlalchemy.orm import Session

from app.db.models import Asset, User
from app.domain import render
from app.domain.permissions import require_asset, require_sequence_access
from app.media.beat_sync import beat_sync
from app.media.export_checks import check_export
from app.media.frame_layout import (
    NEEDS_PICTURE,
    SMALLEST_FACE,
    Box,
    PictureSizes,
    TextSizes,
    checkpoints,
    describe,
    describe_box,
    elements_at,
    find_issues,
    issues_between,
    measure_pictures,
    measure_texts,
    unseen_titles,
)
from app.media.inspection import (
    MediaInspectError,
    extract_preview_frames,
    image_preview_bytes,
    inspect_media,
    make_contact_sheet,
    timecode,
)
from app.media.paths import resolve_key
from app.media.probe import probe_media, probe_picture_seconds
from app.media.render_plan import RenderPlan
from app.media.subjects import face_boxes

MAX_PREVIEW_FRAMES = 12
DEFAULT_PREVIEW_FRAMES = 6
DEFAULT_PREVIEW_WIDTH = 480
MIN_PREVIEW_WIDTH = 160
MAX_PREVIEW_WIDTH = 960
#: 看时间线时同时渲几帧。
PARALLEL_STILLS = 4
VISUAL_KINDS = frozenset({"image", "video", "sequence"})


def probe_asset(db: Session, user: User, asset_id: str, *, loudness: bool = False) -> dict[str, Any]:
    asset = require_asset(db, user, asset_id)
    if asset.kind not in ("image", "audio", "video"):
        raise MediaInspectError("mediaFeedbackErr_notMedia", name=asset.name)
    source = _asset_source(asset)
    facts = inspect_media(source, loudness=loudness)
    return {"asset_id": asset.id, "name": asset.name, "kind": asset.kind, **facts}


def preview_frames(
    db: Session,
    user: User,
    *,
    asset_id: str = "",
    sequence_id: str = "",
    times: list[float] | None = None,
    count: int = DEFAULT_PREVIEW_FRAMES,
    width: int = DEFAULT_PREVIEW_WIDTH,
    grid: bool = False,
) -> dict[str, Any]:
    if bool(asset_id) == bool(sequence_id):
        raise ValueError("Pass exactly one of asset_id or sequence_id")
    if asset_id:
        return _preview_asset(db, user, asset_id, times=times, count=count, width=width, grid=grid)
    return _preview_sequence(db, user, sequence_id, times=times, count=count, width=width, grid=grid)


def _preview_asset(
    db: Session, user: User, asset_id: str, *, times: list[float] | None, count: int, width: int, grid: bool
) -> dict[str, Any]:
    asset = require_asset(db, user, asset_id)
    if asset.kind not in ("image", "video"):
        raise MediaInspectError("mediaFeedbackErr_notVisual", name=asset.name)
    source = _asset_source(asset)
    if asset.kind == "image":
        data, mime = image_preview_bytes(source)
        if grid:
            data = make_contact_sheet([(0.0, data)], width=_clamped_width(width), grid=True)
            mime = "image/jpeg"
        return {
            "asset_id": asset.id,
            "name": asset.name,
            "kind": "image",
            "times": [],
            "count": 1,
            "images": [{
                "view": asset.name + (" · grid" if grid else ""),
                "mime_type": mime,
                "data": base64.b64encode(data).decode(),
            }],
        }

    duration = probe_picture_seconds(source)
    if duration is None:
        duration = _number(probe_media(source).get("duration"))
    if duration is None:
        duration = _number((asset.media_info or {}).get("duration"))
    if not duration or duration <= 0:
        raise MediaInspectError("mediaFeedbackErr_noFrames", name=asset.name)
    chosen = _preview_times(duration, times, count, width)
    frames = extract_preview_frames(source, chosen, width=_clamped_width(width))
    if not frames:
        raise MediaInspectError("mediaFeedbackErr_noFrames", name=asset.name)
    return _preview_result(
        asset.id, asset.name, "video", duration, frames, width=_clamped_width(width), grid=grid
    )


def _preview_sequence(
    db: Session, user: User, sequence_id: str, *, times: list[float] | None, count: int, width: int, grid: bool
) -> dict[str, Any]:
    sequence = require_sequence_access(db, user, sequence_id)
    plan = render.build_plan_for_sequence(db, sequence_id, {"ai_label": False})
    duration = float(plan.timeline_duration or 0)
    if duration <= 0:
        raise MediaInspectError("mediaFeedbackErr_noFrames", name=sequence.name)
    chosen = _preview_times(duration, times, count, width)
    if not plan.output.audio_only:
        render.ensure_text_can_burn(plan)
    frames = _stills(plan, chosen)
    pictures, text_size = measure_pictures(plan, resolve_key), measure_texts(plan, [*chosen, *checkpoints(plan)])
    layout = [_frame_layout(plan, at, still, pictures, text_size) for at, still in frames]
    told = [issue for one in layout for issue in one["issues"]]
    elsewhere = issues_between(plan, pictures, text_size, told)
    #: 看不看得清要有画面才知道:抽查的帧里没露过面的标题,各补看一眼。
    for at, still in _stills(plan, unseen_titles(plan, chosen)):
        issues = _frame_layout(plan, at, still, pictures, text_size)["issues"]
        elsewhere += [{**issue, "from": round(at, 2), "to": round(at, 2)} for issue in issues if issue["kind"] in NEEDS_PICTURE]
    return {
        **_preview_result(
            sequence.id, sequence.name, "sequence", duration, frames, width=_clamped_width(width), grid=grid
        ),
        "layout": layout,
        "layout_elsewhere": elsewhere,
        "beats": beat_sync(plan, resolve_key),
    }


def _stills(plan: RenderPlan, times: list[float]) -> list[tuple[float, bytes]]:
    """这几个时刻的成片画面,几帧同时渲(一帧各起一个 ffmpeg 和排字的页,大半时间在等)。"""
    with (
        tempfile.TemporaryDirectory(prefix="mosael-sequence-preview-") as tmp,
        ThreadPoolExecutor(max_workers=PARALLEL_STILLS) as pool,
    ):
        targets = [Path(tmp) / f"frame-{index:02d}.jpg" for index in range(len(times))]
        rendered = pool.map(lambda target, at: render.render_still(plan, resolve_key, target, at), targets, times)
        return [(at, still.read_bytes()) for at, still in zip(times, rendered, strict=True)]


def _frame_layout(plan: RenderPlan, at: float, still: bytes, pictures: PictureSizes, text_size: TextSizes) -> dict[str, Any]:
    """这一帧上每一块实际在哪儿、脸在哪儿、哪里不对劲(见 media/frame_layout)。"""
    frame = (plan.output.width, plan.output.height)
    elements = elements_at(plan, at, pictures, text_size)
    with Image.open(BytesIO(still)) as image:
        picture = image.convert("RGB").resize(frame)
    faces = [Box(x, y, x + w, y + h) for x, y, w, h in face_boxes(still) if h >= SMALLEST_FACE * frame[1]]
    return {
        "time": round(at, 3),
        "elements": [describe(one, frame) for one in elements],
        "faces": [describe_box(one, frame) for one in faces],
        "issues": find_issues(elements, faces, picture),
    }


def _preview_result(
    object_id: str, name: str, kind: str, duration: float,
    frames: list[tuple[float, bytes]], *, width: int, grid: bool,
) -> dict[str, Any]:
    sheet = make_contact_sheet(frames, width=width, grid=grid)
    shown_times = [round(seconds, 3) for seconds, _data in frames]
    span = f"{timecode(frames[0][0])}–{timecode(frames[-1][0])}"
    return {
        "asset_id": object_id if kind != "sequence" else "",
        "sequence_id": object_id if kind == "sequence" else "",
        "name": name,
        "kind": kind,
        "duration_seconds": round(duration, 3),
        "times": shown_times,
        "count": len(frames),
        "images": [{
            "view": f"{name} · {span}",
            "mime_type": "image/jpeg",
            "data": base64.b64encode(sheet).decode(),
        }],
    }


def review_asset(
    db: Session, user: User, asset_id: str, *, count: int = DEFAULT_PREVIEW_FRAMES, width: int = DEFAULT_PREVIEW_WIDTH
) -> dict[str, Any]:
    """Technical self-check plus a visual contact sheet for an exported asset (local, no AI cost)."""
    asset = require_asset(db, user, asset_id)
    source = _asset_source(asset)
    check = check_export(source, audio_only=asset.kind == "audio")
    technical = check.as_result()
    findings: list[dict[str, Any]] = []
    if not technical["decode_ok"]:
        findings.append({"kind": "decode_failed", "severity": "error", "message": technical.get("error") or "解码失败"})
    for span in technical.get("black_spans") or []:
        findings.append({
            "kind": "black_span", "severity": "warning",
            "start": span["start"], "end": span["end"],
            "message": f"黑场 {timecode(span['start'])}–{timecode(span['end'])}",
        })
    loudness = technical.get("loudness")
    if loudness and isinstance(loudness.get("integrated_lufs"), (int, float)):
        integrated = float(loudness["integrated_lufs"])
        if integrated < -24:
            findings.append({"kind": "too_quiet", "severity": "warning", "message": f"整体响度偏低({integrated:.1f} LUFS)"})
        if integrated > -10:
            findings.append({"kind": "too_loud", "severity": "warning", "message": f"整体响度偏高({integrated:.1f} LUFS)"})
    visual: dict[str, Any] = {}
    result: dict[str, Any] = {
        "asset_id": asset.id,
        "name": asset.name,
        "kind": asset.kind,
        "technical": technical,
        "findings": findings,
        "images": [],
    }
    if asset.kind in ("video", "image") and source.is_file():
        preview = _preview_asset(db, user, asset_id, times=None, count=count, width=width, grid=True)
        result["images"] = preview["images"]
        result["times"] = preview["times"]
        raw = base64.b64decode(preview["images"][0]["data"])
        with Image.open(BytesIO(raw)).convert("L") as gray:
            stat = ImageStat.Stat(gray)
            visual = {"mean_luma": round(stat.mean[0], 1), "luma_std": round(stat.stddev[0], 1)}
        result["visual"] = visual
        if visual["mean_luma"] < 18:
            findings.append({"kind": "too_dark", "severity": "warning", "message": f"画面整体偏暗(平均亮度 {visual['mean_luma']})"})
        elif visual["mean_luma"] > 238:
            findings.append({"kind": "too_bright", "severity": "warning", "message": f"画面整体偏亮(平均亮度 {visual['mean_luma']})"})
        if visual["luma_std"] < 6:
            findings.append({"kind": "low_contrast", "severity": "info", "message": "画面细节/对比度很低,接近纯色"})
    result["summary"] = _review_summary(technical, findings)
    return result


def _review_summary(technical: dict[str, Any], findings: list[dict[str, Any]]) -> str:
    if findings:
        return "；".join(str(item.get("message") or item.get("kind")) for item in findings[:6])
    return str(technical.get("summary") or ("检查通过" if technical.get("decode_ok") else "检查失败"))


def _preview_times(duration: float, times: list[float] | None, count: int, width: int) -> list[float]:
    _clamped_width(width)
    if times is not None:
        if not 1 <= len(times) <= MAX_PREVIEW_FRAMES:
            raise MediaInspectError("mediaFeedbackErr_badTimes", max=MAX_PREVIEW_FRAMES)
        chosen: list[float] = []
        for raw in times:
            try:
                at = float(raw)
            except (TypeError, ValueError):
                raise MediaInspectError("mediaFeedbackErr_badTimes", max=MAX_PREVIEW_FRAMES) from None
            if not math.isfinite(at) or at < 0 or at > duration + 0.01:
                raise MediaInspectError("mediaFeedbackErr_badTimes", max=MAX_PREVIEW_FRAMES)
            # Keep the last requested point just inside the decodable picture.
            chosen.append(min(max(0.0, at), max(0.0, duration - 0.05)))
        return chosen
    if not 1 <= count <= MAX_PREVIEW_FRAMES:
        raise MediaInspectError("mediaFeedbackErr_badCount", max=MAX_PREVIEW_FRAMES)
    return [duration * (index + 0.5) / count for index in range(count)]


def _clamped_width(width: int) -> int:
    try:
        requested = int(width)
    except (TypeError, ValueError):
        requested = DEFAULT_PREVIEW_WIDTH
    return max(MIN_PREVIEW_WIDTH, min(MAX_PREVIEW_WIDTH, requested))


def _asset_source(asset: Asset) -> Path:
    if not asset.file_key:
        raise MediaInspectError("mediaFeedbackErr_missingFile", name=asset.name)
    source = resolve_key(asset.file_key)
    if not source.is_file():
        raise MediaInspectError("mediaFeedbackErr_missingFile", name=asset.name)
    return source


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


__all__ = ["probe_asset", "preview_frames", "review_asset"]
