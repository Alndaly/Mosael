"""从视频里取出来的图,颜色和视频里看到的一样。成片和当前帧的颜色见 test_film_picture。"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from PIL import Image

from app.core.config import settings
from app.domain.shots.frames import _grab
from app.media.filmstrip import _make
from app.media.inspection import extract_preview_frames
from app.media.picture_color import SCALER_FLAGS
from app.media.still import grab_frame

GREEN = (60, 160, 90)
#: 一次 8 位 YUV 往返的误差。系数用错时差 8 以上。
SLACK = 4
SIZE = (320, 180)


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


def _close(actual: tuple[int, ...], expected: tuple[int, int, int]) -> bool:
    return all(abs(a - b) <= SLACK for a, b in zip(actual, expected, strict=True))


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
        _run("-i", str(grain), "-vf", f"scale={width}:{height}:flags={SCALER_FLAGS}:out_color_matrix=bt709:out_range=tv,format=yuv420p", "-f", "null", "-")
