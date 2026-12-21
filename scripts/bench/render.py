#!/usr/bin/env python3
"""导出渲染基准:1080p30 的普通剪辑成片,**经真实的 `render_film`**(画面由随包的 Chromium 画,ffmpeg 编码)。

产出 `x realtime`(时间线时长 ÷ 墙钟)和码率,用来回答「这台机器导一分钟片子要多久」以及
「换编码器 / 降分辨率值不值」。素材现场用 lavfi 生成一次(记时间外),每轮重跑都从同一份素材切。

    backend/.venv/bin/python scripts/bench/render.py                # 1080p30 / 30 秒 / 2 轮
    backend/.venv/bin/python scripts/bench/render.py --seconds 60 --runs 1
    backend/.venv/bin/python scripts/bench/render.py --width 1280 --height 720 --preset veryfast

`--layers` 在每一段上再叠一个画中画和一条花字。对比的是**同一条时间线在不同设置下**的数字,不是不同机器的绝对值。
要先在 frontend 里 `pnpm build`:画成片的那张页在构建产物里。
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import settings
from app.media.film.render import render_film
from app.media.render_plan import FilmAsset, OutputSettings, PictureSource, RenderPlan, SoundClip, build_render_plan
from app.media.video_encoding import choose_hardware_encoder

#: 片段上没写的都是这些。
_CUT_SECONDS = 5.0
_CLIP = {"speed": 1.0, "gain": 1.0, "muted": False, "text_override": None, "effects": {}, "transform": {}}


def _source(path: Path, *, width: int, height: int, fps: int, seconds: float) -> None:
    subprocess.run(
        [
            settings.ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", f"testsrc2=size={width}x{height}:rate={fps}",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
            "-t", f"{seconds:.3f}",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(path),
        ],
        check=True,
    )


def _track(track_id: str, position: int, clips: list[dict]) -> dict:
    return {
        "id": track_id, "kind": "video", "position": position, "muted": False, "hidden": False, "solo": False, "duck": False, "clips": clips,
    }


def _plan(*, seconds: float, output: OutputSettings, layers: bool) -> RenderPlan:
    """每段 5 秒、从素材不同位置切,模拟「一条剪辑好的时间线」而不是一次整段转码。"""
    cuts = []
    for index in range(math.ceil(seconds / _CUT_SECONDS)):
        start = index * _CUT_SECONDS
        cuts.append({**_CLIP, "id": f"cut{index}", "asset_id": "a", "timeline_start": start, "src_in": start, "src_out": min(seconds, start + _CUT_SECONDS)})
    tracks = [_track("cuts", 2, cuts)]
    if layers:
        small = {"scale": 0.3, "x": 0.6, "y": -0.6}
        tracks.append(_track("pictures", 1, [{**cut, "id": f"pip-{cut['id']}", "transform": small} for cut in cuts]))
        tracks.append(_track("titles", 0, [{**cut, "id": f"title-{cut['id']}", "asset_id": None, "text_override": "每一段一条标题"} for cut in cuts]))
    picture = PictureSource(
        sequence={"width": output.width, "height": output.height, "reframe": {}, "subtitle_style": {}, "tracks": tracks},
        assets={"a": FilmAsset("video", "source.mp4")}, luts={}, fonts={},
    )
    heard = [SoundClip(clip=cut, track_id="cuts", file_key="source.mp4", from_video=True) for cut in cuts]
    return build_render_plan(sequence_id="bench", revision=1, output=output, picture=picture, shown=picture.clips(), heard=heard)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=float, default=30.0, help="时间线时长(秒)")
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--preset", default="veryfast")
    parser.add_argument("--crf", type=int, default=20)
    parser.add_argument("--layers", action="store_true", help="每一段再叠一个画中画和一条花字")
    parser.add_argument("--runs", type=int, default=2, help="取中位数")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="mosael-bench-render-") as tmp:
        work = Path(tmp)
        source = work / "source.mp4"
        print(f"generating source: {args.width}x{args.height}@{args.fps} {args.seconds:.0f}s …", file=sys.stderr)
        _source(source, width=args.width, height=args.height, fps=args.fps, seconds=args.seconds)

        output_settings = OutputSettings(width=args.width, height=args.height, fps=args.fps, crf=args.crf, encode_preset=args.preset)
        plan = _plan(seconds=args.seconds, output=output_settings, layers=args.layers)
        timings, sizes = [], []
        for run in range(args.runs):
            output = work / f"out-{run}.mp4"
            started = time.perf_counter()
            render_film(plan, lambda key: work / key, output)
            timings.append(time.perf_counter() - started)
            sizes.append(output.stat().st_size)

        wall = statistics.median(timings)
        payload_mb = statistics.median(sizes) / 1_000_000
        print(json.dumps({
            "width": args.width,
            "height": args.height,
            "fps": args.fps,
            "timeline_seconds": plan.timeline_duration,
            "encoder": choose_hardware_encoder(plan.output, plan.timeline_duration) or "libx264",
            "preset": args.preset,
            "crf": args.crf,
            "wall_seconds": round(wall, 3),
            "x_realtime": round(plan.timeline_duration / wall, 2),
            "output_mb": round(payload_mb, 2),
            "mbit_per_second": round(payload_mb * 8 / plan.timeline_duration, 2),
            "runs": [round(one, 3) for one in timings],
        }, ensure_ascii=False))


if __name__ == "__main__":
    main()
