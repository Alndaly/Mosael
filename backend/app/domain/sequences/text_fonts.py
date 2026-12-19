"""字体:样式里选了上传的字体(`font_id`)时,把它的字族名也写进 `font_family`。

监视器按 `font_family` 取字体(FontFaces 用文件里读出来的字族名登记),编辑器选字体时两个字段一起写;
智能体的 `insert_title` / `set_text_style` 只给 `font_id`。在落库这一处补齐,预览就不会悄悄换成默认字体。"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Font


def with_font_family(db: Session, workspace_id: str, style: dict[str, Any]) -> dict[str, Any]:
    """`style` 选了本工作区的上传字体时,回一份带上它字族名的;别的原样交回。
    写法同前端 FontFaces.uploadedFontStack:字族名加引号,后面跟一个通用字族兜底。"""
    font_id = str(style.get("font_id") or "").strip()
    font = db.get(Font, font_id) if font_id else None
    if font is None or font.workspace_id != workspace_id:
        return style
    return {**style, "font_family": f"{json.dumps(font.family, ensure_ascii=False)}, sans-serif"}


def effects_with_font_family(db: Session, workspace_id: str, effects: dict[str, Any]) -> dict[str, Any]:
    """同上,样式在 `effects.text_style` 里。"""
    style = effects.get("text_style")
    return {**effects, "text_style": with_font_family(db, workspace_id, style)} if isinstance(style, dict) else effects
