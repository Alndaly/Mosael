"""分组动画原语:把一组片段当作一个整体做缩放 / 位移 / 旋转 / 透明度动画。

组变换围绕 ``pivot``(省略时取组内片段的平均中心)作用,并按每个片段自己的时间线位置
把组时间映射到片段进度后烘焙进片段自己的 ``transform`` 关键帧。写入结果永远是可检查、
可撤销的普通片段变换,不引入新的持久化字段。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Sequence
from app.domain.sequences._timeline import _record_operation, _require_clip, _require_sequence, timeline_span
from app.domain.sequences.clip_properties import clean_transform
from app.media.clip_limits import TRANSFORM_BOUNDS, TRANSFORM_DEFAULTS
from app.domain.sequences.errors import SequenceDomainError

_PROPS = ("scale", "x", "y", "rotation", "opacity")
_IDENTITY = {"scale": 1.0, "x": 0.0, "y": 0.0, "rotation": 0.0, "opacity": 1.0}


@dataclass(frozen=True)
class AnimateGroup:
    clip_ids: tuple[str, ...]
    transform: dict[str, Any]
    pivot: tuple[float, float] | None = None
    actor_id: str | None = None


def _tracks(transform: dict[str, Any]) -> dict[str, list[tuple[float, float]]]:
    tracks: dict[str, list[tuple[float, float]]] = {prop: [] for prop in _PROPS}
    for key in transform.get("keyframes") or []:
        if not isinstance(key, dict) or not isinstance(key.get("t"), (int, float)):
            continue
        for prop in _PROPS:
            if isinstance(key.get(prop), (int, float)):
                tracks[prop].append((float(key["t"]), float(key[prop])))
    for points in tracks.values():
        points.sort()
    return tracks


def _sample_track(points: list[tuple[float, float]], at: float, default: float) -> float:
    if not points:
        return default
    if at <= points[0][0]:
        return points[0][1]
    if at >= points[-1][0]:
        return points[-1][1]
    for (t0, v0), (t1, v1) in zip(points, points[1:]):
        if t0 <= at <= t1:
            span = t1 - t0
            return v0 + (v1 - v0) * ((at - t0) / span if span > 1e-9 else 0.0)
    return default


def _sample(transform: dict[str, Any], at: float) -> dict[str, float]:
    tracks = _tracks(transform)
    out: dict[str, float] = {}
    for prop in _PROPS:
        base = float(transform.get(prop, TRANSFORM_DEFAULTS[prop]))
        out[prop] = _sample_track(tracks[prop], max(0.0, min(1.0, at)), base)
    return out


def _clamp(prop: str, value: float) -> float:
    lo, hi = TRANSFORM_BOUNDS[prop]
    return max(lo, min(hi, value))


def _combine(clip_tf: dict[str, Any], group_tf: dict[str, Any], pivot: tuple[float, float],
             progress: float, group_progress: float) -> dict[str, float]:
    own = _sample(clip_tf, progress)
    group = _sample(group_tf, group_progress)
    px, py = pivot
    g_scale = group["scale"]
    return {
        "scale": _clamp("scale", own["scale"] * g_scale),
        "x": _clamp("x", px + (own["x"] - px) * g_scale + group["x"]),
        "y": _clamp("y", py + (own["y"] - py) * g_scale + group["y"]),
        "rotation": _clamp("rotation", own["rotation"] + group["rotation"]),
        "opacity": _clamp("opacity", own["opacity"] * group["opacity"]),
    }


#: 合出来的点里,去掉之后直线仍然落在原曲线上(误差不超过这么多)的就不留。半帧单位 0.0001 ≈ 1080p 上十分之一个像素:
#: 一组里每个片段各留各的点,容许的误差大了,推拉时它们就会彼此错开。
_THIN_TOLERANCE = 1e-4


def _thin(samples: list[tuple[float, dict[str, float]]]) -> list[tuple[float, dict[str, float]]]:
    """去掉多余的点(Ramer–Douglas–Peucker,各属性一起看):镜头停着不动的几秒、匀速的一段,两个端点就够了。"""
    if len(samples) <= 2:
        return samples
    (t0, first), (t1, last) = samples[0], samples[-1]
    worst, at = 0.0, 0
    for index, (t, point) in enumerate(samples[1:-1], start=1):
        f = (t - t0) / (t1 - t0) if t1 - t0 > 1e-9 else 0.0
        off = max(abs(point[prop] - (first[prop] + (last[prop] - first[prop]) * f)) for prop in _PROPS)
        if off > worst:
            worst, at = off, index
    if worst <= _THIN_TOLERANCE:
        return [samples[0], samples[-1]]
    return [*_thin(samples[:at + 1])[:-1], *_thin(samples[at:])]


def _combined_transform(clip_tf: dict[str, Any], group_tf: dict[str, Any], pivot: tuple[float, float],
                        offset: float, duration: float, span: float) -> dict[str, Any]:
    own_keys = [float(key["t"]) for key in clip_tf.get("keyframes") or []
                if isinstance(key, dict) and isinstance(key.get("t"), (int, float))]
    group_keys = [float(key["t"]) for key in group_tf.get("keyframes") or []
                  if isinstance(key, dict) and isinstance(key.get("t"), (int, float))]
    mapped_group = [(tau * span - offset) / duration for tau in group_keys]
    has_motion = bool(own_keys or group_keys)
    if not has_motion:
        return clean_transform(_combine(clip_tf, group_tf, pivot, 0.0, 0.0))
    times = {0.0, 1.0}
    times.update(max(0.0, min(1.0, value)) for value in own_keys)
    times.update(value for value in mapped_group if 0.0 <= value <= 1.0)
    ordered = sorted(round(value, 6) for value in times)
    # 两个变换相乘后段内不再是线性;每个区间再补 3 个采样点,避免预览/导出出现折线。
    dense: list[float] = []
    for left, right in zip(ordered, ordered[1:]):
        dense.append(left)
        if right - left > 1e-6:
            dense.extend(round(left + (right - left) * step / 4, 6) for step in (1, 2, 3))
    dense.extend(ordered[-1:])
    samples = []
    for progress in dense:
        group_progress = max(0.0, min(1.0, (offset + progress * duration) / span))
        samples.append((progress, _combine(clip_tf, group_tf, pivot, progress, group_progress)))
    samples = _thin(samples)
    statics = {prop: round(samples[0][1][prop], 6) for prop in _PROPS}
    moving = {
        prop for prop in _PROPS
        if any(abs(point[prop] - statics[prop]) > 1e-5 for _, point in samples)
    }
    out: dict[str, Any] = dict(statics)
    if moving:
        out["keyframes"] = [
            {"t": round(progress, 6), **{prop: round(point[prop], 6) for prop in moving}}
            for progress, point in samples
        ]
    return clean_transform(out)


def animate_group(db: Session, sequence_id: str, op: AnimateGroup) -> Sequence:
    sequence = _require_sequence(db, sequence_id)
    if not op.clip_ids:
        raise SequenceDomainError("seqErr_opsEmpty")
    if len(set(op.clip_ids)) != len(op.clip_ids):
        raise SequenceDomainError("seqErr_opsEmpty")
    clips = [_require_clip(db, sequence_id, clip_id) for clip_id in op.clip_ids]
    group_tf = clean_transform(op.transform)
    start = min(float(clip.timeline_start) for clip in clips)
    end = max(float(clip.timeline_start) + timeline_span(clip) for clip in clips)
    span = end - start
    if span <= 1e-6:
        raise SequenceDomainError("seqErr_opsEmpty")
    if op.pivot is not None:
        pivot = (max(-1.0, min(1.0, float(op.pivot[0]))), max(-1.0, min(1.0, float(op.pivot[1]))))
    else:
        own = [clean_transform(clip.transform or {}) for clip in clips]
        pivot = (
            sum(float(item.get("x", 0.0)) for item in own) / len(own),
            sum(float(item.get("y", 0.0)) for item in own) / len(own),
        )
    entries: list[dict[str, Any]] = []
    for clip in clips:
        previous = dict(clip.transform or {})
        own_tf = clean_transform(previous)
        duration = timeline_span(clip)
        if duration <= 1e-6:
            continue
        offset = float(clip.timeline_start) - start
        combined = _combined_transform(own_tf, group_tf, pivot, offset, duration, span)
        clip.transform = combined
        entries.append({"clip_id": clip.id, "previous": previous, "transform": combined})
    if not entries:
        raise SequenceDomainError("seqErr_opsEmpty")
    _record_operation(
        db,
        sequence,
        kind="animate_group",
        payload={"entries": entries},
        summary={"operation": "animate_group", "clip_ids": [entry["clip_id"] for entry in entries]},
        actor_id=op.actor_id,
    )
    return sequence
