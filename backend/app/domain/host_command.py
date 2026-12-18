"""在本机运行**结构化命令**(不经 shell),用于 git、ffmpeg、语言工具链这类本地操作。

边界和 `host_code` 不同:
- 不拼接字符串、不经过 shell,参数逐个传;
- 只允许一组开发工具的可执行名;
- 工作目录必须由调用方过 `host_files` 的信任目录闸;
- 仍只在本机桌面、只有部署管理员能批准,且走确认卡。

## 前台与后台(ADR 0125 决定 6)

- **前台**(缺省):`run` 在这一次工具调用里跑完,最多 120 秒,输出(1 MiB 以内)直接回给模型;
- **后台**(`background=true`):`start_job` 放成一个 `host_command` 任务 —— 最多 30 分钟、能在任务中心里停,
  输出(stdout 与 stderr 合在一起)写进 `<数据目录>/host_commands/<任务 id>.log`,模型用 `host_command_output`
  按偏移量一段段读(`read_output`)。开发服务器、整套测试、一次完整构建走这条,不把一次对话卡在一个请求上。

日志有上限(`LOG_BYTES_CAP`):写满了就停下整棵进程树、任务落失败 —— 跑飞的命令不该把盘写满。
日志留 7 天,每起一个新的后台命令时顺手清掉过期的(`prune_logs`)。
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.child_process import ProcessOutputLimitExceeded, kill_tree, run_bounded, run_logged
from app.core.config import settings
from app.core.i18n import LocalizedError
from app.core.unit_of_work import unit_of_work
from app.db.models import Job
from app.domain.host_code import child_env
from app.domain.jobs import begin_job, blame, complete_job, create_job, dispatch_job, finish_job, say
from app.domain.jobs.constants import TERMINAL_STATUSES

#: 任务种类(domain/jobs/catalog)。
JOB_KIND = "host_command"
TIMEOUT_SECONDS = 120.0
BACKGROUND_TIMEOUT_SECONDS = 1800.0
#: 后台命令的日志最多写这么多;再多就停下它。
LOG_BYTES_CAP = 32 * 1024 * 1024
#: `read_output` 一次最多回这么多(给模型看的一段)。
READ_BYTES_CAP = 64 * 1024
LOG_RETENTION_SECONDS = 7 * 24 * 3600
#: 盯日志大小的间隔。
_WATCH_SECONDS = 0.5
OUTPUT_CAP = 1024 * 1024
ARG_COUNT_CAP = 64
ARG_CHARS_CAP = 4096

#: 只允许开发/媒体工具,不允许 `rm`、`mv`、`cp` 这类已经由文件工具负责的破坏性操作。
ALLOWED_COMMANDS = frozenset({
    "git", "python", "python3", "node", "pnpm", "npm", "npx",
    "ffmpeg", "ffprobe", "rg", "ls", "pwd", "cat", "head", "tail", "wc", "mkdir",
})


class HostCommandError(LocalizedError, ValueError):
    """命令本身不合法(不在白名单、参数太多、超时、输出超限)。"""


def timeout_cap(*, background: bool) -> float:
    return BACKGROUND_TIMEOUT_SECONDS if background else TIMEOUT_SECONDS


def validate(
    command: str,
    args: list[str] | None,
    timeout: float,
    *,
    background: bool = False,
    allow_any: bool = False,
) -> list[str]:
    name = str(command or "").strip()
    if not name:
        raise HostCommandError("hostCmdErr_notAllowed", command=name)
    if not allow_any and (name not in ALLOWED_COMMANDS or "/" in name or "\\" in name):
        raise HostCommandError("hostCmdErr_notAllowed", command=name)
    cleaned = [str(item) for item in (args or [])]
    if len(cleaned) > ARG_COUNT_CAP or any(len(item) > ARG_CHARS_CAP for item in cleaned):
        raise HostCommandError("hostCmdErr_argsTooLarge", limit=ARG_COUNT_CAP)
    cap = timeout_cap(background=background)
    if not 1 <= timeout <= cap:
        raise HostCommandError("hostCmdErr_timeoutRange", max=f"{cap:g}")
    return cleaned


def resolve_executable(command: str, *, allow_any: bool = False) -> str:
    if not settings.local_desktop:
        raise HostCommandError("hostCodeErr_localOnly")
    if allow_any and os.path.isabs(command):
        if os.path.isfile(command) and os.access(command, os.X_OK):
            return command
        raise HostCommandError("hostCmdErr_missing", command=command)
    executable = shutil.which(command)
    if not executable:
        raise HostCommandError("hostCmdErr_missing", command=command)
    return executable


SCRIPT_INTERPRETERS = {
    ".js": "node",
    ".mjs": "node",
    ".cjs": "node",
    ".py": "python3",
    ".sh": "bash",
    ".bash": "bash",
    ".zsh": "zsh",
    ".rb": "ruby",
    ".pl": "perl",
    ".php": "php",
}


def script_argv(script: str, args: list[str] | None, interpreter: str = "") -> tuple[str, list[str]]:
    """Resolve one script file into a structured interpreter argv (no shell).

    An explicit interpreter may be a command/absolute path with optional leading arguments
    (`"python3 -u"`). Otherwise the shebang wins, falling back to the file suffix.
    """
    path = Path(str(script or "").strip())
    if not path.is_absolute():
        raise HostCommandError("scriptErr_notAbsolute", script=str(script or ""))
    if not path.is_file():
        raise HostCommandError("scriptErr_notFound", script=str(path))
    chosen = str(interpreter or "").strip()
    prefix: list[str] = []
    if chosen:
        parts = shlex.split(chosen)
        if not parts:
            raise HostCommandError("scriptErr_noInterpreter", script=str(path))
        command, prefix = parts[0], parts[1:]
    else:
        command = ""
        try:
            first = path.open("rb").readline(512).decode("utf-8", errors="ignore").strip()
        except OSError:
            first = ""
        if first.startswith("#!"):
            parts = shlex.split(first[2:].strip())
            if parts:
                if Path(parts[0]).name == "env":
                    rest = [one for one in parts[1:] if not one.startswith("-")]
                    if rest:
                        command, prefix = rest[0], rest[1:]
                else:
                    command, prefix = parts[0], parts[1:]
        if not command:
            command = SCRIPT_INTERPRETERS.get(path.suffix.lower(), "")
        if not command:
            raise HostCommandError("scriptErr_noInterpreter", script=str(path))
    return command, [*prefix, str(path), *[str(item) for item in (args or [])]]


def run(
    command: str,
    args: list[str] | None,
    *,
    cwd: Path,
    timeout: float = 60.0,
    allow_any: bool = False,
) -> dict[str, Any]:
    cleaned = validate(command, args, timeout, allow_any=allow_any)
    executable = resolve_executable(command, allow_any=allow_any)
    try:
        completed = run_bounded(
            [executable, *cleaned], timeout=timeout, max_output_bytes=OUTPUT_CAP,
            env=child_env(), cwd=str(cwd), what=f"本机命令 {command}",
        )
    except subprocess.TimeoutExpired as exc:
        raise HostCommandError("hostCodeErr_timeout", seconds=f"{timeout:g}") from exc
    except ProcessOutputLimitExceeded as exc:
        raise HostCommandError("hostCodeErr_outputTooLarge", limit=OUTPUT_CAP // 1024) from exc
    return {
        "command": [command, *cleaned],
        "cwd": str(cwd),
        "exit_code": completed.returncode,
        "stdout": completed.stdout.decode(errors="replace"),
        "stderr": completed.stderr.decode(errors="replace"),
    }


# --- 后台 ------------------------------------------------------------------


def log_path(job_id: str) -> Path:
    return settings.data_dir / "host_commands" / f"{job_id}.log"


def start_job(
    db: Session,
    *,
    workspace_id: str,
    command: str,
    args: list[str] | None,
    cwd: Path,
    timeout: float,
    created_by: str | None,
    allow_any: bool = False,
) -> Job:
    """把一条命令放成后台任务,返回刚建好的 Job(不提交,线程在调用方提交之后才起)。

    命令合不合法、这台机器上有没有,在建任务**之前**就说 —— 不留一个注定失败的任务。
    """
    cleaned = validate(command, args, timeout, background=True, allow_any=allow_any)
    resolve_executable(command, allow_any=allow_any)
    prune_logs()
    argv = [command, *cleaned]
    job = create_job(
        db,
        workspace_id=workspace_id,
        kind=JOB_KIND,
        payload={"command": argv, "cwd": str(cwd), "timeout_seconds": timeout},
        created_by=created_by,
        message="jobMsg_hostCommandQueued",
        message_params={"command": " ".join(argv)},
    )
    job_id = job.id
    dispatch_job(db, job, lambda: _run_job(job_id, argv, str(cwd), timeout, allow_any))
    return job


def _run_job(job_id: str, argv: list[str], cwd: str, timeout: float, allow_any: bool = False) -> None:
    """任务执行体:两段短事务夹着一段不碰库的长活(同 host_code._run_job)。

    取消:`run_logged` 跑在任务的开关里(jobs.dispatch_job 套的 abort.scope),取消一拉停下整棵进程树。
    命令自己失败(退出码不是 0)落成任务失败,退出码照样记在结果里 —— 模型读输出时要它。
    """
    line = " ".join(argv)
    with unit_of_work() as db:
        job = db.get(Job, job_id)
        if job is None or not begin_job(db, job, "jobMsg_hostCommandRunning", command=line):
            return
    path = log_path(job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    overflowed = threading.Event()
    with path.open("wb") as log:
        try:
            completed = run_logged(
                [resolve_executable(argv[0], allow_any=allow_any), *argv[1:]], what=f"本机后台命令 {argv[0]}",
                stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                cwd=cwd, env=child_env(), timeout=timeout, group=True,
                on_child=lambda process: _watch_log_size(process, log, overflowed),
            )
        except subprocess.TimeoutExpired as exc:
            raise HostCommandError("hostCodeErr_timeout", seconds=f"{timeout:g}") from exc
    # 盯大小的线程半秒看一次:跑得快的命令可能在它看见之前就写完了 —— 收尾再对一次,上限对谁都是同一条。
    if overflowed.is_set() or path.stat().st_size > LOG_BYTES_CAP:
        raise HostCommandError("hostCmdErr_logTooLarge", limit=LOG_BYTES_CAP // 1024)
    result = {"command": argv, "cwd": cwd, "exit_code": completed.returncode, "log_bytes": path.stat().st_size}
    with unit_of_work() as db:
        job = db.get(Job, job_id)
        if job is None:
            return
        if completed.returncode == 0:
            complete_job(db, job, result, "jobMsg_hostCommandDone", command=line)
            return
        failure = HostCommandError("hostCmdErr_exitCode", code=completed.returncode)
        if finish_job(db, job, status="failed", result=result, **blame(failure)):
            say(job, "jobMsg_hostCommandFailed", command=line, code=completed.returncode)


def _watch_log_size(process: subprocess.Popen, log: Any, overflowed: threading.Event) -> None:
    """日志写过上限就停下整棵进程树(子进程直接写文件,我们看不见每一个字节,只能盯着大小)。"""

    def watch() -> None:
        while process.poll() is None:
            if os.fstat(log.fileno()).st_size > LOG_BYTES_CAP:
                overflowed.set()
                kill_tree(process)
                return
            time.sleep(_WATCH_SECONDS)

    threading.Thread(target=watch, name=f"host-command-log-{process.pid}", daemon=True).start()


def read_output(job: Job, *, offset: int = 0, length: int = READ_BYTES_CAP) -> dict[str, Any]:
    """读一个后台命令的日志,从 `offset`(字节)起最多 `length` 字节。

    回 `{status, exit_code, text, offset, next_offset, size, eof}`:`next_offset` 是下一次接着读的位置;
    `eof` = 命令已经结束、而且读到了日志末尾 —— 不必再来。一段只在**完整字符**的边界上结束(`_whole_characters`):
    汉字是三个字节,按字节切会把它劈成两半、两段各显示成乱码;`next_offset` 因此可能比 `offset + length` 少几个字节。
    """
    if job.kind != JOB_KIND:
        raise HostCommandError("hostCmdErr_notCommandJob")
    if offset < 0 or not 1 <= length <= READ_BYTES_CAP:
        raise HostCommandError("hostCmdErr_readRange", max=READ_BYTES_CAP)
    path = log_path(job.id)
    size = path.stat().st_size if path.is_file() else 0
    chunk = b""
    if offset < size:
        with path.open("rb") as log:
            log.seek(offset)
            chunk = log.read(length)
        if offset + len(chunk) < size:  # 后面还有:别把最后一个字符劈开
            chunk = _whole_characters(chunk)
    next_offset = min(offset, size) + len(chunk)
    finished = job.status in TERMINAL_STATUSES
    return {
        "status": job.status,
        "exit_code": (job.result or {}).get("exit_code"),
        "text": chunk.decode("utf-8", errors="replace"),
        "offset": offset,
        "next_offset": next_offset,
        "size": size,
        "eof": finished and next_offset >= size,
    }


def _whole_characters(chunk: bytes) -> bytes:
    """去掉末尾那个没读完的 UTF-8 字符(最多三个字节)。整段都是半个字符(段长小于一个字符)时原样返回 ——
    否则 `next_offset` 不前进,读的人会原地打转。"""
    for back in range(1, min(4, len(chunk)) + 1):
        byte = chunk[-back]
        if byte & 0b1100_0000 == 0b1000_0000:  # 续字节,接着往回找开头
            continue
        width = 1 if byte < 0x80 else 2 if byte >> 5 == 0b110 else 3 if byte >> 4 == 0b1110 else 4
        cut = len(chunk) - back
        return chunk if width <= back or cut == 0 else chunk[:cut]
    return chunk


def prune_logs(*, now: float | None = None) -> int:
    """清掉超过保留期的日志,回清了几份。读不到、删不掉的跳过 —— 清理不该挡住起一条新命令。"""
    folder = settings.data_dir / "host_commands"
    if not folder.is_dir():
        return 0
    cutoff = (now if now is not None else time.time()) - LOG_RETENTION_SECONDS
    removed = 0
    for one in folder.glob("*.log"):
        try:
            if one.stat().st_mtime < cutoff:
                one.unlink()
                removed += 1
        except OSError:
            continue
    return removed
