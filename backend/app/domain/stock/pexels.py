"""Pexels:图片 + 视频,免费 API Key(https://www.pexels.com/api/)。

下载链接由平台自己给;导入时再按 id 查一次,客户端交回来的只有 id。
"""

from __future__ import annotations

from urllib.parse import quote

from app.domain.stock.base import (
    PAGE_SIZE,
    get_json,
    number,
    require_key,
    require_query,
    seconds,
    text,
)
from app.domain.stock.errors import StockError, StockItemNotFound
from app.domain.stock.types import StockItem, StockSearchPage

_BASE = "https://api.pexels.com"
_LICENSE = "Pexels License"
_LICENSE_URL = "https://www.pexels.com/license/"


class PexelsAdapter:
    id = "pexels"
    label = "Pexels"
    kinds = ("image", "video")
    requires_key = True
    key_url = "https://www.pexels.com/api/"

    def search(
        self, query: str, kind: str, page: int, orientation: str, api_key: str
    ) -> StockSearchPage:
        key = require_key(self.id, self.label, api_key, self.key_url)
        q = require_query(query)
        if kind == "image":
            data = get_json(
                f"{_BASE}/v1/search",
                params={
                    "query": q,
                    "orientation": orientation,
                    "per_page": PAGE_SIZE,
                    "page": max(1, page),
                },
                headers={"Authorization": key},
                provider=self.id,
                label=self.label,
            )
            rows = data.get("photos") if isinstance(data.get("photos"), list) else []
            items = [self._photo(row) for row in rows if isinstance(row, dict)]
            return StockSearchPage(items=items, page=max(1, page), has_more=bool(data.get("next_page")))
        if kind == "video":
            data = get_json(
                f"{_BASE}/videos/search",
                params={
                    "query": q,
                    "orientation": orientation,
                    "per_page": PAGE_SIZE,
                    "page": max(1, page),
                },
                headers={"Authorization": key},
                provider=self.id,
                label=self.label,
            )
            rows = data.get("videos") if isinstance(data.get("videos"), list) else []
            items = [self._video(row) for row in rows if isinstance(row, dict)]
            return StockSearchPage(items=items, page=max(1, page), has_more=bool(data.get("next_page")))
        raise _unsupported(kind)

    def resolve(self, item_id: str, kind: str, api_key: str) -> StockItem:
        key = require_key(self.id, self.label, api_key, self.key_url)
        kinds = [kind] if kind in self.kinds else list(self.kinds)
        for candidate in kinds:
            path = "v1" if candidate == "image" else "videos/videos"
            try:
                data = get_json(
                    f"{_BASE}/{path}/{quote(item_id, safe='')}",
                    headers={"Authorization": key},
                    provider=self.id,
                    label=self.label,
                )
            except StockItemNotFound:
                continue
            return self._photo(data) if candidate == "image" else self._video(data)
        raise StockItemNotFound("stockErr_itemNotFound", provider=self.label)

    def _photo(self, row: dict) -> StockItem:
        src = row.get("src") if isinstance(row.get("src"), dict) else {}
        url = text(row.get("url"), 2000)
        original = text(src.get("original"), 2000)
        return StockItem(
            id=text(row.get("id"), 100),
            provider=self.id,
            kind="image",
            title=text(row.get("alt")) or "Pexels photo",
            thumbnail_url=text(src.get("medium"), 2000) or text(src.get("small"), 2000),
            preview_url=text(src.get("large"), 2000) or original,
            download_url=original,
            width=number(row.get("width")),
            height=number(row.get("height")),
            creator=text(row.get("photographer"), 160),
            creator_url=text(row.get("photographer_url"), 2000),
            page_url=url,
            license=_LICENSE,
            license_url=_LICENSE_URL,
        )

    def _video(self, row: dict) -> StockItem:
        files = row.get("video_files") if isinstance(row.get("video_files"), list) else []
        chosen = _best_video(files)
        return StockItem(
            id=text(row.get("id"), 100),
            provider=self.id,
            kind="video",
            title=text(row.get("alt")) or "Pexels video",
            thumbnail_url=text(row.get("image"), 2000),
            preview_url=text(chosen.get("link") if chosen else "", 2000),
            download_url=text(chosen.get("link") if chosen else "", 2000),
            width=number(chosen.get("width") if chosen else row.get("width")),
            height=number(chosen.get("height") if chosen else row.get("height")),
            duration=seconds(row.get("duration")),
            creator=text((row.get("user") or {}).get("name") if isinstance(row.get("user"), dict) else "", 160),
            creator_url=text((row.get("user") or {}).get("url") if isinstance(row.get("user"), dict) else "", 2000),
            page_url=text(row.get("url"), 2000),
            license=_LICENSE,
            license_url=_LICENSE_URL,
        )


def _best_video(files: list) -> dict:
    """优先 1080p 左右的那一档:原片常有 4K / 竖屏 4K,导入时不该默认拉一个几百 MB 的文件。"""
    candidates = [row for row in files if isinstance(row, dict) and text(row.get("link"), 2000)]
    if not candidates:
        return {}
    fitting = [row for row in candidates if 0 < number(row.get("width")) <= 1920]
    if fitting:
        return max(fitting, key=lambda row: number(row.get("width")))
    return min(candidates, key=lambda row: number(row.get("width")) or 10**9)


def _unsupported(kind: str):
    return StockError("stockErr_kindUnsupported", provider="Pexels", kind=kind)
