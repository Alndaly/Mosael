"""适配器的共同部分:一次 JSON 请求、错误翻译、分页与许可字段。

平台自己的字段名只出现在各自的模块里;这里不猜任何一家的响应形状。
"""

from __future__ import annotations

from typing import Any, Protocol

import httpx

from app.core.http_retry import RetryingClient
from app.domain.stock.errors import StockError, StockItemNotFound, StockUpstreamError
from app.domain.stock.types import StockItem, StockSearchPage

#: 一次搜索 20 条。Openverse 的匿名请求上限就是 20(page_size 超过它直接回 401);
#: 三家用同一个数,网格也翻得完。
PAGE_SIZE = 20


class StockAdapter(Protocol):
    id: str
    label: str
    kinds: tuple[str, ...]
    requires_key: bool
    key_url: str

    def search(
        self, query: str, kind: str, page: int, orientation: str, api_key: str
    ) -> StockSearchPage: ...

    def resolve(self, item_id: str, kind: str, api_key: str) -> StockItem: ...


def require_key(provider: str, label: str, api_key: str, key_url: str) -> str:
    key = (api_key or "").strip()
    if not key:
        raise StockError("stockErr_missingKey", provider=label, url=key_url)
    return key


def require_query(query: str) -> str:
    value = (query or "").strip()
    if not value:
        raise StockError("stockErr_emptyQuery")
    return value[:100]


def get_json(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    provider: str,
    label: str,
) -> dict[str, Any]:
    """读一份 JSON。401/403、429、5xx 都翻成能行动的话,而不是把 httpx 的堆栈交给界面。"""
    try:
        with RetryingClient(timeout=20, max_retries=1) as client:
            response = client.get(url, params=params, headers=headers)
    except httpx.HTTPError as exc:
        raise StockUpstreamError("stockErr_network", provider=label) from exc

    if response.status_code in (401, 403):
        raise StockError("stockErr_keyRejected", provider=label)
    if response.status_code == 429:
        raise StockUpstreamError("stockErr_rateLimited", provider=label)
    if response.status_code == 404:
        raise StockItemNotFound("stockErr_itemNotFound", provider=label)
    if response.status_code >= 400:
        raise StockUpstreamError(
            "stockErr_provider", provider=label, detail=f"HTTP {response.status_code}"
        )
    try:
        data = response.json()
    except ValueError as exc:
        raise StockUpstreamError("stockErr_provider", provider=label, detail="invalid JSON") from exc
    if not isinstance(data, dict):
        raise StockUpstreamError("stockErr_provider", provider=label, detail="unexpected JSON")
    return data


def text(value: Any, limit: int = 300) -> str:
    return str(value or "").strip()[:limit]


def number(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def seconds(value: Any) -> float:
    try:
        return max(0.0, float(value or 0))
    except (TypeError, ValueError):
        return 0.0
