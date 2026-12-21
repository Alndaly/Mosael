"""成片里的画面:该在哪一帧出现、画成什么样。全部真画一遍、逐像素看。

画法本身(取样、摆放、文字排版)是前端的,它的规则由前端的用例钉住;这里看的是**从时间线到成片**这一整条:计划里的东西
有没有到页面、素材取得对不对、解码和编码动没动颜色、成片的第 k 帧是不是时间线上的第 k 帧。
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.media.film import render as film_render
from tests.film_timeline import clip, draws_film, film, frame_times, frames, make, picture, probe, still, stills, subtitles, timeline, video
from tests.font_files import triangle_font

pytestmark = draws_film

RED, INK, PAPER, GREEN, ORANGE = (200, 40, 40), (22, 21, 28), (0xF1, 0xF2, 0xF6), (60, 160, 90), (226, 86, 42)
ON_PAPER = {"background": "#f1f2f6"}
#: 一次 8 位 YUV 往返的误差。颜色的系数用错时差 8 以上。
SLACK = 4


def is_color(pixel: np.ndarray, color: tuple[int, int, int], slack: int = SLACK) -> bool:
    return bool(np.abs(pixel - color).max() <= slack)


def box(shown: np.ndarray) -> tuple[int, int, int, int]:
    """(左, 上, 宽, 高)。"""
    ys, xs = np.nonzero(shown)
    assert len(xs), "画面上找不到"
    return int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)


def near(frame: np.ndarray, color: tuple[int, int, int]) -> np.ndarray:
    return np.abs(frame - color).max(axis=2) < 60


def plain_video(target: Path, color: tuple[int, int, int], size: tuple[int, int]) -> None:
    """10fps、2 秒的纯色视频。"""
    picture(target.with_suffix(".png"), color, size)
    make(target, "-loop", "1", "-framerate", "10", "-t", "2", "-i", str(target.with_suffix(".png")),
         "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-crf", "8")


# ---- 第 k 帧就是时间线上的第 k 帧 ----

def test_every_frame_shows_the_moment_it_stands_for(tmp_path: Path) -> None:
    """四十段,长短都不在帧格上,从素材的各处剪来。成片的每一帧都是时间线那一刻的那一帧:不多、不少、不往后漂。"""
    #: 素材第 n 帧的序号写在画面里:左半边的灰度是 n 的低四位,右半边是高四位。
    make(tmp_path / "counter.mp4", "-f", "lavfi", "-i",
         "color=black:s=64x36:r=25:d=8,geq=lum='16+14*if(lt(X,32),mod(N,16),floor(N/16))':cb=128:cr=128", "-crf", "4",
         "-pix_fmt", "yuv420p", "-color_range", "tv", "-colorspace", "bt709")
    clips, at = [], 0.0
    for index in range(40):
        seconds = 0.13 + 0.037 * (index % 5)
        clips.append(clip(f"c{index}", at, seconds, src_in=(index * 0.73) % 6, asset_id="a"))
        at += seconds
    shown = frames(film(timeline(video(*clips), assets={"a": "counter.mp4"}, size=(64, 36), fps=30, crf=1), tmp_path))
    assert len(shown) == math.ceil(at * 30 - 1e-6)
    wrong = []
    for index, frame in enumerate(shown):
        #: 归哪一段看这一帧的中点(四舍五入到最近的剪口),画素材的哪一刻看这一帧开始的时候(差 1 毫秒以内算同一刻)。
        begins, middle = index / 30, (index + 0.5) / 30 - 1e-6
        playing = next(one for one in clips if one["timeline_start"] <= middle < one["timeline_start"] + one["src_out"] - one["src_in"])
        expected = math.floor((playing["src_in"] + max(0.0, begins - playing["timeline_start"]) + 1e-3) * 25)
        low, high = (round(frame[18, x].mean() * 219 / 255 / 14) for x in (16, 48))
        if low + 16 * high != expected:
            wrong.append((index, low + 16 * high, expected))
    assert not wrong


def test_the_film_is_the_same_however_it_is_split(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """几张页各画一截再接起来:接缝上的帧不重、不漏,间隔也均匀。"""
    picture(tmp_path / "dot.png", "white", (40, 40))
    moving = {"scale": 0.2, "keyframes": [{"t": 0, "x": -0.8, "scale": 0.2}, {"t": 1, "x": 0.8, "scale": 0.2}]}
    plan = timeline(video(clip("c", 0, 4, asset_id="a", transform=moving)), assets={"a": "dot.png"}, fps=30)
    (tmp_path / "parts").mkdir()
    monkeypatch.setattr(film_render, "_SHORTEST_PART", 10)
    in_parts = film(plan, tmp_path)
    in_parts = in_parts.rename(tmp_path / "parts.mp4")
    monkeypatch.setattr(film_render, "_MOST_PAGES", 1)
    whole = film(plan, tmp_path)

    def where(file: Path) -> list[float]:
        return [float(np.nonzero(frame[90].mean(axis=1) > 128)[0].mean()) for frame in frames(file)]

    assert len(where(whole)) == 120
    assert where(in_parts) == pytest.approx(where(whole), abs=0.6)
    times = [float(one) for one in frame_times(in_parts)]
    assert times == pytest.approx([index / 30 for index in range(120)], abs=1e-3)


def test_a_clip_owns_its_first_frame_and_not_the_one_after_its_last(tmp_path: Path) -> None:
    """相邻两段的交界帧只属于后一段。花字、字幕、上层画面同一条规则。"""
    for name, color in (("red", RED), ("green", GREEN)):
        picture(tmp_path / f"{name}.png", color)
    plan = timeline(
        subtitles(clip("s1", 0, 0.5, text_override="字"), clip("s2", 0.5, 0.5, text_override="字字字字字字")),
        video(clip("a", 0, 0.5, asset_id="red"), clip("b", 0.5, 0.3, asset_id="green")),
        assets={"red": "red.png", "green": "green.png"}, reframe=ON_PAPER, subtitle_style={"font_size": 20},
    )
    shown = frames(film(plan, tmp_path))
    assert [next(name for name, color in (("red", RED), ("green", GREEN), ("paper", PAPER)) if is_color(one[20, 160], color)) for one in shown] \
        == ["red"] * 5 + ["green"] * 3 + ["paper"] * 2
    widths = [box(np.abs(one[130:] - one[125, 5]).max(axis=2) > 40)[2] for one in shown]
    assert max(widths[:5]) * 2 < min(widths[5:])


def test_letters_coming_in_never_blink(tmp_path: Path) -> None:
    """逐字入场:墨迹只增不减,停住之后一动不动。"""
    animated = {"text_style": {"font_size": 60, "color": "#ffffff"}, "text_animation": {"in": {"id": "stamp", "duration": 0.6}}}
    plan = timeline(video(clip("t", 0.45, 1.2, text_override="一个人,", effects=animated)), fps=30)
    ink = [int((frame.mean(axis=2) > 128).sum()) for frame in frames(film(plan, tmp_path))]
    first = next(index for index, amount in enumerate(ink) if amount)
    assert first in (13, 14, 15)
    settled = ink[-1]
    assert min(ink[first + 20:]) > 0.97 * settled
    assert all(amount > 0 for amount in ink[first:])


def test_letters_already_there_stand_still_while_the_rest_come_in(tmp_path: Path) -> None:
    """「AVA,To」的字距紧挨着:后面的字还在路上时,前面落定的字一个像素都不挪。"""
    animated = {"text_style": {"font_size": 60, "color": "#ffffff"}, "text_animation": {"in": {"id": "char-rise", "duration": 1.2}}}
    plan = timeline(video(clip("t", 0, 3, text_override="AVA,To wait", effects=animated)), fps=30)
    *coming, settled = stills(plan, tmp_path, [0.5, 0.6, 0.7, 0.8, 0.9, 2.5])
    left, _top, width, _height = box(settled.mean(axis=2) > 128)
    already_there = slice(left, left + width // 6)
    assert (settled[:, already_there].mean(axis=2) > 128).sum() > 100
    for frame in coming:
        assert np.abs(frame[:, already_there].astype(int) - settled[:, already_there]).max() <= 100


def test_ink_reaching_out_of_its_line_is_not_cut_off(tmp_path: Path) -> None:
    """行高压到 1 时,g、y 的下半截伸出行框:照样要画全,和行高宽松时一样高。"""
    def ink_height(line_height: float) -> int:
        style = {"font_size": 90, "color": "#ffffff", "line_height": line_height}
        plan = timeline(video(clip("t", 0, 1, text_override="gypsy,", effects={"text_style": style})))
        return box(still(plan, tmp_path, 0.5).mean(axis=2) > 128)[3]

    assert ink_height(1.0) == pytest.approx(ink_height(1.6), abs=2)


# ---- 摆在哪儿 ----

@pytest.mark.parametrize(("fill_mode", "expected"), [("cover", (0, 0, 320, 180)), ("contain", (109, 0, 101, 180)), ("blur", (109, 0, 101, 180))])
def test_a_tall_clip_fills_a_wide_frame_the_way_it_is_told(tmp_path: Path, fill_mode: str, expected: tuple) -> None:
    """打了关键帧、什么都没变的片段和没打的画得一样。"""
    plain_video(tmp_path / "tall.mp4", RED, (90, 160))
    held = {"keyframes": [{"t": 0, "scale": 1}, {"t": 1, "scale": 1}]}
    for transform in ({}, held):
        shown = still(
            timeline(video(clip("c", 0, 2, asset_id="a", transform=transform)), assets={"a": "tall.mp4"}, reframe={"fill_mode": fill_mode}),
            tmp_path, 1.0,
        )
        assert is_color(shown[90, 160], RED, 6)
        side = shown[90, 20]
        assert is_color(side, RED, 6) if fill_mode == "cover" else is_color(side, (0, 0, 0), 2) if fill_mode == "contain" else side[0] > side[1] + 20
        if fill_mode != "blur":
            assert box(near(shown, RED)) == pytest.approx(expected, abs=2)


@pytest.mark.parametrize("appearance", [{}, {"shadow": {"enabled": True, "opacity": 0.0}}, {"mask": {"shape": "rounded", "radius": 0.02}}])
def test_a_tall_picture_in_picture_stays_tall(tmp_path: Path, appearance: dict) -> None:
    picture(tmp_path / "tall.png", RED, (90, 160))
    placed = clip("c", 0, 1, asset_id="a", transform={"scale": 0.3}, effects={"appearance": appearance})
    assert box(near(still(timeline(video(placed), assets={"a": "tall.png"}), tmp_path, 0.5), RED))[2:] == pytest.approx((96, 171), abs=2)


def test_the_upper_track_covers_the_lower_one_whenever_they_start(tmp_path: Path) -> None:
    """叠放次序看轨道,不看谁先开始:上层的小图先出来,下层的大图后开始,也不能盖住它。"""
    picture(tmp_path / "ink.png", INK)
    picture(tmp_path / "red.png", RED)
    plan = timeline(
        video(clip("above", 0, 2, asset_id="ink", transform={"scale": 0.3})), video(clip("below", 1, 1, asset_id="red")),
        assets={"ink": "ink.png", "red": "red.png"},
    )
    shown = still(plan, tmp_path, 1.5)
    assert is_color(shown[90, 160], INK) and is_color(shown[10, 10], RED)


def test_moving_things_glide_between_pixels(tmp_path: Path) -> None:
    """慢推带旋转:四个白点每一帧都落在曲线说的小数位置上,不跟着整数像素一格一格地抖。"""
    dots, radius, (width, height) = ((120, 70), (360, 70), (120, 200), (360, 200)), 14, (480, 270)
    big = Image.new("L", (width * 8, height * 8), 0)
    for x, y in dots:
        ImageDraw.Draw(big).ellipse([(x - radius) * 8, (y - radius) * 8, (x + radius) * 8 - 1, (y + radius) * 8 - 1], fill=255)
    big.resize((width, height), Image.Resampling.BOX).convert("RGB").save(tmp_path / "dots.png")
    begins, ends = {"scale": 0.55, "x": 0.0, "y": 0.04, "rotation": 0.0}, {"scale": 0.7, "x": 0.06, "y": -0.02, "rotation": 17.0}
    plan = timeline(
        video(clip("c", 0, 2, asset_id="a", transform={"keyframes": [{"t": 0, **begins}, {"t": 1, **ends}]})),
        assets={"a": "dots.png"}, size=(width, height), fps=30,
    )
    times = [index / 30 for index in range(0, 60, 7)]
    ys, xs = np.mgrid[0:height, 0:width] + 0.5
    for moment, frame in zip(times, stills(plan, tmp_path, times), strict=True):
        now = {key: begins[key] + (ends[key] - begins[key]) * moment / 2 for key in begins}
        turn = math.radians(now["rotation"])
        for x, y in dots:
            dx, dy = (x - width / 2) * now["scale"], (y - height / 2) * now["scale"]
            expected_x = (0.5 + now["x"] / 2) * width + dx * math.cos(turn) - dy * math.sin(turn)
            expected_y = (0.5 + now["y"] / 2) * height + dx * math.sin(turn) + dy * math.cos(turn)
            light = frame.mean(axis=2) * ((xs - expected_x) ** 2 + (ys - expected_y) ** 2 < 20 ** 2)
            assert (light * xs).sum() / light.sum() == pytest.approx(expected_x, abs=0.15)
            assert (light * ys).sum() / light.sum() == pytest.approx(expected_y, abs=0.15)


def test_a_low_frame_rate_clip_zooms_on_every_output_frame(tmp_path: Path) -> None:
    """素材 10fps 又放慢了:大小照样每帧都变。"""
    plain_video(tmp_path / "slow.mp4", RED, (320, 180))
    zoom = {"keyframes": [{"t": 0, "scale": 1}, {"t": 1, "scale": 0.2}]}
    plan = timeline(video(clip("c", 0, 1, asset_id="a", speed=0.6, transform=zoom)), assets={"a": "slow.mp4"}, fps=30)
    widths = [int(near(frame, RED)[90].sum()) for frame in frames(film(plan, tmp_path))]
    assert widths == pytest.approx([320 * (1 - 0.8 * index / 30) for index in range(30)], abs=3)


# ---- 形状、擦除、底色 ----

def _red_card(tmp_path: Path, effects: dict, at: float, size: tuple[int, int] = (320, 180)) -> np.ndarray:
    """纸色画布上,0.5–2.5 秒放一张红图。"""
    picture(tmp_path / "red.png", RED, size)
    return still(timeline(video(clip("c", 0.5, 2, asset_id="a", effects=effects)), assets={"a": "red.png"}, reframe=ON_PAPER), tmp_path, at)


def test_where_nothing_covers_it_the_canvas_colour_is_exact(tmp_path: Path) -> None:
    assert is_color(_red_card(tmp_path, {}, 0.0)[90, 160], PAPER, 0)


def test_a_polygon_cuts_the_picture_and_the_border_runs_inside_it(tmp_path: Path) -> None:
    shape = {"shape": "polygon", "points": [[0.25, 0.25], [0.75, 0.25], [0.75, 0.75], [0.25, 0.75]]}
    shown = _red_card(tmp_path, {"appearance": {"mask": shape, "border": {"enabled": True, "color": "#16151c", "width": 10}}}, 1.0)
    assert is_color(shown[90, 160], RED) and is_color(shown[90, 85], INK) and is_color(shown[90, 72], PAPER)


@pytest.mark.parametrize(("key", "at", "left_shown"), [("wipe_in", 0.75, True), ("wipe_out", 2.25, False)])
def test_a_wipe_reveals_then_hides_from_the_same_side(tmp_path: Path, key: str, at: float, left_shown: bool) -> None:
    shown = _red_card(tmp_path, {key: {"duration": 0.5, "angle": 0}}, at)
    left, right = shown[90, 60], shown[90, 260]
    assert is_color(left if left_shown else right, RED) and is_color(right if left_shown else left, PAPER)


def test_a_fading_clip_lets_the_canvas_through(tmp_path: Path) -> None:
    halfway = _red_card(tmp_path, {"fade_in_visual": 1.0, "fade_in": 1.0}, 1.0)[90, 160]
    assert is_color(halfway, RED) or is_color(halfway, tuple((np.array(RED) + PAPER) // 2), 8)


# ---- 颜色 ----

def _colour_source(folder: Path, name: str, color: tuple[int, int, int]) -> str:
    """`.png` / `.jpg` / `tagged.mp4`(写明 BT.709)/ `untagged.mp4`(同样的数,没写标记)/ `sd.mp4`(写明 BT.601)。"""
    file, plain = f"{color[0]}-{name}", folder / f"{color[0]}.png"
    picture(plain, color)
    if not name.endswith(".mp4"):
        Image.open(plain).save(folder / file, quality=98)
        return file
    matrix = "bt601" if name == "sd.mp4" else "bt709"
    tags = {"tagged.mp4": ["-colorspace", "bt709", "-color_range", "tv"], "sd.mp4": ["-colorspace", "smpte170m", "-color_range", "tv"]}
    make(folder / file, "-loop", "1", "-i", str(plain), "-t", "1", "-r", "30", "-crf", "8",
         "-vf", f"scale=out_color_matrix={matrix}:out_range=tv,format=yuv420p", *tags.get(name, []))
    return file


@pytest.mark.parametrize("name", ["image.png", "image.jpg", "tagged.mp4", "untagged.mp4", "sd.mp4"])
def test_a_film_keeps_its_colours_whatever_it_starts_with(tmp_path: Path, name: str) -> None:
    """底轨一种、上层一种,都是这一类素材。成片写明 BT.709,颜色和素材一样。"""
    assets = {"base": _colour_source(tmp_path, name, GREEN), "upper": _colour_source(tmp_path, name, ORANGE)}
    plan = timeline(
        video(clip("u", 0, 1, asset_id="upper", transform={"scale": 0.5, "x": -0.5})), video(clip("b", 0, 1, asset_id="base")), assets=assets, fps=30,
    )
    made = film(plan, tmp_path)
    assert probe(made, "stream=pix_fmt,color_range,color_space")[:3] == ["yuv420p", "tv", "bt709"]
    shown = frames(made)[15]
    assert is_color(shown[20, 280], GREEN, 6) and is_color(shown[90, 80], ORANGE, 6), (shown[20, 280], shown[90, 80])


def test_a_picture_the_same_colour_as_the_canvas_leaves_no_seam(tmp_path: Path) -> None:
    """自带浅灰底的图标放在同色画布上,不管动不动都看不出边界。"""
    plate = (240, 242, 246)
    picture(tmp_path / "icon.png", plate)
    growing = {"keyframes": [{"t": 0, "scale": 0.4}, {"t": 1, "scale": 0.6}]}
    shown = still(timeline(video(clip("c", 0, 1, asset_id="a", transform=growing)), assets={"a": "icon.png"}, reframe={"background": "#f0f2f6"}), tmp_path, 0.5)
    assert np.abs(shown - plate).max() <= 1


def test_a_lut_and_the_manual_grade_reach_the_film(tmp_path: Path) -> None:
    """LUT 文件从素材库到页面;换掉红和蓝的那一张一眼就看得出有没有用上。"""
    picture(tmp_path / "red.png", RED)
    steps = [(r, g, b) for b in (0, 1) for g in (0, 1) for r in (0, 1)]
    (tmp_path / "swap.cube").write_text("LUT_3D_SIZE 2\n" + "".join(f"{b} {g} {r}\n" for r, g, b in steps), encoding="utf-8")
    graded = clip("c", 0, 1, asset_id="a", effects={"color": {"lut": "swap"}})
    shown = still(timeline(video(graded), assets={"a": "red.png"}, luts={"swap": "swap.cube"}), tmp_path, 0.5)
    assert is_color(shown[90, 160], RED[::-1], 6)


def test_a_look_from_the_library_changes_the_picture(tmp_path: Path) -> None:
    from app.media import looks

    picture(tmp_path / "red.png", RED)
    mono = next(look for look in looks.catalog().view()["looks"] if "mono" in look["id"] or "bw" in look["id"])
    shown = still(timeline(video(clip("c", 0, 1, asset_id="a", effects={"look": {"id": mono["id"], "intensity": 1}})), assets={"a": "red.png"}), tmp_path, 0.5)
    middle = shown[70:110, 140:180].mean(axis=(0, 1))
    assert middle.max() - middle.min() < 25


# ---- 文字 ----

def test_two_subtitle_tracks_make_one_box_like_two_lines_on_one_track(tmp_path: Path) -> None:
    """双语:原文一条轨、译文一条轨,和一条轨里写两行是同一个画面 —— 两行都在样式指定的那一头,先建的那条在上。"""
    picture(tmp_path / "green.png", GREEN, (640, 360))
    base = video(clip("g", 0, 1, asset_id="g"))

    def shown(position: str, *tracks: dict) -> np.ndarray:
        style = {"box": None, "anchor": position, "y": 0.84 if position == "bottom" else -0.84, "font_size": 24}
        return still(timeline(base, *tracks, assets={"g": "green.png"}, size=(640, 360), subtitle_style=style), tmp_path, 0.5)

    for position in ("bottom", "top"):
        two = shown(position, subtitles(clip("zh", 0, 1, text_override="字字")), subtitles(clip("en", 0, 1, text_override="字字字字字字")))
        one = shown(position, subtitles(clip("both", 0, 1, text_override="字字\n字字字字字字")))
        assert (two != one).sum() == 0
        left, top, width, height = box(np.abs(two - GREEN).max(axis=2) > 60)
        assert (top > 180) if position == "bottom" else (top + height < 180)
        first_line = box(np.abs(two[top:top + height // 2] - GREEN).max(axis=2) > 60)[2]
        assert first_line < width / 2


def test_text_is_drawn_in_the_uploaded_font(tmp_path: Path) -> None:
    """上传的字体里「A」是一个实心三角形。"""
    (tmp_path / "studio.ttf").write_bytes(triangle_font("Studio"))

    def shown(family: str) -> np.ndarray:
        style = {"font_size": 120, "color": "#ffffff", "font_family": family, "bold": False}
        plan = timeline(video(clip("t", 0, 1, text_override="A", effects={"text_style": style})), fonts={"Studio": "studio.ttf"})
        return still(plan, tmp_path, 0.5).mean(axis=2) > 128

    drawn, plain = shown("Studio"), shown("")
    _left, _top, width, height = box(drawn)
    assert drawn.sum() == pytest.approx(width * height / 2, rel=0.1)
    assert (drawn != plain).sum() > 500


@pytest.mark.parametrize(("size", "text"), [((720, 1280), "AI-generated"), ((1920, 1080), "AI 生成")], ids=["竖屏", "横屏"])
@pytest.mark.parametrize("background", ["black", "white"])
def test_the_ai_label_is_readable_and_hugs_the_corners(tmp_path: Path, size: tuple[int, int], text: str, background: str) -> None:
    """标识压在纯黑、纯白上都读得出;片头那块在左上、角标在右上,都按边距贴边,不压画面中间的人脸,也不互相撞。"""
    width, height = size
    picture(tmp_path / "a.png", background, (64, 64))
    plan = timeline(video(clip("c", 0, 5, asset_id="a")), assets={"a": "a.png"}, size=size, ai_label=text)
    opening, corner = plan.ai_labels
    assert (opening.placement, corner.placement) == ("top_left", "top_right") and opening.font_size > corner.font_size
    early, late = (frame.mean(axis=2) for frame in stills(plan, tmp_path, [1.0, 4.0]))
    canvas = 0 if background == "black" else 255
    regions = {"left": (opening, early[:, :width // 2]), "right": (corner, late[:, width // 2:])}
    for side, (label, region) in regions.items():
        left, top, wide, high = box(np.abs(region - canvas) > 40)
        bright = (region[top:top + high, left:left + wide] > 200).sum()
        assert bright >= 0.08 * label.font_size ** 2 * len(text.replace(" ", "")), "白字太少,读不出"
        assert top + high < height * 0.15
        if background == "white":
            tolerance = max(3, label.font_size * 0.15)
            assert top == pytest.approx(label.margin, abs=tolerance)
            gap = left if side == "left" else region.shape[1] - left - wide
            assert gap == pytest.approx(label.margin, abs=tolerance)
            assert (region[top:top + high, left:left + wide] < 160).mean() > 0.3, "白底上没有底框,字融进画面里了"
    assert np.abs(late[:, :width // 2] - canvas).max() < 10, "片头那块没有下去"


# ---- 换个尺寸、只取一帧 ----

def _busy_plan(tmp_path: Path, **output):
    make(tmp_path / "v.mp4", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=2", "-crf", "8", "-pix_fmt", "yuv420p")
    picture(tmp_path / "card.png", ORANGE, (300, 200))
    card = clip("card", 0.3, 1.5, asset_id="card", transform={"scale": 0.3, "x": 0.5, "y": -0.4}, effects={
        "appearance": {"shadow": {"enabled": True, "color": "#000000", "blur": 20, "offset_x": 10, "offset_y": 10, "opacity": 0.8}},
    })
    title = clip("t", 0.2, 1.6, text_override="标题", effects={"text_style": {"font_size": 70, "stroke_width": 6, "shadow": 8}})
    return timeline(
        video(title), video(card), video(clip("v", 0, 2, asset_id="v")), subtitles(clip("s", 0, 2, text_override="一句字幕")),
        assets={"v": "v.mp4", "card": "card.png"}, size=(640, 360), fps=30, **output,
    )


def test_a_still_is_the_frame_the_film_has_there(tmp_path: Path) -> None:
    plan = _busy_plan(tmp_path, crf=1)
    shown = frames(film(plan, tmp_path))[36]
    assert np.abs(shown - still(plan, tmp_path, 36.5 / 30 - 1e-6)).mean() < 2.5


def test_exporting_smaller_shrinks_everything_together(tmp_path: Path) -> None:
    """字号、描边、投影都是按序列画幅记的:导出小一半,整个画面就是缩小一半的同一个画面。"""
    full = frames(film(_busy_plan(tmp_path, crf=1), tmp_path))[36]
    half = frames(film(_busy_plan(tmp_path, width=320, height=180, crf=1), tmp_path))[36]
    shrunk = np.asarray(Image.fromarray(full.astype(np.uint8)).resize((320, 180), Image.Resampling.BOX)).astype(int)
    assert half.shape == (180, 320, 3)
    assert np.abs(half - shrunk).mean() < 5


@draws_film
def test_a_sped_up_clip_on_an_upper_track_keeps_its_look_and_fades_out(tmp_path: Path) -> None:
    """两倍速:素材第 2 秒的换色在第 1 秒看到;套着黑白、最后半秒淡出,播完露出画布。"""
    make(tmp_path / "a.mp4", "-f", "lavfi", "-i", "color=red:s=64x36:r=20:d=2", "-f", "lavfi", "-i", "color=yellow:s=64x36:r=20:d=2",
         "-filter_complex", "concat", "-pix_fmt", "yuv420p")
    effects = {"look": {"id": "bw", "intensity": 1.0}, "video_fade_out": 0.5}
    plan = timeline(video(clip("c", 1, 2, asset_id="a", speed=2, effects=effects)), assets={"a": "a.mp4"}, fps=20)
    before, red, yellow, fading, after = (frame[90, 160] for frame in stills(plan, tmp_path, [0.5, 1.5, 2.25, 2.8, 3.0]))
    assert before.max() == after.max() == 0
    assert np.ptp(red) <= 3 and np.ptp(yellow) <= 3, "黑白"
    assert yellow[0] > red[0] + 60
    assert fading[0] < yellow[0] * 0.7
