#!/usr/bin/env python3
"""导出渲染基准:1080p30 的普通剪辑成片,**经真实的 `execute_render`**(不是另写一条 ffmpeg 命令)。

产出 `x realtime`(时间线时长 ÷ 墙钟)和码率,用来回答「这台机器导一分钟片子要多久」以及
「换编码器 / 降分辨率值不值」。素材现场用 lavfi 生成一次(记时间外),每轮重跑都从同一份素材切。

    backend/.venv/bin/python scripts/bench/render.py                # 1080p30 / 30 秒 / 2 轮
    backend/.venv/bin/python scripts/bench/render.py --seconds 60 --runs 1
    backend/.venv/bin/python scripts/bench/render.py --width 1280 --height 720 --preset veryfast

对比的是**同一条时间线在不同设置下**的数字,不是不同机器的绝对值。文本烧录会起无头 Chromium,不在这个
基准里(见 ADR 0123 之外的字幕链路测试)。
"""

from __future__ import annotations

import argparse
import json
import logging
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import settings
from app.media.render_executor import execute_render
from app.media.render_plan import build_render_plan

#: 抓 "render start: encoder=…" 那一行,报告实际用的编码器(硬件 / libx264)。
_ENCODER: list[str] = []


class _EncoderCapture(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        if message.startswith("render start: encoder="):
            _ENCODER.append(message.split("encoder=", 1)[1].split(" ", 1)[0])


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


def _plan(*, seconds: float, width: int, height: int, fps: int, preset: str, crf: int):
    #: 每段 5 秒、从素材不同位置切,模拟「一条剪辑好的时间线」而不是一次整段转码。
    clips, at, offset = [], 0.0, 0.0
    while at < seconds - 1e-6:
        length = min(5.0, seconds - at)
        clips.append({
            "id": f"c{len(clips)}", "asset_id": "a",
            "timeline_start": round(at, 6), "src_in": offset, "src_out": offset + length,
            "speed": 1.0, "has_audio": True,
        })
        at += length
        offset += length
    return build_render_plan(
        sequence_id="bench", revision=1, width=width, height=height, fps=fps,
        clips=clips, assets={"a": {"file_key": "source.mp4"}},
        crf=crf, encode_preset=preset,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=float, default=30.0, help="时间线时长(秒)")
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--preset", default="veryfast")
    parser.add_argument("--crf", type=int, default=20)
    parser.add_argument("--runs", type=int, default=2, help="取中位数")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("app.media.render_executor").addHandler(_EncoderCapture())

    with tempfile.TemporaryDirectory(prefix="mosael-bench-render-") as tmp:
        work = Path(tmp)
        source = work / "source.mp4"
        print(f"generating source: {args.width}x{args.height}@{args.fps} {args.seconds:.0f}s …", file=sys.stderr)
        _source(source, width=args.width, height=args.height, fps=args.fps, seconds=args.seconds)

        plan = _plan(seconds=args.seconds, width=args.width, height=args.height, fps=args.fps,
                     preset=args.preset, crf=args.crf)
        timings, sizes = [], []
        for run in range(args.runs):
            output = work / f"out-{run}.mp4"
            _ENCODER.clear()
            started = time.perf_counter()
            execute_render(plan, lambda key: work / key, output)
            timings.append(time.perf_counter() - started)
            sizes.append(output.stat().st_size)

        wall = statistics.median(timings)
        payload_mb = statistics.median(sizes) / 1_000_000
        print(json.dumps({
            "width": args.width,
            "height": args.height,
            "fps": args.fps,
            "timeline_seconds": plan.timeline_duration,
            "encoder": _ENCODER[-1] if _ENCODER else "unknown",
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
