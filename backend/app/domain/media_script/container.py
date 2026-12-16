"""Docker runtime for isolated media scripts (ADR 0127).

The container sees only:
- /input (read-only): script.py, inputs.json, and staged media files
- /out (writable): declared outputs
Root is read-only, network is disabled, secrets/proxy env are not forwarded.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.core.child_process import popen_text, run_logged
from app.core.i18n import tr
from app.core.text import blame_line
from app.domain.media_script.errors import MediaScriptError

MAX_TIMEOUT_SECONDS = 300.0
MEMORY = "2g"
CPUS = "2"
PIDS = "256"
TMPFS = "/tmp:size=512m,mode=1777,exec,nosuid,nodev"
HEAD_CHARS = 4_000
TAIL_CHARS = 16_000
PULL_TIMEOUT_SECONDS = 150
BUILD_TIMEOUT_SECONDS = 600
NEGATIVE_CACHE_SECONDS = 60
#: Default image used when `MOSAEL_MEDIA_SCRIPT_IMAGE` is unset. It is built locally on first run
#: from the bundled Dockerfile so the tool works out of the box without a manual registry setup.
BUNDLED_IMAGE = "mosael-media-script:py3.14-ffmpeg"
_BUNDLED_DOCKERFILE = """FROM python:3.14-slim
RUN apt-get update \\
 && apt-get install -y --no-install-recommends ffmpeg \\
 && rm -rf /var/lib/apt/lists/*
"""


@dataclass(frozen=True)
class RunResult:
    exit_code: int | None
    output: str
    truncated: bool
    timed_out: bool
    seconds: float


class ContainerRuntime(Protocol):
    name: str

    def available(self) -> bool: ...

    def ensure_image(self, image: str) -> None: ...

    def run(
        self,
        *,
        input_dir: Path,
        output_dir: Path,
        log: Path,
        image: str,
        command: str,
        timeout: float,
    ) -> RunResult: ...


_DOCKER_ENV_KEYS = (
    "HOME", "PATH", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_CERT_PATH",
    "DOCKER_TLS_VERIFY", "DOCKER_API_VERSION", "XDG_RUNTIME_DIR", "SystemRoot",
)
_PROXY_KEYS = ("HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "ALL_PROXY", "NO_PROXY")


def _docker_env() -> dict[str, str]:
    return {"LANG": "C.UTF-8", **{key: os.environ[key] for key in _DOCKER_ENV_KEYS if key in os.environ}}


class DockerRuntime:
    name = "docker"

    def __init__(self) -> None:
        self.executable: str | None = None

    def available(self) -> bool:
        self.executable = shutil.which("docker")
        if not self.executable:
            return False
        try:
            probe = run_logged(
                [self.executable, "info", "--format", "{{.OSType}}"], timeout=20,
                env=_docker_env(), what="媒体脚本沙箱探测", capture_output=True, text=True,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return probe.returncode == 0 and probe.stdout.strip() == "linux"

    def _docker(self) -> str:
        docker = self.executable or shutil.which("docker")
        if not docker:
            raise MediaScriptError("mediaScriptErr_runtimeUnavailable")
        return docker

    def ensure_image(self, image: str) -> None:
        docker = self._docker()
        inspected = run_logged(
            [docker, "image", "inspect", "--format", "{{.Id}}", image], timeout=20,
            env=_docker_env(), what="媒体脚本镜像", capture_output=True, text=True,
        )
        if inspected.returncode == 0:
            return
        if image == BUNDLED_IMAGE:
            self._build_bundled(docker)
            return
        try:
            pulled = run_logged(
                [docker, "pull", "--quiet", image], timeout=PULL_TIMEOUT_SECONDS,
                env=_docker_env(), what="媒体脚本拉镜像", capture_output=True, text=True,
            )
        except subprocess.TimeoutExpired as exc:
            raise MediaScriptError("mediaScriptErr_imageFailed", image=image, detail=tr("mediaScriptErr_pullTimeout")) from exc
        if pulled.returncode != 0:
            raise MediaScriptError(
                "mediaScriptErr_imageFailed", image=image,
                detail=blame_line(pulled.stderr or pulled.stdout or "") or tr("mediaScriptErr_pullFailed"),
            )

    def _build_bundled(self, docker: str) -> None:
        import tempfile

        with tempfile.TemporaryDirectory(prefix="mosael-media-script-image-") as context:
            (Path(context) / "Dockerfile").write_text(_BUNDLED_DOCKERFILE, encoding="utf-8")
            try:
                built = run_logged(
                    [docker, "build", "--tag", BUNDLED_IMAGE, context], timeout=BUILD_TIMEOUT_SECONDS,
                    env=_docker_env(), what="媒体脚本构建内置镜像", capture_output=True, text=True,
                )
            except subprocess.TimeoutExpired as exc:
                raise MediaScriptError("mediaScriptErr_imageFailed", image=BUNDLED_IMAGE, detail=tr("mediaScriptErr_buildTimeout")) from exc
        if built.returncode != 0:
            raise MediaScriptError(
                "mediaScriptErr_imageFailed", image=BUNDLED_IMAGE,
                detail=blame_line(built.stderr or built.stdout or "") or tr("mediaScriptErr_buildFailed"),
            )

    def run(
        self,
        *,
        input_dir: Path,
        output_dir: Path,
        log: Path,
        image: str,
        command: str,
        timeout: float,
    ) -> RunResult:
        docker = self._docker()
        name = "mosael-media-script-" + uuid.uuid4().hex
        argv = [
            docker, "create", "--name", name, "--pull=never",
            "--network", "none", "--read-only", "--tmpfs", TMPFS,
            "--mount", f"type=bind,source={input_dir},target=/input,readonly",
            "--mount", f"type=bind,source={output_dir},target=/out",
            "--workdir", "/out",
            *_same_user(),
            "--memory", MEMORY, "--memory-swap", MEMORY, "--cpus", CPUS, "--pids-limit", PIDS,
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--log-driver", "none",
            "--env", "HOME=/tmp", "--env", "PYTHONDONTWRITEBYTECODE=1",
            *[arg for key in _PROXY_KEYS for spelling in (key, key.lower()) for arg in ("--env", f"{spelling}=")],
            image, "sh", "-c", command,
        ]
        created = run_logged(
            argv, timeout=30, env=_docker_env(), what="媒体脚本建容器", capture_output=True, text=True,
        )
        if created.returncode != 0:
            raise MediaScriptError(
                "mediaScriptErr_containerFailed",
                detail=blame_line(created.stderr or created.stdout or "") or "container create failed",
            )
        started = time.monotonic()
        process: subprocess.Popen | None = None
        exit_code: int | None = None
        timed_out = False
        try:
            with log.open("wb") as sink:
                process = popen_text(
                    [docker, "start", "--attach", name], stdout=sink, stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL, text=False, env=_docker_env(),
                )
                try:
                    exit_code = process.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    timed_out = True
        finally:
            run_logged(
                [docker, "rm", "--force", name], timeout=30, env=_docker_env(),
                what="媒体脚本收容器", capture_output=True, text=True,
            )
            if process is not None and process.poll() is None:
                process.kill()
                process.wait()
        output, truncated = read_log(log)
        return RunResult(
            exit_code=exit_code, output=output, truncated=truncated, timed_out=timed_out,
            seconds=round(time.monotonic() - started, 1),
        )


def _same_user() -> list[str]:
    if hasattr(os, "getuid"):
        return ["--user", f"{os.getuid()}:{os.getgid()}"]
    return []


def read_log(log: Path) -> tuple[str, bool]:
    try:
        data = log.read_bytes()
    finally:
        log.unlink(missing_ok=True)
    text = data.decode("utf-8", errors="replace")
    if len(text) <= HEAD_CHARS + TAIL_CHARS:
        return text, False
    skipped = len(text) - HEAD_CHARS - TAIL_CHARS
    return f"{text[:HEAD_CHARS]}\n… (省略中间 {skipped} 字)…\n{text[-TAIL_CHARS:]}", True


_RUNTIMES: tuple[ContainerRuntime, ...] = (DockerRuntime(),)
_found: ContainerRuntime | None = None
_missing_until = 0.0


def runtime() -> ContainerRuntime | None:
    global _found, _missing_until
    if _found is not None:
        return _found
    if time.monotonic() < _missing_until:
        return None
    for candidate in _RUNTIMES:
        if candidate.available():
            _found = candidate
            return candidate
    _missing_until = time.monotonic() + NEGATIVE_CACHE_SECONDS
    return None


def required() -> ContainerRuntime:
    found = runtime()
    if found is None:
        raise MediaScriptError("mediaScriptErr_runtimeUnavailable")
    return found


def forget() -> None:
    global _found, _missing_until
    _found, _missing_until = None, 0.0


__all__ = ["ContainerRuntime", "DockerRuntime", "MAX_TIMEOUT_SECONDS", "RunResult", "forget", "read_log", "required", "runtime"]
