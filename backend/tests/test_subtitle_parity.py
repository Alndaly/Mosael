"""字幕契约的后端一侧:跑 contracts/subtitle-cases.json。

前端 `subtitleStyle.parity.test.ts` 跑**同一份文件**。

字幕由前端画(预览和成片是同一支画笔);后端要读同一份样式、算同一个框,是因为「字幕转花字」要把框的位置换成
花字的位置、智能体要知道字落在哪儿。语料记两者共同的结果。

**改语义时**:先改 contracts/subtitle-cases.json,看着两侧一起红,再改两侧实现。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.media.text_style import DEFAULT_SUBTITLE_STYLE, emphasis_segments, read_subtitle_style, subtitle_box_origin

_CONTRACT = Path(__file__).resolve().parents[2] / "contracts" / "subtitle-cases.json"
_CASES = json.loads(_CONTRACT.read_text(encoding="utf-8"))["cases"]


def test_contract_is_present_and_versioned() -> None:
    data = json.loads(_CONTRACT.read_text(encoding="utf-8"))
    assert data["contract"] == "subtitle" and data["version"] >= 5 and data["cases"]


@pytest.mark.parametrize("case", _CASES, ids=[case["name"] for case in _CASES])
def test_style_reads_like_the_frontend(case: dict) -> None:
    assert read_subtitle_style(case["style"]).view() == case["expect_style"]


@pytest.mark.parametrize("case", _CASES, ids=[case["name"] for case in _CASES])
def test_box_lands_on_the_same_pixel(case: dict) -> None:
    style = read_subtitle_style(case["style"])
    x, y = subtitle_box_origin(style, case["box"]["w"], case["box"]["h"], case["frame"]["w"], case["frame"]["h"])
    assert {"x": x, "y": y} == case["placement"]


def test_the_empty_style_is_the_default() -> None:
    assert read_subtitle_style({}) == DEFAULT_SUBTITLE_STYLE


def test_safe_area_clamps_a_landscape_subtitle_above_the_caption_bar() -> None:
    style = read_subtitle_style({"safe_area": True})
    #: 横屏画面 1080 高、底部说明栏 12%(129.6):默认框的顶边从 938 拉到 894。
    assert subtitle_box_origin(style, 220, 56, 1920, 1080) == (850, 894)


def test_safe_area_clamps_a_portrait_subtitle_off_the_side_buttons_and_bottom() -> None:
    style = read_subtitle_style({"x": 0.6, "y": 0.9, "anchor": "center", "safe_area": True})
    #: 竖屏 1080 宽右侧按钮 15%(162)、1920 高底部说明栏 20%(384):左 614→418,上 1789→1466。
    assert subtitle_box_origin(style, 500, 70, 1080, 1920) == (418, 1466)


def test_disabled_safe_area_leaves_a_saved_position_outside_it() -> None:
    style = read_subtitle_style({"safe_area": False})
    assert subtitle_box_origin(style, 220, 56, 1920, 1080) == (850, 938)


def test_emphasis_marks_split_the_text() -> None:
    assert emphasis_segments("今天**真的**很好") == [("今天", False), ("真的", True), ("很好", False)]
    assert emphasis_segments("2**3=6") == [("2**3=6", False)], "没配成对的就是普通的星号"
