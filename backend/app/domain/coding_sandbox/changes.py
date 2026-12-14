"""副本和真目录差在哪,以及怎么落回去(ADR 0126 决定 5)。

**diff 说的是「批了之后真目录会变成什么样」**:前一半是真目录**此刻**的那一份,后一半是副本里的那一份。
哪些文件算改过,按副本对**基线**(拷的那一刻的哈希)比;忽略规则和拷的时候同一套(`copies.project_files`),
所以容器里装出来的依赖不进 diff。

**冲突**:拷出来之后真目录里那个文件又被改过(人在编辑器里改了、别的工具写了)—— 真目录此刻的哈希不等于基线。
落回时这些文件**不覆盖**,列出来交给人;diff 上照样给出来、标明冲突,人能看见会丢掉什么。

**卡上的就是落下去的**:开卡时记下每个文件在副本里的哈希(`after`),批准那一刻逐个再对一次。开卡之后
智能体又改了副本 —— 那个文件不落,报「开卡之后又改过」,而不是把人没看过的版本写回去。
"""

from __future__ import annotations

import difflib
import os
import shutil
import stat
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from app.domain.coding_sandbox.copies import Sandbox, hash_or_none, project_files
from app.domain.coding_sandbox.errors import CodingSandboxError

Status = Literal["added", "modified", "deleted"]

#: 一份 diff 里一个文本文件最多带这么多行上下文。
CONTEXT_LINES = 3
#: 读多大以内的文件当文本比;再大的只报「改了,N 字节」—— 几十 MB 的数据文件逐行比既慢又没人读。
MAX_TEXT_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True)
class FileChange:
    path: str
    status: Status
    #: unified diff(真目录此刻 → 副本)。二进制或太大的文件为空,看 `binary` 与 `size`。
    diff: str
    binary: bool
    #: 真目录里这一份在拷出来之后又被改过:落回时不覆盖。
    conflict: bool
    #: 副本里这一份的哈希;删掉的是 None。落回时据此确认「还是卡上那一份」。
    after: str | None
    #: 副本里这一份多大(删掉的是 0)。
    size: int

    def as_dict(self) -> dict:
        return {
            "path": self.path, "status": self.status, "diff": self.diff, "binary": self.binary,
            "conflict": self.conflict, "after": self.after, "size": self.size,
        }


@dataclass(frozen=True)
class Landing:
    """一次落回的结果。"""

    #: 写回(或删掉)了的。
    applied: list[str]
    #: 真目录里拷出来之后又被改过的 —— 没覆盖。
    conflicts: list[str]
    #: 开卡之后副本里又改过的 —— 没落(人没看过这一版)。
    changed_since_card: list[str]
    #: 落下去之后真目录里每个文件的新基线(None = 删了)。
    landed: dict[str, str | None]


def changes(sandbox: Sandbox, paths: Collection[str] = ()) -> list[FileChange]:
    """副本相对基线改了哪些文件(`paths` 给了只看这几个),按路径排好。"""
    wanted = set(paths)
    current = {rel: path for rel, path in project_files(sandbox.work)}
    #: 拷进来的文件后来被忽略规则盖住了(智能体改了 .gitignore):它仍是项目的一部分,照样比。
    for rel in sandbox.baseline:
        path = sandbox.work / rel
        if rel not in current and path.is_file() and not path.is_symlink():
            current[rel] = path
    out: list[FileChange] = []
    for rel in sorted(set(current) | set(sandbox.baseline)):
        if wanted and rel not in wanted:
            continue
        before = sandbox.baseline.get(rel)
        after = hash_or_none(current[rel]) if rel in current else None
        if after == before:
            continue
        status: Status = "added" if before is None else "deleted" if after is None else "modified"
        out.append(_describe(sandbox, rel, status, after))
    unknown = wanted - {change.path for change in out}
    if unknown:
        raise CodingSandboxError("codingSandboxErr_unchangedPaths", paths=", ".join(sorted(unknown)))
    return out


def _describe(sandbox: Sandbox, rel: str, status: Status, after: str | None) -> FileChange:
    real = sandbox.source_path / rel
    conflict = hash_or_none(real) != sandbox.baseline.get(rel)
    copy = sandbox.work / rel
    size = copy.stat().st_size if after is not None else 0
    old = _text(real)
    new = _text(copy) if after is not None else ""
    binary = old is None or new is None
    diff = "" if binary else "".join(difflib.unified_diff(
        old.splitlines(keepends=True), new.splitlines(keepends=True),
        fromfile=f"a/{rel}" if status != "added" else "/dev/null",
        tofile=f"b/{rel}" if status != "deleted" else "/dev/null",
        n=CONTEXT_LINES,
    ))
    return FileChange(path=rel, status=status, diff=_ended(diff), binary=binary, conflict=conflict, after=after, size=size)


def _text(path: Path) -> str | None:
    """文本内容;不在是空串,二进制或太大是 None。"""
    try:
        if path.is_symlink() or not path.is_file():
            return ""
        if path.stat().st_size > MAX_TEXT_BYTES:
            return None
        data = path.read_bytes()
    except OSError:
        return ""
    if b"\0" in data[:8192]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _ended(diff: str) -> str:
    """最后一行没有换行符的文件,unified_diff 的最后一行也没有 —— 补上,拼起来的整份 diff 不会两行粘在一起。"""
    return diff if not diff or diff.endswith("\n") else diff + "\n\\ No newline at end of file\n"


def land(sandbox: Sandbox, expected: dict[str, str | None]) -> Landing:
    """把 `expected`(卡上那几个文件 → 开卡时副本里的哈希)写回真目录。逐个对哈希,说不通的不碰。

    调用方负责「真目录仍在信任目录里」(批准那一刻按批的人再判一次,见 confirmable/coding_sandbox)。
    """
    applied: list[str] = []
    conflicts: list[str] = []
    stale: list[str] = []
    landed: dict[str, str | None] = {}
    root = Path(os.path.realpath(sandbox.source_path))
    for rel, after in sorted(expected.items()):
        copy = sandbox.work / rel
        if hash_or_none(copy) != after:
            stale.append(rel)
            continue
        real = root / rel
        if hash_or_none(real) != sandbox.baseline.get(rel):
            conflicts.append(rel)
            continue
        _ensure_inside(root, real)
        if after is None:
            real.unlink(missing_ok=True)
        else:
            real.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(copy, real)
            os.chmod(real, stat.S_IMODE(copy.stat().st_mode))
        applied.append(rel)
        landed[rel] = after
    return Landing(applied=applied, conflicts=conflicts, changed_since_card=stale, landed=landed)


def _ensure_inside(root: Path, target: Path) -> None:
    """真目录里一个指向外面的符号链接目录(`lib -> /etc`)不能把写入带出去:按父目录的真实位置再判一次。"""
    parent = Path(os.path.realpath(target.parent)) if target.parent.exists() else _deepest_existing(target.parent)
    if not (parent == root or parent.is_relative_to(root)):
        raise CodingSandboxError("codingSandboxErr_escapes", path=str(target))


def _deepest_existing(path: Path) -> Path:
    while not path.exists():
        path = path.parent
    return Path(os.path.realpath(path))
