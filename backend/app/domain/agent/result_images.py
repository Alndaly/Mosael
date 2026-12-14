"""工具结果里的截图:大图不进数据库,结果里只记一张**已入库截图**的素材 id(ADR 0123)。

`computer_observe` 拍的每一帧、`computer_act` 做完之后那一帧,都存成素材(`source="captured"`,工具行里能点开、
能拿去用;不算这一轮答案的产出 —— 前端结果区不认单数的这个键)。确认卡的结果落库,也只带这个 id。

交回模型时再读出来,变成**视觉输入**:

- MCP 客户端轮询 `get_confirmation`,结果里有截图就带一个图片块;
- pi sidecar 等到卡执行完,取一次 `GET /api/confirmations/{id}/images`(见 api/routes/confirmations)。

两条路读的是同一个 `images_of`,约定只写在这里。
"""

from __future__ import annotations

import base64
import logging
from typing import Any

from app.core.db import SessionLocal
from app.db.models import Asset
from app.domain.assets.importer import import_binary_asset
from app.media.paths import resolve_key

logger = logging.getLogger(__name__)

#: 结果里记截图的那个键。
SCREENSHOT_KEY = "screenshot_asset_id"
#: 交给模型的图都叫这一类(工具行据此知道这是「那一刻的窗口」)。
SCREENSHOT_VIEW = "computer"


def keep_screenshot(workspace_id: str, image: str, *, name: str) -> str:
    """一张 base64 PNG → 存成这个工作区的素材,返回 id。

    用自己的会话,不搭调用方的事务:入库失败(磁盘满、工作区没了)不该让动作本身回滚,也不该让模型看不见这一帧 ——
    失败只记日志、返回空串,调用方照常把图直接交给模型。
    """
    if not workspace_id or not image:
        return ""
    try:
        with SessionLocal() as db:
            asset = import_binary_asset(
                db,
                workspace_id=workspace_id,
                project_id=None,
                data=base64.b64decode(image),
                original="computer-frame.png",
                content_type="image/png",
                source="captured",
                name=name or "窗口截图",
            )
            return asset.id
    except Exception:  # noqa: BLE001 —— 入库失败不该让模型也看不见这张图
        logger.warning("screenshot asset import failed", exc_info=True)
        return ""


def images_of(result: Any) -> list[dict[str, str]]:
    """结果里记着截图 → `[{view, mime_type, data}]`(模型的视觉输入);没有、或文件已经不在了就是空列表。"""
    asset_id = result.get(SCREENSHOT_KEY) if isinstance(result, dict) else None
    if not isinstance(asset_id, str) or not asset_id:
        return []
    try:
        with SessionLocal() as db:
            asset = db.get(Asset, asset_id)
            if asset is None or not asset.file_key or asset.kind != "image":
                return []
            data = base64.b64encode(resolve_key(asset.file_key).read_bytes()).decode("ascii")
    except OSError:
        return []
    return [{"view": SCREENSHOT_VIEW, "mime_type": "image/png", "data": data}]
