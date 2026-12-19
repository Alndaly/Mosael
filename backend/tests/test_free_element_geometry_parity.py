"""自由元素(带蒙版/阴影的片段)的几何 —— 和前端跑**同一份**语料。

前端 features/editor/playback/freeElementGeometry.parity.test.ts 跑 contracts 里的同一个文件。
各写一遍的结果已经见过两次:先是圆的大小差 1.78 倍,修好大小之后圆里的**内容**又差 1.78 倍。
两次都要等到看成片才发现 —— 而两边各自的单元测试素材恰好和画幅同比例,那一档两种写法都对,
所以一次都没拦住。

导出的元素多大只由 clip_shape 说了算:element_size 给尺寸,fit_filter 给把素材缩到那么大的滤镜串。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.media.clip_shape import element_size, fit_filter, shape_filters
from app.media.render_plan import BorderSpec, ClipAppearance, MaskSpec, ShadowSpec


CONTRACT = json.loads((Path(__file__).parents[2] / "contracts" / "clip-free-element-geometry.json").read_text())


def test_contract_is_versioned() -> None:
    assert CONTRACT["contract"] == "clip-free-element-geometry"
    assert CONTRACT["version"] == 2
    assert CONTRACT["cases"]


#: 语料里的 style → 一份这样的外观。
_STYLES = {
    "circle": ClipAppearance(mask=MaskSpec(shape="circle", radius=0.5)),
    "shadow": ClipAppearance(shadow=ShadowSpec(enabled=True, opacity=0.5)),
    "polygon": ClipAppearance(mask=MaskSpec(shape="polygon", points=((0.1, 0.0), (1.0, 0.0), (0.9, 1.0))),
                              shadow=ShadowSpec(enabled=True, opacity=0.5)),
    "border": ClipAppearance(border=BorderSpec(enabled=True)),
}


def test_export_element_size_matches_the_shared_contract(tmp_path: Path) -> None:
    for case in CONTRACT["cases"]:
        appearance = _STYLES[case["style"]]
        frame = (case["frame"]["width"], case["frame"]["height"])
        media = (case["source"]["width"], case["source"]["height"])
        size = element_size(appearance, media, "increase", frame)
        want = (case["expected"]["element"]["width"], case["expected"]["element"]["height"])
        fit = fit_filter(appearance, "increase", frame, size)
        if case["style"] in ("polygon", "border"):
            # 视频编码要偶数边长:导出四舍五入到偶数,和语料最多差一个像素。
            assert all(abs(got - expected) <= 1 for got, expected in zip(size, want)), case["name"]
            assert fit == f"scale={size[0]}:{size[1]}", case["name"]
            continue
        # 圆、只有阴影:先裁成画幅那么大,圆再中心裁成正方。
        assert size == frame and fit.endswith(f"crop={frame[0]}:{frame[1]}"), case["name"]
        filters, _label, own_size = shape_filters(
            "in", appearance, (None, None), size, "p", tmp_path, start=0, duration=1, fps=30)
        assert own_size is (case["style"] == "circle"), case["name"]
        if own_size:
            assert f"crop={want[0]}:{want[1]}:" in filters[0], case["name"]
        else:
            assert filters == [] and size == want, case["name"]


def test_source_rect_is_element_over_cover_scale() -> None:
    """源区域 = 元素输出尺寸 ÷ 铺满系数,居中。

    导出侧这块是 `scale=W:H:force_original_aspect_ratio=increase` + `crop=W:H` 做的(它写在
    fit_filter 里),所以这里按同一条式子核语料本身自洽 ——
    前端那侧用同一批数字去断言 canvas 的 drawImage 源矩形。
    """
    for case in CONTRACT["cases"]:
        mw, mh = case["source"]["width"], case["source"]["height"]
        frame_w, frame_h = case["frame"]["width"], case["frame"]["height"]
        cover = max(frame_w / mw, frame_h / mh)
        element = case["expected"]["element"]
        rect = case["expected"]["source_rect"]

        assert rect["width"] == pytest.approx(element["width"] / cover, abs=1e-5), case["name"]
        assert rect["height"] == pytest.approx(element["height"] / cover, abs=1e-5), case["name"]
        assert rect["x"] == pytest.approx((mw - element["width"] / cover) / 2, abs=1e-5), case["name"]
        assert rect["y"] == pytest.approx((mh - element["height"] / cover) / 2, abs=1e-5), case["name"]
