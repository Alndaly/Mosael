"""把时间线上所有的声音混成一条(ADR 0132:画面由浏览器画,声音在这里)。

底轨、上层视频自带的声音、音频轨走的是同一条路:每一段按采样数摆到时间线上,互不重叠的几段接成一路(`_lanes`),
几路再相加、过总线(限幅 / 响度标准化)。
"""

from __future__ import annotations

import itertools
import logging
import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from app.core.child_process import run_logged
from app.core.config import settings
from app.media.probe import probe_has_audio_many
from app.media.render_plan import RenderPlan, SoundItem
from app.media.tempo import atempo_filters

SAMPLE_RATE = 48000

#: 闪避压到多少(≈ −10.5 dB)。
DUCK_GAIN = 0.3
#: 闪避压下去 / 抬回来用多久(秒):压在人声开口**之前**的 30 ms 里,抬在人声结束**之后**的 30 ms 里。
#: 一刀切的话,音乐在窗口边上瞬间掉 10 dB,听得见一声「咔」。
DUCK_RAMP = 0.03
#: 增益包络的采样率。包络是分段线性的(平台 + 30 ms 斜坡),1 kHz 足够,进滤镜图时再升到 48 kHz。
DUCK_ENVELOPE_RATE = 1000

#: 总线限幅的天花板:−1 dBFS。AAC 编码会让峰值再冒一点,留 1 dB 给它。
MASTER_CEILING = 0.891
#: 响度标准化的目标(短视频平台的常见值):整体 −14 LUFS,真峰值 −1 dBTP,响度范围 11 LU(不压得太扁)。
LOUDNORM_TARGET = "I=-14:TP=-1:LRA=11"

#: 入点比这还早就从头解,不值得快进。
_SEEK_THRESHOLD = 0.05
#: 快进点比入点再往前留这么多秒,atrim 从这里切到入点。**快进点正好落在关键帧上时**,声音解码器的头一帧没有前一帧可以叠
#: (AAC 的 MDCT 重叠、MP3 的比特池、Opus 的预滚都要前一帧),入点开头几十毫秒的声音和源对不上,听起来是一声「咔」。
#: 半秒够任何一种编码收敛。
_SEEK_PREROLL = 0.5
#: 同一份素材里,后一段的入点离前一段的出点不超过这么多秒就接着读同一路输入;再远就另开一路、快进过去。
_SHARE_MAX_GAP = 10.0


def mix_command(plan: RenderPlan, resolve: Callable[[str], Path], target: Path, workdir: Path, encoding: list[str]) -> list[str]:
    """混音的 ffmpeg 命令:整条时间线那么长的一条声音,按 `encoding` 写进 `target`。滤镜图放在 `workdir` 的文件里。"""
    graph = _MixGraph(plan, resolve, workdir)
    script = workdir / "sound.filters"
    script.write_text(graph.build(), encoding="utf-8")
    return [
        settings.ffmpeg, "-y", "-v", "error", *graph.inputs,
        _filter_script_flag(settings.ffmpeg), str(script), "-map", "[master]", "-vn", *encoding, str(target),
    ]


