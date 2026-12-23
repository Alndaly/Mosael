"""一次导出要做什么:多长、什么格式、画面照哪份时间线画、混哪几段声音。纯数据,不碰数据库也不碰 ffmpeg。

画面和声音的写法不同,因为做它们的人不同(ADR 0132):

- **画面**原样交给前端那支画笔(`PictureSource`),谁在场、怎么摆、怎么调色、字长什么样都由它说了算 —— 后端不再解读一遍;
- **声音**在这里展开成一段段的 `SoundItem`,由 `sound_mix` 混成一条。
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from app.core.i18n import tr

#: 导出能选的格式。视频三种都带声音;音频三种只出整条时间线混好的声音,不起浏览器。
VIDEO_CONTAINERS = ("mp4", "mov", "webm")
AUDIO_CONTAINERS = ("mp3", "wav", "m4a")

X264_PRESETS = frozenset(
    {"ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"}
)

#: 片段能变速的范围(倍)。
SPEED_RANGE = (0.25, 4.0)

#: 时间线上相差这么点以内算同一刻(秒)。
SAME_TIME = 1e-6
#: 剪口去爆音(ADR 0117 §5):同一条轨上首尾相接的两段声音,各加 10 ms 微淡入 / 淡出。预览 audioMix 用同一个数。
MICRO_FADE = 0.010


class RenderPlanError(ValueError):
    pass


@dataclass(frozen=True)
class OutputSettings:
    """成片的尺寸和编码(导出对话框可调)。"""

    width: int
    height: int
    fps: float
    #: CRF 越小画质越高;preset 是 x264 速度档。
    crf: int = 20
    encode_preset: str = "veryfast"
    #: 写进成片文件的元数据(key, value),比如 AI 生成内容的 AIGC 隐式标识(ADR 0028 §5)。
    metadata: tuple[tuple[str, str], ...] = ()
    #: 响度标准化:整条混音拉到 −14 LUFS / −1 dBTP。限幅不看它,总是有。
    loudnorm: bool = False
    #: 成片的格式(就是扩展名)。
    container: str = "mp4"

    def __post_init__(self) -> None:
        if self.container not in VIDEO_CONTAINERS + AUDIO_CONTAINERS:
            raise RenderPlanError(f"Unknown export format {self.container!r}")
        if not 0 <= self.crf <= 51 or self.encode_preset not in X264_PRESETS:
            raise RenderPlanError(f"Unknown export quality {self.crf}/{self.encode_preset!r}")

    @property
    def audio_only(self) -> bool:
        return self.container in AUDIO_CONTAINERS


@dataclass(frozen=True)
class FilmAsset:
    """画面上用到的一份素材。"""

    kind: str  # video | image
    file_key: str


@dataclass(frozen=True)
class PictureSource:
    """画面照什么画。`sequence` 是剪辑台从接口读到的那个形状里画法要看的几项(见 domain/render)。"""

    sequence: dict[str, Any]
    assets: dict[str, FilmAsset]
    #: LUT id → 文件。
    luts: dict[str, str]
    #: 上传的字体:字族名 → 文件。
    fonts: dict[str, str]

    def clips(self) -> list[dict[str, Any]]:
        """用到画面素材的片段。"""
        return [clip for track in self.sequence["tracks"] for clip in track["clips"] if clip["asset_id"] in self.assets]


@dataclass(frozen=True)
class SoundSource:
    asset_id: str
    file_key: str
    src_in: float
    src_out: float


@dataclass(frozen=True)
class SoundItem:
    """时间线上的一段声音:音频轨上的片段,或者视频片段自带的声音。"""

    clip_id: str
    track_id: str
    start: float
    duration: float
    source: SoundSource
    speed: float = 1.0
    gain: float = 1.0
    #: 音量关键帧:(片段进度 0–1, 增益)。少于两个时看 `gain`。
    gain_keyframes: tuple[tuple[float, float], ...] = ()
    fade_in: float = 0.0
    fade_out: float = 0.0
    #: 闪避:这些时段里(时间线时间)别的轨上有人说话,这一段压低。
    duck_windows: tuple[tuple[float, float], ...] = ()
    #: 视频自带的声音:素材里可能根本没有音轨,混之前探一下,没有就跳过。音频轨上的必须有。
    optional: bool = False


@dataclass(frozen=True)
class AiLabelItem:
    """「AI 生成」显式标识的一块(ADR 0028 §5)。不是花字:用户改不了它的样子,它也不跟画面走;样子在前端
    `filmExport/FilmOverlay`。字号、边距都是**成片像素**,按画幅短边算:换分辨率导出跟着缩放。

    `placement`:top_left 是片头那一块大字,贴左上角;top_right 是整片右上角那一行。两块都按边距贴边,长短不同的文字都不会
    被裁。片头那块不放正中:数字人出镜、口播的片头人脸正好在中间,标识办法要的是「起始画面」加显著提示,没有要求居中。"""

    start: float
    duration: float
    text: str
    font_size: float
    placement: str
    margin: float


@dataclass(frozen=True)
class RenderPlan:
    sequence_id: str
    sequence_revision: int
    timeline_duration: float
    output: OutputSettings
    picture: PictureSource
    sounds: tuple[SoundItem, ...] = ()
    ai_labels: tuple[AiLabelItem, ...] = ()
    render_plan_hash: str = field(default="", compare=False)

    def asset_ids(self) -> list[str]:
        """成片用到的素材,不重复:看得见的、听得见的。"""
        return list(dict.fromkeys([*self.picture.assets, *(item.source.asset_id for item in self.sounds)]))


def frame_count(plan: RenderPlan) -> int:
    """片长在建计划时取整到微秒。先在秒上扣掉半个微秒的舍入误差,再向上取整到帧。"""
    return max(1, math.ceil((plan.timeline_duration - 0.5e-6) * plan.output.fps))


@dataclass(frozen=True)
class SoundClip:
    """一条听得见的片段,和它那条轨上的开关。轨道静音、片段静音、被别处的独奏关掉的不在这里。"""

    clip: dict[str, Any]
    track_id: str
    file_key: str
    #: 这条轨给别的声音让路。
    ducked: bool = False
    #: 视频自带的声音(见 SoundItem.optional)。
    from_video: bool = False


def heard_clips(tracks: list[dict[str, Any]], assets: dict[str, FilmAsset]) -> list[SoundClip]:
    """听得见的片段:音频轨上的,和视频片段自带的声音(图片没有)。和预览(playback/audioMix)同一条判据 ——
    这里不探文件:没有音轨的视频两边都当有声处理,好过两边各猜各的。"""
    solo_active = any(track["solo"] for track in tracks)
    heard = []
    for track in tracks:
        if track["kind"] not in ("video", "audio") or track["muted"] or (solo_active and not track["solo"]):
            continue
        for clip in track["clips"]:
            if clip["muted"] or not clip["asset_id"]:
                continue
            asset = assets[clip["asset_id"]]
            if track["kind"] == "audio" or asset.kind == "video":
                heard.append(SoundClip(
                    clip=clip, track_id=track["id"], file_key=asset.file_key, ducked=bool(track["duck"]), from_video=track["kind"] == "video",
                ))
    return heard


def build_render_plan(
    *,
    sequence_id: str,
    revision: int,
    output: OutputSettings,
    picture: PictureSource,
    shown: Iterable[dict[str, Any]],
    heard: Iterable[SoundClip],
    ai_label: str = "",
) -> RenderPlan:
    """`shown` 是画面上看得见的片段(画面、花字、字幕),`heard` 是听得见的。片长到最后一段结束为止。

    `ai_label`:显式标识的那几个字,空 = 不加。"""
    heard = list(heard)
    duration = max((clip_end(clip) for clip in itertools.chain(shown, (one.clip for one in heard))), default=0.0)
    if duration <= SAME_TIME:
        raise RenderPlanError(tr("renderErr_nothingToExport"))
    plan = RenderPlan(
        sequence_id=sequence_id,
        sequence_revision=revision,
        timeline_duration=round(duration, 6),
        output=output,
        picture=picture,
        sounds=_sound_items(heard),
        ai_labels=_ai_label_items(ai_label, duration, output) if ai_label else (),
    )
    digest = hashlib.sha256(json.dumps(asdict(plan), sort_keys=True, default=str).encode()).hexdigest()[:32]
    return replace(plan, render_plan_hash=digest)


def clip_timing(clip: dict[str, Any]) -> tuple[float, float]:
    """(倍速, 在时间线上占几秒)。"""
    speed = float(clip["speed"] if clip.get("speed") is not None else 1.0)
    if not SPEED_RANGE[0] <= speed <= SPEED_RANGE[1]:
        raise RenderPlanError(f"Clip {clip['id']} has speed outside [0.25, 4]")
    duration = (float(clip["src_out"]) - float(clip["src_in"])) / speed
    if duration <= 0:
        raise RenderPlanError(f"Clip {clip['id']} has non-positive duration")
    return speed, duration


def clip_end(clip: dict[str, Any]) -> float:
    return float(clip["timeline_start"]) + clip_timing(clip)[1]


# ---- 声音 ----


def _sound_items(heard: list[SoundClip]) -> tuple[SoundItem, ...]:
    """每一段的起止、音量、淡变、闪避。语义和预览的 audioMix 一致(contracts/audio-mix-cases.json)。"""
    #: 让别人闪避的声音:自己不闪避、也不是环境声(雨声、水滴不是说话的人,让它把配乐压下去只会让整段更轻)。
    speaking = [
        (float(one.clip["timeline_start"]), clip_end(one.clip))
        for one in heard if not one.ducked and not _effects(one.clip).get("ambience")
    ]
    items = []
    for one in sorted(heard, key=lambda each: float(each.clip["timeline_start"])):
        clip, effects = one.clip, _effects(one.clip)
        start = float(clip["timeline_start"])
        speed, duration = clip_timing(clip)
        fade_in, fade_out = _fades(effects, duration)
        items.append(SoundItem(
            clip_id=str(clip["id"]), track_id=one.track_id, start=start, duration=round(duration, 6), speed=speed,
            source=SoundSource(str(clip["asset_id"]), one.file_key, float(clip["src_in"]), float(clip["src_out"])),
            gain=float(clip.get("gain", 1.0)), gain_keyframes=_gain_keyframes(effects), fade_in=fade_in, fade_out=fade_out,
            duck_windows=_overlaps(start, start + duration, speaking) if one.ducked else (), optional=one.from_video,
        ))
    return tuple(_with_micro_fades(items))


def _effects(clip: dict[str, Any]) -> dict[str, Any]:
    return clip.get("effects") or {}


def _fades(effects: dict[str, Any], duration: float) -> tuple[float, float]:
    """淡入、淡出各几秒;加起来比片段长就按比例一起缩。"""
    fade_in, fade_out = (max(0.0, float(effects.get(key) or 0.0)) for key in ("fade_in", "fade_out"))
    ratio = min(1.0, duration / (fade_in + fade_out)) if fade_in + fade_out > 0 else 1.0
    return round(fade_in * ratio, 6), round(fade_out * ratio, 6)


def _gain_keyframes(effects: dict[str, Any]) -> tuple[tuple[float, float], ...]:
    """`effects.gain_keyframes`([{t, gain}]) → 按时间排好、钳过范围的 (t, gain)。读不出数的点不算。"""
    raw = effects.get("gain_keyframes")
    points: list[tuple[float, float]] = []
    for point in raw if isinstance(raw, list) else []:
        try:
            points.append((max(0.0, min(1.0, float(point["t"]))), max(0.0, min(4.0, float(point["gain"])))))
        except (KeyError, TypeError, ValueError):
            continue
    return tuple(sorted(points))


def _overlaps(start: float, end: float, spans: list[tuple[float, float]]) -> tuple[tuple[float, float], ...]:
    """[start, end] 里和 `spans` 重叠的时段,挨着的并成一段。"""
    merged: list[tuple[float, float]] = []
    for low, high in sorted((max(start, low), min(end, high)) for low, high in spans):
        if high - low <= 0.01:
            continue
        if merged and low <= merged[-1][1] + 0.01:
            merged[-1] = (merged[-1][0], max(merged[-1][1], high))
        else:
            merged.append((low, high))
    return tuple((round(low, 6), round(high, 6)) for low, high in merged)


def _with_micro_fades(items: list[SoundItem]) -> list[SoundItem]:
    """同一条轨上首尾相接的两段,剪口两边没有用户淡变的各补一段微淡变(见 MICRO_FADE)。"""
    out = list(items)
    by_track = sorted(range(len(out)), key=lambda index: (out[index].track_id, out[index].start))
    for before, after in itertools.pairwise(by_track):
        left, right = out[before], out[after]
        if left.track_id != right.track_id or abs(left.start + left.duration - right.start) > SAME_TIME:
            continue
        fade = round(min(MICRO_FADE, left.duration / 2, right.duration / 2), 6)
        out[before] = replace(left, fade_out=left.fade_out or fade)
        out[after] = replace(right, fade_in=right.fade_in or fade)
    return out


# ---- 「AI 生成」标识 ----

#: 片头那一块停多久(秒)。《人工智能生成合成内容标识办法》要求视频在**起始画面**和播放区域周边加提示。
AI_LABEL_OPENING_SECONDS = 3.0
#: 标识的大小按画幅**短边**的比例给(成片像素):1080 宽的竖屏片头字 65 px、角标 30 px;720 宽的 43 / 20 px。
AI_LABEL_OPENING_SIZE = 0.06
AI_LABEL_CORNER_SIZE = 0.028
AI_LABEL_MARGIN = 0.03
#: 角标再小就读不出了(480p 的短边乘出来只有 13 px)。
AI_LABEL_MIN_SIZE = 16.0


def _ai_label_items(text: str, duration: float, output: OutputSettings) -> tuple[AiLabelItem, ...]:
    """显式标识(ADR 0028 §5):片头左上角一块大字,整片右上角一行小字。成片里有,预览里没有(预览不是要发布的东西)。"""
    short = min(output.width, output.height)

    def label(seconds: float, size: float, placement: str) -> AiLabelItem:
        return AiLabelItem(
            start=0.0, duration=round(seconds, 6), text=text, font_size=round(max(AI_LABEL_MIN_SIZE, short * size), 1),
            placement=placement, margin=round(short * AI_LABEL_MARGIN),
        )

    return (
        label(min(AI_LABEL_OPENING_SECONDS, duration), AI_LABEL_OPENING_SIZE, "top_left"),
        label(duration, AI_LABEL_CORNER_SIZE, "top_right"),
    )
