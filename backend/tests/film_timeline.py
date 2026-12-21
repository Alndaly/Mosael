"""给「真画一遍」的测试用:几行写一条时间线,导出来,按帧、按采样读回来。

走的是产品那条路:随包的 Chromium 打开前端构建出的导出页,ffmpeg 混音、编码。**不打桩** —— 要证明的正是画出来、
混出来的东西。本机要先在 frontend 里 `pnpm build`(或者用 MOSAEL_FRONTEND_DIST 指到一份构建);没有的话用例跳过,
CI 的后端那一组总是有(见 test_film_page_is_built_on_ci)。
"""

from __future__ import annotations

import io
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from app.core.config import settings
from app.media.film.page import ensure_film_can_be_drawn
from app.media.film.render import render_film
from app.media.film.stills import open_film
from app.media.film.work import RenderExecutionError
from app.media.render_plan import FilmAsset, OutputSettings, PictureSource, RenderPlan, build_render_plan, heard_clips
from app.media.scene import text_layers

SAMPLE_RATE = 48000

#: 片段和轨道上没写的都是这些 —— 和库里的缺省一样。
_CLIP = {"speed": 1.0, "gain": 1.0, "muted": False, "asset_id": None, "text_override": None, "effects": {}, "transform": {}}
_TRACK = {"muted": False, "hidden": False, "solo": False, "duck": False}


def _why_it_cannot_be_drawn() -> str:
    try:
        ensure_film_can_be_drawn()
    except RenderExecutionError as error:
        return str(error)
    return ""


#: 要真画一遍的用例都挂这个。
draws_film = pytest.mark.skipif(bool(_why_it_cannot_be_drawn()), reason=_why_it_cannot_be_drawn() or "能画")


def clip(clip_id: str, at: float, seconds: float, *, src_in: float = 0.0, **fields: Any) -> dict[str, Any]:
    """时间线上 `at` 秒起、占 `seconds` 秒的一段。`src_in` 是从素材第几秒开始用。"""
    speed = float(fields.get("speed", 1.0))
    return {**_CLIP, "id": clip_id, "timeline_start": at, "src_in": src_in, "src_out": src_in + seconds * speed, **fields}


def video(*clips: dict[str, Any], **flags: Any) -> dict[str, Any]:
    return {**_TRACK, "kind": "video", "clips": list(clips), **flags}


def audio(*clips: dict[str, Any], **flags: Any) -> dict[str, Any]:
    return {**_TRACK, "kind": "audio", "clips": list(clips), **flags}


def subtitles(*clips: dict[str, Any], **flags: Any) -> dict[str, Any]:
    return {**_TRACK, "kind": "subtitle", "clips": list(clips), **flags}


def timeline(
    *tracks: dict[str, Any], assets: dict[str, str] | None = None, size: tuple[int, int] = (320, 180), fps: float = 10.0,
    subtitle_style: dict[str, Any] | None = None, reframe: dict[str, Any] | None = None, ai_label: str = "",
    luts: dict[str, str] | None = None, fonts: dict[str, str] | None = None, **output: Any,
) -> RenderPlan:
    """几条轨(时间线上从上到下)→ 一次导出要做什么。

    `assets` 是素材 id → 文件名,种类看扩展名。`output` 是 OutputSettings 的其余几项(container、width……)。"""
    placed = [{**track, "id": f"t{index}", "position": index} for index, track in enumerate(tracks)]
    known = {asset_id: FilmAsset(_kind(name), name) for asset_id, name in (assets or {}).items()}
    width, height = size
    picture = PictureSource(
        sequence={"width": width, "height": height, "reframe": reframe or {}, "subtitle_style": subtitle_style or {}, "tracks": placed},
        assets={asset_id: asset for asset_id, asset in known.items() if asset.kind != "audio"},
        luts=luts or {}, fonts=fonts or {},
    )
    texts = text_layers(placed)
    return build_render_plan(
        sequence_id="s", revision=1, output=OutputSettings(**{"width": width, "height": height, "fps": fps, **output}), picture=picture,
        shown=[*picture.clips(), *texts.titles, *texts.subtitles], heard=heard_clips(placed, known), ai_label=ai_label,
    )


def _kind(name: str) -> str:
    suffix = Path(name).suffix
    if suffix in {".png", ".jpg", ".gif", ".webp"}:
        return "image"
    return "audio" if suffix in {".wav", ".mp3", ".m4a"} else "video"


def still(plan: RenderPlan, folder: Path, at: float) -> np.ndarray:
    """`at` 这一刻的画面,(高, 宽, RGB)。"""
    return stills(plan, folder, [at])[0]


def stills(plan: RenderPlan, folder: Path, times: list[float]) -> list[np.ndarray]:
    with open_film(plan, lambda key: folder / key, times) as page:
        return [np.asarray(Image.open(io.BytesIO(page.still(at, "image/png"))).convert("RGB")).astype(int) for at in times]


def film(plan: RenderPlan, folder: Path) -> Path:
    """整条导出来,返回成片。"""
    target = folder / f"film.{plan.output.container}"
    render_film(plan, lambda key: folder / key, target)
    return target


def frames(file: Path) -> np.ndarray:
    """成片的每一帧,(帧, 高, 宽, RGB)。"""
    width, height = (int(one) for one in _ask(file, "v:0", "stream=width,height").split(",")[:2])
    raw = subprocess.run(
        [settings.ffmpeg, "-v", "error", "-i", str(file), "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
        check=True, capture_output=True,
    ).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, height, width, 3).astype(int)


def frame_times(file: Path) -> list[float]:
    """成片每一帧的时刻(秒)。"""
    return [float(line.strip(",")) for line in _ask(file, "v:0", "frame=pts_time").split()]


def sound(file: Path) -> np.ndarray:
    """成片的声音:左声道,每秒 48000 个采样,−1 到 1。"""
    raw = subprocess.run(
        [settings.ffmpeg, "-v", "error", "-i", str(file), "-vn", "-ac", "2", "-ar", str(SAMPLE_RATE), "-f", "f32le", "-"],
        check=True, capture_output=True,
    ).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, 2)[:, 0]


def loudness(samples: np.ndarray, start: float, end: float) -> float:
    """[start, end) 秒这一段有多响(均方根)。"""
    part = samples[round(start * SAMPLE_RATE):round(end * SAMPLE_RATE)]
    return float(np.sqrt(np.mean(part.astype(np.float64) ** 2)))


def make(target: Path, *arguments: str) -> None:
    """用 ffmpeg 现做一份素材。`arguments` 是输入和编码那几项。"""
    subprocess.run([settings.ffmpeg, "-v", "error", "-y", *arguments, str(target)], check=True, capture_output=True)


def picture(target: Path, color: str | tuple[int, int, int], size: tuple[int, int] = (320, 180)) -> None:
    Image.new("RGB", size, color).save(target)


def _ask(file: Path, stream: str, entries: str) -> str:
    return subprocess.run(
        [settings.ffprobe, "-v", "error", "-select_streams", stream, "-show_entries", entries, "-of", "csv=p=0", str(file)],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def probe(file: Path, entries: str) -> list[str]:
    """ffprobe 说的,一行一项。"""
    told = subprocess.run(
        [settings.ffprobe, "-v", "error", "-show_entries", entries, "-of", "default=nw=1:nk=1", str(file)],
        check=True, capture_output=True, text=True,
    ).stdout
    return told.split()
