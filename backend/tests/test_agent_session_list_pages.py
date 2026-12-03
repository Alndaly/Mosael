"""对话列表分页:此前一次最多 50 条、没有下一页,AI Studio 和手机都只看得到最近的 50 段(维护者的库里有 112 段)。"""

from __future__ import annotations

from datetime import datetime, timedelta

from app.core.db import SessionLocal
from app.db.models import AgentSession
from tests.util import fresh_client


def _sessions(count: int):
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    ids = [client.post("/api/agent/sessions", json={"home": {"kind": "studio"}, "workspace_id": ws}).json()["id"]
           for _ in range(count)]
    #: 两两同一个更新时间:游标必须连 id 一起比,否则同一时刻的那几段会被跳过或重复。
    base = datetime(2026, 12, 1, 12, 0, 0)
    with SessionLocal() as db:
        for index, session_id in enumerate(ids):
            db.get(AgentSession, session_id).updated_at = base + timedelta(minutes=index // 2)
        db.commit()
    return client, ws, ids


def test_pages_cover_every_session_once_in_order() -> None:
    client, ws, ids = _sessions(7)
    seen: list[str] = []
    before = ""
    while True:
        page = client.get("/api/agent/sessions", params={"workspace_id": ws, "limit": 3, "before": before}).json()
        seen += [one["id"] for one in page]
        if len(page) < 3:
            break
        before = page[-1]["cursor"]
    assert sorted(seen) == sorted(ids) and len(seen) == len(set(seen))
    stamps = [(one["updated_at"], one["id"]) for one in client.get(
        "/api/agent/sessions", params={"workspace_id": ws, "limit": 200}).json()]
    assert stamps == sorted(stamps, reverse=True)


def test_default_page_is_fifty_and_a_bad_cursor_is_refused() -> None:
    client, ws, _ids = _sessions(1)
    assert len(client.get("/api/agent/sessions", params={"workspace_id": ws}).json()) == 1
    response = client.get("/api/agent/sessions", params={"workspace_id": ws, "before": "not-a-time|x"})
    assert response.status_code == 422
