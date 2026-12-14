"""hooks:工作区的规矩 —— 到了一轮里的某个时刻、满足条件,就自动做一件事(ADR 0126 决定 4)。

- **建本机命令这一行就是批它**:只有本机桌面版、部署管理员、目录在他的信任目录里才建得成;只有两个工具时刻能按工具名限定;
- **`before_tool` 能拦**:命令退出码 2 = 拦下,stderr 是交给模型的原因;别的非零、超时都不拦;
- **`turn_start` 的输出进这一轮的提示**(不改存下的那条用户消息);`turn_end` 在这一轮正常答完之后跑;
- **时间线上留行**:哪条 hook、什么时刻、结果、用时、输出,和工具卡一样随这一轮落库;
- **条件**:出处不在列、关掉了,都不触发 —— sidecar 开轮时问到的时刻也跟着没有;
- **工作流动作**:替建它的人起一次运行,入参按开始节点声明的名字给。
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from app.ai.sidecar.pi_client import TurnResult
from app.core.config import settings
from app.core.db import SessionLocal
from app.core.security import mint_service_session
from app.db.models import AgentMessage, User, Workflow
from app.domain.agent import host
from app.domain.agent.hooks import actions
from app.domain.agent.stream import _stream_reset, get_stream_state
from tests.test_agent_skills import _configured
from tests.turn_runtime_fake import use_fake_turn_runtime
from tests.util import fresh_client, second_client

#: 一个和 Claude Code hooks 同一种写法的脚本:读 stdin 的 JSON,记下来;改 main.py 就以退出码 2 拦下。
GUARD = """
import json, sys, pathlib
event = json.load(sys.stdin)
pathlib.Path("seen.jsonl").open("a").write(json.dumps(event, ensure_ascii=False) + "\\n")
if event.get("tool_input", {}).get("path") == "main.py":
    print("main.py 不许直接改,先开分支", file=sys.stderr)
    sys.exit(2)
