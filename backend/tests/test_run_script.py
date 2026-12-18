"""通用脚本执行 `run_script`:任意本地脚本 + 每次确认卡,结构化 argv 不走 shell。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.security import mint_service_session
from app.db.models import ToolConfirmation, User
from app.domain import host_command
from app.domain.agent import autopilot
from app.domain.agent.skills import store
from mosael_formats.agent_skill import SkillDoc
from tests.util import fresh_client


@pytest.fixture
def home(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(settings, "local_desktop", True)
    documents = (tmp_path / "Documents" / "Mosael").resolve()
    documents.mkdir(parents=True)
    (tmp_path / "Downloads" / "Mosael").mkdir(parents=True)
    return documents


def _conversation(client) -> tuple[str, str]:
    own_login = client.headers["Authorization"]
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    session = client.post(
        "/api/agent/sessions", json={"home": {"kind": "studio"}, "workspace_id": workspace, "title": "T"}
    ).json()["id"]
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "tester").one()
        client.headers["Authorization"] = f"Bearer {mint_service_session(db, user.id, agent_session_id=session)}"
    return own_login, workspace


def _tool(client, name: str, **arguments):
    response = client.post(f"/api/agent/tools/{name}", json={"arguments": arguments})
    assert response.status_code == 200, response.text
    return response.json()


def _approve(client, own_login: str, card_id: str):
    turn = client.headers["Authorization"]
    client.headers["Authorization"] = own_login
    approved = client.post(f"/api/confirmations/{card_id}/approve", json={})
    assert approved.status_code == 200, approved.text
    autopilot.wait_for_idle_autopilot()
    with SessionLocal() as db:
        card = db.get(ToolConfirmation, card_id)
        assert card is not None and card.status == "executed", (card.status, card.result)
        result = card.result
    client.headers["Authorization"] = turn
    return result


def test_script_argv_detects_interpreter_from_shebang_suffix_and_explicit(tmp_path: Path) -> None:
    py = tmp_path / "a.py"
    py.write_text("print(1)\n", encoding="utf-8")
    cmd, argv = host_command.script_argv(str(py), ["x"])
    assert cmd == "python3" and argv[-1] == "x" and argv[-2] == str(py)

    sh = tmp_path / "run"
    sh.write_text("#!/usr/bin/env node\n", encoding="utf-8")
    cmd, _ = host_command.script_argv(str(sh), [])
    assert cmd == "node"

    mjs = tmp_path / "plugin-cli.mjs"
    mjs.write_text("console.log('ok')\n", encoding="utf-8")
    cmd, argv = host_command.script_argv(str(mjs), ["check"])
    assert cmd == "node" and argv == [str(mjs), "check"]

    cmd, argv = host_command.script_argv(str(sh), ["a"], interpreter="python3 -u")
    assert cmd == "python3" and argv[:3] == ["-u", str(sh), "a"]

    with pytest.raises(host_command.HostCommandError) as missing:
        host_command.script_argv(str(tmp_path / "missing.sh"), [])
    assert missing.value.key == "scriptErr_notFound"


def test_run_script_runs_any_script_after_confirmation(home: Path) -> None:
    client = fresh_client()
    own_login, _ = _conversation(client)
    script = home / "say.py"
    script.write_text("import sys\nprint(','.join(sys.argv[1:]))\n", encoding="utf-8")
    opened = _tool(client, "run_script", script=str(script), args=["a", "b"], cwd=str(home))
    card = opened["result"]
    assert card["status"] == "pending"
    result = _approve(client, own_login, card["confirmation_id"])
    assert result["exit_code"] == 0
    assert result["stdout"].strip() == "a,b"
    assert result["cwd"] == str(home)


def test_run_script_can_resolve_a_path_inside_an_enabled_skill(home: Path) -> None:
    client = fresh_client()
    own_login, ws = _conversation(client)
    with SessionLocal() as db:
        store.create(
            db, ws,
            SkillDoc(name="demo-script", description="带脚本的技能", body="正文\n"),
            origin="created", user_id=None,
            files={"scripts/hello.py": b"import sys\nprint('skill:' + ','.join(sys.argv[1:]))\n"},
        )
        db.commit()
    opened = _tool(client, "run_script", **{
        "from": "skill:demo-script",
        "script": "scripts/hello.py",
        "args": ["ok"],
        "cwd": str(home),
        "workspace_id": ws,
    })
    card = opened["result"]
    result = _approve(client, own_login, card["confirmation_id"])
    assert result["exit_code"] == 0
    assert result["stdout"].strip() == "skill:ok"
