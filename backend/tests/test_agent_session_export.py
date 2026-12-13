"""导出一段对话(ADR 0126 决定 3):`jsonl` 给机器读,`markdown` 给人读。

钉住的是**导出里有什么、没有什么**:
- 有:消息、每轮的步骤(思考 / 正文 / 工具,原样顺序;子智能体的步骤挂在派它的那一步下面)、工具参数原样、
  结果的摘要、开过的卡和结局、每轮用量与记的账(各记在实际用的模型上);
- 没有:`adapter_state`(模型内部格式)、还在写的草稿、结果里的 `details`;
- 看得见这段对话就导得出(共享来的也行),看不见就 404。
"""

from __future__ import annotations

import json
from urllib.parse import unquote

from fastapi.testclient import TestClient

from app.core.db import SessionLocal
from app.db.models import AgentMessage, AgentSession, ProviderUsageEvent, ToolConfirmation, User
from app.domain.agent.export.records import RESULT_TEXT_LIMIT
from tests.util import fresh_client, second_client

SECRET_STATE = "模型内部状态-不该出现在导出里"
LONG_RESULT = "网页正文 " * 1000  # 远超 RESULT_TEXT_LIMIT
FENCE_IN_RESULT = "前面\n```\n里面还有一个围栏\n```\n后面"


def _seeded(client: TestClient, workspace: str) -> str:
    """一段做过事的对话:一问一答,答里有思考、两次工具调用(一次过了卡、一次派了子智能体)、用量和两笔账。"""
    sid = client.post(
        "/api/agent/sessions", json={"home": {"kind": "studio"}, "workspace_id": workspace, "title": "整理素材/第一批"}
    ).json()["id"]
    with SessionLocal() as db:
        session = db.get(AgentSession, sid)
        session.adapter_state = [{"role": "user", "content": SECRET_STATE}]
        owner = db.query(User).filter(User.username == "tester").one()
        db.add(AgentMessage(session_id=sid, role="user", content="把这批素材按场景分好"))
        db.flush()
        answer = AgentMessage(
            session_id=sid,
            role="assistant",
            content="分好了,共三组。",
            payload={
                "timeline": [
                    {"type": "thinking", "text": "先看看有哪些素材", "done": True, "duration_seconds": 2.5},
                    {"type": "tool", "tool": {
                        "id": "call-search", "name": "web_fetch", "args": {"url": "https://example.com/a"}, "status": "done",
                        "usage": {"duration_seconds": 1.2},
                        "result": {"content": [{"type": "text", "text": LONG_RESULT}, {"type": "image", "data": "AAAA"}],
                                   "details": {"internal": "界面用的附件"}},
                    }},
                    {"type": "tool", "tool": {
                        "id": "call-sub", "name": "run_subagent", "args": {"task": "看完 40 个素材"}, "status": "done",
                        "result": {"content": [{"type": "text", "text": FENCE_IN_RESULT}]},
                    }},
                    {"type": "subtool", "parent_id": "call-sub", "tool": {
                        "id": "sub-1", "name": "list_assets", "args": {"limit": 40}, "status": "done",
                        "result": {"content": [{"type": "text", "text": "40 个"}]},
                    }},
                    {"type": "text", "text": "分好了,共三组。"},
                ],
                "usage": {"duration_seconds": 12.3, "metering": {
                    "input_tokens": 1200, "output_tokens": 300, "cache_read_tokens": 800, "requests": 3}},
            },
        )
        db.add(answer)
        db.add(AgentMessage(session_id=sid, role="assistant", content="写了一半", payload={"streaming": True}))
        db.flush()
        db.add(ToolConfirmation(
            workspace_id=workspace, session_id=sid, tool_call_id="call-search", tool="web_fetch", permission="external",
            summary="打开 example.com", payload={"url": "https://example.com/a"}, status="executed", decision_mode="manual",
            decided_by=owner.id,
        ))
        db.add(ToolConfirmation(
            workspace_id=workspace, session_id=sid, tool="browser_open", permission="edit",
            summary="打开一个网页", payload={"url": "https://example.com/b"}, status="rejected",
        ))
        for operation, model in (("agent_turn", "big-model"), ("agent_subagent", "cheap-model")):
            db.add(ProviderUsageEvent(
                workspace_id=workspace, user_id=owner.id, provider="openai", model=model, capability="chat",
                operation=operation, agent_message_id=answer.id, units={"input_tokens": 100},
                cost_micros=12_000, currency="USD", cost_confidence="estimated",
                idempotency_key=f"agent-message:{answer.id}:{operation}",
            ))
        db.commit()
    return sid


def _client() -> tuple[TestClient, str]:
    client = fresh_client()
    return client, client.post("/api/workspaces", json={"name": "W"}).json()["id"]


