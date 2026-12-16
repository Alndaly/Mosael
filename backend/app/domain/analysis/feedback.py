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
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Asset, User
from app.domain import render
from app.domain.permissions import require_asset, require_sequence_access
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

MAX_PREVIEW_FRAMES = 12
DEFAULT_PREVIEW_FRAMES = 6
DEFAULT_PREVIEW_WIDTH = 480
MIN_PREVIEW_WIDTH = 160
MAX_PREVIEW_WIDTH = 960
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
    frames: list[tuple[float, bytes]] = []
    with tempfile.TemporaryDirectory(prefix="mosael-sequence-preview-") as tmp:
        root = Path(tmp)
        for index, at in enumerate(chosen):
            target = root / f"frame-{index:02d}.jpg"
            render.render_still(plan, resolve_key, target, at)
            if target.is_file() and target.stat().st_size > 0:
                frames.append((at, target.read_bytes()))
    if not frames:
        raise MediaInspectError("mediaFeedbackErr_noFrames", name=sequence.name)
    return _preview_result(
        sequence.id, sequence.name, "sequence", duration, frames, width=_clamped_width(width), grid=grid
    )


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


__all__ = ["probe_asset", "preview_frames"]
