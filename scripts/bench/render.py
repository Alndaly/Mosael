#!/usr/bin/env python3
"""经真实的 render_film 测导出速度、体积和码率。先在 frontend 执行 pnpm build。

    backend/.venv/bin/python scripts/bench/render.py                # 1080p30 / 30 秒 / 2 轮
    backend/.venv/bin/python scripts/bench/render.py --width 1280 --height 720 --preset veryfast
    backend/.venv/bin/python scripts/bench/render.py --jump-cuts --source source.mp4 --output-dir runs/jump
    backend/.venv/bin/python scripts/bench/render.py --layers --source source.mp4 --output-dir runs/layers

每轮使用同一份素材。未指定 --source 时临时生成。--output-dir 保存 out-0.mp4 起的各轮成片,
可交给 preview.py 同预览比对。计时排除生成素材和一次性编解码能力探测,保留每轮导出自身的启动开销。
ffmpeg_encoder_candidate 只指走 FFmpeg 时的候选编码器。部分成片可直接由 WebCodecs 编码。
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
from app.media.film.page import decodable_codecs
from app.media.film.render import render_film
from app.media.render_plan import (
    FilmAsset,
    OutputSettings,
    PictureSource,
    RenderPlan,
    SoundClip,
    build_render_plan,
)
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


def _plan(*, seconds: float, output: OutputSettings, layers: bool, jump_cuts: bool = False) -> RenderPlan:
    """每段 5 秒。跳剪时倒序取用原片各段,段内仍正放。仅主轨出声,画中画同步跳剪。"""
    if jump_cuts and (seconds < 2 * _CUT_SECONDS or seconds % _CUT_SECONDS):
        raise ValueError("跳剪需要至少两段完整的 5 秒素材")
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
    if jump_cuts:
        for clip in picture.clips():
            clip["src_in"], clip["src_out"] = seconds - clip["src_out"], seconds - clip["src_in"]
    heard = [SoundClip(clip=cut, track_id="cuts", file_key="source.mp4", from_video=True) for cut in cuts]
    return build_render_plan(sequence_id="bench", revision=1, output=output, picture=picture, shown=picture.clips(), heard=heard)


def _scene_options(parser: argparse.ArgumentParser) -> None:
    """性能基准和监视器比对共用同一组输入参数。"""
    parser.add_argument("--source", type=Path, help="复用已有基准素材,省略则生成")
    parser.add_argument("--seconds", type=float, default=30.0, help="时间线时长(秒)")
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--layers", action="store_true", help="每一段再叠一个画中画和一条花字")
    parser.add_argument("--jump-cuts", action="store_true", help="倒序取用片段,时长须为 5 秒的整数倍且至少 10 秒")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    _scene_options(parser)
    parser.add_argument("--preset", default="veryfast")
    parser.add_argument("--crf", type=int, default=20)
    parser.add_argument("--output-dir", type=Path, help="保存成片到新目录或空目录")
    parser.add_argument("--runs", type=int, default=2, help="取中位数")
    args = parser.parse_args()
    if min(args.runs, args.width, args.height, args.fps, args.seconds) <= 0:
        parser.error("轮次、尺寸、帧率和时长须为正")
    if args.source and not args.source.is_file():
        parser.error("找不到 --source 指定的素材")
    if args.output_dir and args.output_dir.exists() and (
        not args.output_dir.is_dir() or any(args.output_dir.iterdir())
    ):
        parser.error("--output-dir 需要新目录或空目录,避免覆盖已有文件")
    output_settings = OutputSettings(width=args.width, height=args.height, fps=args.fps, crf=args.crf, encode_preset=args.preset)
    plan = _plan(seconds=args.seconds, output=output_settings, layers=args.layers, jump_cuts=args.jump_cuts)

    with tempfile.TemporaryDirectory(prefix="mosael-bench-render-") as tmp:
        work = args.output_dir or Path(tmp)
        work.mkdir(parents=True, exist_ok=True)
        source = args.source or Path(tmp) / "source.mp4"
        if not args.source:
            print(f"generating source: {args.width}x{args.height}@{args.fps} {args.seconds:.0f}s …", file=sys.stderr)
            _source(source, width=args.width, height=args.height, fps=args.fps, seconds=args.seconds)

        decodable_codecs()
        candidate = choose_hardware_encoder(plan.output, plan.timeline_duration) or "libx264"
        timings, sizes = [], []
        for run in range(args.runs):
            output = work / f"out-{run}.mp4"
            # 探测期间另一个进程也可能选中这个空目录。在计时外独占本轮的文件名。
            output.touch(exist_ok=False)
            started = time.perf_counter()
            render_film(plan, lambda _: source, output)
            timings.append(time.perf_counter() - started)
            sizes.append(output.stat().st_size)

        wall = statistics.median(timings)
        payload_mb = statistics.median(sizes) / 1_000_000
        print(json.dumps({
            "width": args.width,
            "height": args.height,
            "fps": args.fps,
            "timeline_seconds": plan.timeline_duration,
            "ffmpeg_encoder_candidate": candidate,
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
