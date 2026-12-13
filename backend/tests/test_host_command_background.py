"""后台本机命令(ADR 0125 决定 6):`host_run_command(background=true)` 变成任务总线上的 `host_command` 任务。

  · 前台上限 120 秒不变,后台上限 30 分钟;超出范围开卡就拒;
  · 卡上照实写「在后台运行」;批了立刻回 `job_id`,命令在任务里跑,输出(stdout + stderr)写进日志;
  · `host_command_output` 按字节偏移一段段读,`next_offset` 接得上,`eof` 只在跑完且读完时为真;
  · 退出码不是 0 落成失败、退出码照样记着;能取消,取消停下整棵进程树;日志写过上限就停下;过期日志会被清掉。

从真的工具通道走(带这次对话的回合令牌开卡、人用自己的登录批),命令是真的子进程(python3 -c …)。
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.security import mint_service_session
from app.db.models import Job, ToolConfirmation, User
from app.domain import host_command
from app.domain.agent import autopilot
from tests.util import fresh_client, until, wait_status

#: 白名单里的解释器名;子进程从 PATH 上找它。
PYTHON = "python3"


@pytest.fixture
def home(tmp_path: Path, monkeypatch) -> Path:
    """家目录换成临时目录:部署管理员的默认信任目录落在这里;回一个信任目录里的工作目录。"""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(settings, "local_desktop", True)
    documents = (tmp_path / "Documents" / "Mosael").resolve()
    documents.mkdir(parents=True)
    (tmp_path / "Downloads" / "Mosael").mkdir(parents=True)
    return documents


def _conversation(client) -> str:
    """一次真的对话;返回人自己的登录头。之后 client 用的是这次对话的回合令牌。"""
    own_login = client.headers["Authorization"]
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    session = client.post(
        "/api/agent/sessions", json={"home": {"kind": "studio"}, "workspace_id": workspace, "title": "T"}
    ).json()["id"]
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "tester").one()
        client.headers["Authorization"] = f"Bearer {mint_service_session(db, user.id, agent_session_id=session)}"
    return own_login


def _tool(client, name: str, **arguments) -> dict:
    response = client.post(f"/api/agent/tools/{name}", json={"arguments": arguments})
    assert response.status_code == 200, response.text
    return response.json()


def _start(client, own_login: str, code: str, cwd: Path, timeout: int = 60) -> str:
    """开一张后台命令卡、人批了,回任务 id。"""
    opened = _tool(client, "host_run_command", command=PYTHON, args=["-c", code], cwd=str(cwd),
                   timeout_seconds=timeout, background=True)
    card_id = opened["result"]["confirmation_id"]
    turn = client.headers["Authorization"]
    client.headers["Authorization"] = own_login
    approved = client.post(f"/api/confirmations/{card_id}/approve", json={})
    assert approved.status_code == 200, approved.text
    autopilot.wait_for_idle_autopilot()
    with SessionLocal() as db:
        card = db.get(ToolConfirmation, card_id)
        assert card is not None and card.status == "executed", (card.status, card.result)
        job_id = card.result["job_id"]
    client.headers["Authorization"] = turn
    return job_id


def _wait(client, own_login: str, job_id: str, timeout: float = 60.0) -> str:
    """等任务落终态:任务接口看的是人自己的登录(回合令牌只给工具通道用)。"""
    turn = client.headers["Authorization"]
    client.headers["Authorization"] = own_login
    try:
        return wait_status(client, job_id, timeout=timeout)
    finally:
        client.headers["Authorization"] = turn


def _read_all(client, job_id: str, length: int = 7) -> tuple[str, dict]:
    """用小段长一点点接着读完,回 (全文, 最后一次的回包)。段长故意取得很小:接缝处不丢、不重。"""
    text, offset = b"", 0
    while True:
        part = _tool(client, "host_command_output", job_id=job_id, offset=offset, length=length)["result"]
        text += part["text"].encode()
        assert part["next_offset"] >= offset
        offset = part["next_offset"]
        if part["eof"]:
            return text.decode(), part


def test_timeout_ranges_differ_between_foreground_and_background() -> None:
    assert host_command.validate("git", ["status"], 120)
    with pytest.raises(host_command.HostCommandError):
        host_command.validate("git", ["status"], 121)
    assert host_command.validate("git", ["status"], 1800, background=True)
    with pytest.raises(host_command.HostCommandError):
        host_command.validate("git", ["status"], 1801, background=True)


def test_the_card_says_background_and_a_foreground_card_does_not(home) -> None:
    client = fresh_client()
    _conversation(client)
    background = _tool(client, "host_run_command", command="git", args=["status"], cwd=str(home), background=True)
    foreground = _tool(client, "host_run_command", command="git", args=["status"], cwd=str(home))
    with SessionLocal() as db:
        assert "后台" in db.get(ToolConfirmation, background["result"]["confirmation_id"]).summary
        assert "后台" not in db.get(ToolConfirmation, foreground["result"]["confirmation_id"]).summary
    too_long = client.post("/api/agent/tools/host_run_command", json={"arguments": {
        "command": "git", "args": ["status"], "cwd": str(home), "timeout_seconds": 1801, "background": True}})
    assert "1800" in str(too_long.json())


def test_a_background_command_runs_as_a_job_and_its_output_reads_back_in_pieces(home) -> None:
    client = fresh_client()
    own_login = _conversation(client)
    code = "import sys; print('第一行 hello'); sys.stderr.write('错误流\\n'); print('done')"
    job_id = _start(client, own_login, code, home)

    assert _wait(client, own_login, job_id) == "succeeded"
    text, last = _read_all(client, job_id)
    # stdout 有缓冲、stderr 没有:两条流交错的先后不定,内容一行不少就行。
    assert sorted(text.splitlines()) == sorted(["第一行 hello", "错误流", "done"])
    assert last["status"] == "succeeded" and last["exit_code"] == 0 and last["next_offset"] == last["size"]
    with SessionLocal() as db:
        job = db.get(Job, job_id)
        assert job.kind == "host_command" and job.result["exit_code"] == 0
        assert job.payload["cwd"] == str(home)


def test_a_failing_command_fails_the_job_and_keeps_the_exit_code(home) -> None:
    client = fresh_client()
    own_login = _conversation(client)
    job_id = _start(client, own_login, "import sys; print('nope'); sys.exit(3)", home)
    assert _wait(client, own_login, job_id) == "failed"
    text, last = _read_all(client, job_id, length=4096)
    assert text.strip() == "nope" and last["exit_code"] == 3 and last["eof"]


def test_reading_while_running_is_not_eof_and_cancelling_stops_the_process(home) -> None:
    client = fresh_client()
    own_login = _conversation(client)
    marker = home / "still-alive"
    code = (
        "import time, pathlib, sys\n"
        "print('started', flush=True)\n"
        f"for _ in range(300):\n    time.sleep(0.1)\n    pathlib.Path({str(marker)!r}).write_text(str(time.time()))\n"
    )
    job_id = _start(client, own_login, code, home)
    assert until(lambda: "started" in _tool(client, "host_command_output", job_id=job_id)["result"]["text"], timeout=30)
    running = _tool(client, "host_command_output", job_id=job_id)["result"]
    assert running["status"] == "running" and running["eof"] is False

    turn = client.headers["Authorization"]
    client.headers["Authorization"] = own_login
    assert client.post(f"/api/jobs/{job_id}/cancel").status_code == 200
    client.headers["Authorization"] = turn
    assert _wait(client, own_login, job_id) == "cancelled"
    assert until(lambda: not marker.exists() or time.time() - float(marker.read_text() or 0) > 1.0, timeout=10), \
        "取消之后子进程还在写文件"


def test_output_past_the_cap_stops_the_command(home, monkeypatch) -> None:
    monkeypatch.setattr(host_command, "LOG_BYTES_CAP", 64 * 1024)
    monkeypatch.setattr(host_command, "_WATCH_SECONDS", 0.05)
    client = fresh_client()
    own_login = _conversation(client)
    job_id = _start(client, own_login, "while True: print('x' * 1000, flush=True)", home, timeout=60)
    assert _wait(client, own_login, job_id, timeout=30) == "failed"
    with SessionLocal() as db:
        assert db.get(Job, job_id).error_key == "hostCmdErr_logTooLarge"


def test_output_reading_refuses_other_jobs_and_bad_ranges(home) -> None:
    client = fresh_client()
    own_login = _conversation(client)
    job_id = _start(client, own_login, "print('ok')", home)
    assert _wait(client, own_login, job_id) == "succeeded"
    assert "error" in _tool(client, "host_command_output", job_id=job_id, offset=-1)
    assert "error" in _tool(client, "host_command_output", job_id=job_id, length=host_command.READ_BYTES_CAP + 1)
    past_end = _tool(client, "host_command_output", job_id=job_id, offset=10_000)["result"]
    assert past_end["text"] == "" and past_end["eof"] is True
    with SessionLocal() as db:
        other = Job(workspace_id=db.get(Job, job_id).workspace_id, kind="render", payload={}, created_by=db.get(Job, job_id).created_by)
        db.add(other)
        db.commit()
        other_id = other.id
    assert "error" in _tool(client, "host_command_output", job_id=other_id)
    assert "error" in _tool(client, "host_command_output", job_id="no-such-job")


def test_old_logs_are_pruned(home) -> None:
    folder = settings.data_dir / "host_commands"
    folder.mkdir(parents=True, exist_ok=True)
    old, fresh = folder / "old.log", folder / "fresh.log"
    old.write_text("a")
    fresh.write_text("b")
    long_ago = time.time() - host_command.LOG_RETENTION_SECONDS - 60
    os.utime(old, (long_ago, long_ago))
    assert host_command.prune_logs() >= 1
    assert not old.exists() and fresh.exists()


def test_a_piece_ends_on_a_whole_character_but_always_moves_forward() -> None:
    word = "第一".encode()  # 两个汉字,各三个字节
    assert host_command._whole_characters(word[:4]) == word[:3], "第二个字只读到一个字节:留到下一段"
    assert host_command._whole_characters(word[:6]) == word
    assert host_command._whole_characters(b"ab" + word[:2]) == b"ab"
    assert host_command._whole_characters(word[:2]) == word[:2], "段长不够一个字:原样给出,不原地打转"
