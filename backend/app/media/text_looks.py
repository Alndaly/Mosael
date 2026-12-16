"""艺术字的目录与动效(ADR 0117 §2):花字模板、入场 / 出场 / 循环动效,以及把动效「烘焙」进片段关键帧的纯函数。

目录在 `catalog/text_presets.json`、`catalog/text_animations.json`,经 `GET /api/editing/catalog` 下发;预览(前端
`features/editor/textAnimation.ts`)和导出(render_plan)跑同一套烘焙,由 `contracts/text-animation-cases.json` 钉住。

**为什么烘焙**:片段已经有一条关键帧轨(t ∈ [0,1],scale / x / y / rotation / opacity 线性插值),预览按它插值、导出把它
编成 ffmpeg 表达式。动效不另起一条动画管线,而是在动效窗口里按固定步长采样「用户关键帧 ∘ 动效」,得到一条新轨交给现有管线。

动效关键帧的值是**偏移**:scale、opacity 乘到用户那条轨上,x、y、rotation 加上去(x / y 和 transform 同一个半帧单位)。

**打字机**不是变换表达得了的:它按字数切成 N 个时间窗,第 k 个窗口显示前 k 个字、其余的字占着位置但不画
(`reveal_steps`),已经出来的字不会随着后面的字出现而挪动。
"""

from __future__ import annotations

import json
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
#: 打字机最多分这么多步;字更多时几个字一组出现。
MAX_REVEAL_STEPS = 60
#: 和 render_plan.TRANSFORM_BOUNDS 同一组范围(在这里重写一份是为了不 import 渲染计划;两份由测试比对)。
BOUNDS = {"scale": (0.1, 4.0), "x": (-2.0, 2.0), "y": (-2.0, 2.0), "rotation": (-180.0, 180.0), "opacity": (0.0, 1.0)}


@dataclass(frozen=True)
class TextAnimation:
    id: str
    kind: str  # in | out | loop
    name: dict[str, str]
    duration: float
    keys: tuple[dict[str, float], ...]
    reveal: bool = False

    def view(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "name": dict(self.name), "duration": self.duration,
                "keys": [dict(key) for key in self.keys], "reveal": self.reveal}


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
        found.append(TextAnimation(id=one["id"], kind=one["kind"], name=dict(one["name"]), duration=float(one["duration"]),
                                   keys=keys, reveal=bool(one.get("reveal", False))))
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
    def reveals(self) -> bool:
        return self.entry is not None and self.entry.reveal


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
    moving = [spec for spec in (plan.entry, plan.exit, plan.loop) if spec is not None and spec.keys]
    if not moving or duration <= 0:
        return list(keyframes)
    entry_d = plan.entry_duration if plan.entry is not None and plan.entry.keys else 0.0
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


def reveal_unit(animation_id: str) -> str:
    """逐词显示:id 以 -word-reveal 结尾(含 word-reveal 本身)。"""
    return "word" if animation_id == "word-reveal" or animation_id.endswith("-word-reveal") else "char"


def _word_prefixes(text: str) -> list[int]:
    """词级显示的字符前缀长度:空白分词;中文按单字;最后一个词包含尾部空白。"""
    out = [match.end() for match in _WORD_TOKEN.finditer(text) if match.group().strip()]
    if out:
        out[-1] = len(text)
    return out


def reveal_steps(text: str, entry_duration: float, duration: float, unit: str = "char") -> list[tuple[float, float, int]]:
    """逐字 / 逐词显示:`[(开始秒, 结束秒, 显示前几个字符)]`,最后一步一直到片段结束。超过 MAX_REVEAL_STEPS 时合并。"""
    chars = len(text)
    if chars == 0 or duration <= 0:
        return []
    if unit == "word":
        prefixes = _word_prefixes(text)
        if not prefixes:
            return []
        if len(prefixes) > MAX_REVEAL_STEPS:
            size = (len(prefixes) + MAX_REVEAL_STEPS - 1) // MAX_REVEAL_STEPS
            prefixes = [value for index, value in enumerate(prefixes) if (index + 1) % size == 0 or index == len(prefixes) - 1]
        shown_steps = prefixes
    else:
        spaces = min(chars, MAX_REVEAL_STEPS)
        shown_steps = [int(chars * (index + 1) / spaces + 0.5) for index in range(spaces)]
    steps = len(shown_steps)
    window = min(entry_duration, duration)
    out: list[tuple[float, float, int]] = []
    for index in range(steps):
        start = round(window * index / steps, 6)
        end = round(window * (index + 1) / steps, 6) if index < steps - 1 else round(duration, 6)
        out.append((start, end, shown_steps[index]))
    return out


def catalog_view() -> dict[str, Any]:
    return {"presets": [one.view() for one in presets()], "animations": [one.view() for one in animations()]}
