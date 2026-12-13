"""超大的工具结果落盘，模型按需回查(ADR 0126 决定 6)。

一次工具结果太长时(判定在 sidecar,见 `agent-sidecar/src/spill.ts`),全文交到这里存成一个文件，
上下文里只留开头、结尾和一个 `result_id`;模型要看中间那段，调 `read_tool_result` 按行号翻、或按关键词找。

此前超大结果只能在发送副本上按窗口裁掉(`pi.ts` 的 `guardRunawayTurn`),被裁的部分模型再也要不回来 ——
一次 `list_jobs` 回几百 KB,裁完它只能猜后半段写了什么。

**文件跟着会话走**:`data_dir/agent-results/<会话>/<result_id>.txt`,删会话即删目录(和 Computer Use 回放同一个做法)。
**只认这段对话自己的**:读的时候会话来自凭据，不来自参数 —— 拿到别人对话里的 result_id 也读不到。
"""

from __future__ import annotations

import re
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

from app.core.config import settings
from app.core.i18n import LocalizedError

RESULTS_ROOT = "agent-results"
#: 一个结果最多存这么多字。再长的(几十 MB 的日志)存下来模型也翻不完，截在这里并如实报出总长。
MAX_STORED_CHARS = 8 * 1024 * 1024
#: 一次回查最多交还这么多字 —— 和 sidecar 落盘的门槛(24 000 字)拉开足够距离，回查的结果自己永远不会再被落盘。
READ_CHARS = 8_000
#: 不给 `limit` 时一次翻多少行。
DEFAULT_LINES = 200
#: 按关键词找时，命中行前后各带几行。
CONTEXT_LINES = 2
#: 按关键词找时最多列多少处命中。
MAX_MATCHES = 50

_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,96}$")


class ToolResultMissing(LocalizedError, LookupError):
    """这段对话里没有这个 result_id(拼错了，或者对话已经删了)。"""


@dataclass(frozen=True)
class StoredResult:
    result_id: str
    chars: int
    lines: int


def _safe(value: str) -> str:
    if not _SAFE_ID.fullmatch(value or ""):
        raise ToolResultMissing("agentToolErr_toolResultMissing", result_id=value)
    return value


def session_dir(session_id: str) -> Path:
    return Path(settings.data_dir) / RESULTS_ROOT / _safe(session_id)


def store(session_id: str, text: str) -> StoredResult:
    """存一份全文，回它的 id 和**原本**有多长(超过上限的部分不存，但长度照实报)。"""
    result_id = uuid.uuid4().hex
    kept = text[:MAX_STORED_CHARS]
    path = session_dir(session_id) / f"{result_id}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".txt.tmp")
    temporary.write_text(kept, encoding="utf-8")
    temporary.replace(path)
    return StoredResult(result_id=result_id, chars=len(text), lines=kept.count("\n") + 1)


def _lines(session_id: str, result_id: str) -> list[str]:
    path = session_dir(session_id) / f"{_safe(result_id)}.txt"
    if not path.is_file():
        raise ToolResultMissing("agentToolErr_toolResultMissing", result_id=result_id)
    return path.read_text(encoding="utf-8").split("\n")


def _within_budget(numbered: list[tuple[int | None, str]]) -> tuple[str, int | None]:
    """把编号行拼起来，到 READ_CHARS 为止;回拼好的文字和「下一次从第几行接着读」(读完了是 None)。

    编号是 None 的是不相邻两段之间的分隔(`--`,和 grep -C 一样)。

    单独一行就超预算时(压成一行的 JSON)只截这一行，并标出截断 —— 否则模型拿到半行会当成全部。
    """
    parts: list[str] = []
    used = 0
    for index, (number, line) in enumerate(numbered):
        entry = f"{number}\t{line}" if number is not None else "--"
        if used + len(entry) + 1 > READ_CHARS:
            if not parts:
                cut = entry[: READ_CHARS - 40]
                parts.append(f"{cut} …[line {number} truncated, {len(line):,} chars]")
                following = numbered[index + 1][0] if index + 1 < len(numbered) else None
                return "\n".join(parts), following
            return "\n".join(parts), number
        parts.append(entry)
        used += len(entry) + 1
    return "\n".join(parts), None


def read_lines(session_id: str, result_id: str, *, offset: int = 1, limit: int = DEFAULT_LINES) -> dict:
    """从第 `offset` 行(从 1 数)起读 `limit` 行，总字数不过 READ_CHARS。"""
    lines = _lines(session_id, result_id)
    start = max(1, offset)
    stop = min(len(lines), start + max(1, limit) - 1)
    numbered: list[tuple[int | None, str]] = [(number, lines[number - 1]) for number in range(start, stop + 1)]
    text, next_offset = _within_budget(numbered)
    if next_offset is None and stop < len(lines):
        next_offset = stop + 1
    return {"result_id": result_id, "total_lines": len(lines), "text": text, "next_offset": next_offset}


def search(session_id: str, result_id: str, pattern: str) -> dict:
    """按关键词(不分大小写的字面匹配)找，命中行连同前后 CONTEXT_LINES 行一起交还。"""
    lines = _lines(session_id, result_id)
    needle = pattern.casefold()
    hits = [number for number, line in enumerate(lines, start=1) if needle in line.casefold()]
    shown: list[int] = []
    for number in hits[:MAX_MATCHES]:
        for around in range(max(1, number - CONTEXT_LINES), min(len(lines), number + CONTEXT_LINES) + 1):
            if not shown or around > shown[-1]:
                shown.append(around)
    numbered: list[tuple[int | None, str]] = []
    for previous, number in zip([None, *shown], shown, strict=False):
        if previous is not None and number != previous + 1:
            numbered.append((None, ""))
        numbered.append((number, lines[number - 1]))
    text, _ = _within_budget(numbered)
    return {
        "result_id": result_id,
        "total_lines": len(lines),
        "matches": len(hits),
        "text": text,
    }


def clear_session_files(session_id: str) -> None:
    shutil.rmtree(session_dir(session_id), ignore_errors=True)
