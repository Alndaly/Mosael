"""动的元素按小数像素摆:推拉、平移、旋转时每一帧都落在曲线说的位置上,不跟着整数像素一格一格地抖。

真渲:一张黑底图上四个白点,逐帧量它们的重心(亚像素),和变换算出来的位置比。
"""

from __future__ import annotations

import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.media.element_placement import place_element
from app.media.render_plan import Transform

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="需要 ffmpeg")

FRAME, FPS, SECONDS = (480, 270), 30, 2.0
#: 元素上四个点的位置(元素像素)和半径。
DOTS, RADIUS = ((120, 70), (360, 70), (120, 200), (360, 200)), 14


def _dots(path: Path, size: tuple[int, int] = FRAME) -> Path:
    big = Image.new("L", (size[0] * 8, size[1] * 8), 0)
    draw = ImageDraw.Draw(big)
    for x, y in DOTS:
        draw.ellipse([(x - RADIUS) * 8, (y - RADIUS) * 8, (x + RADIUS) * 8 - 1, (y + RADIUS) * 8 - 1], fill=255)
    big.resize(size, Image.Resampling.BOX).convert("RGB").save(path)
    return path


def _rendered(tmp_path: Path, transform: Transform, *, skip: float = 0.0) -> np.ndarray:
    """→ 每一帧的亮度 (帧, 高, 宽)。"""
    placed = place_element("e", transform, FRAME, "p", fps=FPS, size=FRAME, duration=SECONDS, skip=skip)
    length = SECONDS - skip
    graph = ";".join([
        f"color=black:s={FRAME[0]}x{FRAME[1]}:r={FPS}:d={length},settb=1/{FPS},setpts=N+{round(skip * FPS)},format=yuv420p[bg]",
        f"[0:v]fps={FPS}[e]", *placed.filters,
        f"[bg][{placed.label}]overlay=x='{placed.x}':y='{placed.y}',trim=end_frame={round(length * FPS)},setpts=PTS-STARTPTS,format=gray[out]",
    ])
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-loop", "1", "-framerate", str(FPS), "-t", str(length), "-i", str(_dots(tmp_path / "d.png")),
         "-filter_complex", graph, "-map", "[out]", "-f", "rawvideo", "-"], check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, FRAME[1], FRAME[0]).astype(float)


def _where(transform: Transform, at: float) -> list[tuple[float, float]]:
    """变换说四个点此刻该在画面的哪儿。"""
    value = {prop: np.interp(at / SECONDS, *zip(*transform.keyed(prop))) if transform.keyed(prop) else getattr(transform, prop)
             for prop in ("scale", "x", "y", "rotation")}
    turn = math.radians(value["rotation"])
    out = []
    for x, y in DOTS:
        dx, dy = (x - FRAME[0] / 2) * value["scale"], (y - FRAME[1] / 2) * value["scale"]
        out.append(((0.5 + value["x"] / 2) * FRAME[0] + dx * math.cos(turn) - dy * math.sin(turn),
                    (0.5 + value["y"] / 2) * FRAME[1] + dx * math.sin(turn) + dy * math.cos(turn)))
    return out


def _worst_miss(frames: np.ndarray, transform: Transform, skip: float = 0.0) -> float:
    """四个点在所有帧里离该在的位置最远差多少像素。"""
    ys, xs = np.mgrid[0:FRAME[1], 0:FRAME[0]] + 0.5
    worst = 0.0
    for index, frame in enumerate(frames):
        for x, y in _where(transform, skip + index / FPS):
            if not (40 < x < FRAME[0] - 40 and 40 < y < FRAME[1] - 40):
                continue
            near = frame * ((xs - x) ** 2 + (ys - y) ** 2 < 34 ** 2)
            near = np.where(near > 20, near, 0)
            assert near.sum() > 0, f"第 {index} 帧 ({x:.1f}, {y:.1f}) 附近没有点"
            worst = max(worst, math.hypot((near * xs).sum() / near.sum() - x, (near * ys).sum() / near.sum() - y))
    return worst


def _keys(**tracks: tuple[float, float]) -> Transform:
    return Transform(keyframes=tuple((t, prop, value) for prop, pair in tracks.items() for t, value in zip((0.0, 1.0), pair)))


@pytest.mark.parametrize("transform", [
    _keys(scale=(1.0, 1.35), x=(0.0, 0.11), y=(0.0, -0.07)),  # 慢推:盖满画面,框贴着画面
    _keys(scale=(0.62, 0.48), x=(0.13, -0.21), y=(0.05, 0.02)),  # 慢拉:缩在画面里,框跟着走
    _keys(x=(0.0, 0.05)),  # 每帧不到半个像素的平移
    _keys(rotation=(0.0, 17.0), scale=(0.55, 0.7), x=(0.0, 0.06)),
], ids=["推近", "拉远", "慢移", "旋转"])
def test_every_frame_lands_where_the_curve_says(tmp_path: Path, transform: Transform) -> None:
    frames = _rendered(tmp_path, transform)
    assert len(frames) == SECONDS * FPS
    assert _worst_miss(frames, transform) < 0.15


def test_a_part_rendered_on_its_own_matches_the_whole(tmp_path: Path) -> None:
    """分块导出从片段中间开始:进度按片段自己的起点算,不从这一块的头一帧重新数。"""
    transform = _keys(scale=(0.6, 0.9), x=(-0.2, 0.2))
    assert _worst_miss(_rendered(tmp_path, transform, skip=1.0), transform, skip=1.0) < 0.15


def test_a_flat_picture_keeps_its_color_up_to_the_edge(tmp_path: Path) -> None:
    """一张纯色图停在半个像素上:边上不多出一条亮线,里面的颜色也不变(插值在硬边旁边会冲过头)。"""
    color = (226, 170, 120)
    source = tmp_path / "flat.png"
    Image.new("RGB", (200, 120), color).save(source)
    transform = _keys(x=(0.013, 0.0171), scale=(0.993, 0.993))
    placed = place_element("e", transform, FRAME, "p", fps=FPS, size=(200, 120), duration=SECONDS)
    graph = ";".join([
        f"color=black:s={FRAME[0]}x{FRAME[1]}:r={FPS}:d={SECONDS},format=gbrp[bg]", f"[0:v]fps={FPS}[e]", *placed.filters,
        f"[bg][{placed.label}]overlay=x='{placed.x}':y='{placed.y}':format=gbrp,format=rgb24[out]",
    ])
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-loop", "1", "-framerate", str(FPS), "-t", str(SECONDS), "-i", str(source),
         "-filter_complex", graph, "-map", "[out]", "-f", "rawvideo", "-"], check=True, capture_output=True).stdout
    frames = np.frombuffer(raw, np.uint8).reshape(-1, FRAME[1], FRAME[0], 3).astype(int)
    assert (frames.max(axis=(0, 1, 2)) - color).max() <= 4, "比图里的颜色还亮"
    assert np.abs(frames[:, 100:160, 200:280] - color).max() <= 2
