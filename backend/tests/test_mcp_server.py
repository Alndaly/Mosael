"""MCP 服务端(ADR 0125 决定 3 + 4):真起一个 uvicorn,用官方 SDK 的客户端连 `/mcp`,两种协议年代各走一遍。

- 只认外部应用的令牌,别的一律 401;
- 工具层给的是对外清单,带 `agent:run` 的多一个 `mosael_agent`;
- 工具里碰到的工作区只有应用那一个(限定跟着处理函数进了线程);
- 开了卡:能交给宿主的人就问 —— 同意就执行、拒绝就不做,留痕 `host` + 哪个应用;档位没勾、客户端不会弹表单的,卡留在 Mosael 里;
- 新协议(2026-07-28)走「回 InputRequiredResult、客户端重发」,旧协议在调用中途发 `elicitation/create`,结果一样;
- `mosael_agent` 把任务交给 Mosael 的智能体,等这一轮做完回它的答复;这一轮里开的卡同样交给宿主的人。
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import asynccontextmanager
from typing import Any

import anyio
import httpx
import httpx2
import mcp_types as types
import pytest
import uvicorn
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.core.db import SessionLocal
from app.db.models import AgentMessage, AgentSession, ToolConfirmation, Workflow
from app.main import app
from app.mcp import approval
from tests.test_agent_apps import _create, _workspace_of
from tests.test_agent_queue import _session
from tests.util import free_port, fresh_client

#: 两种协议年代:旧的握手(请求中途问),新的按版本直接用(回 InputRequiredResult、客户端重发)。
ERAS = ["legacy", "2026-07-28"]


@pytest.fixture
def base_url() -> Iterator[str]:
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=free_port(), log_level="warning", lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{server.config.port}"
    finally:
        server.should_exit = True
        thread.join(timeout=15)


def _app(client, *, scopes=("tools:call",), approves=()) -> tuple[str, str]:
    """建一个应用,回 (令牌, 它的工作区)。"""
    ws = _workspace_of(_session(client))
    created = _create(client, ws, scopes=scopes, approves=approves)
    assert created.status_code == 201, created.text
    return created.json()["token"], ws


@asynccontextmanager
async def _connect(base_url: str, token: str, *, mode: str, answer: str | None = "accept", asked: list[str] | None = None):
    """连上 `/mcp`。`answer`:宿主的人怎么答(accept / decline / cancel);None = 这个客户端不会弹表单。"""

    async def elicit(_context: Any, params: types.ElicitRequestParams) -> types.ElicitResult:
        if asked is not None:
            asked.append(params.message)
        return types.ElicitResult(action=answer)

    http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=30)
    transport = streamable_http_client(f"{base_url}/mcp", http_client=http)
    async with Client(transport, mode=mode, elicitation_callback=elicit if answer else None) as client:
        yield client


def _run(coro_fn) -> Any:
    return anyio.run(coro_fn)


def _workflow_card(ws: str) -> ToolConfirmation:
    with SessionLocal() as db:
        card = db.query(ToolConfirmation).filter_by(workspace_id=ws, tool="create_workflow").one()
        db.expunge(card)
        return card


# ---------- 认人 ----------


def test_只认外部应用的令牌_吊销了下一次就不认(base_url) -> None:
    client = fresh_client()
    login = client.headers["Authorization"]
    token, ws = _app(client)
    revoked = _create(client, ws, scopes=("tools:call",)).json()
    assert client.delete(f"/api/agent-apps/{revoked['id']}").status_code == 204
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}

    def post(authorization: str | None) -> httpx.Response:
        headers = {"Authorization": authorization} if authorization else {}
        return http.post(f"{base_url}/mcp", json=body, headers=headers)

    with httpx.Client(timeout=10, trust_env=False) as http:
        assert post(None).status_code == 401
        assert post("Bearer nope").status_code == 401
        refused = post(login)
        assert refused.status_code == 401, "登录令牌不认:MCP 这条入口只给外部应用(哪怕这个人建过应用)"
        assert refused.headers["www-authenticate"].startswith("Bearer")
        assert post(f"Bearer {revoked['token']}").status_code == 401
        assert post(f"Bearer {token}").status_code != 401, "没吊销的应用令牌认"


# ---------- 工具层 ----------


@pytest.mark.parametrize("mode", ERAS)
def test_清单是对外清单_有agent_run才有mosael_agent(base_url, mode) -> None:
    client = fresh_client()
    tools_only, _ = _app(client)
    both, _ = _app(client, scopes=("tools:call", "agent:run"))

    async def names(token: str) -> set[str]:
        async with _connect(base_url, token, mode=mode) as mcp:
            return {tool.name for tool in (await mcp.list_tools()).tools}

    listed = _run(lambda: names(tools_only))
    assert {"list_assets", "create_workflow"} <= listed
    assert not listed & {"host_read_file", "ask_user", "mosael_agent"}
    assert "mosael_agent" in _run(lambda: names(both))


def test_工具里只看得见应用的工作区_只给内部的工具调不了(base_url) -> None:
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "另一个"})
    token, ws = _app(client)

    async def go() -> tuple[types.CallToolResult, types.CallToolResult]:
        async with _connect(base_url, token, mode="legacy") as mcp:
            return await mcp.call_tool("list_workspaces", {}), await mcp.call_tool("host_trusted_dirs", {})

    listed, internal = _run(go)
    assert not listed.is_error
    assert [one["id"] for one in listed.structured_content["result"]] == [ws]
    assert internal.is_error and "host_trusted_dirs" in internal.content[0].text


@pytest.mark.parametrize("mode", ERAS)
def test_开卡交给宿主的人_同意就执行_留痕记下是哪个应用(base_url, mode) -> None:
    client = fresh_client()
    token, ws = _app(client, approves=("edit",), scopes=("tools:call", "cards:approve"))
    asked: list[str] = []

    async def go() -> types.CallToolResult:
        async with _connect(base_url, token, mode=mode, asked=asked) as mcp:
            return await mcp.call_tool("create_workflow", {"name": "宿主批的"})

    result = _run(go)
    assert not result.is_error, result.content
    assert result.structured_content["status"] == "executed"
    assert len(asked) == 1, "每张卡只问一次"
    card = _workflow_card(ws)
    assert (card.status, card.decision_mode) == ("executed", "host")
    assert card.decided_via is not None
    with SessionLocal() as db:
        assert db.query(Workflow).filter_by(workspace_id=ws, name="宿主批的").count() == 1


@pytest.mark.parametrize("mode", ERAS)
def test_宿主的人拒绝就不做(base_url, mode) -> None:
    client = fresh_client()
    token, ws = _app(client, approves=("edit",), scopes=("tools:call", "cards:approve"))

    async def go() -> types.CallToolResult:
        async with _connect(base_url, token, mode=mode, answer="decline") as mcp:
            return await mcp.call_tool("create_workflow", {"name": "不要"})

    result = _run(go)
    assert result.structured_content["status"] == "rejected"
    assert _workflow_card(ws).decision_mode == "host"


@pytest.mark.parametrize(
    ("scopes", "approves", "answer"),
    [
        (("tools:call", "cards:approve"), ("ai-cost",), "accept"),  # 档位没勾
        (("tools:call",), (), "accept"),  # 没有「替我确认」
        (("tools:call", "cards:approve"), ("edit",), None),  # 客户端不会弹表单
    ],
)
def test_问了也批不了的卡留在Mosael里等人(base_url, scopes, approves, answer) -> None:
    client = fresh_client()
    token, ws = _app(client, scopes=scopes, approves=approves)
    asked: list[str] = []

    async def go() -> types.CallToolResult:
        async with _connect(base_url, token, mode="legacy", answer=answer, asked=asked) as mcp:
            return await mcp.call_tool("create_workflow", {"name": "等人"})

    result = _run(go)
    assert not result.is_error
    assert result.structured_content["status"] == "pending"
    assert result.structured_content["confirmation_id"] == _workflow_card(ws).id
    assert asked == [], "批不了的不问"
    assert _workflow_card(ws).status == "pending"


# ---------- 智能体层 ----------


def _fake_turn(monkeypatch, *, open_card: bool = False) -> None:
    """这一轮不连模型:(可选)开一张卡、等它有结局,然后说一句话收尾。"""
    from app.domain.agent import host

    def run(session_id: str, _prompt: str, _token: str, **_kwargs: Any) -> None:
        with SessionLocal() as db:
            session = db.get(AgentSession, session_id)
            if open_card:
                card = ToolConfirmation(workspace_id=session.workspace_id, tool="create_workflow", permission="edit",
                                        summary="卡", payload={"name": "回合里建的"}, session_id=session_id,
                                        requested_by="pi-agent")
                db.add(card)
                db.commit()
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    db.refresh(card)
                    if card.status != "pending":
                        break
                    time.sleep(0.05)
            db.add(AgentMessage(session_id=session_id, role="assistant", content="做好了"))
            session.status = "idle"
            db.commit()

    monkeypatch.setattr(host, "_run_turn_thread", run)


def test_交给智能体_等这一轮做完回它的答复(base_url, monkeypatch) -> None:
    _fake_turn(monkeypatch)
    client = fresh_client()
    token, ws = _app(client, scopes=("agent:run",))

    async def go() -> types.CallToolResult:
        async with _connect(base_url, token, mode="legacy") as mcp:
            return await mcp.call_tool("mosael_agent", {"task": "整理一下素材"})

    result = _run(go)
    assert not result.is_error, result.content
    assert (result.structured_content["status"], result.structured_content["reply"]) == ("done", "做好了")
    with SessionLocal() as db:
        session = db.get(AgentSession, result.structured_content["session_id"])
        assert session.workspace_id == ws, "对话开在应用的工作区里,AI Studio 里看得见"


@pytest.mark.parametrize("mode", ERAS)
def test_这一轮里开的卡也交给宿主的人(base_url, monkeypatch, mode) -> None:
    _fake_turn(monkeypatch, open_card=True)
    client = fresh_client()
    token, ws = _app(client, scopes=("agent:run", "cards:approve"), approves=("edit",))

    async def go() -> types.CallToolResult:
        async with _connect(base_url, token, mode=mode) as mcp:
            return await mcp.call_tool("mosael_agent", {"task": "建一个工作流"})

    result = _run(go)
    assert result.structured_content["status"] == "done", result.content
    assert [action["status"] for action in result.structured_content["actions"]] == ["executed"]
    assert _workflow_card(ws).decision_mode == "host"


def test_没有agent_run就交不了(base_url) -> None:
    client = fresh_client()
    token, _ = _app(client)

    async def go() -> types.CallToolResult:
        async with _connect(base_url, token, mode="legacy") as mcp:
            return await mcp.call_tool("mosael_agent", {"task": "x"})

    assert _run(go).is_error


def test_request_state_只认这个工具自己开的卡(base_url) -> None:
    """`request_state` 是客户端回传的:拿一张卡的 id 配别的工具名重发,不认;卡也不会因此被批。"""
    client = fresh_client()
    token, ws = _app(client, approves=("edit",), scopes=("tools:call", "cards:approve"))

    async def go() -> types.CallToolResult:
        async with _connect(base_url, token, mode="2026-07-28", answer=None) as mcp:
            await mcp.call_tool("create_workflow", {"name": "等人"})
            accept = {approval.CARD_INPUT: types.ElicitResult(action="accept")}
            return await mcp.call_tool("list_assets", {}, request_state=_workflow_card(ws).id, input_responses=accept)

    assert _run(go).is_error
    assert _workflow_card(ws).status == "pending"
