"""网络素材:平台清单、搜索、导入,以及每人每家的钥匙(ADR 0117 §4)。

搜索是只读的;导入走素材域的上传权限和现有的「从链接导入」任务链路。钥匙归人,所以这里
只认 `CurrentUser`,不提供部署管理员改别人钥匙的入口。
"""

from __future__ import annotations

from fastapi import APIRouter, Query, Response

from app.api.deps import CurrentUser, DbSession, Tx
from app.api.schemas import (
    JobOut,
    StockImportRequest,
    StockItemOut,
    StockKeyIn,
    StockKeyOut,
    StockProviderOut,
    StockSearchPageOut,
)
from app.db.models import Job
from app.domain import stock
from app.domain.assets import use_cases as assets_use_cases

router = APIRouter(tags=["stock"])


@router.get("/stock/providers", response_model=list[StockProviderOut])
def list_stock_providers(db: DbSession, user: CurrentUser) -> list[StockProviderOut]:
    """每家平台、支持哪些素材、这个人配没配钥匙。Openverse 不需要钥匙,永远可用。"""
    return [
        StockProviderOut(
            id=info.id,
            label=info.label,
            kinds=list(info.kinds),
            requires_key=info.requires_key,
            key_url=info.key_url,
            configured=info.configured,
            key_hint=info.key_hint,
        )
        for info in stock.describe_providers(db, user.id)
    ]


@router.get("/stock/search", response_model=StockSearchPageOut)
def search_stock_media(
    db: DbSession,
    user: CurrentUser,
    workspace_id: str,
    query: str = Query(min_length=1, max_length=100),
    kind: str = Query(default="image", pattern="^(image|video|audio)$"),
    page: int = Query(default=1, ge=1, le=100),
    orientation: str = Query(default="", pattern="^(|landscape|portrait|square)$"),
    provider: str = Query(default="", max_length=32),
) -> StockSearchPageOut:
    """按关键词搜可商用素材。权限按「能看这个工作区」判,不要求能导入。"""
    assets_use_cases.ensure_can_browse(db, user, workspace_id)
    result = stock.search(
        db,
        user.id,
        query=query,
        kind=kind,
        page=page,
        orientation=orientation,
        provider=provider,
    )
    return StockSearchPageOut(
        items=[StockItemOut.model_validate(item.public()) for item in result.items],
        page=result.page,
        has_more=result.has_more,
    )


@router.post("/stock/import", response_model=JobOut)
def import_stock_media(body: StockImportRequest, db: Tx, user: CurrentUser) -> Job:
    """把一条网络素材下载进素材库。返回任务;素材的来源、署名与许可写进 `media_info.stock`。"""
    return stock.import_item(
        db,
        user,
        workspace_id=body.workspace_id,
        project_id=body.project_id,
        provider=body.provider,
        item_id=body.item_id,
        kind=body.kind,
    )


@router.put("/settings/stock/{provider}", response_model=StockKeyOut)
def put_stock_key(provider: str, body: StockKeyIn, db: Tx, user: CurrentUser) -> StockKeyOut:
    """保存我在这一家平台的钥匙。覆盖旧的;空值在领域层拒绝。"""
    row = stock.set_key(db, user.id, provider, body.key)
    return StockKeyOut(provider=row.provider, configured=bool(row.api_key), key_hint=f"…{row.api_key[-4:]}")


@router.delete("/settings/stock/{provider}", status_code=204)
def delete_stock_key(provider: str, db: Tx, user: CurrentUser) -> Response:
    """忘掉我在这一家平台的钥匙。平台和搜索结果不受影响。"""
    stock.clear_key(db, user.id, provider)
    return Response(status_code=204)
