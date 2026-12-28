"""网络素材的读取、钥匙与导入编排。

平台适配器只回答「这个平台怎么搜、怎么解析」;这里回答「用谁的钥匙、选哪一家、导入到哪」。
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.db.models import StockCredential, User
from app.domain.stock.base import StockAdapter
from app.domain.stock.errors import StockError, StockItemNotFound
from app.domain.stock.openverse import OpenverseAdapter
from app.domain.stock.pexels import PexelsAdapter
from app.domain.stock.pixabay import PixabayAdapter
from app.domain.assets import from_url, use_cases as assets_use_cases
from app.domain.stock.types import STOCK_KINDS, STOCK_ORIENTATIONS, StockItem, StockProviderInfo, StockSearchPage

_ADAPTERS: tuple[StockAdapter, ...] = (OpenverseAdapter(), PexelsAdapter(), PixabayAdapter())
_BY_ID = {adapter.id: adapter for adapter in _ADAPTERS}


def describe_providers(db: Session, user_id: str) -> list[StockProviderInfo]:
    """界面上能选哪些平台、哪些已经能用。Openverse 永远算「已配置」——它不需要钥匙。"""
    configured = {
        row.provider for row in db.query(StockCredential).filter(StockCredential.owner_user_id == user_id)
    }
    infos: list[StockProviderInfo] = []
    for adapter in _ADAPTERS:
        credential = _credential(db, adapter.id, user_id)
        infos.append(
            StockProviderInfo(
                id=adapter.id,
                label=adapter.label,
                kinds=adapter.kinds,
                requires_key=adapter.requires_key,
                key_url=adapter.key_url,
                configured=not adapter.requires_key or adapter.id in configured,
                key_hint=_hint(credential),
            )
        )
    return infos


def provider_info(db: Session, user_id: str, provider: str) -> StockProviderInfo:
    adapter = _adapter(provider)
    credential = _credential(db, adapter.id, user_id)
    return StockProviderInfo(
        id=adapter.id,
        label=adapter.label,
        kinds=adapter.kinds,
        requires_key=adapter.requires_key,
        key_url=adapter.key_url,
        configured=not adapter.requires_key or bool(credential),
        key_hint=_hint(credential),
    )


# 网页检索和素材检索的 API Key 都按当前用户加密保存，搜索语料和结果类型各自独立。
WEB_KEY_LABELS = {"brave": "Brave Search", "tavily": "Tavily"}


def web_key(db: Session, user_id: str, provider: str) -> str:
    if provider not in WEB_KEY_LABELS:
        raise StockError("stockErr_unknownProvider", provider=provider)
    return _credential(db, provider, user_id)


def _key_owner(provider: str) -> tuple[str, str]:
    if provider in WEB_KEY_LABELS:
        return provider, WEB_KEY_LABELS[provider]
    adapter = _adapter(provider)
    if not adapter.requires_key:
        raise StockError("stockErr_noKeyNeeded", provider=adapter.label)
    return adapter.id, adapter.label


def set_key(db: Session, user_id: str, provider: str, api_key: str) -> StockCredential:
    name, label = _key_owner(provider)
    key = (api_key or "").strip()
    if not key or (name in WEB_KEY_LABELS and (not key.isascii() or not key.isprintable())):
        raise StockError("stockErr_emptyKey", provider=label)
    if len(key) > 300:
        raise StockError("stockErr_keyTooLong")
    row = db.get(StockCredential, {"provider": name, "owner_user_id": user_id})
    if row is None:
        row = StockCredential(provider=name, owner_user_id=user_id, api_key=key)
        db.add(row)
    else:
        row.api_key = key
    db.flush()
    return row


def clear_key(db: Session, user_id: str, provider: str) -> None:
    name, _ = _key_owner(provider)
    row = db.get(StockCredential, {"provider": name, "owner_user_id": user_id})
    if row is not None:
        db.delete(row)


def search(
    db: Session,
    user_id: str,
    *,
    query: str,
    kind: str,
    page: int = 1,
    orientation: str = "",
    provider: str = "",
) -> StockSearchPage:
    kind = (kind or "image").strip().lower()
    orientation = (orientation or "").strip().lower()
    if kind not in STOCK_KINDS:
        raise StockError("stockErr_badKind", kind=kind)
    if orientation not in STOCK_ORIENTATIONS:
        raise StockError("stockErr_badOrientation", orientation=orientation)
    adapter = _adapter(provider) if provider else _default_adapter(db, user_id, kind)
    if kind not in adapter.kinds:
        raise StockError("stockErr_kindUnsupported", provider=adapter.label, kind=kind)
    return adapter.search(query, kind, max(1, page), orientation, _credential(db, adapter.id, user_id))


def resolve_item(db: Session, user_id: str, provider: str, item_id: str, kind: str = "") -> StockItem:
    adapter = _adapter(provider)
    item_id = (item_id or "").strip()
    if not item_id or len(item_id) > 200:
        raise StockItemNotFound("stockErr_itemNotFound", provider=adapter.label)
    wanted = (kind or "").strip().lower()
    if wanted and wanted not in STOCK_KINDS:
        raise StockError("stockErr_badKind", kind=wanted)
    item = adapter.resolve(item_id, wanted, _credential(db, adapter.id, user_id))
    if wanted and item.kind != wanted:
        raise StockItemNotFound("stockErr_itemNotFound", provider=adapter.label)
    return item


def import_item(
    db: Session,
    user: User,
    *,
    workspace_id: str,
    project_id: str | None,
    provider: str,
    item_id: str,
    kind: str = "",
):
    """把一条网络素材排进现有的「从链接导入」下载链路。

    解析在**服务端**再做一次:搜索页交回来的只有平台 + id,导入时按 id 取到的下载地址才是
    真正会下的那一个。素材来源、署名与许可走 `media_info.stock`(见 assets/from_url)。
    """
    assets_use_cases.ensure_can_import(db, user, workspace_id)
    item = resolve_item(db, user.id, provider, item_id, kind)
    return from_url.start_url_import(
        db,
        workspace_id=workspace_id,
        project_id=project_id,
        items=[
            {
                "url": item.download_url,
                "title": item.title,
                #: 来源页在 stock 署名里;不写 `page_url` —— 那不是「从内嵌浏览器页面里采的」。
                "stock": item.attribution(),
            }
        ],
        kind=item.kind,
        created_by=user.id,
    )


def list_items(page: StockSearchPage) -> list[dict[str, object]]:
    return [item.public() for item in page.items]


def _default_adapter(db: Session, user_id: str, kind: str) -> StockAdapter:
    """没指定平台时:Openverse 能搜就先用它;否则挑第一个**已配钥匙**的,都没配才落到第一个支持的。

    落到「没配钥匙」的那一家是有意的:报错会带着申请地址,比悄悄换一家更清楚。
    """
    openverse = _BY_ID["openverse"]
    if kind in openverse.kinds:
        return openverse
    supporting = [adapter for adapter in _ADAPTERS if kind in adapter.kinds]
    if not supporting:
        raise StockError("stockErr_badKind", kind=kind)
    for adapter in supporting:
        if not adapter.requires_key or _credential(db, adapter.id, user_id):
            return adapter
    return supporting[0]


def _adapter(provider: str) -> StockAdapter:
    adapter = _BY_ID.get((provider or "").strip().lower())
    if adapter is None:
        raise StockError("stockErr_unknownProvider", provider=provider)
    return adapter


def _credential(db: Session, provider: str, user_id: str) -> str:
    row = db.get(StockCredential, {"provider": provider, "owner_user_id": user_id})
    return (row.api_key if row is not None else "") or ""


def _hint(key: str) -> str:
    return f"…{key[-4:]}" if key else ""
