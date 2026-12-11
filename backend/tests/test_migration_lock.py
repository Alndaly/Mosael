"""迁移锁:同一份数据目录上的「读计划 → 拍快照 → 跑迁移」必须串行。

跨进程才有意义 —— flock 在同一进程的线程之间不互斥,所以用一个子进程真的拿着锁。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from app.core.file_lock import LockHeld, exclusive

_HOLD = """
import sys, time
from pathlib import Path
from app.core.file_lock import exclusive
with exclusive(Path(sys.argv[1])):
    print("locked", flush=True)
    time.sleep(1.5)
"""


def test_migration_lock_is_exclusive_across_processes(tmp_path: Path) -> None:
    lock = tmp_path / ".migration.lock"
    child = subprocess.Popen(
        [sys.executable, "-c", _HOLD, str(lock)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        cwd=Path(__file__).resolve().parents[1],
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "locked"
        with pytest.raises(LockHeld):
            with exclusive(lock, blocking=False):
                pass
    finally:
        child.wait(timeout=10)

    # 子进程退出后锁随 fd 释放,不需要人工清理。
    with exclusive(lock, blocking=False):
        pass
