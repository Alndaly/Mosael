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
    #: 动的是什么:text 整条一起;char / word 一个字、一个词地来(关键帧是每个字自己的,x / y 以字号为单位)
    unit: Literal["text", "char", "word"]
    #: 每个字自己走完关键帧要几秒;0 = 到了就在(打字机)
    unit_duration: float


class TextCatalogOut(ApiModel):
    presets: list[TextPresetOut]
    animations: list[TextAnimationOut]


class EditingCatalogOut(ApiModel):
    looks: LookCatalogOut
    text: TextCatalogOut
