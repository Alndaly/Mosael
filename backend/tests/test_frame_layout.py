"""版面测量(app/media/frame_layout):每一块在哪儿按导出的规则算,不对劲的地方只说量得出来的事实。"""

from __future__ import annotations

from pathlib import Path

import pytest

from PIL import Image, ImageDraw

from app.media import frame_layout
from app.media.frame_layout import Box, Element, MeasuredText, TextInk, describe, elements_at, find_issues, own_plate
from app.media.render_plan import build_render_plan

FRAME = (1920, 1080)


def _title(text: str, box: tuple[float, float, float, float], *, align: str = "left", px: float = 80) -> Element:
    return Element("title", text, Box(*box), text, align, px)


def _card(box: tuple[float, float, float, float], *, zoom: float = 0.5) -> Element:
    return Element("picture", "card", Box(*box), zoom=zoom)


def _kinds(elements: list[Element], faces: list[Box] = [], frame: tuple[int, int] = FRAME) -> list[str]:  # noqa: B006
    return [issue["kind"] for issue in find_issues(elements, faces, Image.new("RGB", frame, "#808080"))]


def test_a_settled_layout_has_nothing_to_report() -> None:
    assert _kinds([
        Element("picture", "bg", Box(0, 0, 1920, 1080), zoom=0.75), _card((1000, 200, 1800, 650)),
        _title("从一句话开始", (120, 300, 720, 420)), _title("把灵感拆成分镜", (120, 450, 500, 490), px=34),
    ]) == []


@pytest.mark.parametrize(("element", "kind"), [
    (_title("出画", (-40, 300, 400, 400)), "text_cut_off"),
    (_title("贴边", (8, 300, 400, 400)), "text_at_edge"),
    (_title("小字", (200, 300, 400, 320), px=20), "text_too_small"),
    (_card((1200, 200, 1960, 650)), "picture_touches_edge"),
    (_card((300, 200, 1600, 900), zoom=1.6), "picture_enlarged"),
])
def test_one_thing_wrong_is_one_issue(element: Element, kind: str) -> None:
    assert _kinds([element]) == [kind]


def test_a_split_screen_panel_is_meant_to_touch_the_edges() -> None:
    assert _kinds([_card((0, 0, 900, 1080))]) == []


def test_text_is_checked_against_faces_pictures_and_other_text() -> None:
    line = _title("一行字", (300, 300, 900, 400))
    assert _kinds([line], [Box(500, 200, 800, 600)]) == ["text_over_face"]
    assert _kinds([_card((600, 100, 1500, 800)), line]) == ["text_crosses_picture_edge"]
    assert _kinds([_card((200, 100, 1500, 800)), line]) == []
    assert _kinds([line, _title("另一行", (400, 340, 800, 420))]) == ["texts_overlap"]


def test_edges_that_miss_by_a_little_are_reported_with_the_distance() -> None:
    one, other = _title("主标题", (120, 300, 720, 420)), _title("副标题", (134, 450, 500, 490))
    (issue,) = find_issues([one, other], [], Image.new("RGB", FRAME))
    assert issue["kind"] == "almost_aligned" and "左边" in issue["message"] and "偏右 14 像素" in issue["message"]
    assert _kinds([one, _title("有意错开", (320, 450, 700, 490))]) == []


def test_small_text_is_judged_by_the_short_side_so_a_tall_frame_follows_the_same_rule() -> None:
    line = _title("竖屏的字", (300, 900, 700, 940), px=30)
    assert _kinds([line], frame=(1080, 1920)) == []


def test_text_is_hard_to_read_only_where_the_picture_behind_it_matches_its_colour() -> None:
    shape = Image.new("L", (400, 100))
    for x in range(20, 400, 60):
        ImageDraw.Draw(shape).rectangle((x, 20, x + 12, 80), fill=255)
    white = Element("title", "t", Box(300, 300, 700, 400), "白字", "left", 100, ink=TextInk("#ffffff", shape))

    def issues(picture: Image.Image) -> list[str]:
        return [issue["kind"] for issue in find_issues([white], [], picture)]

    assert issues(Image.new("RGB", FRAME, "#202020")) == []
    assert issues(Image.new("RGB", FRAME, "#e8e8e8")) == ["text_hard_to_read"]
    halftone = Image.new("RGB", FRAME, "#101010")
    for y in range(0, 1080, 8):
        ImageDraw.Draw(halftone).rectangle((0, y, 1920, y + 3), fill="#ffffff")
    assert issues(halftone) == ["text_hard_to_read"]


