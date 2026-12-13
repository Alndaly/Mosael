"""导出记录 → JSON Lines:一行一条记录,给机器读(也是评测用例的原料,ADR 0126 决定 3)。"""

from __future__ import annotations

import json
from collections.abc import Iterable

from app.domain.agent.export.records import Record


def render_jsonl(records: Iterable[Record]) -> str:
    #: `ensure_ascii=False`:中文原样写,文件给人打开时读得懂;`default=str` 兜住个别非 JSON 原生的值(时间、小数)。
    return "".join(json.dumps(record, ensure_ascii=False, default=str) + "\n" for record in records)
