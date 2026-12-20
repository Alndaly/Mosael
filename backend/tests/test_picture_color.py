"""写出去的画面颜色不变:成片按 BT.709 编码并写明,JPEG 按 JFIF 的约定编码。全部真跑 ffmpeg 看像素。"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from PIL import Image

from app.core.config import settings
from app.domain.shots.frames import _grab
from app.media.filmstrip import _make
from app.media.inspection import extract_preview_frames
from app.media.render_executor import _filter_graph, build_ffmpeg_command, render_still
from app.media.render_plan import build_render_plan
from app.media.still import grab_frame

GREEN, ORANGE = (60, 160, 90), (226, 86, 42)
#: 一次 8 位 YUV 往返的误差。系数用错时差 8 以上。
SLACK = 4
SIZE = (320, 180)
POLYGON = {"appearance": {"mask": {"shape": "polygon", "points": [[0, 0], [1, 0], [1, 1], [0, 1]]}}}
SHADOW = {"appearance": {"shadow": {"enabled": True, "color": "#000000", "blur": 2, "offset_x": 0, "offset_y": 0, "opacity": 0.5}}}


def _run(*args: str) -> bytes:
    done = subprocess.run([settings.ffmpeg, "-y", "-v", "error", *args], capture_output=True)
    assert done.returncode == 0, done.stderr.decode()[-1500:]
    return done.stdout


def _source(tmp_path: Path, name: str, color: tuple[int, int, int]) -> Path:
    """`image.png` / `image.jpg` / `tagged.mp4`(写明 BT.709)/ `untagged.mp4`(同样的数,没写标记)/ `sd.mp4`(写明 BT.601)。"""
    target = tmp_path / f"{color[0]}-{name}"
    still = tmp_path / f"{color[0]}-source.png"
    Image.new("RGB", SIZE, color).save(still)
    if name.startswith("image"):
        Image.open(still).save(target, quality=98)
        return target
    matrix = "bt601" if name == "sd.mp4" else "bt709"
    tags = {"tagged.mp4": ["-colorspace", "bt709", "-color_range", "tv"], "sd.mp4": ["-colorspace", "smpte170m", "-color_range", "tv"]}
    _run("-loop", "1", "-i", str(still), "-t", "1", "-r", "30", "-crf", "8",
         "-vf", f"scale=out_color_matrix={matrix}:out_range=tv,format=yuv420p", *tags.get(name, []), str(target))
    return target


def _plan(tmp_path: Path, base: str | None, upper: str, effects: dict):
    """底轨 `base`(None = 空档,露出画布),上层一块四分之一大的橙色在左边。"""
    assets = {"upper": {"file_key": str(_source(tmp_path, upper, ORANGE))}}
    clips = []
    if base:
        assets["base"] = {"file_key": str(_source(tmp_path, base, GREEN))}
        clips = [{"id": "b", "asset_id": "base", "timeline_start": 0, "src_in": 0, "src_out": 1}]
    return build_render_plan(
        sequence_id="s", revision=1, width=SIZE[0], height=SIZE[1], fps=30, background="#3ca05a", clips=clips, assets=assets,
        overlay_clips=[{"id": "u", "asset_id": "upper", "timeline_start": 0, "src_in": 0, "src_out": 1, "effects": effects,
                        "transform": {"scale": 0.5, "x": -0.5}}],
    )


def _close(actual: tuple[int, ...], expected: tuple[int, int, int]) -> bool:
    return all(abs(a - b) <= SLACK for a, b in zip(actual, expected, strict=True))


def _colors(picture: Path) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """(底,上层那一块)。"""
    with Image.open(picture) as image:
        rgb = image.convert("RGB")
        return rgb.getpixel((280, 20)), rgb.getpixel((80, 90))


@pytest.mark.parametrize("effects", [{}, POLYGON, SHADOW], ids=["plain", "polygon", "shadow"])
@pytest.mark.parametrize("upper", ["image.png", "untagged.mp4", "sd.mp4"])
@pytest.mark.parametrize("base", [None, "image.png", "image.jpg", "tagged.mp4", "untagged.mp4", "sd.mp4"])
def test_a_film_keeps_its_colours_whatever_it_starts_with(tmp_path: Path, base: str | None, upper: str, effects: dict) -> None:
    film, frame = tmp_path / "film.mp4", tmp_path / "frame.png"
    _run(*build_ffmpeg_command(_plan(tmp_path, base, upper, effects), Path, film)[1:])
    tags = subprocess.run([settings.ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=pix_fmt,color_range,color_space",
                           "-of", "csv=p=0", str(film)], capture_output=True, text=True).stdout.strip()
    assert tags == "yuv420p,tv,bt709"
    _run("-i", str(film), "-frames:v", "1", "-vf", "scale=in_color_matrix=bt709:in_range=tv,format=rgb24", str(frame))
    below, above = _colors(frame)
    assert _close(below, GREEN) and _close(above, ORANGE), (below, above)


#: 一条什么都不改、但要在 RGB 里走一遍的曲线。
FLAT_CURVE = {"color": {"curves": {"master": [[0, 0], [0.5, 0.5], [1, 1]]}}}


@pytest.mark.parametrize("effects", [{}, FLAT_CURVE], ids=["plain", "graded"])
@pytest.mark.parametrize("fill_mode", ["cover", "contain", "blur"])
def test_every_fill_mode_is_encoded_the_same_way(tmp_path: Path, fill_mode: str, effects: dict) -> None:
    plan = build_render_plan(
        sequence_id="s", revision=1, width=180, height=320, fps=30, fill_mode=fill_mode, background="#e2562a",
        assets={"a": {"file_key": str(_source(tmp_path, "image.png", GREEN))}},
        clips=[{"id": "a", "asset_id": "a", "timeline_start": 0, "src_in": 0, "src_out": 1, "effects": effects}],
    )
    film, frame = tmp_path / "film.mp4", tmp_path / "frame.png"
    _run(*build_ffmpeg_command(plan, Path, film)[1:])
    _run("-i", str(film), "-frames:v", "1", "-vf", "scale=in_color_matrix=bt709:in_range=tv,format=rgb24", str(frame))
    with Image.open(frame) as image:
        assert _close(image.getpixel((90, 160)), GREEN)
        assert _close(image.getpixel((90, 10)), ORANGE if fill_mode == "contain" else GREEN)


def test_an_unmarked_video_is_declared_not_recomputed(tmp_path: Path) -> None:
    """没写标记的素材一个像素都不动:滤镜链交给编码器的画面,和写明了 BT.709 的同一份素材逐字节相同。"""
    grain = "testsrc2=s=320x180:r=30:d=1,noise=alls=12:allf=t"
    unmarked, marked = tmp_path / "unmarked.mp4", tmp_path / "marked.mp4"
    _run("-f", "lavfi", "-i", grain, "-crf", "8", "-pix_fmt", "yuv420p", str(unmarked))
    _run("-i", str(unmarked), "-c", "copy", "-bsf:v", "h264_metadata=matrix_coefficients=1:video_full_range_flag=0", str(marked))
    pictures = []
    for source in (unmarked, marked):
        plan = build_render_plan(
            sequence_id="s", revision=1, width=320, height=180, fps=30, assets={"a": {"file_key": str(source)}},
            clips=[{"id": "a", "asset_id": "a", "timeline_start": 0, "src_in": 0, "src_out": 1}],
        )
        command = build_ffmpeg_command(plan, Path, tmp_path / "unused.mp4", force_software=True)
        graph = command[command.index("-filter_complex") + 1]
        pictures.append(_run("-i", str(source), "-filter_complex", graph.split(";")[1], "-map", "[v0]", "-f", "rawvideo", "-"))
    raw = _run("-i", str(unmarked), "-f", "rawvideo", "-")
    assert pictures[0] == pictures[1] == raw


@pytest.mark.parametrize("base", [None, "image.png", "tagged.mp4"])
def test_the_current_frame_saved_as_a_jpeg_keeps_its_colours(tmp_path: Path, base: str | None) -> None:
    below, above = _colors(render_still(_plan(tmp_path, base, "image.png", {}), Path, tmp_path / "frame.jpg", 0.5))
    assert _close(below, GREEN) and _close(above, ORANGE), (below, above)


@pytest.mark.parametrize("video", ["tagged.mp4", "untagged.mp4", "sd.mp4"])
def test_frames_pulled_out_of_a_video_keep_its_colours(tmp_path: Path, video: str) -> None:
    source = _source(tmp_path, video, GREEN)
    grabbed, shot, strip, inspected = (tmp_path / f"{name}.jpg" for name in ("grabbed", "shot", "strip", "inspected"))
    grab_frame(source, 0.5, grabbed)
    _grab(source, 0.5, shot)
    _make(source, strip)
    inspected.write_bytes(extract_preview_frames(source, [0.5], width=160)[0][1])
    for picture in (grabbed, shot, strip, inspected):
        with Image.open(picture) as image:
            assert _close(image.convert("RGB").getpixel((20, 20)), GREEN), picture.name


def test_shrinking_a_jpeg_to_an_odd_height_does_not_crash(tmp_path: Path) -> None:
    """JPEG 换到成片的颜色要在 RGB24 里过一道;高度是奇数时,ffmpeg 的快路会读过缓冲区的末尾(见 SCALER_FLAGS)。
    崩不崩看缓冲区停在哪,所以一种大小起一个进程,扫一串。只在 ARM 上会崩。"""
    grain = tmp_path / "grain.jpg"
    _run("-f", "lavfi", "-i", "testsrc2=s=1920x1080", "-frames:v", "1", str(grain))
    for width in range(1400, 1500, 4):
        height = round(width * 9 / 16) | 1
        graph = _filter_graph([f"[0:v]scale={width}:{height}:out_color_matrix=bt709:out_range=tv,format=yuv420p[out]"])
        _run("-i", str(grain), "-filter_complex", graph, "-map", "[out]", "-f", "null", "-")


@pytest.mark.parametrize("name", ["frame.png", "frame.jpg"])
def test_a_picture_the_same_colour_as_the_canvas_leaves_no_seam(tmp_path: Path, name: str) -> None:
    """自带浅灰底的图标放在同色画布上,不管动不动都看不出边界;存成预览图也还是原来那个颜色。
    换回 RGB 时往小了取,就会差 2–3 级:片子里是一块方板,预览图里两种差 4 级的灰又成了同一种。"""
    plate = (240, 242, 246)
    icon = tmp_path / "icon.png"
    Image.new("RGB", SIZE, plate).save(icon)
    growing = {"scale": 0.4, "keyframes": [{"t": 0, "scale": 0.4}, {"t": 1, "scale": 0.6}]}
    plan = build_render_plan(
        sequence_id="s", revision=1, width=SIZE[0], height=SIZE[1], fps=30, background="#f0f2f6", clips=[], assets={"icon": {"file_key": str(icon)}},
        overlay_clips=[{"id": "u", "asset_id": "icon", "timeline_start": 0, "src_in": 0, "src_out": 1, "transform": growing}],
    )
    with Image.open(render_still(plan, Path, tmp_path / name, 0.5)) as image:
        canvas, moving = (image.convert("RGB").getpixel(at) for at in ((10, 10), (160, 90)))
    assert max(abs(a - b) for a, b in zip(canvas, moving, strict=True)) <= 1, (canvas, moving)
    assert max(abs(a - b) for a, b in zip(canvas, plate, strict=True)) <= 1, canvas
