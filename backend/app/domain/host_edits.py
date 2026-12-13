"""本机文本文件的**局部改**(ADR 0125 决定 6 的 `host_edit_file`):几段精确替换，要么全成，要么一个字都不写。

语义和编辑器里的局部改一样:

- 每段是 `{old, new}`,按给出的顺序**依次**作用在上一段改完的文字上(第二段可以改第一段刚写进去的字);
- 每段 `old` 在那一刻的文字里必须**恰好出现一次** —— 零次说明模型对文件的印象过期了，多次说明它没给够上下文;
  两种都整次不写，报回是第几段、出现了几次，让它重读再来;
- `old` 不能是空串，也不能和 `new` 一样(那是一段什么都不做的改，多半是写错了)。

写盘:先写同目录下的临时文件，再原子地换上去 —— 改到一半断电，文件要么是旧的，要么是新的。权限位照原文件。
文件必须是严格的 UTF-8:读得出乱码的文件，替换以后写回去就把乱码固化了，宁可拒绝。

信任目录的判断不在这里:调用方先过 `host_files.ensure_trusted_path`。
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.i18n import LocalizedError

MAX_EDITS = 50
#: 改完的文件最多多大 —— 和 host_write_file 一次能写的一样。
RESULT_BYTES_CAP = 1024 * 1024
#: 被改的文件最多多大(读进来才能改)。和 host_read_file 一样。
SOURCE_BYTES_CAP = 8 * 1024 * 1024


class HostEditError(LocalizedError, ValueError):
    """这一次改不成(找不到、找到多处、文件不是文本……)。带文案 key(`hostEditErr_*`),一个字都没有写。"""


@dataclass(frozen=True)
class Edit:
    old: str
    new: str


def parse_edits(raw: Any) -> list[Edit]:
    """模型交来的 `edits` → Edit。形状说不通就在读文件之前拒。"""
    if not isinstance(raw, list) or not raw:
        raise HostEditError("hostEditErr_noEdits")
    if len(raw) > MAX_EDITS:
        raise HostEditError("hostEditErr_tooMany", max=MAX_EDITS)
    edits: list[Edit] = []
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict) or not isinstance(item.get("old"), str) or not isinstance(item.get("new"), str):
            raise HostEditError("hostEditErr_shape", index=index)
        if not item["old"]:
            raise HostEditError("hostEditErr_emptyOld", index=index)
        if item["old"] == item["new"]:
            raise HostEditError("hostEditErr_noop", index=index)
        edits.append(Edit(old=item["old"], new=item["new"]))
    return edits


def apply_edits(text: str, edits: list[Edit]) -> str:
    """依次替换。任何一段不是恰好一处，整次作废(抛错，原文不动)。"""
    current = text
    for index, edit in enumerate(edits, start=1):
        count = current.count(edit.old)
        if count == 0:
            raise HostEditError("hostEditErr_notFound", index=index)
        if count > 1:
            raise HostEditError("hostEditErr_ambiguous", index=index, count=count)
        current = current.replace(edit.old, edit.new, 1)
    return current


def edit_file(path: Path, edits: list[Edit]) -> dict[str, Any]:
    """读 → 依次替换 → 原子写回。`path` 是已放行的真实路径。"""
    if path.stat().st_size > SOURCE_BYTES_CAP:
        raise HostEditError("hostEditErr_tooLarge", limit=SOURCE_BYTES_CAP // (1024 * 1024))
    data = path.read_bytes()
    if b"\0" in data[:4096]:
        raise HostEditError("hostEditErr_binary")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HostEditError("hostEditErr_notUtf8") from exc
    updated = apply_edits(text, edits)
    encoded = updated.encode("utf-8")
    if len(encoded) > RESULT_BYTES_CAP:
        raise HostEditError("hostEditErr_resultTooLarge", limit=RESULT_BYTES_CAP // 1024)
    _replace_atomically(path, encoded)
    return {"path": str(path), "edits": len(edits), "bytes": len(encoded)}


def _replace_atomically(path: Path, data: bytes) -> None:
    mode = path.stat().st_mode & 0o7777
    handle, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".mosael-edit", dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
