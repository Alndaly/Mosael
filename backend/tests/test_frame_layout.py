"""版面测量:每一块在哪儿由画成片的那张页量(前端 filmExport/filmMeasure),不对劲的地方只说量得出来的事实(media/frame_layout)。"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from app.media.film.stills import open_film
from app.media.frame_layout import (
    Box,
    Element,
    TextInk,
    checkpoints,
    describe,
    find_issues,
    issues_between,
    own_plate,
    read_elements,
    unseen_titles,
)
from app.media.scene import Span
from tests.film_timeline import clip, draws_film, picture, subtitles, timeline, video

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
    (_title("小字", (200, 300, 400, 326), px=26), "text_too_small"),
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


def test_text_meets_a_picture_by_its_strokes_not_by_its_line_box() -> None:
    """推近的界面压住标题最后一个字,只占整行的一成;字的框带着空白,擦到框不算碰到字。"""
    def beside(left: float, visible: Box) -> list[str]:
        line = Element("title", "t", Box(50, 300, 450, 400), "配乐,一气呵成", "left", 56, visible=visible)
        return _kinds([_card((left, 100, 1800, 900)), line])

    strokes = Box(60, 320, 430, 380)
    assert beside(400, strokes) == ["text_crosses_picture_edge"]
    assert beside(436, strokes) == ["text_crowds_picture"]
    assert beside(445, strokes) == [], "只碰到框右边的空白,离笔画还有 15 像素"


def test_edges_that_miss_by_a_little_are_reported_with_the_distance() -> None:
    one, other = _title("主标题", (120, 300, 720, 420)), _title("副标题", (134, 450, 500, 490))
    (issue,) = find_issues([one, other], [], Image.new("RGB", FRAME))
    assert issue["kind"] == "almost_aligned" and "左边" in issue["message"]
    assert "偏右 14 像素;它的 x 减 0.015 就对齐" in issue["message"], "要挪多少直接给,不让看的人再换算一遍单位"
    assert _kinds([one, _title("有意错开", (320, 450, 700, 490))]) == []


def test_small_text_is_judged_by_the_short_side_so_a_tall_frame_follows_the_same_rule() -> None:
    line = _title("竖屏的字", (300, 900, 700, 940), px=34)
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


def test_a_title_on_top_of_other_writing_is_reported_even_if_only_its_start_is() -> None:
    """满屏界面上压一行标题:对比够、也没出画,可两层字搅在一起。渐变的天空和标题自己的笔画不算。"""
    shape = Image.new("L", (600, 60))
    for x in range(0, 600, 60):
        ImageDraw.Draw(shape).rectangle((x + 8, 8, x + 20, 52), fill=255)
    title = Element("title", "t", Box(300, 300, 900, 360), "一句话展开完整分镜", "left", 60, ink=TextInk("#111827", shape))

    def issues(picture: Image.Image) -> list[str]:
        picture.paste(Image.new("RGB", shape.size, "#111827"), (300, 300), shape)
        return [issue["kind"] for issue in find_issues([title], [], picture)]

    assert issues(Image.new("RGB", FRAME, "#ffffff")) == []
    assert issues(Image.linear_gradient("L").resize(FRAME).convert("RGB").point(lambda value: 160 + value // 3)) == []
    page = Image.new("RGB", FRAME, "#ffffff")
    for y in range(280, 400, 24):
        for x in range(0, 420, 10):
            ImageDraw.Draw(page).rectangle((x, y, x + 4, y + 14), fill="#333333")
    assert issues(page) == ["text_over_detail"]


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
    assert issues("#f4f6fa", outlined=False) == ["picture_shows_its_plate"], "两片浅灰差 4 级,成片里看得见一块方板"
    assert issues("#f0f2f6", outlined=True) == ["picture_shows_its_plate"]
    assert issues("#101014", outlined=False) == ["picture_shows_its_plate"]


#: 量的时候画幅就是序列原尺寸。
CANVAS = (1920, 1080)


def _measured(folder: Path, *tracks: dict, times: list[float], **sequence) -> list[list[Element]]:
    """素材都是一张正方形的图。"""
    picture(folder / "square.png", "#3b4cf0", (1080, 1080))
    plan = timeline(*tracks, assets={"a": "square.png"}, size=CANVAS, **sequence)
    with open_film(plan, lambda key: folder / key, times) as page:
        return read_elements(page.measure(times, {"a": (1080, 1080)}), {})


def _words(at: float = 0, seconds: float = 4, text: str = "两个字", size: int = 50, **fields) -> dict:
    return clip("t", at, seconds, text_override=text, effects={"text_style": {"font_size": size, "align": "left"}}, **fields)


def _placed(elements: list[Element]) -> list[tuple]:
    return [(one.clip_id, tuple(round(edge) for edge in one.box), round(one.zoom, 2)) for one in elements]


@draws_film
def test_boxes_are_where_the_film_draws_them(tmp_path: Path) -> None:
    """铺满 / 装进、自己的宽高比、多边形剪下来的那块、关键帧走到一半。"""
    base = clip("base", 0, 4, asset_id="a")
    assert _placed(_measured(tmp_path, video(base), times=[2])[0]) == [("base", (0, -420, 1920, 1500), 1.78)]
    assert _placed(_measured(tmp_path, video(base), times=[2], reframe={"fill_mode": "contain"})[0]) == [("base", (420, 0, 1500, 1080), 1.0)]
    half = {"mask": {"shape": "polygon", "points": [[0, 0], [0.5, 0], [0.5, 1], [0, 1]]}}
    moving = {"scale": 0.5, "keyframes": [{"t": 0, "x": 0}, {"t": 1, "x": 1}]}
    top = clip("top", 0, 4, asset_id="a", transform=moving, effects={"appearance": half})
    (_, (who, box, zoom)) = _placed(_measured(tmp_path, video(top), video(base), times=[2])[0])
    assert (who, zoom) == ("top", 0.89)
    assert box == pytest.approx((960, 60, 1440, 1020), abs=9), "第 2 秒落在哪一帧上,最多差半帧的移动"


@draws_film
def test_a_title_is_measured_not_guessed(tmp_path: Path) -> None:
    """放大两倍、靠左的字:框跟着真排出来的宽走;花字的强调记号不算字。"""
    ((plain,), (doubled,)) = (
        _measured(tmp_path, video(_words(text="**两个**字", transform={"x": -0.5, "scale": scale})), times=[2])[0] for scale in (1, 2)
    )
    assert (plain.kind, plain.text, plain.text_px, doubled.text_px) == ("title", "两个字", 50, 100)
    width, height = plain.box.right - plain.box.left, plain.box.bottom - plain.box.top
    assert 140 < width < 190 and 50 < height < 100
    assert doubled.box.right - doubled.box.left == pytest.approx(width * 2, abs=1)
    assert (plain.box.left + plain.box.right) / 2 == pytest.approx(480, abs=1)
    assert describe(plain, CANVAS)["x1"] == pytest.approx(plain.box.left / 960 - 1, abs=1e-3)
    assert plain.box.top < plain.visible.top < plain.visible.bottom < plain.box.bottom, "看得见的是笔画,不带行高的空白"
    assert plain.ink is not None and plain.ink.shape.size == (round(width), round(height))


@draws_film
def test_a_backing_makes_the_whole_block_visible(tmp_path: Path) -> None:
    """有底框,看得见的就是整块,也不用再看字色和底图分不分得开;字幕没有片段 id。"""
    boxed = clip("t", 0, 4, text_override="带底框", effects={"text_style": {"font_size": 50, "box": {"color": "#000000", "opacity": 1}}})
    below = subtitles(clip("s", 0, 4, text_override="一句字幕"))
    subtitle, title = _measured(tmp_path, video(boxed), below, times=[2])[0]
    assert title.visible == title.box and title.ink is None
    assert (subtitle.kind, subtitle.clip_id, subtitle.text) == ("subtitle", "", "一句字幕")


def _checked(folder: Path, *tracks: dict, told: list[dict] | None = None, **sequence) -> list[dict]:
    """整条时间线查一遍:在哪些时刻、哪里不对劲。"""
    times = checkpoints([Span("title", one["id"], one["timeline_start"], one["timeline_start"] + one["src_out"] - one["src_in"])
                         for track in tracks for one in track["clips"]])
    return issues_between(zip(times, _measured(folder, *tracks, times=times, **sequence), strict=True), CANVAS, told or [])


@draws_film
def test_a_push_in_that_reaches_the_title_later_is_found_without_looking_there(tmp_path: Path) -> None:
    """右边的画面慢慢推近,到后半段才压住标题;抽查的那一帧干干净净,也要说出来是哪几秒。"""
    pushing = clip("ui", 0, 4, asset_id="a", transform={"x": 0.3, "keyframes": [{"t": 0, "scale": 0.4}, {"t": 1, "scale": 1.0}]})
    tracks = (video(_words(text="一句标题字", size=90, transform={"x": -0.7})), video(pushing), video(clip("base", 0, 4, asset_id="a")))
    crossing = [one for one in _checked(tmp_path, *tracks) if one["kind"] == "text_crosses_picture_edge"]
    assert [(one["clip_ids"], one["to"]) for one in crossing] == [(["t", "ui"], 3.98)]
    assert 2 <= crossing[0]["from"] < 3.98
    again = _checked(tmp_path, *tracks, told=crossing)
    assert all(one["kind"] != "text_crosses_picture_edge" for one in again), "说过的不再说"


@draws_film
def test_a_title_caught_mid_entrance_or_fading_out_is_not_a_problem(tmp_path: Path) -> None:
    """弹入的头一帧本来就小,淡出的尾巴碰到谁也没人看见;停住之后还小的才是真的小。"""
    def said(transform: dict, size: int = 50) -> list[str]:
        base = clip("base", 0, 4, asset_id="a")
        return [one["kind"] for one in _checked(tmp_path, video(_words(size=size, transform=transform)), video(base), reframe={"fill_mode": "contain"})]

    assert said({"keyframes": [{"t": 0, "scale": 0.4}, {"t": 0.2, "scale": 1}]}) == []
    assert said({}, size=20) == ["text_too_small"]
    assert said({"keyframes": [{"t": 0.8, "x": 0, "opacity": 1}, {"t": 1, "x": 1, "opacity": 0}]}) == []


def test_every_title_gets_looked_at_once() -> None:
    """抽查没碰到的标题各补一眼;同时在场的共用,已经看过的不再看。"""
    titles = [Span("title", name, start, start + 2) for name, start in (("seen", 0), ("main", 5), ("sub", 5.5), ("last", 12))]
    assert unseen_titles([Span("cut", "base", 0, 20), *titles], [1.0]) == [6.6, 13.6]


def test_every_span_is_checked_at_its_ends_and_in_between() -> None:
    assert checkpoints([Span("title", "t", 1, 5)]) == [1, 2, 3, 4, 4.98]
