"""网络素材的出入参(ADR 0117 §4)。"""

from __future__ import annotations

from pydantic import Field

from app.api.schemas.base import ApiModel


class StockProviderOut(ApiModel):
    """一家平台当前对**这个人**是否可用。没配钥匙不是错误,界面据此说明怎么申请。"""

    id: str
    label: str
    kinds: list[str] = Field(default_factory=list)
    requires_key: bool = False
    key_url: str = ""
    configured: bool = False
    key_hint: str = ""


class StockItemOut(ApiModel):
    """搜索结果里的一条。**不含下载地址**:导入时按 id 在服务端重新解析。"""

    id: str
    provider: str
    kind: str
    title: str
    thumbnail_url: str = ""
    preview_url: str = ""
    width: int = 0
    height: int = 0
    duration: float = 0.0
    creator: str = ""
    creator_url: str = ""
    page_url: str = ""
    license: str = ""
    license_url: str = ""


class StockSearchPageOut(ApiModel):
    items: list[StockItemOut] = Field(default_factory=list)
    page: int = 1
    has_more: bool = False


class StockImportRequest(ApiModel):
    workspace_id: str
    project_id: str | None = None
    provider: str = Field(min_length=1, max_length=32)
    item_id: str = Field(min_length=1, max_length=200)
    #: 搜索结果里本来就带着;给上可以避免同一个 id 在图片 / 视频两个端点都查。
    kind: str = Field(default="", pattern="^(image|video|audio|)$")


class StockKeyIn(ApiModel):
    key: str = Field(min_length=1, max_length=300)


class StockKeyOut(ApiModel):
    provider: str
    configured: bool
    key_hint: str = ""
