"""In-process work shared by model downloads and local creative engines.

Transfer pieces and immutable plans live on disk. A worker is never resumed
blindly after a restart. The next explicit install can reuse those pieces.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from app.core import abort

logger = logging.getLogger(__name__)
Progress = Callable[[str, int, int], None]
Cancelled = Callable[[], bool]
Work = Callable[[Progress, Cancelled], dict | None]
ACTIVE = {"queued", "running"}


class TaskError(RuntimeError):
    """An expected, user-facing installation error. No raw network exceptions."""


@dataclass
class _Run:
    key: str
    name: str
    state: str = "queued"
    stage: str = ""
    done: int = 0
    total: int = 0
    error: str = ""
    result: dict | None = None
    scope: abort.AbortScope = field(default_factory=abort.AbortScope)
    thread: threading.Thread | None = None

    def snapshot(self) -> dict:
        return {
            "key": self.key, "name": self.name, "state": self.state, "stage": self.stage,
            "done": self.done, "total": self.total, "error": self.error,
            "result": self.result, "cancelling": self.scope.aborted and self.state in ACTIVE,
        }

    def progress(self, stage: str, done: int, total: int) -> None:
        with _lock:
            self.stage, self.done, self.total = stage, max(0, done), max(0, total)


_lock = threading.RLock()
_runs: dict[tuple[str, str], _Run] = {}


def get(owner_id: str, key: str) -> dict | None:
    with _lock:
        item = _runs.get((owner_id, key))
        return item.snapshot() if item else None


def recent(owner_id: str) -> list[dict]:
    with _lock:
        return [run.snapshot() for (owner, _), run in reversed(_runs.items()) if owner == owner_id]


def _run(run: _Run, work: Work) -> None:
    with _lock:
        run.state = "running"
    try:
        with abort.scope(run.scope):
            result = work(run.progress, lambda: run.scope.aborted)
    except Exception as exc:  # noqa: BLE001 — threaded boundary, never expose credentials or URLs.
        with _lock:
            if run.scope.aborted:
                run.state = "cancelled"
            else:
                run.state = "failed"
                run.error = str(exc)[:500] if isinstance(exc, TaskError) else type(exc).__name__
                logger.warning("Studio installation failed: %s", type(exc).__name__)
    else:
        with _lock:
            # A cancellation racing a successful commit must not hide a usable model.
            run.result = result
            run.state = "cancelled" if result is None and run.scope.aborted else "complete"


def submit(owner_id: str, key: str, name: str, work: Work) -> dict:
    with _lock:
        ident = (owner_id, key)
        if (old := _runs.get(ident)) and old.state in ACTIVE:
            raise TaskError("An installation is already running.")
        active = [run for (owner, _), run in _runs.items() if owner == owner_id and run.state in ACTIVE]
        if len(active) >= 3:
            raise TaskError("Wait for one of the current installations to finish.")
        _runs.pop(ident, None)
        completed = [pair for pair, run in _runs.items() if pair[0] == owner_id and run.state not in ACTIVE]
        for expired in completed[:-19]:
            _runs.pop(expired)
        run = _runs[ident] = _Run(key, name)
        run.thread = threading.Thread(target=_run, args=(run, work), daemon=True, name="studio-install-" + key[:14])
        run.thread.start()
        return run.snapshot()


def cancel(owner_id: str, key: str) -> dict:
    with _lock:
        item = _runs.get((owner_id, key))
        if item is None or item.state not in ACTIVE:
            raise TaskError("No active installation.")
    item.scope.kill()
    with _lock:
        return item.snapshot()


def shutdown() -> None:
    with _lock:
        active = [run for run in _runs.values() if run.state in ACTIVE]
    for run in active:
        run.scope.kill()
    for run in active:
        if run.thread:
            run.thread.join(timeout=3)
