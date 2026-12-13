"""超长工具结果落盘与回查(ADR 0126 决定 6)。

sidecar 把太长的结果交来存盘(`POST /api/agent/tool-results`),模型用 `read_tool_result` 按行号或关键词翻。
存在哪段对话、从哪段对话读，都由**凭据**认出来 —— 拿着别的对话的 result_id 读不到。
"""

from __future__ import annotations

from app.core.db import SessionLocal
from app.core.security import mint_service_session
from app.db.models import User
from app.domain.agent import tool_results
from tests.util import fresh_client


def _session(client, title: str = "T") -> dict:
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()
    return client.post(
        "/api/agent/sessions", json={"home": {"kind": "studio"}, "workspace_id": workspace["id"], "title": title}
    ).json()


def _turn_token(session_id: str) -> str:
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "tester").one()
        return mint_service_session(db, user.id, agent_session_id=session_id)


def _numbered(count: int) -> str:
    return "\n".join(f"row {number}: {'needle' if number == 4321 else 'hay'}" for number in range(1, count + 1))


def test_a_turn_stores_a_long_result_and_reads_it_back_by_line_and_by_pattern() -> None:
    client = fresh_client()
    session = _session(client)
    client.headers["Authorization"] = f"Bearer {_turn_token(session['id'])}"
    text = _numbered(5000)

    stored = client.post("/api/agent/tool-results", json={"text": text})
    assert stored.status_code == 200, stored.text
    body = stored.json()
    assert body["chars"] == len(text) and body["lines"] == 5000

    page = client.post(
        "/api/agent/tools/read_tool_result",
        json={"arguments": {"result_id": body["result_id"], "offset": 10, "limit": 3}},
    ).json()["result"]
    assert page["text"] == "10\trow 10: hay\n11\trow 11: hay\n12\trow 12: hay"
    assert page["next_offset"] == 13 and page["total_lines"] == 5000

    found = client.post(
        "/api/agent/tools/read_tool_result",
        json={"arguments": {"result_id": body["result_id"], "pattern": "NEEDLE"}},
    ).json()["result"]
    assert found["matches"] == 1
    assert found["text"].splitlines() == [f"{n}\trow {n}: {'needle' if n == 4321 else 'hay'}" for n in range(4319, 4324)]


def test_one_reply_never_carries_more_than_the_read_budget() -> None:
    session_id = "budget-session"
    stored = tool_results.store(session_id, "\n".join("x" * 500 for _ in range(100)))
    page = tool_results.read_lines(session_id, stored.result_id, offset=1, limit=100)
    assert len(page["text"]) <= tool_results.READ_CHARS
    assert page["next_offset"] is not None and page["next_offset"] > 1

    #: 压成一行的大 JSON:只截这一行并标明，不能拿半行冒充全部。
    one_line = tool_results.store(session_id, "y" * 50_000)
    single = tool_results.read_lines(session_id, one_line.result_id)
    assert len(single["text"]) <= tool_results.READ_CHARS
    assert "line 1 truncated, 50,000 chars" in single["text"]
    assert single["next_offset"] is None
    tool_results.clear_session_files(session_id)


def test_separate_matches_are_split_like_grep_context() -> None:
    session_id = "grep-session"
    stored = tool_results.store(session_id, "\n".join(["hit", *["-"] * 10, "hit"]))
    found = tool_results.search(session_id, stored.result_id, "hit")
    assert found["matches"] == 2
    assert found["text"].splitlines() == ["1\thit", "2\t-", "3\t-", "--", "10\t-", "11\t-", "12\thit"]
    tool_results.clear_session_files(session_id)


def test_another_conversation_cannot_read_the_result() -> None:
    client = fresh_client()
    mine = _session(client, "mine")
    other = _session(client, "other")
    client.headers["Authorization"] = f"Bearer {_turn_token(mine['id'])}"
    result_id = client.post("/api/agent/tool-results", json={"text": "secret"}).json()["result_id"]

    client.headers["Authorization"] = f"Bearer {_turn_token(other['id'])}"
    response = client.post("/api/agent/tools/read_tool_result", json={"arguments": {"result_id": result_id}})
    #: 入参说不通的工具错误作为 `{error}` 交还给模型(它读到会自己改),不是 HTTP 错误。
    assert response.status_code == 200, response.text
    assert result_id in response.json()["error"]
    assert "secret" not in response.text


def test_a_login_token_has_no_conversation_to_store_into() -> None:
    client = fresh_client()
    response = client.post("/api/agent/tool-results", json={"text": "x"})
    assert response.status_code == 403


def test_deleting_the_conversation_deletes_its_stored_results() -> None:
    client = fresh_client()
    session = _session(client)
    login = client.headers["Authorization"]
    client.headers["Authorization"] = f"Bearer {_turn_token(session['id'])}"
    client.post("/api/agent/tool-results", json={"text": "kept until the conversation goes"})
    assert tool_results.session_dir(session["id"]).is_dir()

    client.headers["Authorization"] = login
    assert client.delete(f"/api/agent/sessions/{session['id']}").status_code in (200, 204)
    assert not tool_results.session_dir(session["id"]).exists()
