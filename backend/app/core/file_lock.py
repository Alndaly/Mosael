"""跨进程独占文件锁。

同一个数据目录上的迁移必须串行:两个后端同时「读计划 → 拍快照 → 跑迁移 → 写版本号」，
后一个会把前一个做了一半的 schema 当成起点。锁只覆盖这一段，不跟随后端整个生命周期 ——
开发时对着同一个数据目录手动再起一个后端是允许的（Electron 那份说明里写着这个用法），
两个进程一起跑迁移不是。

POSIX 用 `flock`，Windows 用 `msvcrt.locking`。锁随 fd 关闭释放，进程被强杀也不会留下
需要人工清理的死锁文件。
"""

from __future__ import annotations

import contextlib
from collections.abc import Generator
from pathlib import Path
from typing import BinaryIO

try:  # POSIX
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]

try:  # Windows
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]


class LockHeld(RuntimeError):
    """另一个进程正拿着这把锁。只在非阻塞模式下抛。"""


@contextlib.contextmanager
def exclusive(path: Path, *, blocking: bool = True) -> Generator[None]:
    """独占 `path` 这把锁。`blocking=False` 时被占用就抛 `LockHeld`。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+b")
    try:
        _lock(handle, blocking=blocking)
        try:
            yield
        finally:
            _unlock(handle)
    finally:
        handle.close()


def _lock(handle: BinaryIO, *, blocking: bool) -> None:
    if fcntl is not None:
        flags = fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB
        try:
            fcntl.flock(handle.fileno(), flags)
        except BlockingIOError as exc:
            raise LockHeld(str(handle.name)) from exc
        return
    if msvcrt is None:  # pragma: no cover - 只剩不认识的平台
        raise RuntimeError("no file locking available on this platform")
    # `msvcrt.locking` 锁的是文件当前位置起的一段字节；空文件先写一个字节再锁。
    handle.seek(0)
    if not handle.read(1):
        handle.write(b"\0")
        handle.flush()
    handle.seek(0)
    mode = msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK
    try:
        msvcrt.locking(handle.fileno(), mode, 1)
    except OSError as exc:
        raise LockHeld(str(handle.name)) from exc


def _unlock(handle: BinaryIO) -> None:
    if fcntl is not None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        return
    if msvcrt is not None:  # pragma: no cover - Windows
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
