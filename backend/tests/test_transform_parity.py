"""片段变换契约的后端一侧:跑 contracts/transform-cases.json。

前端 `transform.parity.test.ts` 跑**同一份文件**。画由前端画;后端写入时钳范围,切开、裁剪、成组动画时要在切点上算出
关键帧的值 —— 两边算出不同的数,切一刀画面就跳。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.domain.sequences._timeline import _sample_keyframe_track
from app.domain.sequences.clip_properties import clean_transform
from app.domain.sequences.errors import SequenceDomainError
from app.media.clip_limits import TRANSFORM_BOUNDS, TRANSFORM_DEFAULTS

_CONTRACT = json.loads((Path(__file__).resolve().parents[2] / "contracts" / "transform-cases.json").read_text("utf-8"))


def test_bounds_and_defaults_match_the_contract() -> None:
    """合法范围只有一份 —— 语料说了算。"""
    assert _CONTRACT["contract"] == "transform" and _CONTRACT["normalize"] and _CONTRACT["sample"]
    assert TRANSFORM_DEFAULTS == _CONTRACT["defaults"]
    assert {key: list(value) for key, value in TRANSFORM_BOUNDS.items()} == _CONTRACT["bounds"]


@pytest.mark.parametrize("case", _CONTRACT["normalize"], ids=[case["name"] for case in _CONTRACT["normalize"]])
def test_writing_a_transform_matches_the_contract(case: dict) -> None:
    if case.get("refused_on_write"):
        with pytest.raises(SequenceDomainError):
            clean_transform(case["raw"])
    else:
        assert clean_transform(case["raw"]) == case["transform"], case["why"]


@pytest.mark.parametrize("case", _CONTRACT["sample"], ids=[case["name"] for case in _CONTRACT["sample"]])
def test_a_keyframed_value_matches_the_contract(case: dict) -> None:
    """分段线性、端点保持。一个关键帧都没有时用静态值。"""
    points = sorted((float(one["t"]), float(one[case["prop"]])) for one in case["keyframes"] if isinstance(one.get(case["prop"]), (int, float)))
    value = _sample_keyframe_track(points, case["progress"]) if points else case["base"]
    assert value == pytest.approx(case["value"]), case["why"]
