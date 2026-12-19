"""片段与画面属性:变速、音量、分离音频、特效、画面变换与改画幅。"""

from __future__ import annotations

import math
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Asset, Clip, Sequence, Track
from app.domain.sequences._timeline import (
    _record_operation,
    _require_clip,
    _require_sequence,
    finite_number,
    require_speed,
    timeline_span,
    validate_canvas,
)
from app.domain.sequences.coverage import EPS, clip_end, clips_on_track, shift
from app.domain.sequences.errors import SequenceDomainError, SequenceNotFound
from app.domain.sequences.journal import Journal
from app.domain.sequences.links import new_link_group, with_links
from app.domain.sequences.text_fonts import effects_with_font_family
from app.domain.sequences.tracks import next_track_name
from app.media import looks, motion_presets, text_looks
from app.media.looks import GRADE_FIELDS
from app.media.render_plan import DEFAULT_BACKGROUND, TRANSFORM_BOUNDS, TRANSFORM_DEFAULTS, WIPE_SECONDS, read_color


@dataclass(frozen=True)
class SetClipEffects:
    clip_id: str
    effects: dict[str, Any]
    actor_id: str | None = None


@dataclass(frozen=True)
class PatchClipEffects:
    """一组片段的 effects 各改几个键(值为 None = 去掉这个键),记成**一条**操作、一步撤销。

    滤镜库的套用 / 清除、花字的样式与动效(ADR 0117)都落在这里:它们改的都是 effects 里的某一个键,
    整份覆盖(`SetClipEffects`)会让调用方先读再写,批量时还会变成 N 步撤销。"""

    clip_ids: tuple[str, ...]
    patch: dict[str, Any]
    #: 这些键的值是对象,**浅合并**进片段原来的那一份(子键为 None = 去掉这个子键),而不是整个换掉 ——
    #: 改花字的颜色不该把它的字体、字号冲掉;套模板 = 外观那几个键先清掉再写模板的(text_looks.preset_patch)。
    merge: frozenset[str] = frozenset()
    actor_id: str | None = None


@dataclass(frozen=True)
class SetClipSpeed:
    clip_id: str
    speed: float
    #: 变速改了片段在时间线上的长度,后面的片段怎么办:
    #:
    #: - True(默认,剪映的习惯):同轨后续片段跟着推开 / 拉回,彼此的间距保留 —— 慢放不会盖住下一段,
    #:   快放也不会在后面留出一截空白;
    #: - False:后面的一段都不动。快放留出空当;慢放到会盖住下一段时**拒绝**,而不是替用户把下一段
    #:   裁掉 —— 改的是这一段的属性,用户没有在「放下」什么,悄悄删掉别人的画面是最难发现的那种错。
    ripple: bool = True
    #: 链接组一起变速(分离出去的音频和画面同速,才对得上);False = 只改这一段。见 links.py。
    linked: bool = True
    actor_id: str | None = None


def set_clip_speed(db: Session, sequence_id: str, op: SetClipSpeed) -> Sequence:
    sequence = _require_sequence(db, sequence_id)
    clip = _require_clip(db, sequence_id, op.clip_id)
    speed = require_speed(op.speed)
    group = with_links(db, [clip], linked=op.linked)
    if not op.ripple:
        # 先全部量过再动手:组里第二段放不下时,第一段不该已经改了速。
        for one in group:
            _ensure_room(db, one, speed)
    journal = Journal(db, sequence)
    for one in group:
        _respeed(journal, one, speed, ripple=op.ripple)
    _record_operation(
        db,
        sequence,
        kind="set_clip_speed",
        payload={"clip_id": clip.id, "speed": speed, "changes": journal.entries},
        summary={"operation": "set_clip_speed", "clip_id": clip.id},
        actor_id=op.actor_id,
    )
    return sequence