def _icon(tmp_path: Path, plate: str | None) -> Path:
    """一个圆角图标;`plate` 是它自带的那圈底色,None 是透明底。"""
    image = Image.new("RGBA", (200, 200), plate or (0, 0, 0, 0))
    ImageDraw.Draw(image).rounded_rectangle((20, 20, 180, 180), 40, fill="#3b4cf0")
    path = tmp_path / "icon.png"
    image.save(path)
    return path


def test_an_icon_that_brings_its_own_background_is_recognised(tmp_path: Path) -> None:
    assert own_plate(_icon(tmp_path, "#f0f2f6")) == "#f0f2f6"
    assert own_plate(_icon(tmp_path, None)) == "", "透明底的图标没有方板"
    Image.new("RGB", (200, 200), "#f0f2f6").save(tmp_path / "flat.png")
    assert own_plate(tmp_path / "flat.png") == "", "一整块颜色是色块"
    assert own_plate(tmp_path / "missing.mp4") == ""


def test_a_plate_is_reported_only_where_it_shows() -> None:
    def issues(background: str, *, outlined: bool) -> list[str]:
        icon = Element("picture", "i", Box(800, 300, 1100, 600), zoom=0.5, plate="#f0f2f6", outlined=outlined)
        return [one["kind"] for one in find_issues([icon], [], Image.new("RGB", FRAME, background))]

    assert issues("#f0f2f6", outlined=False) == []
    assert issues("#f0f2f6", outlined=True) == ["picture_shows_its_plate"]
    assert issues("#101014", outlined=False) == ["picture_shows_its_plate"]


def _plan(clips=(), overlays=(), texts=(), **output):
    return build_render_plan(
        sequence_id="s", revision=1, width=1920, height=1080, fps=30, clips=list(clips), overlay_clips=list(overlays),
        text_overlays=list(texts), assets={"a": {"file_key": "a"}}, **output,
    )


def _clip(clip_id: str, **more) -> dict:
    return {"id": clip_id, "asset_id": "a", "timeline_start": 0.0, "src_in": 0.0, "src_out": 4.0, **more}


def test_boxes_follow_the_export_rules(monkeypatch) -> None:
    """铺满 / 装进、自己的宽高比、多边形剪下来的那块、关键帧走到一半,都和导出一样算。"""
    monkeypatch.setattr(frame_layout, "displayed_size_many", lambda paths: {path: (1080, 1080) for path in paths})

    def boxes(plan, at=2.0):
        return [(one.clip_id, tuple(round(v) for v in one.box), round(one.zoom, 2))
                for one in elements_at(plan, at, Path, lambda *_: None)]

    assert boxes(_plan([_clip("base")])) == [("base", (0, -420, 1920, 1500), 1.78)]
    assert boxes(_plan([_clip("base")], fill_mode="contain")) == [("base", (420, 0, 1500, 1080), 1.0)]
    half = {"mask": {"shape": "polygon", "points": [[0, 0], [0.5, 0], [0.5, 1], [0, 1]]}}
    moving = {"scale": 0.5, "keyframes": [{"t": 0, "x": 0}, {"t": 1, "x": 1}]}
    assert boxes(_plan([_clip("base")], [_clip("top", transform=moving, effects={"appearance": half})]))[1] == (
        "top", (960, 60, 1440, 1020), 0.89)


def test_a_title_is_measured_not_guessed() -> None:
    text = {"id": "t", "timeline_start": 0.0, "src_in": 0.0, "src_out": 4.0, "text_override": "**两个**字",
            "transform": {"x": -0.5, "scale": 2}, "effects": {"text_style": {"font_size": 50, "align": "left"}}}
    (_, title) = elements_at(_plan([_clip("base")], texts=[text]), 2.0, Path, lambda *_: MeasuredText(150, 60, Image.new("L", (150, 60))))
    assert (title.text, title.text_px, tuple(title.box)) == ("两个字", 100, (330, 480, 630, 600))
    assert describe(title, FRAME)["x1"] == pytest.approx(330 / 960 - 1, abs=1e-3)
    assert [one.kind for one in elements_at(_plan([_clip("base")], texts=[text]), 2.0, Path, lambda *_: None)] == ["picture"]
