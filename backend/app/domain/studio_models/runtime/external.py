"""Start installed desktop model services only on explicit request.

Ollama's CLI is the server itself. Keep its handle to close only our own
process on shutdown. LM Studio's CLI asks the application's daemon to serve;
that daemon, like any server discovered running, belongs to the user.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from app.core.child_process import ProcessOutputLimitExceeded, run_bounded, spawn_to_file
from app.core.config import settings
from app.domain.plugins.child_env import base_env
from app.domain.studio_models.runtime.control import RuntimeFailure, terminate

_START_TIMEOUT = 15


def _candidates(vendor: str) -> Iterator[Path]:
    """Use installation directories only. Never resolve a command from the current workspace or PATH."""
    home = Path.home()
    if vendor == "lmstudio":
        yield home / ".lmstudio" / "bin" / ("lms.exe" if sys.platform == "win32" else "lms")
    elif vendor == "ollama":
        if sys.platform == "win32":
            if local := os.getenv("LOCALAPPDATA"):
                yield Path(local) / "Programs/Ollama/ollama.exe"
        else:
            if sys.platform == "darwin":
                for parent in (Path("/Applications"), home / "Applications"):
                    yield parent / "Ollama.app/Contents/Resources/ollama"
                yield Path("/opt/homebrew/bin/ollama")
            yield Path("/usr/local/bin/ollama")
            yield Path("/usr/bin/ollama")


def _executable(vendor: str) -> Path | None:
    return next((p for p in _candidates(vendor) if p.is_absolute() and p.is_file() and os.access(p, os.X_OK)), None)


class _Launcher:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.owned: subprocess.Popen | None = None

    def close(self) -> None:
        if self.owned is not None:
            terminate(self.owned)
            self.owned = None

    def launch(self, vendor: str, binary: Path) -> None:
        env = base_env()
        if vendor == "ollama":
            env["OLLAMA_HOST"] = "127.0.0.1:11434"
            self.owned = spawn_to_file([str(binary), "serve"], log=subprocess.DEVNULL, cwd=str(Path.home()), env=env)
        else:
            result = run_bounded(
                [str(binary), "server", "start", "--bind", "127.0.0.1", "--port", "1234"],
                cwd=str(Path.home()), env=env, timeout=12, max_output_bytes=64 * 1024, what="Start LM Studio",
            )
            if result.returncode:
                raise RuntimeFailure("LM Studio could not start. Open LM Studio once and check its server settings.")


_launchers = {"ollama": _Launcher(), "lmstudio": _Launcher()}


def available(vendor: str) -> bool:
    if not settings.local_desktop or vendor not in _launchers:
        return False
    process = _launchers[vendor].owned
    return (process is None or process.poll() is not None) and _executable(vendor) is not None


def start(vendor: str, probe: Callable[[], dict]) -> dict:
    if not settings.local_desktop or vendor not in _launchers:
        raise RuntimeFailure("This service cannot be started here.")
    launcher = _launchers[vendor]
    if not launcher.lock.acquire(blocking=False):
        raise RuntimeFailure("The service is already starting. Refresh the list shortly.")
    try:
        current = probe()
        if current["status"] == "ready":
            return current
        if not current["can_start"] or not (binary := _executable(vendor)):
            raise RuntimeFailure("The port or installation changed. Refresh the service list.")
        deadline = time.monotonic() + _START_TIMEOUT
        try:
            launcher.launch(vendor, binary)
            while time.monotonic() < deadline:
                if launcher.owned is not None and launcher.owned.poll() is not None:
                    raise RuntimeFailure("Ollama exited before it was ready. Check its installation and port.")
                current = probe()
                if current["status"] in {"ready", "auth"}:
                    return current
                time.sleep(0.25)
            raise RuntimeFailure("The service did not respond in time. Check its local server settings.")
        except (OSError, subprocess.TimeoutExpired, ProcessOutputLimitExceeded) as exc:
            raise RuntimeFailure("Could not launch the service. Check the installed application.") from exc
        finally:
            if current["status"] not in {"ready", "auth"}:
                launcher.close()
    finally:
        launcher.lock.release()


def shutdown() -> None:
    for launcher in _launchers.values():
        with launcher.lock:
            launcher.close()