def _followers(db: Session, clip: Clip) -> list[Clip]:
    end = clip_end(clip)
    return [other for other in clips_on_track(db, clip.track_id) if other.id != clip.id and other.timeline_start >= end - EPS]


def _ensure_room(db: Session, clip: Clip, speed: float) -> None:
    """不推开后面的时,改速之后放不放得下;放不下就拒绝。"""
    new_end = clip.timeline_start + (clip.src_out - clip.src_in) / speed
    next_start = min((other.timeline_start for other in _followers(db, clip)), default=float("inf"))
    if new_end > next_start + EPS:
        raise SequenceDomainError("seqErr_speedWouldOverlap")


def _respeed(journal: Journal, clip: Clip, speed: float, *, ripple: bool) -> None:
    followers = _followers(journal.db, clip)
    old_end = clip_end(clip)
    journal.update(clip, speed=speed)
    if ripple:
        shift(journal, followers, clip_end(clip) - old_end)


@dataclass(frozen=True)
class SetClipGain:
    clip_id: str
    #: None = 这一项不变。「把这段静音」只说了 muted —— 顺手把音量改回 1 不是用户要的。
    gain: float | None = None
    muted: bool | None = None
    actor_id: str | None = None


def set_clip_gain(db: Session, sequence_id: str, op: SetClipGain) -> Sequence:
    """A clip's own audio level/mute (a video clip carries its audio, like PR/DaVinci)."""
    sequence = _require_sequence(db, sequence_id)
    clip = _require_clip(db, sequence_id, op.clip_id)
    # 先问有限再钳:NaN 过 min/max 会被钳成 4.0 —— 一次除以零,片段就被推到最大音量。
    gain = clip.gain if op.gain is None else max(0.0, min(4.0, finite_number("gain", op.gain)))
    muted = clip.muted if op.muted is None else bool(op.muted)
    previous = {"gain": clip.gain, "muted": clip.muted}
    clip.gain = gain
    clip.muted = muted
    _record_operation(
        db,
        sequence,
        kind="set_clip_gain",
        payload={"clip_id": clip.id, "gain": gain, "muted": muted, "previous": previous},
        summary={"operation": "set_clip_gain", "clip_id": clip.id},
        actor_id=op.actor_id,
    )
    return sequence


#: 分离音频时跟着声音走的特效:音频淡入淡出、音量关键帧(都按片段计时,分出来的那段时长相同)。
#: 此前只带了速度和音量:声音一分离,淡入淡出和音量曲线就没了,而视频片段被静音,那份设置再也听不见。
#: 画面那一侧的(调色、画面淡变、花字样式、外观)留在视频片段上。
AUDIO_EFFECT_KEYS = ("fade_in", "fade_out", "gain_keyframes")


@dataclass(frozen=True)
class DetachClipAudio:
    clip_id: str
    #: 放到音频轨上的那份声音。缺省是片段自己的素材;译配分离人声时换成它的背景音 ——
    #: 这时源片段也可以在音频轨上(之前已经分离过一次的原声)。
    audio_asset_id: str | None = None
    #: `audio_asset_id` 那份声音从源素材的第几秒开始。只拆了用到的那一段的背景音(见 voices/original_audio)
    #: 不是从第 0 秒开始的:片段的入出点要减掉这个偏移才对得上同一句话。
    audio_src_offset: float = 0.0
    actor_id: str | None = None


def _range_free(track: Track, start: float, end: float) -> bool:
    for other in track.clips:
        other_end = other.timeline_start + timeline_span(other)
        if start < other_end - 1e-6 and other.timeline_start < end - 1e-6:
            return False
    return True


