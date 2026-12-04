"""网络素材平台的个人钥匙。

钥匙归登录的这个人,不归工作区:同一台电脑上的不同工作区共用一份平台凭据,而另一个人
看不见它。所以这几条不套工作区权限,也不放在 `stock.py` 的搜索 / 导入路由里。
"""

from __future__ import annotations

from fastapi import APIRouter, Response

from app.api.deps import CurrentUser, Tx
from app.api.schemas import StockKeyIn, StockKeyOut
from app.domain import stock

router = APIRouter(tags=["stock"])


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
