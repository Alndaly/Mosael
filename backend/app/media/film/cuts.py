"""纯剪快路。只有整条时间线都可以直接取原帧时,跳过画笔,沿用成片的编码、混音和封装。

先检查剪口,再检查原片的每个显示时间戳。任何一项没法确认就整条交回画笔,不在这里复刻画面合成。
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from app.core.config import settings
from app.media.film.work import FilmWork, RenderExecutionError
from app.media.render_plan import OutputSettings, RenderPlan, frame_count
from app.media.video_encoding import video_encode_args

#: 探包看显示时间戳,不解码。限制单份素材的探测量,超长原片交回画笔按需取用。
_MAX_PACKETS = 36_000
#: 一组只起一个编码器。限制同时打开的输入数和单次编码的帧数。
_INPUTS = 8
_PART_FRAMES = 300
# 仅声明。-colorspace 会让 ffmpeg 主动转换未标色的原片,改变原帧里的 YUV 值。
_TAG_709 = "setparams=colorspace=bt709:range=tv:color_primaries=bt709:color_trc=bt709"


@dataclass(frozen=True)
class Cut:
    """从 file 的第 first 帧开始,连取 frames 帧。"""

    file: Path
    first: int
    frames: int


def direct_cuts(plan: RenderPlan, resolve: Callable[[str], Path], work: FilmWork) -> tuple[Cut, ...]:
    """整条都能用原帧时,返回按放映顺序合并的取帧区间。空表示需要画笔。"""
    work.check()
    output = plan.output
    sequence = plan.picture.sequence
    if (plan.ai_labels or sequence.get("reframe") or output.container not in ("mp4", "mov")
            or (sequence["width"], sequence["height"]) != (output.width, output.height)
            or not float(output.fps).is_integer()):
        return ()
    tracks = [track for track in sequence["tracks"] if track["kind"] != "audio" and track["clips"]]
    if len(tracks) != 1 or tracks[0]["kind"] != "video" or tracks[0].get("hidden"):
        return ()

    fps = output.fps
    cursor = 0
    selected: list[tuple[str, int, int]] = []
    for clip in sorted(tracks[0]["clips"], key=lambda item: item["timeline_start"]):
        asset = plan.picture.assets.get(clip.get("asset_id"))
        if (not asset or asset.kind != "video" or clip.get("effects") or clip.get("transform")
                or clip.get("text_override") or clip.get("speed", 1) != 1):
            return ()
        times = [clip[key] * fps for key in ("timeline_start", "src_in", "src_out")]
        if any(abs(frame - round(frame)) > 1e-6 for frame in times):
            return ()
        start, first, end = map(round, times)
        if start != cursor or first < 0 or first >= end:
            return ()
        cursor += end - first
        selected.append((asset.file_key, first, end))
    if cursor != frame_count(plan):
        return ()

    cuts: list[Cut] = []
    required: dict[Path, int] = {}
    for key, first, end in selected:
        file = resolve(key)
        required[file] = max(required.get(file, 0), end)
        if cuts and file == cuts[-1].file and first == cuts[-1].first + cuts[-1].frames:
            first = cuts.pop().first
        cuts.append(Cut(file, first, end - first))

    if not all(_matches(file, end, output, work) for file, end in required.items()):
        return ()
    return tuple(cuts)


def _matches(file: Path, end: int, output: OutputSettings, work: FilmWork) -> bool:
    """H.264 MP4,无旋转、无变形、逐行、BT.709 有限范围。没声明颜色时,跟画笔一样只补标记。"""
    if file.suffix.lower() != ".mp4" or end > _MAX_PACKETS:
        return False
    report = work.workdir / "cut-source.json"
    try:
        work.run([
            settings.ffprobe, "-v", "error", "-select_streams", "v", "-read_intervals", f"%+#{_MAX_PACKETS + 1}",
            "-show_entries", "format=format_name,start_time:stream=codec_name,codec_tag_string,width,height,sample_aspect_ratio,"
            "field_order,pix_fmt,color_space,color_range,color_transfer,color_primaries,chroma_location,avg_frame_rate,"
            "r_frame_rate,time_base,start_pts,nb_frames:stream_side_data=side_data_type:packet=pts,duration,flags",
            "-of", "json", "-o", str(report), str(file),
        ])
        data = json.loads(report.read_bytes())
        stream, = data["streams"]
        packets = data["packets"]
        fps = int(output.fps)
        color = [stream.get(key) for key in ("color_space", "color_transfer", "color_primaries")]
        # Chromium 对标记不完整、高度不足 720 的画面会按 BT.601 解,即使单独写了 BT.709 矩阵。
        if None in color and output.height < 720:
            return False
        if not (
            "mp4" in data["format"]["format_name"].split(",") and float(data["format"]["start_time"]) == 0
            and stream["codec_name"] == "h264" and stream["codec_tag_string"] == "avc1"
            and (stream["width"], stream["height"]) == (output.width, output.height)
            and stream.get("sample_aspect_ratio", "1:1") == "1:1" and not stream.get("side_data_list")
            and stream["field_order"] == "progressive" and stream["pix_fmt"] == "yuv420p"
            and stream.get("chroma_location", "left") == "left" and stream.get("color_range", "tv") == "tv"
            and all(tag in (None, "bt709") for tag in color)
            and stream["start_pts"] == 0 and Fraction(stream["avg_frame_rate"]) == Fraction(stream["r_frame_rate"]) == fps
            and end <= int(stream["nb_frames"]) == len(packets) <= _MAX_PACKETS
        ):
            return False
        # B 帧的包按解码顺序到达。按显示时间查重、查空洞,每一帧必须正好占一格。
        ticks = 1 / (Fraction(stream["time_base"]) * fps)
        step = int(ticks)
        return (
            step == ticks and step > 0 and "K" in packets[0]["flags"]
            and all(p["duration"] == step and "D" not in p["flags"] and "C" not in p["flags"] for p in packets)
            and {p["pts"] for p in packets} == set(range(0, len(packets) * step, step))
        )
    except RenderExecutionError as error:
        if error.key != "renderErr_ffmpegExit":
            raise
        return False
    except (ValueError, KeyError, TypeError, ZeroDivisionError):
        return False


def _groups(cuts: tuple[Cut, ...]) -> Iterator[list[Cut]]:
    group: list[Cut] = []
    used = 0
    for cut in cuts:
        first, left = cut.first, cut.frames
        while left:
            count = min(left, _PART_FRAMES - used)
            group.append(Cut(cut.file, first, count))
            used += count
            first += count
            left -= count
            if used == _PART_FRAMES or len(group) == _INPUTS:
                yield group
                group, used = [], 0
    if group:
        yield group


def _command(group: list[Cut], output: OutputSettings, hardware: str | None, target: Path, progress: Path) -> list[str]:
    # 输入侧精确 seek 会从前一个关键帧开始解。剪口按帧截,不让秒数取整吃掉首尾的一帧。
    args = [settings.ffmpeg, "-v", "error", "-y", "-xerror", "-progress", str(progress)]
    for cut in group:
        args.extend(["-ss", f"{cut.first / output.fps:.9f}", "-i", str(cut.file)])
    if len(group) == 1:
        args.extend(["-map", "0:v:0", "-vf", _TAG_709])
    else:
        filters = [f"[{i}:v:0]trim=end_frame={cut.frames},setpts=PTS-STARTPTS,{_TAG_709}[v{i}]" for i, cut in enumerate(group)]
        inputs = "".join(f"[v{i}]" for i in range(len(group)))
        filters.append(f"{inputs}concat=n={len(group)}:v=1:a=0,setpts=N/{output.fps}/TB[out]")
        args.extend(["-filter_complex", ";".join(filters), "-map", "[out]"])
    return [
        *args, "-map_metadata", "-1", "-map_chapters", "-1", "-frames:v", str(sum(c.frames for c in group)),
        "-r", str(output.fps), "-fps_mode", "cfr", *video_encode_args(output, hardware),
        # 片段时长按帧记录。默认按毫秒取整,24/60fps 片段接得越多,剪口偏得越远。
        "-movie_timescale", str(int(output.fps)), str(target),
    ]


@dataclass
class _Progress:
    """一个编码器的进度。-progress 每隔一段时间和结束时各写一批,每批都有一行 frame=N。"""

    file: Path
    total: int
    frames: int = 0

    def poll(self, finished: bool) -> int:
        previous = self.frames
        if self.file.exists():
            for line in reversed(self.file.read_text(encoding="utf-8").splitlines()):
                if line.startswith("frame=") and line[6:].isdigit():
                    self.frames = int(line[6:])
                    break
        if finished and self.frames != self.total:
            detail = f"Encoded {self.frames} of {self.total} frames"
            raise RenderExecutionError("renderErr_ffmpegExit", code=1, stderr_tail=detail)
        return self.frames - previous


def encode_cuts(
    cuts: tuple[Cut, ...], output: OutputSettings, work: FilmWork, hardware: str | None, on_frames: Callable[[int], None],
) -> list[Path]:
    """分组并行编码。按时间线顺序交给成片封装,进度按各组已完成的总帧数报。"""
    parts: list[Path] = []
    done = 0
    with ThreadPoolExecutor(max_workers=3) as pool:
        pending = {}
        for index, group in enumerate(_groups(cuts)):
            part = work.workdir / f"cut-{index}.mp4"
            parts.append(part)
            report = part.with_suffix(".hw.progress" if hardware else ".progress")
            future = pool.submit(work.run, _command(group, output, hardware, part, report))
            pending[future] = _Progress(report, sum(cut.frames for cut in group))
        try:
            while pending:
                complete, _ = wait(pending, timeout=0.25, return_when=FIRST_COMPLETED)
                before = done
                for finished in complete:
                    finished.result()
                    done += pending.pop(finished).poll(finished=True)
                for future, progress in pending.items():
                    if future.running():
                        done += progress.poll(finished=False)
                if done > before:
                    on_frames(done)
                    work.check()
        finally:
            for future in pending:
                future.cancel()
    return parts
