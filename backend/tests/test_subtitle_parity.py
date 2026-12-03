"""字幕契约的后端一侧:跑 contracts/subtitle-cases.json。

前端 `subtitleStyle.parity.test.ts` 跑**同一份文件**。

字幕(ADR 0117 §3)的外观是一份 TextLook:预览和导出画的是同一个组件(导出由无头 Chromium 打开 text-raster.html),
所以框的几何不再是两侧各写一遍的 CSS。两侧仍各自实现的是:**读样式**(补默认、钳范围、认锚点与动效)和
**一个多大的框放在哪个像素上**(预览用百分比 + 平移让浏览器解析,导出直接算 overlay 坐标)。语料记两者共同的结果。

**改语义时**:先改 contracts/subtitle-cases.json,看着两侧一起红,再改两侧实现。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.media.render_executor import _subtitle_overlay_pos
from app.media.render_plan import DEFAULT_SUBTITLE_STYLE, read_subtitle_style

_CONTRACT = Path(__file__).resolve().parents[2] / "contracts" / "subtitle-cases.json"
_CASES = json.loads(_CONTRACT.read_text(encoding="utf-8"))["cases"]


def test_contract_is_present_and_versioned() -> None:
    data = json.loads(_CONTRACT.read_text(encoding="utf-8"))
    assert data["contract"] == "subtitle" and data["version"] >= 4 and data["cases"]


@pytest.mark.parametrize("case", _CASES, ids=[case["name"] for case in _CASES])
def test_style_reads_like_the_frontend(case: dict) -> None:
    assert read_subtitle_style(case["style"]).view() == case["expect_style"]


@pytest.mark.parametrize("case", _CASES, ids=[case["name"] for case in _CASES])
def test_box_lands_on_the_same_pixel(case: dict) -> None:
    style = read_subtitle_style(case["style"])
    x, y = _subtitle_overlay_pos(style, case["box"]["w"], case["box"]["h"], case["frame"]["w"], case["frame"]["h"])
    assert {"x": x, "y": y} == case["placement"]


def test_the_empty_style_is_the_default() -> None:
    assert read_subtitle_style({}) == DEFAULT_SUBTITLE_STYLE
