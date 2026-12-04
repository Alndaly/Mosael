"""成片里用到的网络素材的署名清单(ADR 0117 §6)。

网络素材导入时平台、作者、来源页和许可已经写进 `Asset.media_info.stock`;导出完成后按**实际用到的素材**
去重收一遍,放进任务结果。清单不写回成片文件 —— 成片可以再被剪、再被导出,事实源始终是素材行。
"""

from __future__ import annotations

from typing import Any, Iterable


def stock_credits(assets: Iterable[Any]) -> list[dict[str, Any]]:
    """从素材行里收 `media_info.stock`。同一条网络素材在时间线上用了几次只列一次。"""
    seen: set[tuple[str, str, str]] = set()
    found: list[dict[str, Any]] = []
    for asset in assets:
        info = getattr(asset, "media_info", None) or {}
        stock = info.get("stock") if isinstance(info, dict) else None
        if not isinstance(stock, dict) or not stock:
            continue
        key = (str(stock.get("provider") or ""), str(stock.get("item_id") or ""),
               str(stock.get("page_url") or ""))
        if key in seen:
            continue
        seen.add(key)
        found.append({
            "asset_id": getattr(asset, "id", ""),
            "asset_name": getattr(asset, "name", ""),
            "provider": str(stock.get("provider") or ""),
            "item_id": str(stock.get("item_id") or ""),
            "title": str(stock.get("title") or ""),
            "creator": str(stock.get("creator") or ""),
            "creator_url": str(stock.get("creator_url") or ""),
            "page_url": str(stock.get("page_url") or ""),
            "license": str(stock.get("license") or ""),
            "license_url": str(stock.get("license_url") or ""),
        })
    return found


__all__ = ["stock_credits"]