"""


@pytest.fixture
def project(tmp_path: Path, monkeypatch) -> Path:
    """家目录换成临时目录:部署管理员的默认信任目录落在这里;项目里放好 hook 脚本。"""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(settings, "local_desktop", True)
    root = (tmp_path / "Documents" / "Mosael" / "proj").resolve()
    root.mkdir(parents=True)
    (root / "guard.py").write_text(GUARD)
    return root


def _conversation(client, *, home: dict | None = None) -> tuple[str, str, dict]:
    """建工作区和一段对话;返回 (工作区, 会话, 这段对话的回合令牌头)。client 仍是人自己的登录。"""
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    session = client.post(
        "/api/agent/sessions", json={"home": home or {"kind": "studio"}, "workspace_id": workspace, "title": "T"}
    ).json()["id"]
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "tester").one()
        turn = {"Authorization": f"Bearer {mint_service_session(db, user.id, agent_session_id=session)}"}
    return workspace, session, turn


def _command_hook(client, workspace: str, cwd: Path, *, moment: str = "before_tool", command: str = f"{sys.executable} guard.py",
                  **extra) -> dict:
    response = client.post(f"/api/workspaces/{workspace}/agent-hooks", json={
        "label": "守着 main", "moment": moment, "action": "command", "command": command, "cwd": str(cwd), **extra,
    })
    assert response.status_code == 201, response.text
    return response.json()


def _fire(client, turn: dict, tool: str, tool_input: dict, moment: str = "before_tool") -> dict:
    response = client.post("/api/agent/hooks/fire", headers=turn, json={
        "moment": moment, "tool_name": tool, "tool_call_id": "call-1", "tool_input": tool_input,
    })
    assert response.status_code == 200, response.text
    return response.json()


def _hook_rows(session_id: str) -> list[dict]:
    return [item["hook"] for item in get_stream_state(session_id).get("timeline", []) if item.get("type") == "hook"]


def test_建本机命令这一行要桌面版_部署管理员_信任目录(project: Path, tmp_path: Path, monkeypatch) -> None:
    client = fresh_client()
    workspace, _, _ = _conversation(client)

    hook = _command_hook(client, workspace, project, tool_pattern="host_*")
    assert hook["cwd"] == str(project) and hook["enabled"] and hook["tool_pattern"] == "host_*"

    outside = tmp_path / "elsewhere"
    outside.mkdir()
    refused = client.post(f"/api/workspaces/{workspace}/agent-hooks", json={
        "label": "x", "moment": "turn_end", "action": "command", "command": "ls", "cwd": str(outside),
    })
    assert refused.status_code >= 400, "信任目录之外的目录批不成"

    pattern_on_turn = client.post(f"/api/workspaces/{workspace}/agent-hooks", json={
        "label": "x", "moment": "turn_start", "tool_pattern": "host_*", "action": "command", "command": "ls", "cwd": str(project),
    })
    assert pattern_on_turn.status_code == 422, "只有两个工具时刻能按工具名限定"

    unbalanced = client.post(f"/api/workspaces/{workspace}/agent-hooks", json={
        "label": "x", "moment": "turn_end", "action": "command", "command": "echo 'oops", "cwd": str(project),
    })
    assert unbalanced.status_code == 422

    monkeypatch.setattr(settings, "local_desktop", False)
    server = client.post(f"/api/workspaces/{workspace}/agent-hooks", json={
        "label": "x", "moment": "turn_end", "action": "command", "command": "ls", "cwd": str(project),
    })
    assert server.status_code == 403, "服务器版上没有本机命令"


def test_不是部署管理员批不了本机命令(project: Path) -> None:
    fresh_client()
    other = second_client()
    with SessionLocal() as db:
        assert not db.query(User).filter(User.username == "other").one().is_deployment_admin
    workspace = other.post("/api/workspaces", json={"name": "他自己的"}).json()["id"]
    refused = other.post(f"/api/workspaces/{workspace}/agent-hooks", json={
        "label": "x", "moment": "turn_end", "action": "command", "command": "ls", "cwd": str(project),
    })
    assert refused.status_code == 403, "自己工作区里有 ai 权限也不够:自动跑本机命令要部署管理员批"


def test_before_tool_退出码2拦下_stderr是原因_时间线留一行(project: Path) -> None:
    client = fresh_client()
    workspace, session, turn = _conversation(client)
    _command_hook(client, workspace, project, tool_pattern="host_*")
    assert client.get("/api/agent/hooks/moments", headers=turn).json() == {"moments": ["before_tool"]}
    _stream_reset(session)

    blocked = _fire(client, turn, "host_edit_file", {"path": "main.py"})
    assert blocked["blocked"] is True
    assert "守着 main" in blocked["reason"] and "main.py 不许直接改" in blocked["reason"]

    allowed = _fire(client, turn, "host_edit_file", {"path": "util.py"})
    assert allowed == {"blocked": False, "reason": ""}

    unmatched = _fire(client, turn, "web_search", {"path": "main.py"})
    assert unmatched["blocked"] is False, "工具名不合通配就不触发"

    seen = [json.loads(line) for line in (project / "seen.jsonl").read_text().splitlines()]
    assert len(seen) == 2, "web_search 那一次没跑脚本"
    assert seen[0]["hook_event_name"] == "before_tool"
    assert seen[0]["tool_name"] == "host_edit_file" and seen[0]["tool_input"] == {"path": "main.py"}
    assert seen[0]["session_id"] == session and seen[0]["cwd"] == str(project)

    rows = _hook_rows(session)
    assert [row["status"] for row in rows] == ["blocked", "ok"]
    assert rows[0]["label"] == "守着 main" and rows[0]["tool"] == "host_edit_file" and rows[0]["moment"] == "before_tool"
    assert "main.py 不许直接改" in rows[0]["output"]
    assert isinstance(rows[0]["usage"]["duration_seconds"], float)


def test_超时和别的非零都不拦(project: Path, monkeypatch) -> None:
    monkeypatch.setattr(actions, "TIMEOUT_SECONDS", 0.5)
    client = fresh_client()
    workspace, session, turn = _conversation(client)
    _command_hook(client, workspace, project, command=f"{sys.executable} -c 'import time; time.sleep(5)'")
    _command_hook(client, workspace, project, command=f"{sys.executable} -c 'import sys; sys.exit(1)'")
    _stream_reset(session)

    assert _fire(client, turn, "host_edit_file", {"path": "main.py"})["blocked"] is False
    assert [row["status"] for row in _hook_rows(session)] == ["timed_out", "failed"]


def test_目录后来不再受信任_这一行失败而不跑(project: Path) -> None:
    client = fresh_client()
    workspace, session, turn = _conversation(client)
    _command_hook(client, workspace, project)
    shutil.rmtree(project)
    _stream_reset(session)

    assert _fire(client, turn, "host_edit_file", {"path": "main.py"})["blocked"] is False
    assert [row["status"] for row in _hook_rows(session)] == ["failed"]


def test_出处不在列_关掉了_都不触发(project: Path) -> None:
    client = fresh_client()
    workspace, session, turn = _conversation(client)
    hook = _command_hook(client, workspace, project, places=["project"])
    assert client.get("/api/agent/hooks/moments", headers=turn).json() == {"moments": []}, "这段对话开在 AI Studio"

    everywhere = _command_hook(client, workspace, project, moment="after_tool")
    assert client.get("/api/agent/hooks/moments", headers=turn).json() == {"moments": ["after_tool"]}
    off = client.put(f"/api/workspaces/{workspace}/agent-hooks/{everywhere['id']}/enabled", json={"enabled": False})
    assert off.status_code == 200 and off.json()["enabled"] is False
    assert client.get("/api/agent/hooks/moments", headers=turn).json() == {"moments": []}

    assert client.delete(f"/api/workspaces/{workspace}/agent-hooks/{hook['id']}").status_code == 204
    assert [one["id"] for one in client.get(f"/api/workspaces/{workspace}/agent-hooks").json()] == [everywhere["id"]]
    _stream_reset(session)
    assert _fire(client, turn, "host_edit_file", {"path": "main.py"})["blocked"] is False
    assert _hook_rows(session) == []


def test_turn_start的输出进这一轮的提示_turn_end在答完之后跑_两行都随这一轮落库(project: Path, monkeypatch) -> None:
    seen: dict = {}

    def fake_run_turn(adapter, *, prompt, **_):
        seen["prompt"] = prompt
        return TurnResult(text="好的,改完了")

    use_fake_turn_runtime(monkeypatch, run=fake_run_turn)
    client = fresh_client()
    _configured()
    workspace, session, _ = _conversation(client)
    _command_hook(client, workspace, project, moment="turn_start", command=f"{sys.executable} -c 'print(\"今天冻结发布\")'")
    record = "import json, sys, pathlib; pathlib.Path('end.json').write_text(sys.stdin.read())"
    _command_hook(client, workspace, project, moment="turn_end", command=f"{sys.executable} -c \"{record}\"")

    sent = client.post(f"/api/agent/sessions/{session}/messages", json={"content": "把 util 改一下"})
    assert sent.status_code == 200, sent.text
    assert host.wait_for_idle_turns()

    assert seen["prompt"].startswith("把 util 改一下")
    assert '<hook_output name="守着 main">\n今天冻结发布\n</hook_output>' in seen["prompt"]
    with SessionLocal() as db:
        messages = db.query(AgentMessage).filter(AgentMessage.session_id == session).order_by(AgentMessage.created_at).all()
        user_message, reply = messages[0], messages[-1]
        assert user_message.content == "把 util 改一下", "存下的那条用户消息不带 hook 的话"
        rows = [item["hook"] for item in reply.payload["timeline"] if item["type"] == "hook"]
    assert [(row["moment"], row["status"]) for row in rows] == [("turn_start", "ok"), ("turn_end", "ok")]
    ended = json.loads((project / "end.json").read_text())
    assert ended["hook_event_name"] == "turn_end" and ended["last_assistant_message"] == "好的,改完了"

    #: 导出(ADR 0126 决定 3)里同样有这两行 —— 回看一轮做过什么,规矩做的事也算。
    lines = client.get(f"/api/agent/sessions/{session}/export?format=jsonl").text.splitlines()
    exported = [step for line in lines for step in json.loads(line).get("steps", []) if step["kind"] == "hook"]
    assert [(step["moment"], step["status"], step["label"]) for step in exported] == [
        ("turn_start", "ok", "守着 main"), ("turn_end", "ok", "守着 main"),
    ]
    assert exported[0]["output"] == "今天冻结发布"
    markdown = client.get(f"/api/agent/sessions/{session}/export?format=markdown").text
    assert "**hook · 守着 main**" in markdown and "今天冻结发布" in markdown


def test_工作流动作_替建它的人起一次运行_入参按开始节点声明的名字给(project: Path, monkeypatch) -> None:
    started: list[dict] = []

    def fake_start(db, workflow, *, created_by, params=None, job=None, **_):
        started.append({"workflow": workflow.id, "created_by": created_by, "params": params, "job": job.id})
        return job

    monkeypatch.setattr("app.domain.workflows.engine.start_workflow_job", fake_start)
    client = fresh_client()
    workspace, session, turn = _conversation(client)
    other_workspace = client.post("/api/workspaces", json={"name": "Other"}).json()["id"]
    with SessionLocal() as db:
        graph = {"nodes": [{"id": "s", "type": "start", "config": {"params": {"hook_input": "", "tool_name": ""}}}], "edges": []}
        mine = Workflow(workspace_id=workspace, name="记一笔", graph=graph)
        theirs = Workflow(workspace_id=other_workspace, name="别处的", graph=graph)
        db.add_all([mine, theirs])
        db.commit()
        mine_id, theirs_id = mine.id, theirs.id

    wrong = client.post(f"/api/workspaces/{workspace}/agent-hooks", json={
        "label": "x", "moment": "after_tool", "action": "workflow", "workflow_id": theirs_id,
    })
    assert wrong.status_code == 422, "只能选这个工作区里的工作流"
    created = client.post(f"/api/workspaces/{workspace}/agent-hooks", json={
        "label": "记一笔", "moment": "after_tool", "action": "workflow", "workflow_id": mine_id,
    })
    assert created.status_code == 201, created.text
    assert created.json()["workflow_name"] == "记一笔" and created.json()["command"] == ""

    _stream_reset(session)
    response = client.post("/api/agent/hooks/fire", headers=turn, json={
        "moment": "after_tool", "tool_name": "host_edit_file", "tool_call_id": "c", "tool_input": {"path": "a.py"},
        "tool_response": "ok",
    })
    assert response.json()["blocked"] is False
    (run,) = started
    assert run["workflow"] == mine_id
    assert set(run["params"]) == {"hook_input", "tool_name"}, "没声明的入参不给"
    assert run["params"]["tool_name"] == "host_edit_file"
    assert json.loads(run["params"]["hook_input"])["tool_response"] == "ok"
    (row,) = _hook_rows(session)
    assert row["status"] == "started" and row["job_id"] == run["job"], "工具时刻起了就走,不等它跑完"
