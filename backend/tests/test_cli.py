"""命令行(ADR 0125 决定 5):真起一个后端,命令行从进程外连进来 —— 和装在用户 PATH 里的 `mosael` 走同一条路。

- `agent run`:开对话、发一轮、跟着事件流打正文和工具、遇卡按应用的档位在终端里问或指去 Mosael;退出码就是结局
  (0 做完 / 1 失败 / 2 钥匙或作用域不对 / 3 被停 / 4 有卡没人批);`--json` 一行一个事件;
- `mcp`:stdio 桥,两种协议年代各走一遍,确认卡的表单穿过桥问到宿主那边;
- 打包版的入口认得这几条命令(`run_backend` 据 `COMMANDS` 判断「这是命令,不是起服务」)。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from typing import Any

import anyio
import mcp_types as types
import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client

from app import cli
from app.ai.sidecar.pi_client import SidecarError, TurnResult
from app.cli.agent_run import Printer
from app.core.db import SessionLocal
from app.db.models import AgentSession, ToolConfirmation, Workflow
from app.domain.agent import stream as agent_stream
from tests.test_agent_apps import _create, _workspace_of
from tests.test_agent_queue import _session
from tests.turn_runtime_fake import use_fake_turn_runtime
from tests.util import fresh_client

# ---------- 辅助 ----------


def _token(client, *, scopes=("agent:run",), approves=()) -> tuple[str, str]:
    ws = _workspace_of(_session(client))
    created = _create(client, ws, scopes=scopes, approves=approves)
    assert created.status_code == 201, created.text
    return created.json()["token"], ws


def _turn(*, text: str = "做好了", card: bool = False, result: TurnResult | None = None, fail: bool = False):
    """假的一轮:(可选)开一张卡、等它有结局(最多 3 秒),说一句话收尾 —— 收尾走真的那条路(事件流会 done)。"""

    def run(_adapter: str, **kwargs: Any) -> TurnResult:
        session_id = kwargs["session_key"]
        if card:
            with SessionLocal() as db:
                session = db.get(AgentSession, session_id)
                row = ToolConfirmation(workspace_id=session.workspace_id, tool="create_workflow", permission="edit",
                                       summary="建工作流", payload={"name": "命令行建的"}, session_id=session_id,
                                       requested_by="pi-agent")
                db.add(row)
                db.commit()
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    db.refresh(row)
                    if row.status != "pending":
                        break
                    time.sleep(0.05)
        if fail:
            raise SidecarError("上游断线")
        agent_stream._stream_append(session_id, text)
        return result or TurnResult(text=text)

    return run


def _run(live_backend: str, token: str | None, *argv: str, monkeypatch, capsys) -> tuple[int, str]:
    if token is None:
        monkeypatch.delenv("MOSAEL_TOKEN", raising=False)
    else:
        monkeypatch.setenv("MOSAEL_TOKEN", token)
    try:
        code = cli.main(["agent", "run", *argv, "--url", live_backend])
    except SystemExit as exc:  # 用法错误(argparse 的 parser.exit)
        code = int(exc.code or 0)
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def _events(output: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in output.splitlines() if line.startswith("{")]


# ---------- agent run ----------


def test_做完了_退出码0_正文与结局都打出来(live_backend, monkeypatch, capsys) -> None:
    use_fake_turn_runtime(monkeypatch, run=_turn(text="素材整理好了"))
    token, ws = _token(fresh_client())
    code, out = _run(live_backend, token, "整理一下素材", monkeypatch=monkeypatch, capsys=capsys)
    assert code == 0, out
    assert "素材整理好了" in out
    with SessionLocal() as db:
        session = db.query(AgentSession).filter_by(workspace_id=ws).order_by(AgentSession.created_at.desc()).first()
        assert session.title.endswith("整理一下素材"), "对话开在应用的工作区里,标题是「应用:任务」"


def test_json_一行一个事件_结局里有退出码和答复(live_backend, monkeypatch, capsys) -> None:
    use_fake_turn_runtime(monkeypatch, run=_turn(text="好了"))
    token, _ = _token(fresh_client())
    code, out = _run(live_backend, token, "x", "--json", monkeypatch=monkeypatch, capsys=capsys)
    events = _events(out)
    assert code == 0
    assert events[0]["event"] == "session"
    assert "".join(event["delta"] for event in events if event["event"] == "text") == "好了"
    assert events[-1] | {"session_id": None} == {
        "event": "done", "outcome": "done", "exit_code": 0, "session_id": None, "reply": "好了", "cards": [],
    }


@pytest.mark.parametrize(
    ("turn", "expected"),
    [
        (_turn(fail=True), 1),
        (_turn(text="", result=TurnResult(text="", aborted=True)), 3),
    ],
    ids=["失败", "被停"],
)
def test_失败与被停各有退出码(live_backend, monkeypatch, capsys, turn, expected) -> None:
    use_fake_turn_runtime(monkeypatch, run=turn)
    token, _ = _token(fresh_client())
    code, out = _run(live_backend, token, "x", "--json", monkeypatch=monkeypatch, capsys=capsys)
    assert code == expected, out
    assert _events(out)[-1]["exit_code"] == expected


def test_档位勾过_终端里问_同意就执行_留痕是这个应用(live_backend, monkeypatch, capsys) -> None:
    use_fake_turn_runtime(monkeypatch, run=_turn(card=True))
    monkeypatch.setattr(Printer, "ask", lambda self, question: True)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    token, ws = _token(fresh_client(), scopes=("agent:run", "cards:approve"), approves=("edit",))
    code, out = _run(live_backend, token, "建个工作流", "--json", monkeypatch=monkeypatch, capsys=capsys)
    assert code == 0, out
    assert [event["status"] for event in _events(out) if event["event"] == "card_decided"] == ["executed"]
    with SessionLocal() as db:
        card = db.query(ToolConfirmation).filter_by(workspace_id=ws, tool="create_workflow").one()
        assert (card.status, card.decision_mode) == ("executed", "host")
        assert db.query(Workflow).filter_by(workspace_id=ws, name="命令行建的").count() == 1


@pytest.mark.parametrize(
    ("scopes", "approves", "argv"),
    [
        (("agent:run", "cards:approve"), ("ai-cost",), ()),  # 档位没勾
        (("agent:run",), (), ()),  # 没有「替我确认」
        (("agent:run", "cards:approve"), ("edit",), ("--no-input",)),  # 不让问
    ],
    ids=["档位没勾", "不能代批", "不让问"],
)
def test_不问的卡指去Mosael_没人批就是退出码4(live_backend, monkeypatch, capsys, scopes, approves, argv) -> None:
    use_fake_turn_runtime(monkeypatch, run=_turn(card=True))
    asked: list[str] = []
    monkeypatch.setattr(Printer, "ask", lambda self, question: asked.append(question) or True)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    token, _ = _token(fresh_client(), scopes=scopes, approves=approves)
    code, out = _run(live_backend, token, "建个工作流", "--json", *argv, monkeypatch=monkeypatch, capsys=capsys)
    assert asked == [], "问了也批不了、或说了不让问的,不问"
    assert any(event["event"] == "card_waiting" for event in _events(out))
    assert code == 4, out
    assert [card["status"] for card in _events(out)[-1]["cards"]] == ["expired"], "这一轮结束,没人批的卡随之作废"


def test_钥匙不对或作用域不够_退出码2(live_backend, monkeypatch, capsys) -> None:
    client = fresh_client()
    assert _run(live_backend, None, "x", monkeypatch=monkeypatch, capsys=capsys)[0] == 2
    code, out = _run(live_backend, "mosael_app_nope", "x", monkeypatch=monkeypatch, capsys=capsys)
    assert code == 2 and "MOSAEL_TOKEN" in out
    tools_only, _ = _token(client, scopes=("tools:call",))
    assert _run(live_backend, tools_only, "x", monkeypatch=monkeypatch, capsys=capsys)[0] == 2


# ---------- mcp(stdio 桥) ----------


@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
def test_stdio桥_两种协议都通_确认卡穿过桥问到宿主(live_backend, mode) -> None:
    client = fresh_client()
    token, ws = _token(client, scopes=("tools:call", "cards:approve"), approves=("edit",))
    env = {**os.environ, "MOSAEL_TOKEN": token, "MOSAEL_BACKEND_URL": live_backend}
    server = StdioServerParameters(command=sys.executable, args=["-m", "app.cli", "mcp"], env=env, cwd=os.getcwd())
    asked: list[str] = []

    async def elicit(_context: Any, params: types.ElicitRequestParams) -> types.ElicitResult:
        asked.append(params.message)
        return types.ElicitResult(action="accept")

    async def go() -> tuple[set[str], types.CallToolResult]:
        async with Client(stdio_client(server), mode=mode, elicitation_callback=elicit) as mcp:
            names = {tool.name for tool in (await mcp.list_tools()).tools}
            return names, await mcp.call_tool("create_workflow", {"name": "桥上建的"})

    names, result = anyio.run(go)
    assert "create_workflow" in names
    assert result.structured_content["status"] == "executed", result.content
    assert len(asked) == 1
    with SessionLocal() as db:
        assert db.query(Workflow).filter_by(workspace_id=ws, name="桥上建的").count() == 1


def test_打包版入口认得这几条命令() -> None:
    assert {"agent", "mcp", "reset-password", "feishu-worker", "check-film"} <= cli.COMMANDS
    out = subprocess.run([sys.executable, "-m", "app.cli", "agent", "run", "--help"], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0 and "MOSAEL_TOKEN" in out.stdout


def test_桥把新协议的版本抄成路由头_握手年代原样过() -> None:
    from mcp.shared.inbound import PROTOCOL_VERSION_META_KEY
    from mcp.shared.message import SessionMessage

    from app.cli.mcp_bridge import _routed

    modern = types.JSONRPCRequest(
        jsonrpc="2.0", id=1, method="tools/call",
        params={"name": "建工作流", "arguments": {}, "_meta": {PROTOCOL_VERSION_META_KEY: "2026-07-28"}},
    )
    headers = _routed(SessionMessage(modern)).metadata.headers
    assert headers["mcp-protocol-version"] == "2026-07-28"
    assert headers["mcp-method"] == "tools/call"
    assert headers["mcp-name"] != "建工作流" and headers["mcp-name"], "非 ASCII 的名字按协议编码,不原样进头"
    legacy = SessionMessage(types.JSONRPCRequest(jsonrpc="2.0", id=2, method="tools/list", params={}))
    assert _routed(legacy) is legacy