@dataclass
class _MixGraph:
    """一张滤镜图和它的输入。"""

    plan: RenderPlan
    resolve: Callable[[str], Path]
    workdir: Path
    inputs: list[str] = field(default_factory=list)
    filters: list[str] = field(default_factory=list)
    _input_count: int = 0

    def build(self) -> str:
        paths = {item: self.resolve(item.source.file_key) for item in self.plan.sounds}
        heard = probe_has_audio_many(path for item, path in paths.items() if item.optional)
        audible = [item for item, path in paths.items() if not item.optional or heard[path]]
        lanes = [self._lane(index, lane, paths) for index, lane in enumerate(_lanes(audible))]
        total = round(self.plan.timeline_duration * SAMPLE_RATE)
        if not lanes:
            self.filters.append(f"anullsrc=r={SAMPLE_RATE}:cl=stereo,atrim=end_sample={total}[mix]")
        else:
            #: 第一路后面补上无尽的静音,混音多长由后面按采样数截定。ffmpeg 7.0 之前的 amix 在第一路结束的那一刻就把它
            #: 关掉,还在等别的路一起混的采样全部扔掉:最后约半秒的声音没了。第一路永远不结束,就走不到那一步。
            self.filters.append(f"{lanes[0]}apad[first]")
            mixed = "".join(["[first]", *lanes[1:]])
            self.filters.append(f"{mixed}amix=inputs={len(lanes)}:normalize=0,atrim=end_sample={total}[mix]")
        self.filters.append(f"[mix]{master_bus(self.plan.output.loudnorm)}[master]")
        return ";\n".join(self.filters)

    def _open(self, *arguments: str) -> int:
        self.inputs += arguments
        self._input_count += 1
        return self._input_count - 1

    def _lane(self, index: int, lane: list[SoundItem], paths: dict[SoundItem, Path]) -> str:
        """同一条轨上前后错开的几段,接成一路。每一段前面的空档由它自己用静音垫上。"""
        sources = self._sources(index, lane, paths)
        pieces = []
        cursor = 0
        for step, item in enumerate(lane):
            begin, end = round(item.start * SAMPLE_RATE), round((item.start + item.duration) * SAMPLE_RATE)
            piece = f"[lane{index}_{step}]"
            self.filters.append(f"{sources[step]}{_placed(item, gap=begin - cursor, length=end - cursor)}{piece}")
            pieces.append(piece)
            cursor = end
        joined = f"[lane{index}]"
        self.filters.append(f"{''.join(pieces)}concat=n={len(pieces)}:v=0:a=1{joined}")
        windows = [window for item in lane for window in item.duck_windows]
        return self._ducked(index, joined, windows) if windows else joined

    def _sources(self, index: int, lane: list[SoundItem], paths: dict[SoundItem, Path]) -> list[str]:
        """这一路里每一段的声音从哪儿来:已经切到这一段、时间从 0 起。

        **同一素材接着往后用的几段共用一路输入**,由 asplit 分给各段。一条 1 小时的口播剪成 300 段,不共用就是 300 个解码器、
        300 次快进。只合并源里的位置只往前走的那几段:倒回去用的话,先解出来的声音要一直攒着等轮到它。"""
        runs: list[list[int]] = []
        for step, item in enumerate(lane):
            previous = lane[runs[-1][-1]] if runs else None
            follows = (
                previous is not None and paths[previous] == paths[item]
                and previous.source.src_out - 1e-6 <= item.source.src_in <= previous.source.src_out + _SHARE_MAX_GAP
            )
            if follows:
                runs[-1].append(step)
            else:
                runs.append([step])
        labels = [""] * len(lane)
        for run in runs:
            opens_at = lane[run[0]].source.src_in - _SEEK_PREROLL
            seek = opens_at if opens_at > _SEEK_THRESHOLD else 0.0
            number = self._open(*(["-ss", f"{seek:.6f}"] if seek else []), "-i", str(paths[lane[run[0]]]))
            taps = [f"[{number}:a]"] if len(run) == 1 else [f"[tap{index}_{step}]" for step in run]
            if len(run) > 1:
                self.filters.append(f"[{number}:a]asplit={len(run)}{''.join(taps)}")
            for step, tap in zip(run, taps, strict=True):
                source = lane[step].source
                labels[step] = f"{tap}{_cut(source.src_in - seek, source.src_out - seek)}"
        return labels

    def _ducked(self, index: int, label: str, windows: list[tuple[float, float]]) -> str:
        """整路乘上闪避的增益包络。包络升到 48 kHz、复制成双声道(不走默认的单→双混音,那会 −3 dB)。"""
        file = self.workdir / f"duck{index}.f32"
        duck_envelope(windows, self.plan.timeline_duration + 1.0).astype("<f4").tofile(file)
        number = self._open("-f", "f32le", "-ar", str(DUCK_ENVELOPE_RATE), "-ac", "1", "-i", str(file))
        self.filters.append(f"[{number}:a]aresample={SAMPLE_RATE},pan=stereo|c0=c0|c1=c0[envelope{index}]")
        self.filters.append(f"{label}[envelope{index}]amultiply[ducked{index}]")
        return f"[ducked{index}]"


