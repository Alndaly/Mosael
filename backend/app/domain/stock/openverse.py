"""Openverse:CC 图片与音频,无需钥匙(ADR 0117 §4)。

免费 API 的匿名配额足够搜索;有账号令牌当然更快,但 ADR 要的是「开箱即用」,所以这一家
不设钥匙。许可过滤固定成 `license_type=commercial`:网络素材的用途是成片,非商用许可
不该出现在默认结果里。
"""

from __future__ import annotations

from urllib.parse import quote

from app.domain.stock.base import PAGE_SIZE, get_json, number, require_query, seconds, text
from app.domain.stock.errors import StockError, StockItemNotFound
from app.domain.stock.types import StockItem, StockSearchPage

_BASE = "https://api.openverse.org/v1"
_ASPECT = {"landscape": "wide", "portrait": "tall", "square": "square"}


class OpenverseAdapter:
    id = "openverse"
    label = "Openverse"
    kinds = ("image", "audio")
    requires_key = False
    key_url = "https://api.openverse.org/v1/"

    def search(
        self, query: str, kind: str, page: int, orientation: str, api_key: str
    ) -> StockSearchPage:
        q = require_query(query)
        if kind not in self.kinds:
            raise _unsupported(kind)
        params = {
            "q": q,
            "page": max(1, page),
            "page_size": PAGE_SIZE,
            "license_type": "commercial",
            "mature": "false",
        }
        if kind == "image" and orientation in _ASPECT:
            params["aspect_ratio"] = _ASPECT[orientation]
        data = get_json(
            f"{_BASE}/{'images' if kind == 'image' else 'audio'}/",
            params=params,
            provider=self.id,
            label=self.label,
        )
        rows = data.get("results") if isinstance(data.get("results"), list) else []
        items = [self._item(row, kind) for row in rows if isinstance(row, dict)]
        page_number = number(data.get("page")) or max(1, page)
        page_count = number(data.get("page_count"))
        return StockSearchPage(items=items, page=page_number, has_more=page_number < page_count)

    def resolve(self, item_id: str, kind: str, api_key: str) -> StockItem:
        kinds = [kind] if kind in self.kinds else list(self.kinds)
        for candidate in kinds:
            path = "images" if candidate == "image" else "audio"
            try:
                data = get_json(
                    f"{_BASE}/{path}/{quote(item_id, safe='')}/",
                    provider=self.id,
                    label=self.label,
                )
            except StockItemNotFound:
                continue
            return self._item(data, candidate)
        raise StockItemNotFound("stockErr_itemNotFound", provider=self.label)

    def _item(self, row: dict, kind: str) -> StockItem:
        image = kind == "image"
        license_name = text(row.get("license"), 40)
        license_version = text(row.get("license_version"), 20)
        license_label = " ".join(part for part in ("CC", license_name.upper(), license_version) if part)
        url = text(row.get("url"), 2000)
        return StockItem(
            id=text(row.get("id"), 100),
            provider=self.id,
            kind=kind,
            title=text(row.get("title")) or ("Openverse image" if image else "Openverse audio"),
            thumbnail_url=text(row.get("thumbnail"), 2000) or url,
            preview_url=url,
            download_url=url,
            width=number(row.get("width")),
            height=number(row.get("height")),
            #: Openverse 的音频时长是毫秒;视频/图片没有这一项。
            duration=seconds(row.get("duration")) / 1000 if not image else 0.0,
            creator=text(row.get("creator"), 160),
            creator_url=text(row.get("creator_url"), 2000),
            page_url=text(row.get("foreign_landing_url"), 2000),
            license=license_label,
            license_url=text(row.get("license_url"), 2000),
        )


def _unsupported(kind: str):
    return StockError("stockErr_kindUnsupported", provider="Openverse", kind=kind)
