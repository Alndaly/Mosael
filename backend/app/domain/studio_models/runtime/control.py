"""Common cancellation and process ownership for managed inference."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass

from app.core.child_process import kill_tree, terminate_group
from app.domain.plugins.child_env import base_env

Progress = Callable[[str, int, int], None]
Cancelled = Callable[[], bool]


class RuntimeFailure(RuntimeError):
    """A short diagnostic that can safely be shown by the model manager."""


@dataclass(frozen=True)
class Operation:
    progress: Progress | None
    cancelled: Cancelled | None

    def check(self) -> None:
        if self.cancelled and self.cancelled():
            raise RuntimeFailure("Cancelled")

    def report(self, stage: str, done: int = 0, total: int = 0) -> None:
        self.check()
        if self.progress:
            self.progress(stage, done, total)


def child_env(*, install: bool = False) -> dict[str, str]:
    # Do not give arbitrary model files access to a user's HF or cloud credentials.
    env = base_env()
    env["PYTHONUTF8"] = "1"
    if install:
        for key in ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"):
            if os.environ.get(key):
                env[key] = os.environ[key]
    else:
        env.update(
            HF_HUB_OFFLINE="1",
            HF_HUB_DISABLE_TELEMETRY="1",
            HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
            TRANSFORMERS_OFFLINE="1",
        )
    return env


def terminate(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    terminate_group(process.pid)
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        kill_tree(process)
        process.wait(timeout=5)
