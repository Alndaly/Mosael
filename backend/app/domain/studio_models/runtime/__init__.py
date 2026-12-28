"""AI Studio's managed local chat engines.

Each engine has one serialized transition at a time. A status lookup does not wait
for downloads or model loading. The returned API key is transient and must only be
used on the server by the provider credential resolver.
"""

from __future__ import annotations

import shutil
import threading
from contextlib import contextmanager
from pathlib import Path

from app.domain.studio_models.runtime import external, packages, server
from app.domain.studio_models.runtime.control import Cancelled, Operation, Progress, RuntimeFailure


class _Slot:
    def __init__(self) -> None:
        self.transition = threading.Lock()
        self.interrupt = threading.Event()
        self.current: server.Server | None = None

    @contextmanager
    def operation(self, progress: Progress | None, cancelled: Cancelled | None):
        if not self.transition.acquire(blocking=False):
            raise RuntimeFailure("Another runtime operation is in progress.")
        try:
            self.interrupt.clear()
            op = Operation(progress, lambda: self.interrupt.is_set() or bool(cancelled and cancelled()))
            op.check()
            yield op
        except OSError as exc:
            raise RuntimeFailure("Could not access or launch the local runtime.") from exc
        finally:
            self.transition.release()

    def close(self, model_id: str = "") -> bool:
        current = self.current
        if current is None or (model_id and current.model_id != model_id):
            return False
        self.current = None
        current.close()
        return True


_slots = {packages.LLAMA: _Slot(), packages.MLX: _Slot()}


def _slot(engine: str) -> _Slot:
    if engine not in _slots:
        raise RuntimeFailure("Unsupported runtime.")
    return _slots[engine]


def status(engine: str) -> dict:
    """Internal inspection. Never expose this mapping directly through a route."""
    current = _slot(engine).current
    running = bool(current and current.alive())
    reason = packages.unsupported_reason(engine)
    return {
        "engine": engine,
        "version": packages.version(engine),
        "supported": not reason,
        "installed": packages.installed(engine),
        "running": running,
        "reason": reason,
        "model_id": current.model_id if running else "",
        "context_window": current.context_window if running else 0,
        "base_url": current.base_url if running else "",
        "api_key": current.api_key if running else "",
    }


def _prepare(engine: str, op: Operation, allow_install: bool) -> None:
    if reason := packages.unsupported_reason(engine):
        raise RuntimeFailure(reason)
    if not packages.installed(engine):
        if not allow_install:
            raise RuntimeFailure("This runtime is not installed. Install it from AI Studio first.")
        packages.provision(engine, op)


def install(engine: str, *, progress: Progress | None = None, cancelled: Cancelled | None = None) -> dict:
    with _slot(engine).operation(progress, cancelled) as op:
        _prepare(engine, op, True)
        return status(engine)


def start(
    engine: str,
    model_path: str | Path,
    *,
    model_id: str,
    progress: Progress | None = None,
    cancelled: Cancelled | None = None,
    install_if_missing: bool = True,
) -> dict:
    """Validate and provision before switching. Reuse only the same live process and model."""
    slot = _slot(engine)
    with slot.operation(progress, cancelled) as op:
        model = server.validate_model(engine, model_path, model_id)
        _prepare(engine, op, install_if_missing)
        current = slot.current
        if current and current.model_id == model_id and current.path == model and current.alive():
            return status(engine)
        op.check()
        slot.close()
        slot.current = server.launch(engine, model, model_id, op)
        return status(engine)


def stop(engine: str, *, model_id: str = "") -> bool:
    slot = _slot(engine)
    with slot.operation(None, None):
        return slot.close(model_id)


def shutdown() -> None:
    """Ask setup operations to terminate as well as stopping resident processes."""
    for slot in _slots.values():
        slot.interrupt.set()
    external.shutdown()
    for slot in _slots.values():
        with slot.transition:
            slot.close()


def uninstall(engine: str) -> bool:
    """Only remove this engine's own installation. Referenced models belong to the library."""
    slot = _slot(engine)
    with slot.operation(None, None):
        slot.close()
        target = packages.folder(engine)
        if not target.exists():
            return False
        shutil.rmtree(target)
        return True
