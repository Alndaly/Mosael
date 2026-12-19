"""艺术字的目录与动效(ADR 0117 §2):花字模板、入场 / 出场 / 循环动效,以及把动效「烘焙」进片段关键帧的纯函数。

目录在 `catalog/text_presets.json`、`catalog/text_animations.json`,经 `GET /api/editing/catalog` 下发;预览(前端
`features/editor/textAnimation.ts`)和导出(render_plan)跑同一套烘焙,由 `contracts/text-animation-cases.json` 钉住。

**为什么烘焙**:片段已经有一条关键帧轨(t ∈ [0,1],scale / x / y / rotation / opacity 线性插值),预览按它插值、导出把它
编成 ffmpeg 表达式。动效不另起一条动画管线,而是在动效窗口里按固定步长采样「用户关键帧 ∘ 动效」,得到一条新轨交给现有管线。

动效关键帧的值是**偏移**:scale、opacity 乘到用户那条轨上,x、y、rotation 加上去(x / y 和 transform 同一个半帧单位)。

**逐字 / 逐词的入场**(打字机、逐词显示、盖印……)不是整条的变换表达得了的:字按先后一个一个开始,每个字自己走一遍
动效的关键帧(`unit_duration` 秒;打字机是 0 —— 到了就在)。任何一刻的样子是一个 `GlyphPhase`:前几个字已经
出来、其中最后几个还在路上各是什么姿势;没轮到的字占着位置但不画,已经出来的字不会随着后面的字出现而挪动。
导出把它切成一条条静止的条目(`glyph_phases`),一条一张 PNG。
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

CATALOG_DIR = Path(__file__).resolve().parent / "catalog"
PROPS = ("scale", "x", "y", "rotation", "opacity")
#: 每个属性在动效里的「没动」值:倍数是 1,偏移是 0。
_IDENTITY = {"scale": 1.0, "opacity": 1.0, "x": 0.0, "y": 0.0, "rotation": 0.0}
_MULTIPLIED = frozenset({"scale", "opacity"})
#: 入场 / 出场窗口里采多少段;循环每个周期采多少段。线性插值逼近曲线,这个密度在 30fps 下肉眼看不出折线。
WINDOW_STEPS = 12
LOOP_STEPS = 8
#: 一条片段烘焙后最多这么多个关键帧(很长的片段上的循环会降低每周期的采样数)。
MAX_KEYFRAMES = 400
#: 逐字入场最多分这么多步;字更多时几个字一组出现。
MAX_REVEAL_STEPS = 60
#: 字还在动的时候多久换一次姿势(秒)。预览也按这个格子取,和成片里的那一张张 PNG 是同一串姿势。
GLYPH_TICK = 1 / 30
#: 和 render_plan.TRANSFORM_BOUNDS 同一组范围(在这里重写一份是为了不 import 渲染计划;两份由测试比对)。
BOUNDS = {"scale": (0.01, 4.0), "x": (-10.0, 10.0), "y": (-10.0, 10.0), "rotation": (-180.0, 180.0), "opacity": (0.0, 1.0)}


@dataclass(frozen=True)
class TextAnimation:
    id: str
    kind: str  # in | out | loop
    name: dict[str, str]
    duration: float
    keys: tuple[dict[str, float], ...]
    #: 动的是什么:text 整条一起;char / word 一个字、一个词地来(只有入场有)。后两种的关键帧是**每个字自己的**,
    #: x / y 以字号为单位(0.5 = 半个字高)。
    unit: str = "text"
    #: 每个字自己走完关键帧要几秒;0 = 到了就在(打字机)。
    unit_duration: float = 0.0

    @property
    def moves_whole_text(self) -> bool:
        return self.unit == "text" and bool(self.keys)

    def view(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "name": dict(self.name), "duration": self.duration,
                "keys": [dict(key) for key in self.keys], "unit": self.unit, "unit_duration": self.unit_duration}


#: 花字模板管的那几项「外观」。字体、字号、对齐、斜体是这条字自己的,换模板时留着(前端 applyTextPreset 同义)。
PRESET_KEYS = ("color", "stroke_color", "stroke_width", "shadow", "shadow_color", "bold", "letter_spacing", "gradient", "box")


@dataclass(frozen=True)
class TextPreset:
    id: str
    name: dict[str, str]
    style: dict[str, Any]

    def view(self) -> dict[str, Any]:
        return {"id": self.id, "name": dict(self.name), "style": dict(self.style)}


@cache
def presets() -> tuple[TextPreset, ...]:
    raw = json.loads((CATALOG_DIR / "text_presets.json").read_text(encoding="utf-8"))
    found = tuple(TextPreset(id=one["id"], name=dict(one["name"]), style=dict(one["style"])) for one in raw["presets"])
    if len({one.id for one in found}) != len(found):
        raise ValueError("duplicate text preset ids")
    for one in found:
        if set(one.style) - set(PRESET_KEYS):
            raise ValueError(f"text preset {one.id}: only appearance keys {PRESET_KEYS}")
    return found


@cache
def animations() -> tuple[TextAnimation, ...]:
    raw = json.loads((CATALOG_DIR / "text_animations.json").read_text(encoding="utf-8"))
    found: list[TextAnimation] = []
    for one in raw["animations"]:
        if one["kind"] not in ("in", "out", "loop"):
            raise ValueError(f"animation {one['id']}: bad kind")
        keys = tuple({key: float(value) for key, value in key_frame.items()} for key_frame in one.get("keys", []))
        if any(set(key) - {"t", *PROPS} or not 0 <= key["t"] <= 1 for key in keys):
            raise ValueError(f"animation {one['id']}: bad keys")
        unit = one.get("unit", "text")
        if unit not in ("text", "char", "word") or (unit != "text" and one["kind"] != "in"):
            raise ValueError(f"animation {one['id']}: bad unit")
        found.append(TextAnimation(id=one["id"], kind=one["kind"], name=dict(one["name"]), duration=float(one["duration"]),
                                   keys=keys, unit=unit, unit_duration=float(one.get("unit_duration", 0.0))))
    if len({one.id for one in found}) != len(found):
        raise ValueError("duplicate animation ids")
    return tuple(found)


def preset(preset_id: str) -> TextPreset | None:
    return next((one for one in presets() if one.id == preset_id), None)


def preset_patch(preset_id: str) -> dict[str, Any] | None:
    """套模板要合并进 `text_style` 的那一份:外观各键取模板的值,模板没写的给 None(合并时去掉、读取时回落默认)。"""
    found = preset(preset_id)
    return None if found is None else {key: found.style.get(key) for key in PRESET_KEYS}


def animation(animation_id: str) -> TextAnimation | None:
    return next((one for one in animations() if one.id == animation_id), None)


@dataclass(frozen=True)
class AnimationPlan:
    """一条片段上的动效,时长已经按片段长短收好(入场 + 出场不超过片段)。"""

    entry: TextAnimation | None = None
    entry_duration: float = 0.0
    exit: TextAnimation | None = None
    exit_duration: float = 0.0
    loop: TextAnimation | None = None

    @property
    def empty(self) -> bool:
        return self.entry is None and self.exit is None and self.loop is None

    @property
    def by_glyph(self) -> bool:
        """入场是一个字一个字(或一个词一个词)来的。"""
        return self.entry is not None and self.entry.unit != "text"


def read_animation(raw: object, clip_duration: float) -> AnimationPlan:
    """`effects.text_animation = {in?: {id, duration?}, out?: {id, duration?}, loop?: {id}}` → 计划。认不出的 id 当没有。

    入场 + 出场比片段还长时按比例一起缩,保证中间至少不倒着走。"""
    if not isinstance(raw, dict) or clip_duration <= 0:
        return AnimationPlan()

    def pick(slot: str, kind: str) -> tuple[TextAnimation | None, float]:
        value = raw.get(slot)
        if not isinstance(value, dict):
            return None, 0.0
        found = animation(str(value.get("id") or ""))
        if found is None or found.kind != kind:
            return None, 0.0
        try:
            duration = float(value.get("duration", found.duration))
        except (TypeError, ValueError):
            duration = found.duration
        return found, max(0.05, min(10.0, duration))

    entry, entry_d = pick("in", "in")
    exit_, exit_d = pick("out", "out")
    loop, _ = pick("loop", "loop")
    total = entry_d + exit_d
    if total > clip_duration:
        scale = clip_duration / total
        entry_d, exit_d = entry_d * scale, exit_d * scale
    return AnimationPlan(entry=entry, entry_duration=round(entry_d, 6), exit=exit_, exit_duration=round(exit_d, 6), loop=loop)


def sample_track(points: list[tuple[float, float]], at: float, default: float) -> float:
    """分段线性、端点外保持端点值 —— 和前端 keyframes.sampleProp 同一语义。"""
    if not points:
        return default
    if at <= points[0][0]:
        return points[0][1]
    if at >= points[-1][0]:
        return points[-1][1]
    for (t0, v0), (t1, v1) in zip(points, points[1:]):
        if t0 <= at <= t1:
            span = t1 - t0
            return v0 + (v1 - v0) * ((at - t0) / span if span > 1e-9 else 0.0)
    return default


def _tracks(keyframes: list[dict[str, float]]) -> dict[str, list[tuple[float, float]]]:
    tracks: dict[str, list[tuple[float, float]]] = {prop: [] for prop in PROPS}
    for key in keyframes:
        for prop in PROPS:
            if isinstance(key.get(prop), (int, float)):
                tracks[prop].append((float(key["t"]), float(key[prop])))
    for points in tracks.values():
        points.sort()
    return tracks


def _offset(spec: TextAnimation, progress: float) -> dict[str, float]:
    tracks = _tracks(list(spec.keys))
    return {prop: sample_track(tracks[prop], progress, _IDENTITY[prop]) for prop in PROPS}


def bake(base: dict[str, float], keyframes: list[dict[str, float]], plan: AnimationPlan, duration: float) -> list[dict[str, float]]:
    """用户的静态变换 + 关键帧 + 动效 → 一条新关键帧轨(t 归一化到片段)。没有变换类动效时原样交回用户关键帧。"""
    moving = [spec for spec in (plan.entry, plan.exit, plan.loop) if spec is not None and spec.moves_whole_text]
    if not moving or duration <= 0:
        return list(keyframes)
    entry_d = plan.entry_duration if plan.entry is not None and plan.entry.moves_whole_text else 0.0
    exit_d = plan.exit_duration if plan.exit is not None and plan.exit.keys else 0.0
    exit_start = duration - exit_d

    seconds: set[float] = {0.0, duration}
    if entry_d > 0:
        seconds.update(entry_d * step / WINDOW_STEPS for step in range(WINDOW_STEPS + 1))
    if exit_d > 0:
        seconds.update(exit_start + exit_d * step / WINDOW_STEPS for step in range(WINDOW_STEPS + 1))
    if plan.loop is not None and plan.loop.keys and exit_start > entry_d:
        period = plan.loop.duration
        span = exit_start - entry_d
        step = max(period / LOOP_STEPS, span / MAX_KEYFRAMES)
        count = int(span / step)
        seconds.update(entry_d + step * index for index in range(count + 1))
        seconds.add(exit_start)
    seconds.update(float(key["t"]) * duration for key in keyframes if isinstance(key.get("t"), (int, float)))

    user = _tracks(keyframes)
    baked: list[dict[str, float]] = []
    for second in sorted({round(value, 6) for value in seconds if 0 <= value <= duration}):
        progress = second / duration
        values = {prop: sample_track(user[prop], progress, float(base.get(prop, _IDENTITY[prop]))) for prop in PROPS}
        offsets: list[dict[str, float]] = []
        if entry_d > 0 and second <= entry_d:
            offsets.append(_offset(plan.entry, second / entry_d))  # type: ignore[arg-type]
        if exit_d > 0 and second >= exit_start:
            offsets.append(_offset(plan.exit, (second - exit_start) / exit_d))  # type: ignore[arg-type]
        if plan.loop is not None and plan.loop.keys and entry_d <= second <= exit_start:
            cycle = ((second - entry_d) % plan.loop.duration) / plan.loop.duration
            offsets.append(_offset(plan.loop, cycle))
        for offset in offsets:
            for prop in PROPS:
                values[prop] = values[prop] * offset[prop] if prop in _MULTIPLIED else values[prop] + offset[prop]
        point = {"t": round(progress, 6)}
        for prop in PROPS:
            lo, hi = BOUNDS[prop]
            point[prop] = round(max(lo, min(hi, values[prop])), 6)
        baked.append(point)
    return baked


_WORD_TOKEN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]|[^\s\u3400-\u4dbf\u4e00-\u9fff]+|\s+")


def _word_prefixes(text: str) -> list[int]:
    """词级显示的字符前缀长度:空白分词;中文按单字;最后一个词包含尾部空白。"""
    out = [match.end() for match in _WORD_TOKEN.finditer(text) if match.group().strip()]
    if out:
        out[-1] = len(text)
    return out


@dataclass(frozen=True)
class GlyphPose:
    """还在路上的一个字(或一个词):占几个字符、此刻的姿势。"""

    chars: int
    scale: float = 1.0
    x: float = 0.0
    y: float = 0.0
    rotation: float = 0.0
    opacity: float = 1.0


@dataclass(frozen=True)
class GlyphPhase:
    """逐字入场的某一刻:前 `shown` 个字符已经开始出来(None = 全部),其中**最后**几个还在路上(`settling`,按先后)。"""

    shown: int | None = None
    settling: tuple[GlyphPose, ...] = ()


WHOLE_TEXT = GlyphPhase()


def _glyph_groups(text: str, unit: str) -> list[int]:
    """一步一步地出现,每一步之后一共有几个字符在场。超过 MAX_REVEAL_STEPS 时合并。"""
    if unit == "word":
        prefixes = _word_prefixes(text)
        if len(prefixes) > MAX_REVEAL_STEPS:
            size = (len(prefixes) + MAX_REVEAL_STEPS - 1) // MAX_REVEAL_STEPS
            prefixes = [value for index, value in enumerate(prefixes) if (index + 1) % size == 0 or index == len(prefixes) - 1]
        return prefixes
    steps = min(len(text), MAX_REVEAL_STEPS)
    return [int(len(text) * (index + 1) / steps + 0.5) for index in range(steps)]


def glyph_phase(text: str, plan: AnimationPlan, at: float, duration: float) -> GlyphPhase:
    """片段开始 `at` 秒时的样子。`text` 是去掉重点标记之后看得见的字。和前端 textAnimation.glyphPhase 同一套,
    由 contracts/text-animation-cases.json 钉住。

    第 i 步在 `(窗口 − 每字时长) × i / 步数` 开始,最后一个字正好在窗口里落定。"""
    if not plan.by_glyph or not text or duration <= 0:
        return WHOLE_TEXT
    entry = plan.entry
    assert entry is not None
    groups = _glyph_groups(text, entry.unit)
    window = min(plan.entry_duration, duration)
    if not groups or at >= window - 1e-9:
        return WHOLE_TEXT
    own = min(entry.unit_duration, window)
    if own > 0:
        at = math.floor(at / GLYPH_TICK + 1e-6) * GLYPH_TICK
    shown, settling = 0, []
    for index, end in enumerate(groups):
        begin = (window - own) * index / len(groups)
        if at < begin - 1e-9:
            break
        if own > 0 and at < begin + own - 1e-9:
            pose = _offset(entry, (at - begin) / own)
            settling.append(GlyphPose(chars=end - shown, **{prop: round(value, 4) for prop, value in pose.items()}))
        shown = end
    if shown >= len(text) and not settling:
        return WHOLE_TEXT
    return GlyphPhase(shown if shown < len(text) else None, tuple(settling))


def glyph_phases(text: str, plan: AnimationPlan, duration: float) -> list[tuple[float, float, GlyphPhase]]:
    """整条片段切成 `[(开始秒, 结束秒, 那一刻的样子)]`,首尾相接、样子不变的并成一条,最后一条到片段结束。"""
    entry = plan.entry
    if entry is None or not plan.by_glyph or not text or duration <= 0:
        return [(0.0, round(duration, 6), WHOLE_TEXT)]
    window = min(plan.entry_duration, duration)
    groups = _glyph_groups(text, entry.unit)
    if entry.unit_duration > 0:
        starts = [tick * GLYPH_TICK for tick in range(math.ceil(window / GLYPH_TICK - 1e-6))]
    else:
        starts = [window * index / len(groups) for index in range(len(groups))]
    out: list[tuple[float, float, GlyphPhase]] = []
    for begin in [*starts, window]:
        if begin >= duration - 1e-9 and out:
            break
        phase = glyph_phase(text, plan, begin, duration)
        if out and out[-1][2] == phase:
            continue
        if out:
            out[-1] = (out[-1][0], round(begin, 6), out[-1][2])
        out.append((round(begin, 6), round(duration, 6), phase))
    return out


def catalog_view() -> dict[str, Any]:
    return {"presets": [one.view() for one in presets()], "animations": [one.view() for one in animations()]}
