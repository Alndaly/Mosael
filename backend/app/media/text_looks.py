"""艺术字的目录(ADR 0117 §2):花字模板、入场 / 出场 / 循环动效。

目录在 `catalog/text_presets.json`、`catalog/text_animations.json`,经 `GET /api/editing/catalog` 下发给预览,也交给画成片的
那张页。动效怎么落到每一刻只有前端一份实现(`frontend/src/features/editor/textAnimation.ts`);后端只认 id、管取值。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

CATALOG_DIR = Path(__file__).resolve().parent / "catalog"
PROPS = ("scale", "x", "y", "rotation", "opacity")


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


def catalog_view() -> dict[str, Any]:
    return {"presets": [one.view() for one in presets()], "animations": [one.view() for one in animations()]}
