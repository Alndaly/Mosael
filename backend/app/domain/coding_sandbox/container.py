"""在容器里跑副本里的一条命令(ADR 0126 决定 5)。

**只挂副本**:`/work` 是这个副本,可写;根文件系统只读,`/tmp` 是一块内存盘(`HOME` 指过去,装包的缓存落在那)。
非 root(和本机用户同一个 uid,副本里新建的文件在本机读写得了)、去掉全部 capability、不许提权;CPU / 内存 /
进程数有上限;**缺省 `--network none`**,人批过联网(一张 `external` 卡)才接上网络。代理变量清空 ——
Docker 会把本机 CLI 配置里的代理(连同凭据)悄悄塞进容器。

和 `domain/sandbox`(`run_code`)同一个底座(Docker、命名容器、跑完 `rm --force` 连子进程一起收掉),
但那边是一段 Python、15 秒、256 MB、什么都不挂;这边要装依赖、跑测试,上限按此放宽。

**输出写盘**:命令的 stdout + stderr 合在一起写进副本旁边的一个文件(不在 `/work` 里),跑完取开头一段和结尾一大段 ——
测试套打几 MB 日志时,失败信息在末尾。

运行时可插拔(`_RUNTIMES`):测试换成一个在本机目录里直接跑的替身,验证接线;真隔离只有 Docker 这一种。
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
from app.core.text import blame_line
from app.domain.coding_sandbox.errors import CodingSandboxError, ContainerUnavailable

#: 一条命令最多跑多久。智能体的一次工具调用在 sidecar 那边 180 秒到点(`TOOL_CALL_TIMEOUT_MS`),这里留出收尾的余量。
MAX_TIMEOUT_SECONDS = 150
MEMORY = "2g"
CPUS = "2"
PIDS = "512"
TMPFS = "/tmp:size=1g,mode=1777,exec,nosuid,nodev"
#: 交回给模型的输出:开头这么多字 + 结尾这么多字。
HEAD_CHARS = 4_000
TAIL_CHARS = 16_000
#: 拉镜像最多等多久(第一次用某个镜像时)。
PULL_TIMEOUT_SECONDS = 150
#: 没找到运行时这件事记多久。找到了一直记着(和 domain/sandbox 一样);没找到不能永远记 ——
#: Docker Desktop 比后端晚开是常事 —— 也不能每一轮都探一次(清单每轮都要算)。
NEGATIVE_CACHE_SECONDS = 60


@dataclass(frozen=True)
class RunResult:
    #: 退出码;超时被停下时为 None。
    exit_code: int | None
    output: str
    #: 输出比交回的长,中间省掉了。
    truncated: bool
    timed_out: bool
    seconds: float


class ContainerRuntime(Protocol):
    name: str

    def available(self) -> bool: ...

    def ensure_image(self, image: str) -> None: ...

    def run(self, *, work: Path, log: Path, image: str, command: str, network: bool, timeout: float) -> RunResult: ...


# 只把 Docker CLI 连守护进程要用的那几个变量交给它;容器里一个都看不到。
_DOCKER_ENV_KEYS = ("HOME", "PATH", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_CERT_PATH",
                    "DOCKER_TLS_VERIFY", "DOCKER_API_VERSION", "XDG_RUNTIME_DIR", "SystemRoot")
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
            probe = run_logged([self.executable, "info", "--format", "{{.OSType}}"], timeout=20,
                               env=_docker_env(), what="编码沙箱探测", capture_output=True, text=True)
        except (OSError, subprocess.SubprocessError):
            return False
        return probe.returncode == 0 and probe.stdout.strip() == "linux"

    def _docker(self) -> str:
        docker = self.executable or shutil.which("docker")
        if not docker:
            raise ContainerUnavailable("codingSandboxErr_noRuntime")
        return docker

    def ensure_image(self, image: str) -> None:
        docker = self._docker()
        inspected = run_logged([docker, "image", "inspect", "--format", "{{.Id}}", image], timeout=20,
                               env=_docker_env(), what="编码沙箱镜像", capture_output=True, text=True)
        if inspected.returncode == 0:
            return
        try:
            pulled = run_logged([docker, "pull", "--quiet", image], timeout=PULL_TIMEOUT_SECONDS,
                                env=_docker_env(), what="编码沙箱拉镜像", capture_output=True, text=True)
        except subprocess.TimeoutExpired as exc:
            raise CodingSandboxError("codingSandboxErr_pullSlow", image=image) from exc
        if pulled.returncode != 0:
            raise CodingSandboxError("codingSandboxErr_pullFailed", image=image,
                                     detail=blame_line(pulled.stderr or pulled.stdout or ""))

    def run(self, *, work: Path, log: Path, image: str, command: str, network: bool, timeout: float) -> RunResult:
        docker = self._docker()
        name = "mosael-coding-" + uuid.uuid4().hex
        argv = [
            docker, "create", "--name", name, "--pull=never",
            "--network", "bridge" if network else "none",
            "--read-only", "--tmpfs", TMPFS,
            "--mount", f"type=bind,source={work},target=/work", "--workdir", "/work",
            *_same_user(),
            "--memory", MEMORY, "--memory-swap", MEMORY, "--cpus", CPUS, "--pids-limit", PIDS,
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--log-driver", "none",
            "--env", "HOME=/tmp", "--env", "PYTHONDONTWRITEBYTECODE=1",
            *[arg for key in _PROXY_KEYS for spelling in (key, key.lower()) for arg in ("--env", f"{spelling}=")],
            image, "sh", "-c", command,
        ]
        created = run_logged(argv, timeout=30, env=_docker_env(), what="编码沙箱建容器", capture_output=True, text=True)
        if created.returncode != 0:
            raise CodingSandboxError("codingSandboxErr_containerFailed",
                                     detail=blame_line(created.stderr or ""), image=image)
        started = time.monotonic()
        process: subprocess.Popen | None = None
        exit_code: int | None = None
        timed_out = False
        try:
            with log.open("wb") as sink:
                process = popen_text([docker, "start", "--attach", name], stdout=sink, stderr=subprocess.STDOUT,
                                     stdin=subprocess.DEVNULL, text=False, env=_docker_env())
                try:
                    exit_code = process.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    timed_out = True
        finally:
            # Docker 客户端只是运输:停掉它不停容器。按名字删容器才把里面的整棵进程树一起收掉。
            run_logged([docker, "rm", "--force", name], timeout=30, env=_docker_env(), what="编码沙箱收容器",
                       capture_output=True, text=True)
            if process is not None and process.poll() is None:
                process.kill()
                process.wait()
        output, truncated = read_log(log)
        return RunResult(exit_code=exit_code, output=output, truncated=truncated, timed_out=timed_out,
                         seconds=round(time.monotonic() - started, 1))


def _same_user() -> list[str]:
    """容器里用本机用户的 uid/gid:副本里新建的文件归本机用户(Linux 上 root 建的文件本机删不掉)。Windows 没有这一说。"""
    if hasattr(os, "getuid"):
        return ["--user", f"{os.getuid()}:{os.getgid()}"]
    return []


def read_log(log: Path) -> tuple[str, bool]:
    """命令输出:不长就全给,长了给开头一段 + 结尾一大段,中间写明省了多少。"""
    try:
        data = log.read_bytes()
    finally:
        log.unlink(missing_ok=True)
    text = data.decode("utf-8", errors="replace")
    if len(text) <= HEAD_CHARS + TAIL_CHARS:
        return text, False
    skipped = len(text) - HEAD_CHARS - TAIL_CHARS
    return f"{text[:HEAD_CHARS]}\n… (省略中间 {skipped} 字)…\n{text[-TAIL_CHARS:]}", True


#: 按优先级试。测试里换掉它来验证接线与「没有运行时就不跑」。
_RUNTIMES: tuple[ContainerRuntime, ...] = (DockerRuntime(),)
_found: ContainerRuntime | None = None
_missing_until = 0.0


def runtime() -> ContainerRuntime | None:
    """这台机器上能用的容器运行时;没有就是 None(找到了记住,没找到记一分钟)。"""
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


def available() -> bool:
    """有没有容器运行时 —— 没有的话这组工具不进清单(ADR 0126 Consequences),智能体照旧在信任目录里直接改。"""
    return runtime() is not None


def required() -> ContainerRuntime:
    found = runtime()
    if found is None:
        raise ContainerUnavailable("codingSandboxErr_noRuntime")
    return found


def forget() -> None:
    """忘掉找没找到,下次重新探(测试换掉 `_RUNTIMES` 时用)。"""
    global _found, _missing_until
    _found, _missing_until = None, 0.0