def detach_clip_audio(db: Session, sequence_id: str, op: DetachClipAudio) -> Sequence:
    """Split a video clip's audio onto an audio track (PR/DaVinci 分离音频): copy the clip's
    audio to the first free audio track (creating one if needed) and mute the source clip so the
    audio isn't doubled. The detached audio inherits the clip's speed/gain.

    With `audio_asset_id` the copy plays *that* asset instead (same timing) — the dub flow puts a
    clip's separated background there. Tracks with a role (the dub track) are never chosen.
    """
    sequence = _require_sequence(db, sequence_id)
    clip = _require_clip(db, sequence_id, op.clip_id)
    track = db.get(Track, clip.track_id)
    replacing = bool(op.audio_asset_id)
    if track is None or track.kind not in (("video", "audio") if replacing else ("video",)):
        raise SequenceDomainError("seqErr_detachAudioVideoOnly")
    if not clip.asset_id:
        raise SequenceDomainError("seqErr_clipNoAudioSource")
    audio_asset_id = op.audio_asset_id or clip.asset_id
    if replacing:
        audio_asset = db.get(Asset, audio_asset_id)
        if audio_asset is None or audio_asset.workspace_id != sequence.workspace_id or audio_asset.kind not in ("audio", "video"):
            raise SequenceNotFound("Asset not found")
    duration = timeline_span(clip)
    start, end = clip.timeline_start, clip.timeline_start + duration
    offset = op.audio_src_offset if replacing else 0.0
    if offset < 0 or clip.src_in - offset < -1e-6:
        raise SequenceDomainError("seqErr_detachAudioOffset")
    audio_in, audio_out = max(0.0, clip.src_in - offset), clip.src_out - offset

    audio_tracks = sorted((t for t in sequence.tracks if t.kind == "audio" and not t.role), key=lambda t: t.position)
    # 锁定的音频轨不挑:往上面放东西就是在改它。
    target = next((t for t in audio_tracks if t.id != track.id and not t.locked and _range_free(t, start, end)), None)
    journal = Journal(db, sequence)
    if target is None:
        target = journal.create_track(
            Track(
                sequence_id=sequence.id,
                kind="audio",
                name=next_track_name(sequence, "audio"),
                position=max((t.position for t in sequence.tracks), default=-1) + 1,
            )
        )

    # 画和分离出去的声音进同一个链接组:之后移动、修剪、切分、删除默认一起,音画不会被单独拖开。
    # 画面已经在一个组里(之前分离过一次)就加进那一组。
    group = clip.link_group or new_link_group()
    journal.create(
        Clip(
            workspace_id=sequence.workspace_id,
            sequence_id=sequence.id,
            track_id=target.id,
            asset_id=audio_asset_id,
            timeline_start=clip.timeline_start,
            src_in=audio_in,
            src_out=audio_out,
            speed=clip.speed,
            gain=clip.gain,
            # 声音原先静着的,分出来也静着 —— 分离是搬家,不是顺手把声音打开。
            muted=clip.muted,
            effects={key: deepcopy(clip.effects[key]) for key in AUDIO_EFFECT_KEYS if key in (clip.effects or {})},
            link_group=group,
        )
    )
    journal.update(clip, muted=True, link_group=group)

    _record_operation(
        db,
        sequence,
        kind="detach_clip_audio",
        payload={"clip_id": clip.id, "changes": journal.entries},
        summary={"operation": "detach_clip_audio", "clip_id": clip.id},
        actor_id=op.actor_id,
    )
    return sequence


