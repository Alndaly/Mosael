"""一次导出里起的所有 ffmpeg:一起停、出了错说得清。"""

from __future__ import annotations

import re
import subprocess
import threading
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import IO

from app.core.child_process import popen_text
from app.core.i18n import LocalizedError

#: ffmpeg 的原话留最后这么多个字符。
_STDERR_TAIL = 4000


class RenderExecutionError(LocalizedError, RuntimeError):
    """渲染没跑成。带文案 key(`renderErr_*`);`stderr_tail` 是 ffmpeg 的原话,给诊断用。"""

    def __init__(self, key: str, *, stderr_tail: str = "", **params: object) -> None:
        super().__init__(key, **params)
        self.stderr_tail = stderr_tail


def _ffmpeg_failure(code: int, said: str) -> RenderExecutionError:
    """从 ffmpeg 的原话里认出用户能处理的两种:盘满了、哪份素材读不了。认不出就只报退出码。"""
    if "No space left on device" in said:
        return RenderExecutionError("renderErr_diskFull", stderr_tail=said)
    unreadable = re.search(r"Error opening input file (.+)", said)
    if unreadable:
        return RenderExecutionError("renderErr_unreadableSource", name=Path(unreadable.group(1).strip().rstrip(".")).name, stderr_tail=said)
    return RenderExecutionError("renderErr_ffmpegExit", code=code, stderr_tail=said)


class FilmWork:
    """取消导出就是 `kill()` 它:正在跑的进程全停,之后要起的一个也起不来。"""

    def __init__(self, workdir: Path) -> None:
        self.workdir = workdir
        self._lock = threading.Lock()
        self._running: set[subprocess.Popen[bytes]] = set()
        self._killed = False
        self._logs = 0

    @property
    def killed(self) -> bool:
        return self._killed

    def kill(self) -> None:
        with self._lock:
            self._killed = True
            for process in self._running:
                process.kill()

    def run(self, command: list[str]) -> None:
        with self.encoder(command):
            pass

    @contextmanager
    def encoder(self, command: list[str]) -> Generator[IO[bytes]]:
        """起一个 ffmpeg,把它的标准输入交出去。出来时等它写完;它没写成就抛,带上它自己说的原因。

        它的错误输出写进文件,不走管道:喂它画面的这一头顾不上读,管道满了两边就互相等住。"""
        log = self._log_file()
        with log.open("wb") as errors:
            process = self._start(command, errors)
            assert process.stdin is not None
            failure: BaseException | None = None
            try:
                yield process.stdin
            except BaseException as error:  # noqa: BLE001 — 先收尾,下面原样抛出去
                failure = error
            finally:
                try:
                    process.stdin.close()
                except BrokenPipeError:
                    pass
                code = process.wait()
                with self._lock:
                    self._running.discard(process)
        if failure is not None or code != 0:
            self.check()
        #: 它自己先退了的话,喂它的那一头也会断 —— 那时它说的才是原因。
        if code != 0:
            raise _ffmpeg_failure(code, log.read_text(encoding="utf-8", errors="replace")[-_STDERR_TAIL:]) from failure
        if failure is not None:
            raise failure

    def check(self) -> None:
        """取消了就抛。"""
        if self._killed:
            raise RenderExecutionError("renderErr_cancelled")

    def _start(self, command: list[str], errors: IO[bytes]) -> subprocess.Popen[bytes]:
        with self._lock:
            self.check()
            #: 喂的是画面字节,不是文字。
            process = popen_text(command, text=False, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors)
            self._running.add(process)
        return process

    def _log_file(self) -> Path:
        with self._lock:
            self._logs += 1
            return self.workdir / f"ffmpeg-{self._logs}.log"
