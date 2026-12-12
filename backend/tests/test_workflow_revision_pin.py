"""开跑前检查的是**钉住的那一版**,不是 current。"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.core.db import SessionLocal
from app.domain.workflows import create_workflow
from app.domain.workflows.errors import WorkflowDomainError
from app.domain.workflows.readiness import check_revision
from tests.util import fresh_client, user_id


def _valid_graph() -> dict:
    return {
        "nodes": [
            {"id": "start", "type": "start", "config": {}},
            {"id": "out", "type": "output", "config": {"values": {"ok": "yes"}}},
        ],
        "edges": [{"id": "e", "source": "start", "target": "out"}],
    }


def test_check_revision_uses_the_passed_graph_not_current() -> None:
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    with SessionLocal() as db:
        workflow = create_workflow(
            db, workspace_id=ws, name="钉住的那一版", graph=_valid_graph(), created_by=user_id(),
        )
        db.commit()
        # current 是有效图;传进来的那一版是空图 —— 如果函数回头读 current,这里会过。
        pinned = SimpleNamespace(graph={"nodes": [], "edges": []})
        with pytest.raises(WorkflowDomainError):
            check_revision(db, workflow, pinned, {}, user_id())
