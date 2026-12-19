"""一层「从哪一帧起显示」和「它的图放在哪一帧」取同一个整;分块渲时底轨的图片不多出一帧。

真渲着看。时刻落在两帧正中间时,两处此前一处往前取、一处往后取:逐字入场切出来的每一小条都空一两帧才有图,
整行字一闪一闪(推广片的「一个人,」显示 1 帧、消失 2 帧)。
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from app.core.config import settings
from app.media import render_executor
from app.media.render_executor import build_ffmpeg_command, compose_text_layers, execute_render
from app.media.render_plan import build_render_plan

pytestmark = pytest.mark.skipif(shutil.which(settings.ffmpeg) is None, reason="ffmpeg not installed")

W, H, FPS = 320, 180, 30


def _frames(path: Path) -> np.ndarray:
    raw = subprocess.run([settings.ffmpeg, "-v", "error", "-i", str(path), "-map", "0:v", "-fps_mode", "passthrough",
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True, timeout=60).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, H, W).astype(int)


def _probe_frames(path: Path, field: str) -> list[str]:
    out = subprocess.run([settings.ffprobe, "-v", "error", "-select_streams", "v", "-show_entries", f"frame={field}", "-of", "csv=p=0",
                          str(path)], capture_output=True, check=True, text=True, timeout=60).stdout
    return [line.split(",")[0] for line in out.split()]


def _frame_times(path: Path) -> list[float]:
    return [float(value) for value in _probe_frames(path, "pts_time")]


def _chroma_locations(path: Path) -> set[str]:
    return set(_probe_frames(path, "chroma_location"))


@pytest.mark.parametrize("keyframes", [[], [{"t": 0, "x": 0.0}, {"t": 1, "x": 0.02}]], ids=["不动", "跟着镜头动"])
@pytest.mark.parametrize("start", [0.45, 0.5, 0.51], ids=["正好半帧", "整帧", "零头"])
def test_letters_coming_in_never_blink(tmp_path: Path, start: float, keyframes: list) -> None:
    """逐字入场的每一小条都换成同一块白:从头一帧到末一帧,一帧都不空。"""
    Image.new("RGB", (W, H), "black").save(tmp_path / "bg.png")
    plan = build_render_plan(
        sequence_id="s", revision=1, width=W, height=H, fps=FPS,
        clips=[{"id": "c", "asset_id": "a", "timeline_start": 0, "src_in": 0, "src_out": 2}],
        assets={"a": {"file_key": "bg.png"}},
        text_overlays=[{"id": "t", "timeline_start": start, "src_in": 0, "src_out": 1.2, "text_override": "一个人,",
                        "transform": {"keyframes": keyframes},
                        "effects": {"text_animation": {"in": {"id": "stamp", "duration": 0.567}}}}],
    )
    assert len(plan.text_overlays) > 5, "没切成一小条一小条,这条用例没有测到问题"
    Image.new("RGBA", (80, 40), "white").save(tmp_path / "white.png")
    layers = compose_text_layers(plan, {"text_overlays": [(tmp_path / "white.png", 80, 40)] * len(plan.text_overlays)}, tmp_path)
    out = tmp_path / "out.mp4"
    command = build_ffmpeg_command(plan, lambda key: tmp_path / key, out, force_software=True, text_layers=layers)
    subprocess.run(command, check=True, capture_output=True, timeout=60)
    lit = [k for k, frame in enumerate(_frames(out)) if frame[H // 2, W // 2] > 128]
    assert lit == list(range(lit[0], lit[-1] + 1)), f"中间空了几帧:{sorted(set(range(lit[0], lit[-1] + 1)) - set(lit))}"
    assert abs(lit[0] - start * FPS) <= 0.5 and len(lit) == 36


def test_a_picture_crossing_a_chunk_seam_is_not_one_frame_longer(tmp_path: Path, monkeypatch) -> None:
    """底轨是一张图片接一段空档,从图片中间切开分块渲:上层小方块每一帧的位置和一次渲完的一样。"""
    Image.new("RGB", (W, H), (40, 40, 40)).save(tmp_path / "bg.png")
    Image.new("RGB", (W, H), (40, 40, 40)).save(tmp_path / "photo.jpg")  # JPEG 的色度采样位置和视频不一样
    Image.new("RGB", (40, 40), "white").save(tmp_path / "dot.png")
    moving = {"scale": 0.2, "keyframes": [{"t": 0, "x": -0.8}, {"t": 1, "x": 0.8}]}
    plan = build_render_plan(
        sequence_id="s", revision=1, width=W, height=H, fps=FPS,
        clips=[{"id": "a", "asset_id": "bg", "timeline_start": 0, "src_in": 0, "src_out": 3},
               {"id": "b", "asset_id": "photo", "timeline_start": 3.5, "src_in": 0, "src_out": 0.5}],
        overlay_clips=[{"id": "o", "asset_id": "dot", "timeline_start": 0, "src_in": 0, "src_out": 4, "transform": moving},
                       *({"id": f"p{first}", "asset_id": "dot", "timeline_start": first / FPS, "src_in": 0, "src_out": 4 / FPS,
                          "transform": {"scale": 0.05, "y": 0.9}} for first in (76, 80))],
        assets={"bg": {"file_key": "bg.png"}, "photo": {"file_key": "photo.jpg"}, "dot": {"file_key": "dot.png"}},
    )
    whole, chunked = tmp_path / "whole.mp4", tmp_path / "chunked.mp4"
    execute_render(plan, lambda key: tmp_path / key, whole)
    monkeypatch.setattr(render_executor, "_CHUNK_LAYERS", 2)
    windows = render_executor._chunk_windows(plan)
    assert windows and any(render_executor._window(plan, a, b).skip > 0 for a, b in windows), "没有从图片中间切开"
    assert 4 in {round((b - a) * FPS) for a, b in windows}, "4 帧长的块:文件头里记的时长(毫秒)偏得最多"
    execute_render(plan, lambda key: tmp_path / key, chunked)
    one, parts = _frames(whole), _frames(chunked)
    assert len(one) == len(parts) == 4 * FPS
    where = lambda frame: float(np.argwhere(frame[H // 2 - 4: H // 2 + 4] > 140)[:, 1].mean())  # noqa: E731
    late = [k for k in range(len(one)) if abs(where(one[k]) - where(parts[k])) > 0.5]
    assert not late, f"这些帧和一次渲完的不一样:{late}"
    assert _frame_times(chunked) == [pytest.approx(k / FPS, abs=1e-4) for k in range(4 * FPS)], "接缝上的两帧靠近或拉开了"
    assert _chroma_locations(chunked) == {"left"}, "各块写的色度采样位置不一样,播放器走到接缝要重置解码"
