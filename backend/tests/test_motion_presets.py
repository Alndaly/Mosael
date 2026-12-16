"""Reusable motion preset catalog and focus-point expansion."""

from __future__ import annotations

import pytest

from app.domain.sequences.operations import EDIT_OP_KINDS, parse_edit_operations
from app.media import motion_presets


def _at(result: dict, t: float, prop: str) -> float:
    point = min(result["keyframes"], key=lambda item: abs(item["t"] - t))
    return float(point.get(prop, result.get(prop, 0.0)))


def test_catalog_contains_reusable_presets() -> None:
    ids = {one.id for one in motion_presets.presets()}
    assert {"focus-punch", "slow-push", "pop", "fade-up", "slide-left", "slide-right", "pulse", "float"} <= ids
    assert "focus-punch" in motion_presets.catalog_note()


def test_focus_preset_zooms_toward_the_subject_point() -> None:
    result = motion_presets.apply_preset(
        {}, "focus-punch", focus_x=0.5, focus_y=-0.25, strength=1.0
    )
    assert result["keyframes"]
    assert _at(result, 0.18, "scale") == pytest.approx(1.12, abs=1e-4)
    assert _at(result, 0.18, "x") == pytest.approx(-0.06, abs=1e-4)
    assert _at(result, 0.18, "y") == pytest.approx(0.03, abs=1e-4)
    assert _at(result, 0.0, "scale") == pytest.approx(1.0, abs=1e-4)
    assert _at(result, 1.0, "scale") == pytest.approx(1.0, abs=1e-4)


def test_offset_preset_composes_with_existing_transform_and_strength() -> None:
    base = {"scale": 2.0, "x": 0.1, "y": -0.2, "rotation": 5.0, "opacity": 0.8}
    result = motion_presets.apply_preset(base, "fade-up", strength=0.5)
    assert _at(result, 0.0, "opacity") == pytest.approx(0.4, abs=1e-4)
    assert _at(result, 0.0, "y") == pytest.approx(-0.17, abs=1e-4)
    assert _at(result, 0.5, "opacity") == pytest.approx(0.8, abs=1e-4)
    assert _at(result, 0.5, "y") == pytest.approx(-0.2, abs=1e-4)
    assert _at(result, 0.5, "scale") == pytest.approx(2.0, abs=1e-4)
    assert _at(result, 0.5, "x") == pytest.approx(0.1, abs=1e-4)
    assert _at(result, 0.5, "rotation") == pytest.approx(5.0, abs=1e-4)


def test_unknown_preset_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown motion preset"):
        motion_presets.apply_preset({}, "does-not-exist")


def test_motion_preset_is_an_edit_operation() -> None:
    assert "apply_motion_preset" in EDIT_OP_KINDS
    parsed = parse_edit_operations([
        {"kind": "apply_motion_preset", "clip_ids": ["c1"], "preset": "pop", "strength": 0.8}
    ])
    kind, args = parsed[0]
    assert kind == "apply_motion_preset"
    assert args.preset == "pop"
    assert args.strength == 0.8
