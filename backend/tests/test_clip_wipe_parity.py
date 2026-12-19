"""擦除入场 / 出场(ADR 0128):和前端 clipWipe.parity.test.ts 跑同一份 contracts/clip-wipe-cases.json。"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import pytest

from app.media.clip_shape import visible_corners, wipe_threshold
from app.media.render_plan import MaskSpec, clip_wipes

CONTRACT = json.loads((Path(__file__).parents[2] / "contracts" / "clip-wipe-cases.json").read_text("utf-8"))


@pytest.mark.parametrize("case", CONTRACT["cases"], ids=lambda case: case["name"])
def test_wipes_match_the_shared_cases(case: dict) -> None:
    entrance, exit_ = clip_wipes(case["effects"], case["duration"])
    assert (entrance and asdict(entrance)) == case["expected"]["entrance"]
    assert (exit_ and asdict(exit_)) == case["expected"]["exit"]
    points = tuple((x, y) for x, y in case["mask_points"])
    corners = visible_corners(MaskSpec(shape="polygon" if points else "none", points=points), tuple(case["size"]))
    for moment in case["expected"]["at"]:
        for plane in moment["planes"]:
            wipe = entrance if plane["keep"] == "below" else exit_
            begin = 0.0 if plane["keep"] == "below" else case["duration"] - exit_.duration
            got = wipe_threshold(wipe.angle, corners, (moment["elapsed"] - begin) / wipe.duration)
            assert got == pytest.approx(plane["threshold"], abs=1e-3)