def _lanes(items: Iterable[SoundItem]) -> list[list[SoundItem]]:
    """分成几路,每一路里前后不重叠。同一条轨上的片段本来就不重叠,所以通常一条轨一路。"""
    lanes: list[list[SoundItem]] = []
    for item in sorted(items, key=lambda one: (one.track_id, one.start)):
        fits = next((lane for lane in lanes if lane[-1].track_id == item.track_id and lane[-1].start + lane[-1].duration <= item.start + 1e-6), None)
        if fits is None:
            lanes.append([item])
        else:
            fits.append(item)
    return lanes


def _cut(begin: float, end: float) -> str:
    """切出 [begin, end),从切口算的 0 开始计时,开头缺的那段补成静音(带尾逗号)。

    减的是**切口**,不是第一个采样自己的时间:素材里的音轨常常比画面晚开始(AAC 的起始延迟、录屏:晚 0.2~0.5 秒),按第一个
    采样归零的话,声音会整段提前那么多,口型对不上。空着的那段由 aresample 的 first_pts=0 补上静音。"""
    return (f"atrim=start={begin:.6f}:end={end:.6f},asetpts=PTS-{begin:.6f}/TB,"
            f"aresample={SAMPLE_RATE}:min_comp=0.001:min_hard_comp=0.01:first_pts=0,")


def _placed(item: SoundItem, *, gap: int, length: int) -> str:
    """一段声音自己的处理(变速、音量、淡变),再在前面垫 `gap` 个采样的静音,凑成正好 `length` 个采样。"""
    delay = f"adelay=delays={gap}S:all=1," if gap > 0 else ""
    return (f"{atempo_filters(item.speed)}{_volume(item)}aresample={SAMPLE_RATE},aformat=sample_fmts=fltp:channel_layouts=stereo"
            f"{_fades(item)},{delay}apad=whole_len={length},atrim=end_sample={length}")


def _volume(item: SoundItem) -> str:
    """音量(带尾逗号,可为空):两个以上的关键帧是随时间变的表达式,不然就是一个数。"""
    if len(item.gain_keyframes) >= 2:
        return f"volume='{_ramps(item.gain_keyframes, f'(t)/{max(item.duration, 1e-6):.6f}')}':eval=frame,"
    return f"volume={item.gain}," if abs(item.gain - 1.0) > 0.001 else ""


def _fades(item: SoundItem) -> str:
    """淡入淡出(带前导逗号,可为空)。"""
    fades = ""
    if item.fade_in > 0:
        fades += f",afade=t=in:st=0:d={item.fade_in}"
    if item.fade_out > 0:
        fades += f",afade=t=out:st={max(0.0, round(item.duration - item.fade_out, 6))}:d={item.fade_out}"
    return fades


def _ramps(points: tuple[tuple[float, float], ...], progress: str) -> str:
    """关键帧 → ffmpeg 表达式:逐段直线,头一个点之前、末一个点之后停在端点值(和前端 sampleGain 一致)。

    各段按**二分**套 if(lt(progress,t),左半,右半),嵌套深度是 log2(段数):ffmpeg 的表达式解析器只认 100 层。"""
    pieces = [f"{points[0][1]:.6f}"]
    for (t0, v0), (t1, v1) in itertools.pairwise(points):
        slope = (v1 - v0) / (t1 - t0) if t1 - t0 > 1e-6 else 0.0
        pieces.append(f"{v0:.6f}{slope:+.6f}*({progress}-{t0:.6f})" if slope else f"{v0:.6f}")
    pieces.append(f"{points[-1][1]:.6f}")

    def between(first: int, last: int) -> str:
        """第 first 截到第 last 截(含)。第 k 截和下一截的分界是第 k 个关键帧。"""
        if first == last:
            return pieces[first]
        middle = (first + last) // 2
        return f"if(lt({progress},{points[middle][0]:.6f}),{between(first, middle)},{between(middle + 1, last)})"

    return between(0, len(points))