def _effect_number(key: str, value: Any, lo: float, hi: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise SequenceDomainError("seqErr_effectBadValue", effect=key)
    return max(lo, min(hi, float(value)))


def _effect_dict(key: str, value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise SequenceDomainError("seqErr_effectBadValue", effect=key)
    return value


def _finite_leaves(key: str, value: Any) -> Any:
    """一棵 JSON 里的每个数都得是有限的。存下的 NaN 序列化出来不是合法 JSON(见 finite_number)。"""
    if isinstance(value, float) and not math.isfinite(value):
        raise SequenceDomainError("seqErr_effectBadValue", effect=key)
    if isinstance(value, dict):
        return {k: _finite_leaves(key, v) for k, v in value.items()}
    if isinstance(value, list):
        return [_finite_leaves(key, v) for v in value]
    return value


def _clean_fade(key: str, value: Any) -> float:
    #: 淡变长度(秒)。超过片段长度的由渲染端按比例收(render_plan._fades),这里只挡负数和非数。
    return _effect_number(key, value, 0.0, 3600.0)


def _clean_flag(key: str, value: Any) -> bool:
    if not isinstance(value, bool):
        raise SequenceDomainError("seqErr_effectBadValue", effect=key)
    return value


def _clean_look(key: str, value: Any) -> dict[str, Any]:
    """滤镜库(ADR 0117 §1):`{id, intensity}`,id 必须在目录里,强度 0..1(缺省 1)。"""
    raw = _effect_dict(key, value)
    look_id = raw.get("id")
    if not isinstance(look_id, str) or looks.catalog().get(look_id) is None:
        raise SequenceDomainError("seqErr_effectBadValue", effect=f"{key}.id")
    intensity = _effect_number(f"{key}.intensity", raw.get("intensity", 1.0), 0.0, 1.0)
    return {"id": look_id, "intensity": intensity}


def _clean_curve(key: str, points: Any) -> list[list[float]]:
    if not isinstance(points, list):
        raise SequenceDomainError("seqErr_effectBadValue", effect=key)
    cleaned: list[list[float]] = []
    for point in points:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise SequenceDomainError("seqErr_effectBadValue", effect=key)
        cleaned.append([_effect_number(key, point[0], 0.0, 1.0), _effect_number(key, point[1], 0.0, 1.0)])
    return cleaned


def _clean_color(key: str, value: Any) -> dict[str, Any]:
    """调色:滑杆值归一化到 [-1, 1](与 render_plan._grade_value 同一范围),LUT 是 id,曲线每通道一串 [x, y]。"""
    raw = _effect_dict(key, value)
    out: dict[str, Any] = {}
    for name in GRADE_FIELDS:
        if raw.get(name) is not None:
            out[name] = _effect_number(f"{key}.{name}", raw[name], -1.0, 1.0)
    if raw.get("lut"):
        if not isinstance(raw["lut"], str):
            raise SequenceDomainError("seqErr_effectBadValue", effect=f"{key}.lut")
        out["lut"] = raw["lut"][:64]
    if raw.get("curves") is not None:
        curves = _effect_dict(f"{key}.curves", raw["curves"])
        out["curves"] = {
            channel: _clean_curve(f"{key}.curves.{channel}", curves[channel])
            for channel in ("luma", "r", "g", "b")
            if curves.get(channel) is not None
        }
    return out


def _clean_gain_keyframes(key: str, value: Any) -> list[dict[str, float]]:
    """音量关键帧 [{t, gain}]:t 是片段内进度 [0, 1],gain 与片段音量同一范围 [0, 4]。"""
    if not isinstance(value, list):
        raise SequenceDomainError("seqErr_effectBadValue", effect=key)
    points = []
    for point in value:
        if not isinstance(point, dict):
            raise SequenceDomainError("seqErr_effectBadValue", effect=key)
        points.append({"t": _effect_number(key, point.get("t"), 0.0, 1.0),
                       "gain": _effect_number(key, point.get("gain"), 0.0, 4.0)})
    return sorted(points, key=lambda point: point["t"])


def _clean_wipe(key: str, value: Any) -> dict[str, float]:
    """擦除入场 / 出场 `{duration, angle?}`:时长(秒)和方向(度,0 向右、90 向下),越界的拒。"""
    raw = _effect_dict(key, value)
    return {
        "duration": _effect_number(f"{key}.duration", raw.get("duration"), *WIPE_SECONDS),
        "angle": _effect_number(f"{key}.angle", raw.get("angle", 0.0), -180.0, 180.0),
    }


def _clean_nested_style(key: str, value: Any) -> dict[str, Any]:
    """花字样式与外观(蒙版 / 描边 / 阴影):两端的读取器逐字段回落默认值、各自钳范围(render_plan 的
    _read_text_style / _read_appearance 与前端的同名函数,由契约语料钉住)—— 这里不再抄一份范围,
    只挡住它们读不了的:不是对象、带着非有限的数。"""
    return _finite_leaves(key, _effect_dict(key, value))


def clean_text_animation(key: str, value: Any, slots: tuple[str, ...] = ("in", "out", "loop")) -> dict[str, Any]:
    """文字动效 `{in?: {id, duration?}, out?: …, loop?: {id}}`(ADR 0117 §2):id 必须是目录里对应那一类的,
    时长 0.05–10 秒。写错的 id **拒**,报错里列出可用的 —— 智能体照着改就行。字幕的动效只有入场 / 出场(`slots`)。"""
    raw = _effect_dict(key, value)
    out: dict[str, Any] = {}
    for slot in slots:
        if raw.get(slot) is None:
            continue
        entry = _effect_dict(f"{key}.{slot}", raw[slot])
        found = text_looks.animation(str(entry.get("id") or ""))
        if found is None or found.kind != slot:
            available = ", ".join(one.id for one in text_looks.animations() if one.kind == slot)
            raise SequenceDomainError("seqErr_unknownTextAnimation", slot=slot, animation=str(entry.get("id")), available=available)
        cleaned: dict[str, Any] = {"id": found.id}
        if entry.get("duration") is not None and slot != "loop":
            cleaned["duration"] = _effect_number(f"{key}.{slot}.duration", entry["duration"], 0.05, 10.0)
        out[slot] = cleaned
    return out


#: effects 里**认得的键** → 怎么清洗。渲染端(render_plan)和预览读的就是这些。
_EFFECT_CLEANERS: dict[str, Any] = {
    "look": _clean_look,
    "color": _clean_color,
    "fade_in": _clean_fade,
    "fade_out": _clean_fade,
    "video_fade_in": _clean_fade,
    "video_fade_out": _clean_fade,
    "wipe_in": _clean_wipe,
    "wipe_out": _clean_wipe,
    "gain_keyframes": _clean_gain_keyframes,
    #: 环境声:这段声音让音乐垫在下面,但**不触发音乐闪避** —— 雨声、水滴不是说话的人,
    #: 把它们当成闪避的触发源会把配乐压掉约 10.5 dB,整段反而比原来更轻。
    "ambience": _clean_flag,
    "text_style": _clean_nested_style,
    "text_animation": clean_text_animation,
    "appearance": _clean_nested_style,
}


def clean_effects(raw: Any) -> dict[str, Any]:
    """收进来的 effects 清洗成渲染端读得了的样子;读不了的值**拒**,而不是存下来。

    此前 set_clip_effects 原样存:`{"fade_in": "abc"}`、`{"color": [1, 2]}`、嵌套的 NaN 全都收,
    而它们要到**导出**时才炸 —— 渲染计划里 float("abc") / list.get 抛出来,是一个 500,
    离用户填错的那一刻已经隔了很久,也说不清是哪一段的哪个值。

    **不认得的键丢掉,不拒。** 渲染和预览都不读它们,而编辑器改特效时是把整份 effects 展开、
    改一处再发回来的 —— 拒收的话,一个片段身上残留的老键(早年的 pip、video_fade)会让它的
    特效从此一个都改不动。null 视同没有这个键。
    """
    if not isinstance(raw, dict):
        raise SequenceDomainError("seqErr_effectsNotObject")
    return {
        key: _EFFECT_CLEANERS[key](key, value)
        for key, value in raw.items()
        if key in _EFFECT_CLEANERS and value is not None
    }


def set_clip_effects(db: Session, sequence_id: str, op: SetClipEffects) -> Sequence:
    sequence = _require_sequence(db, sequence_id)
    clip = _require_clip(db, sequence_id, op.clip_id)
    effects = effects_with_font_family(db, sequence.workspace_id, clean_effects(op.effects))
    previous = dict(clip.effects or {})
    clip.effects = effects
    _record_operation(
        db,
        sequence,
        kind="set_clip_effect",
        payload={"clip_id": clip.id, "effects": effects, "previous": previous},
        summary={"operation": "set_clip_effect", "clip_id": clip.id},
        actor_id=op.actor_id,
    )
    return sequence


def patch_clip_effects(db: Session, sequence_id: str, op: PatchClipEffects) -> Sequence:
    sequence = _require_sequence(db, sequence_id)
    if not op.clip_ids:
        raise SequenceDomainError("seqErr_opsEmpty")
    entries = []
    for clip_id in dict.fromkeys(op.clip_ids):
        clip = _require_clip(db, sequence_id, clip_id)
        previous = dict(clip.effects or {})
        merged = {key: value for key, value in previous.items() if key not in op.patch}
        for key, value in op.patch.items():
            if key in op.merge and isinstance(value, dict):
                base = previous.get(key) if isinstance(previous.get(key), dict) else {}
                value = {sub: item for sub, item in {**base, **value}.items() if item is not None} or None
            if value is not None:
                merged[key] = value
        effects = effects_with_font_family(db, sequence.workspace_id, clean_effects(merged))
        entries.append({"clip_id": clip.id, "effects": effects, "previous": previous})
    #: 每一段都先清洗通过再落:半路一个坏值不该留下改了一半的一组片段。
    for entry in entries:
        _require_clip(db, sequence_id, entry["clip_id"]).effects = entry["effects"]
    _record_operation(
        db,
        sequence,
        kind="patch_clip_effects",
        payload={"entries": entries},
        summary={"operation": "patch_clip_effects", "keys": sorted(op.patch), "count": len(entries)},
        actor_id=op.actor_id,
    )
    return sequence


#: 缓动名 → 曲线(0..1 → 0..1;back-out 会冲过头再回来)。名字和写法的别名都在这一张表里。
#: 越往下越猛:in / out 是二次的,strong-* 四次,whip 五次 —— 甩镜头就要几帧里走完大半程。
EASES: dict[str, Callable[[float], float]] = {
    "in": lambda f: f**2,
    "out": lambda f: 1 - (1 - f) ** 2,
    "in-out": lambda f: 2 * f**2 if f < 0.5 else 1 - 2 * (1 - f) ** 2,
    "smooth": lambda f: f * f * (3 - 2 * f),
    "strong-in": lambda f: f**4,
    "strong-out": lambda f: 1 - (1 - f) ** 4,
    "strong-in-out": lambda f: 8 * f**4 if f < 0.5 else 1 - 8 * (1 - f) ** 4,
    "whip": lambda f: 16 * f**5 if f < 0.5 else 1 - 16 * (1 - f) ** 5,
    "back-out": lambda f: 1 + 2.70158 * (f - 1) ** 3 + 1.70158 * (f - 1) ** 2,
}
_EASE_ALIASES = {"ease-in": "in", "ease-out": "out", "ease-in-out": "in-out"}
#: 一段缓动烘成多少段直线。曲线越陡,折线越要密。
EASE_STEPS = 16


def ease_name(raw: str) -> str | None:
    """写进来的缓动名 → 表里的名字;linear 和不认得的都是 None(直线)。"""
    name = raw.strip().lower()
    name = _EASE_ALIASES.get(name, name)
    return name if name in EASES else None


def _bake_easing(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把每个关键帧点上的 ease 烘进中间线性关键帧。

    渲染内核和预览只认线性关键帧;在写入侧采样缓动曲线,前后端和导出现在自动同步,
    不必再复制一份 easing 解释器。未写 ease 的点保持原样。"""
    if not any(point.get("ease") not in (None, "linear") for point in points):
        return [{k: v for k, v in point.items() if k != "ease"} for point in points]
    by_time: dict[float, dict[str, float]] = {}
    for prop in TRANSFORM_BOUNDS:
        track = [(point["t"], float(point[prop]), str(point.get("ease") or "linear"))
                 for point in points if prop in point]
        track.sort(key=lambda item: item[0])
        for index, (t0, v0, ease) in enumerate(track):
            slot = by_time.setdefault(round(t0, 6), {})
            slot[prop] = v0
            if index + 1 >= len(track):
                continue
            t1, v1, _next_ease = track[index + 1]
            if ease == "linear" or t1 - t0 <= 1e-4:
                continue
            for step in range(1, EASE_STEPS):
                f = step / EASE_STEPS
                at = round(t0 + (t1 - t0) * f, 6)
                by_time.setdefault(at, {})[prop] = v0 + (v1 - v0) * EASES[ease](f)
    return [{"t": t, **props} for t, props in sorted(by_time.items())]


def _clean_keyframes(raw: Any) -> list[dict[str, Any]]:
    """清洗关键帧轨:每点 t 钳到 [0,1],各属性按 transform 范围钳制,丢弃空点,按 t 升序。

    每个属性独立成轨——一个点只携带它打了的属性,缺的属性从静态基值取。非 dict 的点、t 缺失
    或非数字的点直接剔除;某属性值非数字则跳过该属性。ease 是这一点的出段缓动名,写入侧会把它
    烘成线性中间点;存下来的形态与 render_plan 侧的读取语义一致。"""
    if not isinstance(raw, list):
        return []
    cleaned: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            t = float(item["t"])
        except (KeyError, TypeError, ValueError):
            continue
        if not math.isfinite(t):
            raise SequenceDomainError("seqErr_notFiniteNumber", name="transform.keyframes.t")
        point: dict[str, Any] = {"t": max(0.0, min(1.0, t))}
        for key, (lo, hi) in TRANSFORM_BOUNDS.items():
            if key not in item:
                continue
            try:
                value = float(item[key])
            except (TypeError, ValueError):
                continue
            if not math.isfinite(value):
                raise SequenceDomainError("seqErr_notFiniteNumber", name=f"transform.keyframes.{key}")
            point[key] = max(lo, min(hi, value))
        if not any(key in point for key in TRANSFORM_BOUNDS):
            continue
        ease = item.get("ease")
        if isinstance(ease, str):
            known = ease_name(ease)
            if known:
                point["ease"] = known
        cleaned.append(point)
    cleaned.sort(key=lambda p: p["t"])
    return _bake_easing(cleaned)


def clean_transform(raw: dict[str, Any]) -> dict[str, Any]:
    """归一化片段变换:补默认、转 float、按范围钳制;保留并清洗关键帧轨。"""
    out: dict[str, Any] = {}
    for key, default in TRANSFORM_DEFAULTS.items():
        try:
            value = float(raw.get(key, default))
        except (TypeError, ValueError) as exc:
            raise SequenceDomainError("seqErr_transformNotNumber", field=key) from exc
        if not math.isfinite(value):  # NaN 过 min/max 会被钳成上限
            raise SequenceDomainError("seqErr_notFiniteNumber", name=f"transform.{key}")
        lo, hi = TRANSFORM_BOUNDS[key]
        out[key] = max(lo, min(hi, value))
    keyframes = _clean_keyframes(raw.get("keyframes"))
    if keyframes:
        out["keyframes"] = keyframes
    return out


@dataclass(frozen=True)
class SetClipTransform:
    clip_id: str
    transform: dict[str, Any]
    actor_id: str | None = None


def set_clip_transform(db: Session, sequence_id: str, op: SetClipTransform) -> Sequence:
    sequence = _require_sequence(db, sequence_id)
    clip = _require_clip(db, sequence_id, op.clip_id)
    previous = dict(clip.transform or {})
    clip.transform = clean_transform(op.transform)
    _record_operation(
        db,
        sequence,
        kind="set_clip_transform",
        payload={"clip_id": clip.id, "transform": clip.transform, "previous": previous},
        summary={"operation": "set_clip_transform", "clip_id": clip.id},
        actor_id=op.actor_id,
    )
    return sequence


@dataclass(frozen=True)
class ApplyMotionPreset:
    clip_ids: tuple[str, ...]
    preset: str
    focus_x: float = 0.0
    focus_y: float = 0.0
    strength: float = 1.0
    actor_id: str | None = None


def apply_motion_preset(db: Session, sequence_id: str, op: ApplyMotionPreset) -> Sequence:
    """Compose a named reusable motion preset over each clip's own transform keyframes."""
    sequence = _require_sequence(db, sequence_id)
    if not op.clip_ids:
        raise SequenceDomainError("seqErr_opsEmpty")
    found = motion_presets.preset(op.preset)
    if found is None:
        available = ", ".join(one.id for one in motion_presets.presets())
        raise SequenceDomainError("seqErr_unknownMotionPreset", preset=op.preset, available=available)
    focus_x = max(-1.0, min(1.0, finite_number("focus_x", op.focus_x)))
    focus_y = max(-1.0, min(1.0, finite_number("focus_y", op.focus_y)))
    strength = max(0.0, min(2.0, finite_number("strength", op.strength)))
    entries: list[dict[str, Any]] = []
    for clip_id in dict.fromkeys(op.clip_ids):
        clip = _require_clip(db, sequence_id, clip_id)
        previous = dict(clip.transform or {})
        expanded = motion_presets.apply_preset(
            previous, op.preset, focus_x=focus_x, focus_y=focus_y, strength=strength
        )
        clip.transform = clean_transform(expanded)
        entries.append({"clip_id": clip.id, "previous": previous, "transform": clip.transform})
    _record_operation(
        db,
        sequence,
        kind="apply_motion_preset",
        payload={"entries": entries, "preset": op.preset, "focus_x": focus_x, "focus_y": focus_y, "strength": strength},
        summary={"operation": "apply_motion_preset", "preset": op.preset, "count": len(entries)},
        actor_id=op.actor_id,
    )
    return sequence


_FILL_MODES = ("cover", "contain", "blur")


@dataclass(frozen=True)
class SetSequenceReframe:
    width: int
    height: int
    fill_mode: str = "cover"
    #: 画布底色 `#rrggbb`;None = 留着原来的。
    background: str | None = None
    actor_id: str | None = None


def set_sequence_reframe(db: Session, sequence_id: str, op: SetSequenceReframe) -> Sequence:
    """改画幅(横转竖等):改序列输出宽高 + 填充模式 + 画布底色。"""
    sequence = _require_sequence(db, sequence_id)
    payload = reframe_sequence(sequence, op)
    _record_operation(
        db,
        sequence,
        kind="set_sequence_reframe",
        payload=payload,
        summary={"operation": "set_sequence_reframe"},
        actor_id=op.actor_id,
    )
    return sequence


def reframe_sequence(sequence: Sequence, op: SetSequenceReframe) -> dict[str, Any]:
    """改画幅的本体 —— **不记账**,交回撤销记录(与 placement.place_clip 同一个理由)。"""
    validate_canvas(op.width, op.height)
    fill_mode = op.fill_mode if op.fill_mode in _FILL_MODES else "cover"
    previous = {"width": sequence.width, "height": sequence.height, "reframe": dict(sequence.reframe or {})}
    sequence.width = int(op.width)
    sequence.height = int(op.height)
    background = read_color(op.background or (sequence.reframe or {}).get("background"), DEFAULT_BACKGROUND)
    sequence.reframe = {"fill_mode": fill_mode, "background": background}
    return {"width": sequence.width, "height": sequence.height, "reframe": sequence.reframe, "previous": previous}
