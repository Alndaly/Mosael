"""把时间线上的素材摆成导出页解得开的样子(media/film/footage):用多少搬多少,浏览器解得开的原样搬,解不开的转一遍。

素材的怪样子(带旋转标记、非方像素、10 位、带透明、动图、变帧率……)都真画出来看。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from app.media.film.footage import prepare_footage
from app.media.film.work import FilmWork, RenderExecutionError
from app.media.transparency import is_transparent
from tests.film_timeline import clip, draws_film, film, frames, make, picture, probe, still, stills, timeline, video

#: 不靠这台机器的浏览器:就当它只解得开 H.264。
ONLY_H264 = {"h264"}


def _counter(target: Path, *encoding: str, size: str = "64x36") -> None:
    """25fps、8 秒,第 n 帧的灰度是 16+n。"""
    make(target, "-f", "lavfi", "-i", f"color=black:s={size}:r=25:d=8,geq=lum='16+N':cb=128:cr=128", *encoding)


def _prepared(folder: Path, *clips: dict, times: list[float] | None = None, name: str = "a.mp4"):
    (folder / "work").mkdir()
    plan = timeline(video(*clips), assets={"a": name})
    return prepare_footage(plan.picture, lambda key: folder / key, FilmWork(folder / "work"), ONLY_H264, times=times)


def _seconds(file: Path) -> float:
    return float(probe(file, "format=duration")[0])


# ---- 搬多少、怎么搬 ----

def test_only_the_used_part_is_carried_and_not_encoded_again(tmp_path: Path) -> None:
    """一小时的原片里用了两秒,就只搬两秒(从前一个关键帧起),而且不重新编码。"""
    make(tmp_path / "a.mp4", "-f", "lavfi", "-i", "testsrc2=s=64x36:r=25:d=120", "-g", "25", "-crf", "30", "-pix_fmt", "yuv420p")
    ready = _prepared(tmp_path, clip("c", 0, 2, src_in=90.3, asset_id="a"))["c"]
    assert 88 <= ready.starts_at <= 90
    assert _seconds(ready.file) < 5
    assert "libx264" in " ".join(probe(ready.file, "stream_tags")) or probe(ready.file, "stream=codec_name") == ["h264"]
    assert ready.file.stat().st_size < (tmp_path / "a.mp4").stat().st_size / 10


def test_nearby_cuts_share_one_piece_and_far_ones_do_not(tmp_path: Path) -> None:
    make(tmp_path / "a.mp4", "-f", "lavfi", "-i", "testsrc2=s=64x36:r=10:d=120", "-g", "10", "-crf", "30", "-pix_fmt", "yuv420p")
    ready = _prepared(
        tmp_path, clip("x", 0, 1, src_in=1, asset_id="a"), clip("y", 1, 1, src_in=4, asset_id="a"), clip("z", 2, 1, src_in=100, asset_id="a"),
    )
    assert ready["x"].file == ready["y"].file != ready["z"].file


def test_looking_at_one_moment_prepares_only_what_is_on_screen(tmp_path: Path) -> None:
    make(tmp_path / "a.mp4", "-f", "lavfi", "-i", "testsrc2=s=64x36:r=10:d=60", "-g", "10", "-pix_fmt", "yuv420p")
    ready = _prepared(tmp_path, clip("x", 0, 20, asset_id="a"), clip("y", 20, 20, src_in=30, asset_id="a"), times=[35.0])
    assert set(ready) == {"y"}
    assert _seconds(ready["y"].file) < 3


def test_what_the_browser_cannot_decode_is_converted(tmp_path: Path) -> None:
    _counter(tmp_path / "a.mov", "-c:v", "prores_ks", "-pix_fmt", "yuv422p10le")
    ready = _prepared(tmp_path, clip("c", 0, 2, src_in=3, asset_id="a"), name="a.mov")["c"]
    assert probe(ready.file, "stream=codec_name,pix_fmt") == ["h264", "yuv420p"]
    assert ready.starts_at == pytest.approx(2.5)


def test_a_broken_file_is_named(tmp_path: Path) -> None:
    (tmp_path / "坏掉的.mp4").write_bytes(b"not a video")
    with pytest.raises(RenderExecutionError) as caught:
        _prepared(tmp_path, clip("c", 0, 2, asset_id="a"), name="坏掉的.mp4")
    assert caught.value.key == "renderErr_unreadableSource" and "坏掉的.mp4" in str(caught.value)


# ---- 画出来对不对 ----

@draws_film
@pytest.mark.parametrize(("name", "encoding"), [
    ("b-frames.mp4", ["-c:v", "libx264", "-bf", "3", "-g", "50", "-pix_fmt", "yuv420p"]),
    ("hevc.mp4", ["-c:v", "libx265", "-x265-params", "log-level=none", "-tag:v", "hvc1", "-pix_fmt", "yuv420p"]),
    ("vp9.webm", ["-c:v", "libvpx-vp9", "-deadline", "realtime", "-pix_fmt", "yuv420p"]),
    ("prores.mov", ["-c:v", "prores_ks", "-pix_fmt", "yuv422p10le"]),
    ("mpeg2.ts", ["-c:v", "mpeg2video", "-q:v", "2", "-pix_fmt", "yuv420p"]),
])
def test_the_right_frame_is_found_in_every_kind_of_file(tmp_path: Path, name: str, encoding: list[str]) -> None:
    """从中间剪、倒回去剪,取到的都是那一刻的那一帧。"""
    _counter(tmp_path / name, *encoding, size="128x72")
    cuts = [clip("x", 0, 1, src_in=4.6, asset_id="a"), clip("y", 1, 1, src_in=1.2, asset_id="a"), clip("z", 2, 1, src_in=6.0, asset_id="a")]
    plan = timeline(video(*cuts), assets={"a": name}, size=(128, 72), fps=25)
    shown = stills(plan, tmp_path, [0.02, 0.5, 1.02, 1.9, 2.5])
    seen = [frame[36, 64].mean() * 219 / 255 for frame in shown]
    assert seen == pytest.approx([115, 127, 30, 52, 162], abs=1.6)


@draws_film
def test_a_phone_clip_filmed_upright_stays_upright(tmp_path: Path) -> None:
    """手机竖拍:像素是横着存的,旁边写着「转 90 度」。"""
    make(tmp_path / "lying.mp4", "-f", "lavfi", "-i", "color=red:s=160x90:r=10:d=1[r];color=blue:s=160x90:r=10:d=1[b];[r][b]overlay=x=80", "-pix_fmt", "yuv420p")
    make(tmp_path / "a.mp4", "-display_rotation", "90", "-i", str(tmp_path / "lying.mp4"), "-c", "copy")
    shown = still(timeline(video(clip("c", 0, 1, asset_id="a")), assets={"a": "a.mp4"}, size=(90, 160)), tmp_path, 0.5)
    top, bottom = shown[30, 45], shown[130, 45]
    assert {int(top.argmax()), int(bottom.argmax())} == {0, 2}
    assert np.abs(shown[30, 5] - shown[30, 85]).max() < 10, "左右两边该是同一个颜色"


@draws_film
def test_pixels_that_are_not_square_are_spread_out(tmp_path: Path) -> None:
    """变形宽银幕:存成 160×180,看上去是 320×180。"""
    make(tmp_path / "a.mp4", "-f", "lavfi", "-i", "color=red:s=160x180:r=10:d=1,setsar=2", "-pix_fmt", "yuv420p")
    shown = still(timeline(video(clip("c", 0, 1, asset_id="a")), assets={"a": "a.mp4"}, reframe={"fill_mode": "contain"}), tmp_path, 0.5)
    assert shown[90, 5, 0] > 180 and shown[90, 315, 0] > 180


@draws_film
@pytest.mark.parametrize(("name", "encoding"), [
    ("a.webm", ["-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-auto-alt-ref", "0"]),
    ("a.mov", ["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le"]),
])
def test_a_transparent_video_lets_the_canvas_through(tmp_path: Path, name: str, encoding: list[str]) -> None:
    """左半边不透明、右半边全透明、中间一条半透明。边上不露一圈黑。"""
    strip = Image.new("RGBA", (320, 180), (226, 86, 42, 0))
    strip.paste((226, 86, 42, 255), (0, 0, 120, 180))
    strip.paste((226, 86, 42, 128), (120, 0, 200, 180))
    strip.save(tmp_path / "strip.png")
    make(tmp_path / name, "-loop", "1", "-framerate", "10", "-t", "1", "-i", str(tmp_path / "strip.png"),
         "-vf", "scale=out_color_matrix=bt709:out_range=tv", *encoding)
    shown = still(timeline(video(clip("c", 0, 1, asset_id="a")), assets={"a": name}, reframe={"background": "#f0f2f6"}), tmp_path, 0.5)
    canvas, orange = np.array((240, 242, 246)), np.array((226, 86, 42))
    for x, expected in ((60, orange), (160, (orange + canvas) / 2), (280, canvas)):
        assert np.abs(shown[90, x] - expected).max() <= 8, (x, shown[90, x])
    assert shown[90, 202:210].mean() > 225, "透明的边上露出一圈黑"


def test_transparency_is_told_from_the_stream() -> None:
    assert is_transparent({"pix_fmt": "yuva420p"}) and is_transparent({"pix_fmt": "yuv420p", "tags": {"ALPHA_MODE": "1"}})
    assert not is_transparent({"pix_fmt": "yuv420p"}) and not is_transparent({"pix_fmt": "yuv420p", "tags": {"alpha_mode": "0"}})


@draws_film
def test_a_gif_plays_on_and_loops(tmp_path: Path) -> None:
    """三个颜色各 0.2 秒的动图,在时间线上放 1.2 秒:转两圈。"""
    colors = [(200, 40, 40), (40, 160, 40), (40, 40, 200)]
    pages = [Image.new("RGB", (64, 36), color) for color in colors]
    pages[0].save(tmp_path / "a.gif", save_all=True, append_images=pages[1:], duration=200, loop=0)
    made = frames(film(timeline(video(clip("c", 0, 1.2, asset_id="a")), assets={"a": "a.gif"}), tmp_path))
    assert [int(frame[90, 160].argmax()) for frame in made] == [0, 0, 1, 1, 2, 2] * 2


@draws_film
def test_a_clip_longer_than_its_file_holds_the_last_frame(tmp_path: Path) -> None:
    """声音比画面长半秒的素材很常见:画面停在最后一帧,不变成黑的。"""
    picture(tmp_path / "red.png", (200, 40, 40))
    make(tmp_path / "a.mp4", "-loop", "1", "-framerate", "10", "-t", "1", "-i", str(tmp_path / "red.png"), "-pix_fmt", "yuv420p")
    made = frames(film(timeline(video(clip("c", 0, 1.5, asset_id="a")), assets={"a": "a.mp4"}), tmp_path))
    assert len(made) == 15 and all(frame[90, 160, 0] > 150 for frame in made)
