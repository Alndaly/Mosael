"""画整条片子:备料、混音、分几截同时画、接起来。"""

from __future__ import annotations

import itertools
import os
import shutil
import tempfile
import threading
import time
from collections.abc import Callable
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from typing import IO, NamedTuple

from app.core.config import settings
from app.media.film.cuts import Cut, direct_cuts, encode_cuts
from app.media.film.footage import Footage, prepare_footage
from app.media.film.page import decodable_codecs, open_film_page
from app.media.film.work import FilmWork, RenderExecutionError
from app.media.picture_color import FILM
from app.media.render_plan import RenderPlan, frame_count
from app.media.sound_mix import mix_command
from app.media.video_encoding import choose_hardware_encoder, container_tail, final_avc_quantizer, video_encode_args

#: 渲染的阶段:备料和混音(进度停在 0)→ 一帧帧画和编码(有速度、有剩余时间)→ 封装。
#: fallback:硬件编码器跑到一半不行了,画面改用软件编码从头再画一遍。
PHASE_PREPARE = "prepare"
PHASE_ENCODE = "encode"
PHASE_FINALIZE = "finalize"
PHASE_REENCODE = "reencode"
PHASE_FALLBACK = "fallback"

#: 同时开几张页画。再多就轮流等显卡,不再变快。
_MOST_PAGES = 3
#: 一截至少这么多帧:再短,开一张页的时间就不值了。
_SHORTEST_PART = 60
_READ_CHUNK = 1 << 20
#: 画面先编成这一种封装,接起来时不再重新编码。
_PART_SUFFIX = {"webm": ".webm"}


class RenderProgress(NamedTuple):
    """画到哪儿了。`speed` 是实时的几倍。"""

    fraction: float
    speed: float | None
    eta_seconds: float | None


@dataclass(frozen=True)
class RenderWatch:
    """想知道渲染进展的人挂在这里。"""

    on_phase: Callable[[str], None] = lambda phase: None
    on_progress: Callable[[RenderProgress], None] = lambda progress: None
    #: 交出这次的 FilmWork:要取消就 `kill()` 它。
    on_start: Callable[[FilmWork], None] = lambda work: None


def render_film(plan: RenderPlan, resolve: Callable[[str], Path], target: Path, watch: RenderWatch = RenderWatch()) -> None:
    """把 `plan` 做成一个文件。`resolve` 把素材的 file_key 变成路径。"""
    with tempfile.TemporaryDirectory(prefix="film-", dir=target.parent) as tmp:
        work = FilmWork(Path(tmp))
        watch.on_start(work)
        watch.on_phase(PHASE_PREPARE)
        if plan.output.audio_only:
            work.run(mix_command(plan, resolve, target, work.workdir, container_tail(plan.output)))
            return
        sound = work.workdir / "sound.wav"
        prepared = _prepare(plan, resolve, sound, work)
        watch.on_phase(PHASE_ENCODE)
        pictures = _draw(plan, prepared, resolve, work, watch)
        watch.on_phase(PHASE_FINALIZE)
        _join(plan, pictures, sound, target, work)


type Prepared = tuple[Cut, ...] | dict[str, Footage]


def _prepare(plan: RenderPlan, resolve: Callable[[str], Path], sound: Path, work: FilmWork) -> Prepared:
    """画面备料和混音互不相干,同时做。"""
    with ThreadPoolExecutor(max_workers=1) as pool:
        mixing = pool.submit(work.run, mix_command(plan, resolve, sound, work.workdir, ["-c:a", "pcm_f32le"]))
        try:
            prepared = direct_cuts(plan, resolve, work) or prepare_footage(plan.picture, resolve, work, decodable_codecs())
        except BaseException:
            work.kill()
            raise
        mixing.result()
    return prepared


def _draw(plan: RenderPlan, prepared: Prepared, resolve: Callable[[str], Path], work: FilmWork, watch: RenderWatch) -> list[Path]:
    hardware = choose_hardware_encoder(plan.output, plan.timeline_duration)
    if isinstance(prepared, dict):
        quantizer = final_avc_quantizer(plan.output, hardware)
        if quantizer is not None:
            try:
                return _draw_parts(plan, prepared, resolve, work, watch, hardware, quantizer)
            except RenderExecutionError as error:
                if work.killed or error.key not in ("renderErr_drawingFailed", "renderErr_ffmpegExit"):
                    raise
                # 所有分段用同一编码策略。任一页不能按约定出帧时,整条改由 ffmpeg 编码。
                watch.on_phase(PHASE_REENCODE)

    def encode(encoder: str | None) -> list[Path]:
        if isinstance(prepared, tuple):
            meter = _Meter(frame_count(plan), plan.output.fps, watch.on_progress)
            return encode_cuts(prepared, plan.output, work, encoder, lambda frames: meter.drawn(0, frames))
        return _draw_parts(plan, prepared, resolve, work, watch, encoder)

    try:
        return encode(hardware)
    except RenderExecutionError as error:
        if hardware is None or work.killed or error.key != "renderErr_ffmpegExit":
            raise
    watch.on_phase(PHASE_FALLBACK)
    return encode(None)


