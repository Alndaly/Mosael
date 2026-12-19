"""多边形裁切、描边、擦除、画布底色(ADR 0128)在**真的 ffmpeg 输出**里是什么样 —— 逐像素看,不看滤镜串。"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from PIL import Image

from app.core.config import settings
from app.media.render_executor import _with_filter_script, build_ffmpeg_command
from app.media.render_plan import RenderPlan, build_render_plan

PAPER = "#f1f2f6"
RED, INK = (255, 0, 0), (22, 21, 28)


def _close(pixel: tuple[int, ...], want: tuple[int, int, int], slack: int = 12) -> bool:
    return all(abs(a - b) <= slack for a, b in zip(pixel[:3], want))


def _red_clip_plan(tmp_path: Path, effects: dict, size: tuple[int, int] = (320, 180), **clip) -> RenderPlan:
    """320×180 的画布上,0.5–2.5 秒放一张纯红图(尺寸 `size`)。"""
    source = tmp_path / "red.png"
    Image.new("RGB", size, RED).save(source)
    return build_render_plan(
        sequence_id="s", revision=1, width=320, height=180, fps=30, background=PAPER,
        clips=[], assets={"a": {"file_key": str(source)}},
        overlay_clips=[{"id": "c", "asset_id": "a", "timeline_start": 0.5, "src_in": 0, "src_out": 2, "effects": effects, **clip}],
    )


def _frame(tmp_path: Path, effects: dict, at: float = 0.0, **clip) -> Image.Image:
    """导出整条,取 `at` 秒那一帧。"""
    film, still = tmp_path / "out.mp4", tmp_path / "frame.png"
    command = _with_filter_script(build_ffmpeg_command(_red_clip_plan(tmp_path, effects, **clip), Path, film), tmp_path)
    done = subprocess.run(command, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-2000:]
    subprocess.run([settings.ffmpeg, "-y", "-v", "error", "-i", str(film), "-vf", f"select=gte(t\\,{at - 0.001})", "-frames:v", "1", str(still)], check=True)
    return Image.open(still).convert("RGB")


def test_the_background_is_the_exact_colour_where_nothing_covers_it(tmp_path: Path) -> None:
    frame = _frame(tmp_path, {}, at=0.0)
    assert _close(frame.getpixel((160, 90)), (0xF1, 0xF2, 0xF6), slack=2)


def test_a_polygon_cuts_the_picture_and_the_border_runs_inside_it(tmp_path: Path) -> None:
    effects = {"appearance": {
        "mask": {"shape": "polygon", "points": [[0.25, 0.25], [0.75, 0.25], [0.75, 0.75], [0.25, 0.75]]},
        "border": {"enabled": True, "color": "#16151c", "width": 10},
    }}
    frame = _frame(tmp_path, effects, at=1.0)
    assert _close(frame.getpixel((160, 90)), RED)  # 正中
    assert _close(frame.getpixel((85, 90)), INK)  # 左边线在形状里面:80 起 10 像素
    assert _close(frame.getpixel((72, 90)), (0xF1, 0xF2, 0xF6))  # 形状外面露出画布


def test_polygon_points_are_in_the_pictures_own_coordinates(tmp_path: Path) -> None:
    """竖图进横画幅:先铺满、保持自己的宽高比,再按自己的坐标裁 —— 上半张在画面上方外面。"""
    effects = {"appearance": {"mask": {"shape": "polygon", "points": [[0, 0.5], [1, 0.5], [1, 1], [0, 1]]}}}
    frame = _frame(tmp_path, effects, at=1.0, size=(160, 320))
    assert _close(frame.getpixel((160, 80)), (0xF1, 0xF2, 0xF6)) and _close(frame.getpixel((160, 100)), RED)


@pytest.mark.parametrize(("key", "at", "left_shown"), [("wipe_in", 0.75, True), ("wipe_out", 2.25, False)])
def test_a_wipe_reveals_then_hides_from_the_same_side(tmp_path: Path, key: str, at: float, left_shown: bool) -> None:
    """片段 0.5–2.5 秒,擦 0.5 秒:到一半时分界线正好在画面中间。"""
    frame = _frame(tmp_path, {key: {"duration": 0.5, "angle": 0}}, at=at)
    left, right = frame.getpixel((60, 90)), frame.getpixel((260, 90))
    shown, hidden = (left, right) if left_shown else (right, left)
    assert _close(shown, RED) and _close(hidden, (0xF1, 0xF2, 0xF6))


def test_a_single_grabbed_frame_is_wiped_like_the_film(tmp_path: Path) -> None:
    """取一帧时只渲那一截(从片段中间开始):擦到哪儿了要和成片里同一刻一样。"""
    plan = _red_clip_plan(tmp_path, {"wipe_out": {"duration": 0.5, "angle": 0}})
    still = tmp_path / "still.png"
    done = subprocess.run(build_ffmpeg_command(plan, Path, still, still_at=2.25), capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-2000:]
    frame = Image.open(still).convert("RGB")
    assert _close(frame.getpixel((60, 90)), (0xF1, 0xF2, 0xF6)) and _close(frame.getpixel((260, 90)), RED)


def test_a_wiped_clip_is_whole_outside_the_wipe(tmp_path: Path) -> None:
    frame = _frame(tmp_path, {"wipe_in": {"duration": 0.3, "angle": 15}, "wipe_out": {"duration": 0.3, "angle": 15}}, at=1.5)
    assert all(_close(frame.getpixel(point), RED) for point in ((4, 4), (315, 4), (4, 175), (315, 175)))


def test_hundreds_of_keyframes_still_render(tmp_path: Path) -> None:
    """ffmpeg 的表达式最多嵌 100 层:镜头烘成的几百个关键帧此前让导出直接失败(Invalid argument)。"""
    keyframes = [{"t": i / 400, "scale": 0.5 + 0.2 * (i % 2), "x": i / 800} for i in range(401)]
    frame = _frame(tmp_path, {}, at=0.5, transform={"keyframes": keyframes})
    assert _close(frame.getpixel((160, 90)), RED)


def test_the_upper_track_covers_the_lower_one_whenever_they_start(tmp_path: Path) -> None:
    """叠放次序看轨道,不看谁先开始:上层的小图先出来,下层的大图后开始,也不能盖住它。"""
    small, large = tmp_path / "ink.png", tmp_path / "red.png"
    Image.new("RGB", (320, 180), INK).save(small)
    Image.new("RGB", (320, 180), RED).save(large)
    plan = build_render_plan(
        sequence_id="s", revision=1, width=320, height=180, fps=30, clips=[],
        assets={"small": {"file_key": str(small)}, "large": {"file_key": str(large)}},
        overlay_clips=[
            {"id": "below", "asset_id": "large", "timeline_start": 1, "src_in": 0, "src_out": 1},
            {"id": "above", "asset_id": "small", "timeline_start": 0, "src_in": 0, "src_out": 2, "transform": {"scale": 0.3}},
        ],
    )
    assert [item.start for item in plan.overlays] == [1, 0]
    film, still = tmp_path / "out.mp4", tmp_path / "frame.png"
    subprocess.run(build_ffmpeg_command(plan, Path, film), check=True, capture_output=True)
    subprocess.run([settings.ffmpeg, "-y", "-v", "error", "-ss", "1.5", "-i", str(film), "-frames:v", "1", str(still)], check=True)
    frame = Image.open(still).convert("RGB")
    assert _close(frame.getpixel((160, 90)), INK) and _close(frame.getpixel((20, 20)), RED)


def _zooming_out_widths(tmp_path: Path, start: float, speed: float) -> list[int]:
    """一段 10fps 的纯红视频在上层从 1 缩到 0.2,逐帧量它在成片里多宽(从片段第一帧到最后一帧)。"""
    source = tmp_path / "slow.mp4"
    subprocess.run([settings.ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "color=red:s=320x180:r=10:d=2", "-pix_fmt", "yuv420p", str(source)], check=True)
    plan = build_render_plan(
        sequence_id="s", revision=1, width=320, height=180, fps=30, clips=[], assets={"a": {"file_key": str(source)}},
        overlay_clips=[{"id": "c", "asset_id": "a", "timeline_start": start, "src_in": 0, "src_out": speed, "speed": speed,
                        "transform": {"keyframes": [{"t": 0, "scale": 1}, {"t": 1, "scale": 0.2}]}}],
    )
    film = tmp_path / "out.mp4"
    subprocess.run(build_ffmpeg_command(plan, Path, film), check=True, capture_output=True)
    raw = subprocess.run([settings.ffmpeg, "-v", "error", "-i", str(film), "-vf", "format=rgb24,crop=320:1:0:90", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         check=True, capture_output=True).stdout
    rows = [raw[at:at + 960] for at in range(0, len(raw), 960)]
    first = round(start * 30)
    return [sum(row[x] > 128 for x in range(0, 960, 3)) for row in rows[first:first + 30]]


@pytest.mark.parametrize(("start", "speed"), [(0.5, 1.0), (0.5, 0.6), (0.71, 1.0)])
def test_a_low_frame_rate_clip_zooms_on_every_output_frame(tmp_path: Path, start: float, speed: float) -> None:
    """缩放按成片的帧走,不按素材自己的帧:素材 10fps(再放慢就更少)时,大小不能三帧才变一次、和位置、和同组别的片段错开。"""
    widths = _zooming_out_widths(tmp_path, start, speed)
    offset = round(start * 30) / 30 - start  # 起点不在帧格上时,第一帧在片段里已经走了这么多
    assert widths == pytest.approx([320 * (1 - 0.8 * (k / 30 + offset)) for k in range(30)], abs=3)
