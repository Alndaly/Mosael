"""导出一段对话(ADR 0126 决定 3):`jsonl` 给机器读(评测用例的原料),`markdown` 给人读。

两种格式读同一串记录(`records.session_records`),格式只决定怎么写。要加一种格式,在 `FORMATS` 里加一行。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Literal

from sqlalchemy.orm import Session

from app.db.models import AgentSession
from app.domain.agent.export.jsonl import render_jsonl
from app.domain.agent.export.markdown import render_markdown
from app.domain.agent.export.records import Record, session_records

ExportFormat = Literal["jsonl", "markdown"]


@dataclass(frozen=True)
class _Writer:
    render: Callable[[Iterable[Record]], str]
    extension: str
    media_type: str


FORMATS: dict[str, _Writer] = {
    "jsonl": _Writer(render_jsonl, "jsonl", "application/x-ndjson"),
    "markdown": _Writer(render_markdown, "md", "text/markdown"),
}


@dataclass(frozen=True)
class ExportFile:
    filename: str
    media_type: str
    body: str


def export_session(db: Session, session: AgentSession, fmt: ExportFormat) -> ExportFile:
    """调用方先做过读权限校验(看得见这段对话就导得出)。"""
    writer = FORMATS[fmt]
    return ExportFile(
        filename=f"{_file_stem(session)}.{writer.extension}",
        media_type=f"{writer.media_type}; charset=utf-8",
        body=writer.render(session_records(db, session)),
    )


def _file_stem(session: AgentSession) -> str:
    """文件名 = 标题(去掉文件系统不认的字符)+ 建的日期。标题空了用会话 id。"""
    title = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", session.title or "").strip()[:80] or session.id
    return f"{title} {session.created_at:%Y-%m-%d}"


__all__ = ["ExportFile", "ExportFormat", "FORMATS", "export_session"]