def _draw_parts(
    plan: RenderPlan, footage: dict[str, Footage], resolve: Callable[[str], Path], work: FilmWork, watch: RenderWatch,
    hardware: str | None, quantizer: int | None = None,
) -> list[Path]:
    total = frame_count(plan)
    parts = split_frames(total, min(_MOST_PAGES, max(1, (os.cpu_count() or 2) // 2)))
    suffix = _PART_SUFFIX.get(plan.output.container, ".mp4")
    pictures = [work.workdir / f"part-{index}{suffix}" for index in range(len(parts))]
    meter = _Meter(total, plan.output.fps, watch.on_progress)
    stop = threading.Event()

    def draw(part: int) -> None:
        first, last = parts[part]
        with open_film_page() as page:
            work.check()
            page.load(plan, footage, resolve)
            incoming = page.frame_format(quantizer)
            if (incoming == "final-h264") != (quantizer is not None):
                raise RenderExecutionError("renderErr_drawingFailed", reason="Unexpected frame encoding")
            with work.encoder(_encode_command(plan, incoming, hardware, pictures[part])) as encoder:

                def receive(body: IO[bytes], length: int, drawn: int) -> None:
                    _pour(body, length, encoder)
                    meter.drawn(part, drawn)
                    if stop.is_set():
                        raise BrokenPipeError("another part failed")

                page.render(first, last, receive)

    with ThreadPoolExecutor(max_workers=len(parts)) as pool:
        drawing = [pool.submit(draw, part) for part in range(len(parts))]
        done, _waiting = wait(drawing, return_when=FIRST_EXCEPTION)
        #: 一截没画成,别的就不用画了。
        stop.set()
        for one in done:
            one.result()
    return pictures


def split_frames(total: int, most: int) -> list[tuple[int, int]]:
    """把 [0, total) 平均切成几截,最多 `most` 截。"""
    count = max(1, min(most, total // _SHORTEST_PART))
    edges = [round(total * index / count) for index in range(count + 1)]
    return list(itertools.pairwise(edges))


def _encode_command(plan: RenderPlan, incoming: str, hardware: str | None, target: Path) -> list[str]:
    output = plan.output
    # MP4 默认按毫秒取整片长。在非整秒剪口保持整帧时钟,避免拼接后出现额外的帧间隔。
    timescale = ["-movie_timescale", str(int(output.fps))] if target.suffix == ".mp4" and float(output.fps).is_integer() else []
    if incoming == "final-h264":
        # 裸 Annex B 没有逐帧容器时间戳。显式指定每一帧的 PTS / DTS 和时长,避免用码流猜出的帧率。
        clock = f"setts=ts=round(N/({output.fps}*TB)):duration=round(1/({output.fps}*TB))"
        return [
            settings.ffmpeg, "-y", "-v", "error", "-f", "h264", "-framerate", str(output.fps), "-i", "pipe:0",
            "-c:v", "copy", "-bsf:v", clock, *timescale, str(target),
        ]
    size = f"{output.width}x{output.height}"
    reading = ["-f", "h264", "-framerate", str(output.fps)] if incoming == "h264" else [
        "-f", "rawvideo", "-pix_fmt", "rgba", "-s", size, "-framerate", str(output.fps),
    ]
    return [settings.ffmpeg, "-y", "-v", "error", *reading, "-i", "pipe:0", "-vf", FILM, *video_encode_args(output, hardware), *timescale, str(target)]


def _pour(body: IO[bytes], length: int, encoder: IO[bytes]) -> None:
    while length > 0:
        piece = body.read(min(length, _READ_CHUNK))
        if not piece:
            raise BrokenPipeError("the page went away")
        encoder.write(piece)
        length -= len(piece)


def _join(plan: RenderPlan, pictures: list[Path], sound: Path, target: Path, work: FilmWork) -> None:
    listing = work.workdir / "parts.txt"
    listing.write_text("".join(f"file '{one.name}'\n" for one in pictures), encoding="utf-8")
    joined = work.workdir / f"film{target.suffix}"
    work.run([
        settings.ffmpeg, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-i", str(sound),
        "-map", "0:v", "-map", "1:a", "-c:v", "copy", *container_tail(plan.output), str(joined),
    ])
    shutil.move(joined, target)


class _Meter:
    """几截各画了多少帧 → 一个进度。"""

    def __init__(self, total: int, fps: float, report: Callable[[RenderProgress], None]) -> None:
        self._total = total
        self._fps = fps
        self._report = report
        self._drawn: dict[int, int] = {}
        self._lock = threading.Lock()
        self._started = time.monotonic()

    def drawn(self, part: int, frames: int) -> None:
        with self._lock:
            self._drawn[part] = frames
            done = sum(self._drawn.values())
            pace = done / max(time.monotonic() - self._started, 1e-3)
            self._report(RenderProgress(done / self._total, pace / self._fps, (self._total - done) / pace))