def duck_envelope(windows: Iterable[tuple[float, float]], length: float) -> np.ndarray:
    """闪避的增益包络:窗口外 1、窗口里 DUCK_GAIN,两头各一段 DUCK_RAMP 的线性斜坡。时间是时间线时间。

    写成一个文件,不写成 volume 的 enable 表达式:一条配音一个窗口,译配一集一两百句,表达式超过 ffmpeg 的解析上限。
    窗口挨得比两段斜坡还近时取两者的小值,中间不回弹。

    不用 sidechaincompress(按人声电平触发):预览(audioMix.audioGainAt)是按窗口压到 0.3 的,按电平压两边听起来就不一样了。"""
    rate = DUCK_ENVELOPE_RATE
    envelope = np.ones(math.ceil(length * rate) + 1, dtype=np.float32)
    ramp = max(1, round(DUCK_RAMP * rate))
    down = np.linspace(1.0, DUCK_GAIN, ramp + 1, dtype=np.float32)
    for start, end in windows:
        low, high = round(start * rate), round(end * rate)
        for at, values in ((low - ramp, down), (low, np.full(max(0, high - low), DUCK_GAIN, np.float32)), (high, down[::-1])):
            first, last = max(0, at), min(len(envelope), at + len(values))
            if last > first:
                envelope[first:last] = np.minimum(envelope[first:last], values[first - at:last - at])
    return envelope


def master_bus(loudnorm: bool) -> str:
    """混音之后、编码之前的总线。

    **限幅总是有**:几路是直接相加的,增益关键帧又能拉到 4 倍,人声 + 音乐 + 原声叠在一起轻易超过 ±1,编码时被硬削成方波。
    alimiter 在 −1 dBFS 处软压:level=0 不做自动增益(不改没超的部分),latency=1 补偿它的前视延迟(不然整条声音晚 5 ms)。

    **响度标准化可选,默认关**:单遍的 loudnorm 会改动混音的起伏,预览听不到它;主流平台播放时自己会做响度归一。它会把采样率
    升到 192 kHz,后面接一个 aresample 拉回来。"""
    normalize = f"loudnorm={LOUDNORM_TARGET},aresample={SAMPLE_RATE}," if loudnorm else ""
    return f"{normalize}alimiter=limit={MASTER_CEILING}:level=0:latency=1"


_FILTER_SCRIPT_FLAGS: dict[str, str] = {}


def _filter_script_flag(ffmpeg: str) -> str:
    """「从文件读滤镜图」在这台机器的 ffmpeg 上怎么写(按可执行文件缓存)。放进文件,命令行就和时间线多长无关了
    (Windows 上一条命令最长 32767 个字符)。

    ffmpeg 7.0 起是通用的 `-/filter_complex <文件>`,旧的 `-filter_complex_script` 8.0 起删了;6.x 及更早只认后者。所以看
    `-h full` 里还列不列它。探测没成就按新版算,但**不记住**。"""
    if ffmpeg in _FILTER_SCRIPT_FLAGS:
        return _FILTER_SCRIPT_FLAGS[ffmpeg]
    try:
        probe = run_logged(
            [ffmpeg, "-hide_banner", "-h", "full"],
            capture_output=True, text=True, timeout=20, what="ffmpeg 选项探测", level=logging.DEBUG,
        )
    except Exception:  # noqa: BLE001 — 探测失败不该挡住导出
        return "-/filter_complex"
    if probe.returncode != 0 or not probe.stdout:
        return "-/filter_complex"
    flag = "-filter_complex_script" if "-filter_complex_script" in probe.stdout else "-/filter_complex"
    _FILTER_SCRIPT_FLAGS[ffmpeg] = flag
    return flag
