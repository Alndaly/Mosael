"""缓动曲线:名字、形状,和怎么把它们烘成直线关键帧。

存下来的关键帧只有直线,渲染和预览都不解释缓动;写入的一侧(片段关键帧、运动预设)在这里取曲线、取点。
"""

from __future__ import annotations

from collections.abc import Callable
from functools import cache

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
#: 缓动烘成直线时,离真正的曲线最多差这一段行程的多少:万分之五,甩过两千像素也只差一个像素。
_EASE_TOLERANCE = 5e-4


@cache
def ease_steps(name: str) -> tuple[float, ...]:
    """这条曲线中间要落哪几个点(0..1,不含两头),连成直线才看不出是折线。

    弯得厉害的地方点密,平的地方点稀。此前每条曲线一律等分 16 段:甩镜头(whip)最陡的那一下偏出行程的
    1.6%,速度一截一截地变,镜头看着一顿一顿。"""
    curve = EASES[name]

    def between(left: float, right: float) -> list[float]:
        low, high = curve(left), curve(right)
        inner = [left + (right - left) * step / 16 for step in range(1, 16)]
        off = max(abs(curve(at) - (low + (high - low) * (at - left) / (right - left))) for at in inner)
        if off <= _EASE_TOLERANCE:
            return []
        middle = (left + right) / 2
        return [*between(left, middle), middle, *between(middle, right)]

    return tuple(between(0.0, 1.0))


def ease_name(raw: str) -> str | None:
    """写进来的缓动名 → 表里的名字;linear 和不认得的都是 None(直线)。"""
    name = raw.strip().lower()
    name = _EASE_ALIASES.get(name, name)
    return name if name in EASES else None
