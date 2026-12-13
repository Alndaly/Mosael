"""在一个**已放行**的本机目录里按内容搜(ADR 0125 决定 6 的 `host_grep`)。

两种引擎，同一个结果形状:

- **ripgrep**(这台机器上有 `rg` 就用它):快，认 `.gitignore`。经 `run_logged` 起子进程、参数逐个传、不经 shell;
- **纯 Python**(没有 `rg` 时):逐个文件读、用 `re` 匹配。不认 `.gitignore`,但跳过隐藏目录与 `node_modules` ——
  那是 `.gitignore` 里最常见、也最大的一项，不跳的话一次搜索就会被它占满。

两边共同的边界:不跟符号链接(结果永远落在给定目录里)、跳过隐藏文件、跳过二进制、单文件超过 8 MiB 不读、
每行截到 `LINE_CHARS` 个字、最多 `MAX_RESULTS` 条。模式是正则;两种引擎都支持的是常用子集(字面量、字符类、
`\\b`、`\\d`、`.*`、分组与 `|`),回溯引用和环视只有 Python 那条认 —— 说明里这么告诉模型。

信任目录的判断不在这里:调用方先过 `host_files.ensure_trusted_path`,把真实路径交进来。
"""

from __future__ import annotations

import base64
import fnmatch
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from app.core.child_process import run_logged
from app.core.i18n import LocalizedError
from app.core.text import blame_line

MAX_RESULTS = 500
MAX_CONTEXT = 5
LINE_CHARS = 500
FILE_BYTES_CAP = 8 * 1024 * 1024
TIMEOUT_SECONDS = 30.0
#: 纯 Python 那条跳过的目录名(隐藏目录另按「以点开头」跳)。
SKIPPED_DIRS = frozenset({"node_modules"})

Engine = Literal["rg", "python"]


class HostGrepError(LocalizedError, ValueError):
    """模式写不通、参数越界、搜索超时。带文案 key(`hostGrepErr_*`)。"""


@dataclass
class Match:
    path: str
    line: int
    text: str
    before: list[str] = field(default_factory=list)
    after: list[str] = field(default_factory=list)

    def as_dict(self, root: Path) -> dict[str, Any]:
        return {
            "path": self.path,
            "relative_path": os.path.relpath(self.path, root),
            "line": self.line,
            "text": self.text,
            "before": self.before,
            "after": self.after,
        }


def search(
    root: Path, pattern: str, *, glob: str = "", context: int = 0, max_results: int = 100, engine: Engine | None = None,
) -> dict[str, Any]:
    """在 `root`(目录或单个文件，已是真实路径)里搜 `pattern`。`engine` 只给测试点名用;缺省有 `rg` 就用它。"""
    if not pattern:
        raise HostGrepError("hostGrepErr_emptyPattern")
    try:
        compiled = re.compile(pattern)
    except re.error as exc:
        raise HostGrepError("hostGrepErr_badPattern", detail=str(exc)) from exc
    if not 0 <= context <= MAX_CONTEXT:
        raise HostGrepError("hostGrepErr_contextRange", max=MAX_CONTEXT)
    limit = max(1, min(max_results, MAX_RESULTS))
    chosen: Engine = engine or ("rg" if shutil.which("rg") else "python")
    if chosen == "rg":
        matches, truncated = _search_rg(root, pattern, glob=glob, context=context, limit=limit)
    else:
        matches, truncated = _search_python(root, compiled, glob=glob, context=context, limit=limit)
    base = root if root.is_dir() else root.parent
    return {
        "path": str(root),
        "engine": chosen,
        "matches": [one.as_dict(base) for one in matches],
        "truncated": truncated,
    }


# ---------------------------------------------------------------- ripgrep


