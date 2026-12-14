"""副本:把信任目录里的一个项目拷进数据目录,记下拷的那一刻每个文件的哈希(ADR 0126 决定 5)。

**拷哪些**:项目里不被忽略的普通文件 —— 忽略规则是项目自己的 `.gitignore`(每一层的都认)加几条缺省
(`.git/`、`node_modules/`、虚拟环境、各种缓存)。符号链接不拷:它在容器里指向一个没挂进去的位置,
在本机又会把文件工具带出副本。比对改动(`changes`)用的是同一套规则,所以副本里 `npm install` 装出来的
几万个文件不会出现在 diff 里。

**为什么不用 `git worktree`**(ADR 原文这么写过):worktree 只有**提交过的**内容,用户手上没提交的改动不在里面,
落回时会被当成「副本把它改回去了」;它的 `.git` 是一个指向真仓库的文件,挂进容器就断了;建它还要往用户的
真仓库里写一份 worktree 登记。按文件拷没有这三件事。

**存在哪**:`data_dir/agent-sandboxes/<会话>/<副本 id>/`,里面是 `work/`(副本本身)和 `sandbox.json`
(从哪拷的、镜像、联没联网、每个文件拷时的哈希)。**跟着会话走**:删会话即删目录(和落盘的工具结果同一个做法);
只认这段对话自己的 —— 会话来自凭据,不来自参数。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import uuid
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path

import pathspec

from app.core.config import settings
from app.core.file_lock import exclusive
from app.domain.coding_sandbox.errors import CodingSandboxError, SandboxMissing

ROOT = "agent-sandboxes"
WORK = "work"
META = "sandbox.json"
#: 一个副本最多拷这么多(ADR 原文:上限 2 GB)。依赖目录本来就跳过,真到这个量的是素材仓库,不该进沙箱。
MAX_COPY_BYTES = 2 * 1024 * 1024 * 1024
MAX_COPY_FILES = 100_000
#: 项目没写也照样跳过的:版本库本身、依赖、虚拟环境、缓存。容器里装出来的东西都落在这些地方。
DEFAULT_IGNORES = (
    ".git/", "node_modules/", ".venv/", "venv/", "__pycache__/", "*.pyc",
    ".pytest_cache/", ".mypy_cache/", ".ruff_cache/", ".DS_Store",
)


@dataclass(frozen=True)
class Sandbox:
    """一个打开着的副本。`baseline` 是「真目录里这个文件此刻应当是什么」:拷的那一刻的哈希,落回之后换成落回的那一份。"""

    id: str
    session_id: str
    #: 从哪拷的(真实路径,开的时候已过信任目录判断)。
    source: str
    image: str
    created_at: str
    #: 人批过联网(一张 `external` 卡)。批过之前容器一律 `--network none`。
    network: bool = False
    #: 相对路径(`/` 分隔)→ sha256。
    baseline: dict[str, str] = field(default_factory=dict)

    @property
    def work(self) -> Path:
        return _sandbox_dir(self.session_id, self.id) / WORK

    @property
    def source_path(self) -> Path:
        return Path(self.source)


@dataclass(frozen=True)
class Opened:
    sandbox: Sandbox
    files: int
    bytes: int
    #: 没拷的符号链接(相对路径)。
    skipped_links: list[str]
    #: 这段对话里已经开过同一个目录的副本:直接交回那一个,不再拷第二份。
    reused: bool


def _sessions_root() -> Path:
    return Path(settings.data_dir) / ROOT


def _safe(value: str) -> str:
    if not value or not value.replace("-", "").replace("_", "").isalnum() or len(value) > 96:
        raise SandboxMissing("codingSandboxErr_missing", sandbox_id=value)
    return value


def session_dir(session_id: str) -> Path:
    return _sessions_root() / _safe(session_id)


def _sandbox_dir(session_id: str, sandbox_id: str) -> Path:
    return session_dir(session_id) / _safe(sandbox_id)


def _lock(session_id: str, sandbox_id: str):
    return exclusive(_sandbox_dir(session_id, sandbox_id) / ".lock")


# ---------- 拷哪些文件 ----------


class _Ignores:
    """一棵目录树上的忽略规则:缺省几条,加上每一层 `.gitignore`(规则相对它所在的那一层)。"""

    def __init__(self) -> None:
        self._specs: list[tuple[str, pathspec.GitIgnoreSpec]] = [("", pathspec.GitIgnoreSpec.from_lines(DEFAULT_IGNORES))]

    def enter(self, root: Path, rel_dir: str) -> None:
        gitignore = root / rel_dir / ".gitignore" if rel_dir else root / ".gitignore"
        if gitignore.is_file() and not gitignore.is_symlink():
            lines = gitignore.read_text(encoding="utf-8", errors="replace").splitlines()
            self._specs.append((rel_dir, pathspec.GitIgnoreSpec.from_lines(lines)))

    def ignored(self, rel: str, *, directory: bool) -> bool:
        for base, spec in self._specs:
            if base and not rel.startswith(base + "/"):
                continue
            inner = rel[len(base) + 1:] if base else rel
            if spec.match_file(inner + "/" if directory else inner):
                return True
        return False


def project_files(root: Path) -> Iterator[tuple[str, Path]]:
    """`root` 下不被忽略的普通文件:(相对路径, 绝对路径)。符号链接不交出来(见 `links`)。"""
    for rel, path, kind in _walk(root):
        if kind == "file":
            yield rel, path


def _walk(root: Path) -> Iterator[tuple[str, Path, str]]:
    ignores = _Ignores()
    stack = [""]
    while stack:
        rel_dir = stack.pop()
        ignores.enter(root, rel_dir)
        try:
            entries = sorted(os.scandir(root / rel_dir if rel_dir else root), key=lambda entry: entry.name)
        except OSError:
            continue
        for entry in entries:
            rel = f"{rel_dir}/{entry.name}" if rel_dir else entry.name
            if entry.is_symlink():
                if not ignores.ignored(rel, directory=False):
                    yield rel, Path(entry.path), "link"
                continue
            if entry.is_dir():
                if not ignores.ignored(rel, directory=True):
                    stack.append(rel)
            elif entry.is_file() and not ignores.ignored(rel, directory=False):
                yield rel, Path(entry.path), "file"


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def hash_or_none(path: Path) -> str | None:
    """这个位置现在是什么:普通文件给哈希,不在(或不是普通文件)给 None。"""
    try:
        if path.is_symlink() or not path.is_file():
            return None
        return file_hash(path)
    except OSError:
        return None


# ---------- 开、找、存、关 ----------


def open_copy(session_id: str, source: Path, *, image: str) -> Opened:
    """把 `source`(已过信任目录判断的目录)拷成这段对话的一个副本。同一个目录开第二次交回已有的那一个。"""
    source = Path(os.path.realpath(source))
    for existing in for_session(session_id):
        if existing.source == str(source):
            return Opened(existing, files=len(existing.baseline), bytes=_size(existing.work), skipped_links=[], reused=True)

    files: list[tuple[str, Path, int]] = []
    links: list[str] = []
    total = 0
    for rel, path, kind in _walk(source):
        if kind == "link":
            links.append(rel)
            continue
        size = path.stat().st_size
        total += size
        files.append((rel, path, size))
        if total > MAX_COPY_BYTES or len(files) > MAX_COPY_FILES:
            raise CodingSandboxError("codingSandboxErr_tooLarge", gib=MAX_COPY_BYTES // 1024 ** 3, files=MAX_COPY_FILES)

    sandbox = Sandbox(
        id=uuid.uuid4().hex[:12], session_id=session_id, source=str(source), image=image,
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )
    work = sandbox.work
    work.mkdir(parents=True)
    baseline: dict[str, str] = {}
    try:
        for rel, path, _ in files:
            target = work / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            baseline[rel] = _copy_hashing(path, target)
    except OSError:
        shutil.rmtree(work.parent, ignore_errors=True)
        raise
    sandbox = replace(sandbox, baseline=baseline)
    _write(sandbox)
    return Opened(sandbox, files=len(files), bytes=total, skipped_links=links, reused=False)


def _copy_hashing(source: Path, target: Path) -> str:
    """拷一个文件,同时算**拷进来的那份**的哈希(读一遍,不是拷完再读一遍)。权限位跟着拷(可执行的脚本还能执行)。"""
    digest = hashlib.sha256()
    with source.open("rb") as reader, target.open("wb") as writer:
        while chunk := reader.read(1024 * 1024):
            digest.update(chunk)
            writer.write(chunk)
    os.chmod(target, stat.S_IMODE(source.stat().st_mode) | stat.S_IWUSR)
    return digest.hexdigest()


def _size(root: Path) -> int:
    return sum(path.stat().st_size for _, path in project_files(root))


def find(session_id: str, sandbox_id: str) -> Sandbox:
    """这段对话里的这个副本;没有就 `SandboxMissing`(别的对话的副本在这里也是「没有」)。"""
    meta = _sandbox_dir(session_id, sandbox_id) / META
    try:
        data = json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SandboxMissing("codingSandboxErr_missing", sandbox_id=sandbox_id) from exc
    return Sandbox(**{**data, "session_id": session_id})


def locate(sandbox_id: str) -> Sandbox:
    """按 id 找副本,不论哪段对话(id 全局唯一)。给确认卡用:开卡的校验拿不到会话,得由它自己核对这段对话是谁的。"""
    for meta in _sessions_root().glob(f"*/{_safe(sandbox_id)}/{META}"):
        return find(meta.parent.parent.name, sandbox_id)
    raise SandboxMissing("codingSandboxErr_missing", sandbox_id=sandbox_id)


def for_session(session_id: str) -> list[Sandbox]:
    root = session_dir(session_id)
    if not root.is_dir():
        return []
    out = []
    for child in sorted(root.iterdir()):
        try:
            out.append(find(session_id, child.name))
        except SandboxMissing:
            continue
    return out


def work_roots(session_id: str) -> list[Path]:
    """这段对话开着的副本(文件工具对它们免卡)。不在对话里(空会话)就没有。"""
    if not session_id:
        return []
    try:
        return [Path(os.path.realpath(one.work)) for one in for_session(session_id)]
    except SandboxMissing:
        return []


def _write(sandbox: Sandbox) -> None:
    data = asdict(sandbox)
    data.pop("session_id")
    path = _sandbox_dir(sandbox.session_id, sandbox.id) / META
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def allow_network(session_id: str, sandbox_id: str) -> Sandbox:
    with _lock(session_id, sandbox_id):
        sandbox = replace(find(session_id, sandbox_id), network=True)
        _write(sandbox)
    return sandbox


def settle(session_id: str, sandbox_id: str, landed: dict[str, str | None]) -> Sandbox:
    """落回之后:真目录里这些文件现在就是副本里那一份了(None = 删了),基线跟着换,下一次 diff 不再列它们。"""
    with _lock(session_id, sandbox_id):
        sandbox = find(session_id, sandbox_id)
        baseline = dict(sandbox.baseline)
        for rel, digest in landed.items():
            if digest is None:
                baseline.pop(rel, None)
            else:
                baseline[rel] = digest
        sandbox = replace(sandbox, baseline=baseline)
        _write(sandbox)
    return sandbox


def close(session_id: str, sandbox_id: str) -> None:
    directory = _sandbox_dir(session_id, sandbox_id)
    if not (directory / META).is_file():
        raise SandboxMissing("codingSandboxErr_missing", sandbox_id=sandbox_id)
    shutil.rmtree(directory)


def clear_session_files(session_id: str) -> None:
    """删会话时清掉它的全部副本(在提交之后调,见 domain/agent/use_cases.delete_session)。"""
    shutil.rmtree(session_dir(session_id), ignore_errors=True)
