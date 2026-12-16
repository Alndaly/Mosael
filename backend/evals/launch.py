"""起一个**隔离后端**来跑评测:用当前检出的代码、指定的数据目录、一个空闲端口,跑完就停。

- **数据目录**由跑的人指定(里面要有一个部署管理员和要测的那个连接,例如 `.claude/kimi-test/data`)。
  同一个数据目录同一时间只许一个后端:进门先拿 `<数据目录>.lock` 的排他锁(和 kimi-test 的 start-backend.sh
  用的是同一把锁)—— 刷新令牌是一次性的,两个进程一起刷新会把登录顶掉;
- **不碰密码**:后端起来之后直接在库里给那个人铸一份登录凭据,跑完撤掉;
- 按桌面版起(`MOSAEL_LOCAL_DESKTOP=true`):编码类用例要用信任目录里的本机工具;
- sidecar 用当前检出的 `agent-sidecar/dist/sidecar.cjs`,开跑前先构建一遍(`--no-build` 跳过)。
"""

from __future__ import annotations

import fcntl
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = BACKEND_DIR.parent
SIDECAR_DIR = REPO_DIR / "agent-sidecar"
STARTUP_SECONDS = 90


@contextmanager
def snapshot_data_dir(source: Path) -> Iterator[Path]:
    """把正在使用的数据目录做成一次性快照：SQLite 一致性备份 + 同一把主密钥（明文或钥匙串解封）。

    评测要建临时工作区、可能刷新 OAuth 令牌，不能直接拿活跃数据目录当隔离环境跑；
    快照只留在临时目录，退出即删。
    """
    source = source.resolve()
    database = source / "mosael.db"
    if not database.is_file():
        raise LaunchError(f"数据目录里没有 mosael.db:{source}")
    root = Path(tempfile.mkdtemp(prefix="mosael-eval-snapshot-"))
    try:
        data = root / "data"
        data.mkdir(mode=0o700)
        sqlite_source = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
        sqlite_target = sqlite3.connect(data / "mosael.db")
        try:
            sqlite_source.backup(sqlite_target)
        finally:
            sqlite_target.close()
            sqlite_source.close()
        plain = source / "secret.key"
        if plain.is_file():
            shutil.copyfile(plain, data / "secret.key")
            (data / "secret.key").chmod(0o600)
        elif (source / "secret.key.sealed").is_file():
            (data / "secret.key").write_text(_unseal_master_key(source), encoding="utf-8")
            (data / "secret.key").chmod(0o600)
        yield data
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _unseal_master_key(source: Path) -> str:
    electron = REPO_DIR / "node_modules" / ".bin" / "electron"
    script = REPO_DIR / "scripts" / "print-master-key.cjs"
    if not electron.is_file() or not script.is_file():
        raise LaunchError(f"解不开 {source / 'secret.key.sealed'}:找不到 Electron 托盘脚本")
    try:
        done = subprocess.run(  # noqa: S603 —— 本仓库自己的脚本，参数固定
            [str(electron), "--no-sandbox", str(script)],
            env={**os.environ, "MOSAEL_DATA_DIR": str(source)},
            capture_output=True, text=True, timeout=30, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise LaunchError(f"解不开 {source / 'secret.key.sealed'}:{exc}") from exc
    key = done.stdout.strip()
    if done.returncode != 0 or not key:
        tail = (done.stderr or "").strip().splitlines()[-1:]
        raise LaunchError(f"解不开 {source / 'secret.key.sealed'}:{' / '.join(tail) or '钥匙串没有返回主密钥'}")
    return key


class LaunchError(RuntimeError):
    pass


@dataclass(frozen=True)
class Backend:
    base_url: str
    token: str

    def client(self) -> httpx.Client:
        #: 一轮真模型的回复要几十秒,但这里每个请求都是即时的(发消息只是排上,轮询看状态)—— 30 秒够宽。
        return httpx.Client(base_url=self.base_url, headers={"Authorization": f"Bearer {self.token}"}, timeout=30)


@contextmanager
def isolated_backend(data_dir: Path, *, user: str | None, log_path: Path, port: int | None = None,
                     build_sidecar: bool = True) -> Iterator[Backend]:
    data_dir = data_dir.resolve()
    if not data_dir.is_dir():
        raise LaunchError(f"数据目录不存在:{data_dir}")
    with _exclusive(Path(f"{data_dir}.lock")):
        if build_sidecar:
            subprocess.run(["npm", "--prefix", str(SIDECAR_DIR), "run", "-s", "build"], check=True)  # noqa: S607
        port = port or _free_port()
        base_url = f"http://127.0.0.1:{port}"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("w") as log:
            process = subprocess.Popen(  # noqa: S603 —— 本仓库的后端,参数都是自己拼的
                [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
                cwd=BACKEND_DIR, stdout=log, stderr=subprocess.STDOUT,
                env={**os.environ, "MOSAEL_DATA_DIR": str(data_dir), "MOSAEL_BACKEND_PORT": str(port),
                     "MOSAEL_LOCAL_DESKTOP": "true", "MOSAEL_PI_SIDECAR": str(SIDECAR_DIR / "dist" / "sidecar.cjs")},
            )
            try:
                _wait_healthy(base_url, process, log_path)
                with _login(data_dir, user) as token:
                    yield Backend(base_url=base_url, token=token)
            finally:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()


@contextmanager
def _exclusive(lock_path: Path) -> Iterator[None]:
    with lock_path.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise LaunchError(f"已经有一个后端在用这个数据目录({lock_path} 被锁着),先停掉它") from exc
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _wait_healthy(base_url: str, process: subprocess.Popen, log_path: Path) -> None:
    deadline = time.monotonic() + STARTUP_SECONDS
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise LaunchError(f"后端没起来(退出码 {process.returncode}),看 {log_path}")
        try:
            if httpx.get(f"{base_url}/api/health", timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise LaunchError(f"后端 {STARTUP_SECONDS} 秒没就绪,看 {log_path}")


@contextmanager
def _login(data_dir: Path, username: str | None) -> Iterator[str]:
    """在库里给要扮演的那个人铸一份登录凭据,用完撤掉。库的 schema 由刚起的后端迁好,所以要等它就绪之后再来。"""
    os.environ["MOSAEL_DATA_DIR"] = str(data_dir)
    from app.core.db import SessionLocal  # noqa: PLC0415 —— 数据目录由环境变量定,必须在设好之后才 import
    from app.core.security import mint_login_session, revoke_session  # noqa: PLC0415
    from app.db.models import User  # noqa: PLC0415

    with SessionLocal() as db:
        query = db.query(User).filter(User.username == username) if username else db.query(User).filter(User.is_deployment_admin)
        people = query.all()
        if len(people) != 1:
            who = f"用户 {username}" if username else "部署管理员"
            raise LaunchError(f"数据目录里的{who}有 {len(people)} 个;用 --user 指定一个")
        token = mint_login_session(db, people[0].id)
    try:
        yield token
    finally:
        with SessionLocal() as db:
            revoke_session(db, token)
            db.commit()