def _search_rg(root: Path, pattern: str, *, glob: str, context: int, limit: int) -> tuple[list[Match], bool]:
    """在 `root` 里(目录就进去搜 `.`,文件就进它的上一级搜它的名字)跑 rg。

    相对着搜是为了让带 `/` 的 glob 按相对路径比(给绝对路径时 rg 拿绝对路径去比,`src/**/*.ts` 永远不中)。
    `--glob` 会盖过 rg 自己的隐藏文件规则,所以用户的 glob 后面再补两条排除:和纯 Python 那条跳过的是同一批。
    """
    base, target = (root, ".") if root.is_dir() else (root.parent, root.name)
    args = [
        shutil.which("rg") or "rg", "--json", "--no-config", "--no-follow", "--max-filesize", f"{FILE_BYTES_CAP}",
        "--sort", "path", "--context", str(context), "--regexp", pattern,
    ]
    if glob:
        args += ["--glob", glob]
    args += ["--glob", "!.*", *(arg for name in sorted(SKIPPED_DIRS) for arg in ("--glob", f"!{name}")), "--", target]
    try:
        completed = run_logged(
            args, what="按内容搜索本机文件", cwd=str(base), capture_output=True, text=True, timeout=TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise HostGrepError("hostGrepErr_timeout", seconds=f"{TIMEOUT_SECONDS:g}") from exc
    # 退出码 1 = 一条都没找到(不是错);2 = 模式或参数说不通,stderr 里是 rg 自己的那句话。
    if completed.returncode not in (0, 1):
        raise HostGrepError("hostGrepErr_badPattern", detail=blame_line(completed.stderr or ""))
    return _parse_rg(completed.stdout, base, limit, context)


def _parse_rg(stream: str, base: Path, limit: int, context: int) -> tuple[list[Match], bool]:
    """rg 的 JSON 行 → Match。

    rg 把两条匹配之间的上下文行只发一次,分不清它算前一条的 `after` 还是后一条的 `before`。所以先把每个文件发来的
    行(匹配行和上下文行)按行号收齐,最后按行号给每条匹配切出前后各 `context` 行 —— 和纯 Python 那条一样,
    两条挨着的匹配会互相出现在对方的上下文里。
    """
    matches: list[Match] = []
    seen: dict[str, dict[int, str]] = {}
    truncated = False
    for raw in stream.splitlines():
        event = json.loads(raw)
        kind = event.get("type")
        if kind not in ("match", "context"):
            continue
        data = event["data"]
        path = os.path.normpath(os.path.join(base, _rg_text(data["path"])))
        number = int(data["line_number"])
        text = _clip(_rg_text(data["lines"]).rstrip("\r\n"))
        seen.setdefault(path, {})[number] = text
        if kind == "context":
            continue
        if len(matches) >= limit:
            truncated = True
            break
        matches.append(Match(path=path, line=number, text=text))
    for one in matches:
        lines = seen[one.path]
        one.before = [lines[at] for at in range(one.line - context, one.line) if at in lines]
        one.after = [lines[at] for at in range(one.line + 1, one.line + 1 + context) if at in lines]
    return matches, truncated


def _rg_text(value: dict[str, Any]) -> str:
    """rg 把不是 UTF-8 的字节放在 `bytes`(base64)里;文件名和行都可能这样。"""
    if "text" in value:
        return str(value["text"])
    return base64.b64decode(value.get("bytes") or "").decode("utf-8", errors="replace")


# ---------------------------------------------------------------- 纯 Python


def _search_python(root: Path, pattern: re.Pattern[str], *, glob: str, context: int, limit: int) -> tuple[list[Match], bool]:
    matches: list[Match] = []
    for path in _files(root, glob):
        lines = _text_lines(path)
        if lines is None:
            continue
        for index, line in enumerate(lines):
            if not pattern.search(line):
                continue
            if len(matches) >= limit:
                return matches, True
            matches.append(Match(
                path=str(path),
                line=index + 1,
                text=_clip(line),
                before=[_clip(one) for one in lines[max(0, index - context):index]],
                after=[_clip(one) for one in lines[index + 1:index + 1 + context]],
            ))
    return matches, False


def _files(root: Path, glob: str) -> list[Path]:
    """按完整路径排好序(和 rg 的 `--sort path` 同一个顺序):截断时两种引擎留下的是同一批。"""
    if root.is_file():
        return [root] if _glob_ok(root.name, glob) else []
    found: list[Path] = []
    for current, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [name for name in dirs if not name.startswith(".") and name not in SKIPPED_DIRS]
        for name in files:
            path = Path(current) / name
            if name.startswith(".") or path.is_symlink() or not _glob_ok(path.relative_to(root).as_posix(), glob):
                continue
            found.append(path)
    return sorted(found, key=str)


def _glob_ok(relative: str, glob: str) -> bool:
    """和 rg 的 `--glob` 同一种读法:不带 `/` 的模式比文件名(哪一层都算),带 `/` 的比相对路径。"""
    if not glob:
        return True
    if "/" in glob:
        return fnmatch.fnmatch(relative, glob.removeprefix("/"))
    return fnmatch.fnmatch(relative.rsplit("/", 1)[-1], glob)


def _text_lines(path: Path) -> list[str] | None:
    """读成行;太大、读不了、是二进制(前 4 KiB 里有 NUL,和 host_read_file 同一条判据)都回 None。"""
    try:
        if path.stat().st_size > FILE_BYTES_CAP:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:4096]:
        return None
    return data.decode("utf-8", errors="replace").splitlines()


def _clip(line: str) -> str:
    return line if len(line) <= LINE_CHARS else line[:LINE_CHARS] + "…"
