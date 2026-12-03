"""剪辑的样式目录(ADR 0117):滤镜库、花字模板、文字动效。

目录住在后端包里(`app/media/catalog/looks.json` …),这里原样下发给前端 —— 预览、检查器的列表和导出读的是同一份。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import CurrentUser
from app.api.schemas.editing import EditingCatalogOut
from app.media import looks, text_looks

router = APIRouter(tags=["editing"])


@router.get("/editing/catalog", response_model=EditingCatalogOut)
def editing_catalog(user: CurrentUser) -> dict:
    return {"looks": looks.catalog().view(), "text": text_looks.catalog_view()}
