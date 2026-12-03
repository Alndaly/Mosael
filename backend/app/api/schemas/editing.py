"""剪辑能力目录(ADR 0117):滤镜库、花字模板、文字动效,经 `GET /api/editing/catalog` 下发。"""

from __future__ import annotations

from typing import Any, Literal

from app.api.schemas.base import ApiModel


class LocalizedName(ApiModel):
    zh: str
    en: str


class LookCategoryOut(ApiModel):
    id: str
    name: LocalizedName


class LookOut(ApiModel):
    id: str
    category: str
    name: LocalizedName
    #: 和片段手动调色同一组滑杆(GRADE_FIELDS),[-1, 1]
    grade: dict[str, float]
    #: Luma / R / G / B 的控制点 [[x, y], …](0..1)
    curves: dict[str, list[list[float]]]
    #: 胶片颗粒 0..1
    grain: float


class LookCatalogOut(ApiModel):
    categories: list[LookCategoryOut]
    looks: list[LookOut]


class TextPresetOut(ApiModel):
    id: str
    name: LocalizedName
    #: 一份花字外观(clip.effects.text_style 的子集,不含字体与字号)
    style: dict[str, Any]


class TextAnimationKeyOut(ApiModel):
    #: 动效内的归一化时间 0..1
    t: float
    #: 偏移:scale、opacity 是倍数,x、y(半帧单位)、rotation(度)是加数
    scale: float | None = None
    x: float | None = None
    y: float | None = None
    rotation: float | None = None
    opacity: float | None = None


class TextAnimationOut(ApiModel):
    id: str
    kind: Literal["in", "out", "loop"]
    name: LocalizedName
    #: 默认时长(秒);循环是一个周期
    duration: float
    keys: list[TextAnimationKeyOut]
    #: 打字机:逐字出现,不靠关键帧
    reveal: bool


class TextCatalogOut(ApiModel):
    presets: list[TextPresetOut]
    animations: list[TextAnimationOut]


class EditingCatalogOut(ApiModel):
    looks: LookCatalogOut
    text: TextCatalogOut
