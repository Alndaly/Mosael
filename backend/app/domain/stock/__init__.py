"""网络素材(ADR 0117 §4)。

三家平台的响应形状差别很大,但界面和智能体只该看见一种:标题、缩略图、预览、宽高 / 时长、
作者、来源页、许可。适配器把各自的 JSON 收进 `StockItem`;选择哪一家、有没有钥匙由这里决定。

**没有下载地址也照样是一条结果**:搜索页只需要缩略图和预览。真正的下载地址在导入时按
`item_id` 再问一次平台,所以客户端不能把一条任意 URL 塞进下载链路。
"""

from __future__ import annotations

from app.domain.stock.service import (
    StockSearchPage,
    clear_key,
    describe_providers,
    import_item,
    list_items,
    provider_info,
    resolve_item,
    search,
    set_key,
)
from app.domain.stock.types import STOCK_KINDS, STOCK_ORIENTATIONS, StockItem, StockProviderInfo

__all__ = [
    "STOCK_KINDS",
    "STOCK_ORIENTATIONS",
    "StockItem",
    "StockProviderInfo",
    "StockSearchPage",
    "clear_key",
    "describe_providers",
    "import_item",
    "list_items",
    "provider_info",
    "resolve_item",
    "search",
    "set_key",
]