def test_jsonl_carries_the_whole_process_and_nothing_internal():
    client, workspace = _client()
    sid = _seeded(client, workspace)
    res = client.get(f"/api/agent/sessions/{sid}/export", params={"format": "jsonl"})
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("application/x-ndjson")
    assert SECRET_STATE not in res.text
    assert "界面用的附件" not in res.text  # details 不导出
    assert "写了一半" not in res.text  # 还在写的草稿不导出

    records = [json.loads(line) for line in res.text.splitlines()]
    session = records[0]
    assert session["type"] == "session" and session["format"] == "mosael.agent-session/1"
    assert session["title"] == "整理素材/第一批"

    messages = [record for record in records if record["type"] == "message"]
    assert [message["role"] for message in messages] == ["user", "assistant"]
    answer = messages[1]
    assert [step["kind"] for step in answer["steps"]] == ["thinking", "tool", "tool", "text"]
    fetched, delegated = answer["steps"][1], answer["steps"][2]
    #: 参数原样;结果只留摘要:文字截断(记下原长)、图片只记张数。
    assert fetched["args"] == {"url": "https://example.com/a"}
    assert len(fetched["result"]["text"]) == RESULT_TEXT_LIMIT
    assert fetched["result"]["truncated_from"] == len(LONG_RESULT.rstrip("\n"))
    assert fetched["result"]["images"] == 1
    #: 卡挂在开它的那一步上,结局和怎么过的都在。
    assert fetched["confirmation"]["status"] == "executed"
    assert fetched["confirmation"]["decision_mode"] == "manual"
    #: 子智能体的步骤挂在派它的那一步下面,不和主智能体的步骤混在一层。
    assert [step["name"] for step in delegated["steps"]] == ["list_assets"]
    #: 用量与两笔账,各记在实际用的模型上。
    assert answer["usage"]["tokens"]["cache_read_tokens"] == 800
    assert [(bill["operation"], bill["model"]) for bill in answer["billing"]] == [
        ("agent_turn", "big-model"), ("agent_subagent", "cheap-model"),
    ]
    assert answer["billing"][0]["cost"] == 0.012

    #: 没挂在任何一步上的卡单独成行。
    loose = [record for record in records if record["type"] == "confirmation"]
    assert [(card["tool"], card["status"]) for card in loose] == [("browser_open", "rejected")]


def test_markdown_reads_as_one_page():
    client, workspace = _client()
    sid = _seeded(client, workspace)
    res = client.get(f"/api/agent/sessions/{sid}/export", params={"format": "markdown"}, headers={"Accept-Language": "zh-CN"})
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("text/markdown")
    page = res.text
    assert page.startswith("# 整理素材/第一批\n")
    assert SECRET_STATE not in page
    assert "**`web_fetch`**" in page and "↳ **`list_assets`**" in page
    assert "确认卡「打开 example.com」:已批准并执行(人点的)" in page
    assert "big-model(这一轮)" in page and "cheap-model(子智能体)" in page
    #: 结果里自带 ``` 时,外面那层围栏要更长,否则块被截断。
    assert "````\n" + FENCE_IN_RESULT + "\n````" in page


def test_the_file_is_named_after_the_conversation():
    client, workspace = _client()
    sid = _seeded(client, workspace)
    disposition = client.get(f"/api/agent/sessions/{sid}/export", params={"format": "jsonl"}).headers["content-disposition"]
    assert disposition.startswith("attachment;")
    utf8_name = unquote(disposition.split("filename*=UTF-8''", 1)[1])
    #: 标题里文件系统不认的「/」换成空格,后面跟建的日期。
    assert utf8_name.startswith("整理素材 第一批 ") and utf8_name.endswith(".jsonl")


def test_whoever_can_read_it_can_export_it():
    owner, workspace = _client()
    mate = second_client("mate")
    owner.post(f"/api/workspaces/{workspace}/invitations", json={"username": "mate", "role": "editor"})
    invitation = mate.get("/api/invitations").json()["invitations"][0]
    mate.post(f"/api/invitations/{invitation['id']}/accept")
    sid = _seeded(owner, workspace)

    assert mate.get(f"/api/agent/sessions/{sid}/export").status_code == 404  # 没共享:看不见就不存在
    owner.post(f"/api/shares/agent_session/{sid}", json={"workspace_id": workspace})
    assert mate.get(f"/api/agent/sessions/{sid}/export").status_code == 200


def test_an_unknown_format_is_refused():
    client, workspace = _client()
    sid = _seeded(client, workspace)
    assert client.get(f"/api/agent/sessions/{sid}/export", params={"format": "pdf"}).status_code == 422
