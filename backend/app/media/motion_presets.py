"""Reusable motion presets: small named transform animations that expand into clip keyframes.

The catalog is data-driven (``catalog/motion_presets.json``).  Presets describe transform
*offsets* (scale/opacity multiply, x/y/rotation add) over normalized clip progress 0..1, so
they compose with an existing per-clip transform instead of replacing it.  The ``focus`` kind
takes a subject point in half-frame coordinates and derives x/y from the zoom so a subject
point stays put while the frame pushes in.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

CATALOG_DIR = Path(__file__).resolve().parent / "catalog"
PROPS = ("scale", "x", "y", "rotation", "opacity")
DEFAULTS = {"scale": 1.0, "opacity": 1.0, "x": 0.0, "y": 0.0, "rotation": 0.0}
BOUNDS = {"scale": (0.01, 4.0), "x": (-10.0, 10.0), "y": (-10.0, 10.0), "rotation": (-180.0, 180.0), "opacity": (0.0, 1.0)}


@dataclass(frozen=True)
class MotionPreset:
    id: str
    name: dict[str, str]
    kind: str
    description: str
    keyframes: tuple[dict[str, Any], ...]


@cache
def presets() -> tuple[MotionPreset, ...]:
    raw = json.loads((CATALOG_DIR / "motion_presets.json").read_text(encoding="utf-8"))
    found: list[MotionPreset] = []
    for one in raw["presets"]:
        keys = tuple(
            {
                "t": float(keyframe["t"]),
                **{key: float(value) for key, value in keyframe.items() if key not in ("t", "ease")},
                **({"ease": str(keyframe["ease"])} if isinstance(keyframe.get("ease"), str) else {}),
            }
            for keyframe in one.get("keyframes", [])
        )
        found.append(MotionPreset(
            id=str(one["id"]),
            name=dict(one["name"]),
            kind=str(one.get("kind") or "offset"),
            description=str(one.get("description") or ""),
            keyframes=keys,
        ))
    if len({one.id for one in found}) != len(found):
        raise ValueError("duplicate motion preset ids")
    return tuple(found)


def preset(preset_id: str) -> MotionPreset | None:
    return next((one for one in presets() if one.id == preset_id), None)


def catalog_note() -> str:
    return "presets: " + ", ".join(one.id for one in presets())


def _ease_fraction(name: object, fraction: float) -> float:
    f = max(0.0, min(1.0, fraction))
    if name == "in":
        return f * f
    if name == "out":
        return 1.0 - (1.0 - f) ** 2
    if name == "in-out":
        return 2.0 * f * f if f < 0.5 else 1.0 - 2.0 * (1.0 - f) ** 2
    if name == "smooth":
        return f * f * (3.0 - 2.0 * f)
    return f


def _sample(points: list[tuple[float, float, object]], at: float, fallback: float) -> float:
    if not points:
        return fallback
    if at <= points[0][0]:
        return points[0][1]
    if at >= points[-1][0]:
        return points[-1][1]
    for (t0, v0, ease0), (t1, v1, _ease1) in zip(points, points[1:]):
        if t0 <= at <= t1:
            span = t1 - t0
            raw = (at - t0) / span if span > 1e-9 else 0.0
            return v0 + (v1 - v0) * _ease_fraction(ease0, raw)
    return fallback


def _tracks(raw: Any) -> dict[str, list[tuple[float, float, object]]]:
    tracks: dict[str, list[tuple[float, float, object]]] = {prop: [] for prop in PROPS}
    if isinstance(raw, list):
        for point in raw:
            if not isinstance(point, dict) or not isinstance(point.get("t"), (int, float)):
                continue
            t = float(point["t"])
            ease = point.get("ease")
            for prop in PROPS:
                value = point.get(prop)
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    tracks[prop].append((t, float(value), ease))
    for points in tracks.values():
        points.sort()
    return tracks


def _sample_transform(transform: dict[str, Any], at: float) -> dict[str, float]:
    tracks = _tracks(transform.get("keyframes"))
    out: dict[str, float] = {}
    for prop in PROPS:
        fallback = transform.get(prop, DEFAULTS[prop])
        raw = fallback if isinstance(fallback, (int, float)) and not isinstance(fallback, bool) else DEFAULTS[prop]
        out[prop] = _sample(tracks[prop], at, float(raw))
    return out


def _sample_preset(spec: MotionPreset, at: float) -> dict[str, float]:
    tracks = _tracks(list(spec.keyframes))
    return {prop: _sample(tracks[prop], at, DEFAULTS[prop]) for prop in PROPS}


def _sample_times(transform: dict[str, Any], spec: MotionPreset) -> list[float]:
    breaks = {0.0, 1.0}
    for point in [k for k in (transform.get("keyframes") or []) if isinstance(k, dict)]:
        if isinstance(point.get("t"), (int, float)):
            breaks.add(max(0.0, min(1.0, float(point["t"]))))
    for point in spec.keyframes:
        if isinstance(point.get("t"), (int, float)):
            breaks.add(max(0.0, min(1.0, float(point["t"]))))
    ordered = sorted(breaks)
    times: set[float] = set(ordered)
    for t0, t1 in zip(ordered, ordered[1:]):
        if t1 - t0 > 1e-6:
            for step in range(1, 4):
                times.add(round(t0 + (t1 - t0) * step / 4, 6))
    return sorted(times)


def apply_preset(
    transform: dict[str, Any] | None,
    preset_id: str,
    *,
    focus_x: float = 0.0,
    focus_y: float = 0.0,
    strength: float = 1.0,
) -> dict[str, Any]:
    """Compose a motion preset over an existing clip transform and return cleaned-style raw keyframes."""
    spec = preset(preset_id)
    if spec is None:
        raise ValueError(f"unknown motion preset {preset_id!r}")
    base = transform if isinstance(transform, dict) else {}
    fx = max(-1.0, min(1.0, float(focus_x)))
    fy = max(-1.0, min(1.0, float(focus_y)))
    amp = max(0.0, min(2.0, float(strength)))
    samples: list[tuple[float, dict[str, float]]] = []
    for at in _sample_times(base, spec):
        own = _sample_transform(base, at)
        motion = _sample_preset(spec, at)
        scale_eff = 1.0 + (motion["scale"] - 1.0) * amp
        focus_shift_x = -fx * (motion["scale"] - 1.0) * amp if spec.kind == "focus" else 0.0
        focus_shift_y = -fy * (motion["scale"] - 1.0) * amp if spec.kind == "focus" else 0.0
        values = {
            "scale": own["scale"] * scale_eff,
            "x": own["x"] + motion["x"] * amp + focus_shift_x,
            "y": own["y"] + motion["y"] * amp + focus_shift_y,
            "rotation": own["rotation"] + motion["rotation"] * amp,
            "opacity": own["opacity"] * (1.0 + (motion["opacity"] - 1.0) * amp),
        }
        clamped: dict[str, float] = {}
        for prop in PROPS:
            lo, hi = BOUNDS[prop]
            clamped[prop] = round(max(lo, min(hi, values[prop])), 6)
        samples.append((at, clamped))
    result: dict[str, Any] = {}
    varying: list[str] = []
    for prop in PROPS:
        values = [point[prop] for _, point in samples]
        if max(values) - min(values) < 1e-6:
            result[prop] = values[0]
        else:
            varying.append(prop)
    if varying:
        result["keyframes"] = [
            {"t": round(at, 6), **{prop: point[prop] for prop in varying}}
            for at, point in samples
        ]
    return result
