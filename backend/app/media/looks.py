"""滤镜库(ADR 0117 §1):一条滤镜 = 一组调色旋钮的取值,不是新的调色原语。

目录在 `catalog/looks.json`;渲染(render_plan → render_executor)、预览(经 `GET /api/editing/catalog` 下发给前端)、
智能体(`edit_timeline` 的 `apply_look` 说明)读的是同一份。加一条滤镜 = 在 JSON 里加一条。

一条滤镜:
- `grade`:和片段手动调色同一组 16 个滑杆(`GRADE_FIELDS`),[-1, 1];
- `curves`:可选,Luma / R / G / B 的控制点 [x, y](0..1);
- `grain`:可选,胶片颗粒 0..1。

片段上存 `effects.look = {id, intensity}`。强度线性缩放:滑杆值 × k,曲线点向对角线插值 `y' = x + (y − x)·k`,颗粒 × k。
滤镜在片段自己的手动调色**之前**施加(先套风格、再微调)。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

#: 剪辑样式目录都住在 `catalog/` 下(打包时整个文件夹随应用带上,见根 package.json 的 build:backend)。
#: 片段手动调色的全部滑杆 —— 滤镜条目也只用这些旋钮(调色的词表住在这里,render_plan / clip_properties 从这里取)。
# Full manual-grade field set, ported from the predecessor project's color panel. All values
# are normalized to [-1, 1] in clip effects.color; the executor maps them onto
# the same FFmpeg formulas the old app used (eq/curves/hue/colortemperature/
# vibrance/colorbalance/unsharp/vignette).
GRADE_FIELDS = (
    "exposure",
    "brightness",
    "contrast",
    "gamma",
    "highlights",
    "shadows",
    "whites",
    "blacks",
    "temperature",
    "tint",
    "saturation",
    "vibrance",
    "hue",
    "fade",
    "sharpen",
    "vignette",
)

CATALOG_PATH = Path(__file__).resolve().parent / "catalog" / "looks.json"
CURVE_CHANNELS = ("luma", "r", "g", "b")


@dataclass(frozen=True)
class Look:
    id: str
    category: str
    name: dict[str, str]
    grade: dict[str, float]
    curves: dict[str, tuple[tuple[float, float], ...]]
    grain: float

    def view(self) -> dict[str, Any]:
        """给前端 / 智能体的形状。"""
        return {
            "id": self.id,
            "category": self.category,
            "name": dict(self.name),
            "grade": dict(self.grade),
            "curves": {channel: [list(point) for point in points] for channel, points in self.curves.items()},
            "grain": self.grain,
        }


@dataclass(frozen=True)
class AppliedLook:
    """按强度换算之后,这一级真正要施加的旋钮。"""

    grade: dict[str, float]
    curves: dict[str, tuple[tuple[float, float], ...]]
    grain: float


@dataclass(frozen=True)
class Catalog:
    categories: tuple[dict[str, Any], ...]
    looks: tuple[Look, ...]

    def get(self, look_id: str) -> Look | None:
        return next((look for look in self.looks if look.id == look_id), None)

    def view(self) -> dict[str, Any]:
        return {"categories": [dict(one) for one in self.categories], "looks": [look.view() for look in self.looks]}


@cache
def catalog() -> Catalog:
    """读并整份校验目录(进程内只读一次)。目录写错是开发期的错误,直接抛。"""
    raw = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    categories = tuple(raw["categories"])
    category_ids = {one["id"] for one in categories}
    looks: list[Look] = []
    for entry in raw["looks"]:
        look_id = entry["id"]
        if entry["category"] not in category_ids:
            raise ValueError(f"look {look_id}: unknown category {entry['category']!r}")
        grade = {str(key): float(value) for key, value in entry.get("grade", {}).items()}
        unknown = set(grade) - set(GRADE_FIELDS)
        if unknown or any(not -1 <= value <= 1 for value in grade.values()):
            raise ValueError(f"look {look_id}: grade keys / range invalid")
        curves = {
            channel: tuple((float(x), float(y)) for x, y in points)
            for channel, points in entry.get("curves", {}).items()
        }
        if set(curves) - set(CURVE_CHANNELS) or any(
            not (0 <= x <= 1 and 0 <= y <= 1) for points in curves.values() for x, y in points
        ):
            raise ValueError(f"look {look_id}: curves invalid")
        grain = float(entry.get("grain", 0.0))
        if not 0 <= grain <= 1:
            raise ValueError(f"look {look_id}: grain out of range")
        looks.append(Look(id=look_id, category=entry["category"], name=dict(entry["name"]),
                          grade=grade, curves=curves, grain=grain))
    ids = [look.id for look in looks]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate look ids")
    return Catalog(categories=categories, looks=tuple(looks))


def apply(look: Look, intensity: float) -> AppliedLook:
    """按强度换算(和前端 `applyLook` 同一套,由契约 `contracts/look-intensity-cases.json` 钉住)。"""
    k = max(0.0, min(1.0, intensity))
    grade = {key: round(value * k, 6) for key, value in look.grade.items() if abs(value * k) > 1e-6}
    curves = {
        channel: tuple((x, round(x + (y - x) * k, 6)) for x, y in points)
        for channel, points in look.curves.items()
    } if k > 0 else {}
    return AppliedLook(grade=grade, curves=curves, grain=round(look.grain * k, 6))


def read_look(raw: object) -> tuple[Look, float] | None:
    """`effects.look` → (滤镜, 强度);没有 / 空 id → None。id 不在目录里抛 `KeyError`(调用方转成自己的错误)。"""
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    look = catalog().get(str(raw["id"]))
    if look is None:
        raise KeyError(str(raw["id"]))
    try:
        intensity = float(raw.get("intensity", 1.0))
    except (TypeError, ValueError):
        intensity = 1.0
    return look, max(0.0, min(1.0, intensity))
