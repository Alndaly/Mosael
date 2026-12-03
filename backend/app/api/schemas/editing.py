"""剪辑能力目录(ADR 0117):滤镜库等,经 `GET /api/editing/catalog` 下发。"""

from __future__ import annotations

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


class EditingCatalogOut(ApiModel):
    looks: LookCatalogOut
