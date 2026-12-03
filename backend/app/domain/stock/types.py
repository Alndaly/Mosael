"""网络素材的统一形状与平台说明。"""

from __future__ import annotations

from dataclasses import asdict, dataclass

#: 与素材库的 `Asset.kind` 对齐;平台不支持的种类不会出现在它的 `kinds` 里。
STOCK_KINDS = ("image", "video", "audio")
#: 横竖筛选。空串 = 不限。square 只有部分平台支持。
STOCK_ORIENTATIONS = ("", "landscape", "portrait", "square")


@dataclass(frozen=True)
class StockItem:
    """一条可导入的网络素材。

    `download_url` 只在服务端用:搜索接口不返回它,导入时按 id 重新解析 —— 客户端能选的
    只有平台和条目,不能借导入接口去下载任意地址。
    """

    id: str
    provider: str
    kind: str
    title: str
    thumbnail_url: str
    preview_url: str
    download_url: str
    width: int = 0
    height: int = 0
    duration: float = 0.0
    creator: str = ""
    creator_url: str = ""
    page_url: str = ""
    license: str = ""
    license_url: str = ""

    def attribution(self) -> dict[str, object]:
        """写进 `Asset.media_info.stock` 的那一份;不带下载地址,导出署名清单只需要出处。"""
        return {
            "provider": self.provider,
            "item_id": self.id,
            "kind": self.kind,
            "title": self.title,
            "creator": self.creator,
            "creator_url": self.creator_url,
            "page_url": self.page_url,
            "license": self.license,
            "license_url": self.license_url,
        }

    def public(self) -> dict[str, object]:
        data = asdict(self)
        data.pop("download_url", None)
        return data


@dataclass(frozen=True)
class StockSearchPage:
    items: list[StockItem]
    page: int
    has_more: bool


@dataclass(frozen=True)
class StockProviderInfo:
    id: str
    label: str
    kinds: tuple[str, ...]
    requires_key: bool
    key_url: str
    configured: bool
    key_hint: str = ""
