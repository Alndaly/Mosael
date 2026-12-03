"""Pixabay:图片 + 视频,免费 API Key(https://pixabay.com/api/docs/)。

Pixabay 的公开 API 只有图片与视频两类端点,没有音频/音乐端点 —— ADR 0117 §4 里写的
「音乐」在当前 API 上做不到,这里如实只声明这两种;音乐由 Openverse 的音频结果覆盖。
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

_BASE = "https://pixabay.com/api"
_LICENSE = "Pixabay Content License"
_LICENSE_URL = "https://pixabay.com/service/license-summary/"


class PixabayAdapter:
    id = "pixabay"
    label = "Pixabay"
    kinds = ("image", "video")
    requires_key = True
    key_url = "https://pixabay.com/api/docs/"

    def search(
        self, query: str, kind: str, page: int, orientation: str, api_key: str
    ) -> StockSearchPage:
        key = require_key(self.id, self.label, api_key, self.key_url)
        q = require_query(query)
        if kind not in self.kinds:
            raise _unsupported(kind)
        params = {
            "key": key,
            "q": q,
            "page": max(1, page),
            "per_page": PAGE_SIZE,
            "safesearch": "true",
        }
        if kind == "image":
            params["image_type"] = "photo"
            if orientation in ("landscape", "portrait"):
                params["orientation"] = "horizontal" if orientation == "landscape" else "vertical"
            data = get_json(
                f"{_BASE}/", params=params, provider=self.id, label=self.label
            )
            rows = data.get("hits") if isinstance(data.get("hits"), list) else []
            items = [self._image(row) for row in rows if isinstance(row, dict)]
        else:
            data = get_json(
                f"{_BASE}/videos/", params=params, provider=self.id, label=self.label
            )
            rows = data.get("hits") if isinstance(data.get("hits"), list) else []
            items = [self._video(row) for row in rows if isinstance(row, dict)]
        if orientation == "square":
            items = [item for item in items if item.width and item.width == item.height]
        elif orientation in ("landscape", "portrait"):
            wide = orientation == "landscape"
            items = [
                item
                for item in items
                if not item.width or not item.height or (item.width >= item.height) == wide
            ]
        total = number(data.get("totalHits"))
        return StockSearchPage(
            items=items,
            page=max(1, page),
            has_more=max(1, page) * PAGE_SIZE < total,
        )

    def resolve(self, item_id: str, kind: str, api_key: str) -> StockItem:
        key = require_key(self.id, self.label, api_key, self.key_url)
        kinds = [kind] if kind in self.kinds else list(self.kinds)
        for candidate in kinds:
            path = "" if candidate == "image" else "videos/"
            data = get_json(
                f"{_BASE}/{path}",
                params={"key": key, "id": quote(item_id, safe="")},
                provider=self.id,
                label=self.label,
            )
            rows = data.get("hits") if isinstance(data.get("hits"), list) else []
            if rows and isinstance(rows[0], dict):
                return self._image(rows[0]) if candidate == "image" else self._video(rows[0])
        raise StockItemNotFound("stockErr_itemNotFound", provider=self.label)

    def _image(self, row: dict) -> StockItem:
        page_url = text(row.get("pageURL"), 2000)
        download = (
            text(row.get("largeImageURL"), 2000)
            or text(row.get("webformatURL"), 2000)
            or text(row.get("previewURL"), 2000)
        )
        return StockItem(
            id=text(row.get("id"), 100),
            provider=self.id,
            kind="image",
            title=text(row.get("tags")) or "Pixabay image",
            thumbnail_url=text(row.get("previewURL"), 2000) or text(row.get("webformatURL"), 2000),
            preview_url=text(row.get("webformatURL"), 2000) or download,
            download_url=download,
            width=number(row.get("imageWidth")) or number(row.get("webformatWidth")),
            height=number(row.get("imageHeight")) or number(row.get("webformatHeight")),
            creator=text(row.get("user"), 160),
            creator_url=_creator_url(row),
            page_url=page_url,
            license=_LICENSE,
            license_url=_LICENSE_URL,
        )

    def _video(self, row: dict) -> StockItem:
        chosen = _best_video(row.get("videos") if isinstance(row.get("videos"), dict) else {})
        return StockItem(
            id=text(row.get("id"), 100),
            provider=self.id,
            kind="video",
            title=text(row.get("tags")) or "Pixabay video",
            thumbnail_url=text(chosen.get("thumbnail"), 2000),
            preview_url=text(chosen.get("url"), 2000),
            download_url=text(chosen.get("url"), 2000),
            width=number(chosen.get("width")),
            height=number(chosen.get("height")),
            duration=seconds(row.get("duration")),
            creator=text(row.get("user"), 160),
            creator_url=_creator_url(row),
            page_url=text(row.get("pageURL"), 2000),
            license=_LICENSE,
            license_url=_LICENSE_URL,
        )


def _creator_url(row: dict) -> str:
    user = text(row.get("user"), 160)
    user_id = text(row.get("user_id"), 100)
    return f"https://pixabay.com/users/{quote(user, safe='')}-{quote(user_id, safe='')}/" if user and user_id else ""


def _best_video(videos: dict) -> dict:
    #: 先 1080p 那一档:large 常是 4K,导入默认拉一个几百 MB 的原片没有意义。
    for key in ("medium", "small", "large", "tiny"):
        value = videos.get(key)
        if isinstance(value, dict) and text(value.get("url"), 2000):
            return value
    return {}


def _unsupported(kind: str):
    return StockError("stockErr_kindUnsupported", provider="Pixabay", kind=kind)
