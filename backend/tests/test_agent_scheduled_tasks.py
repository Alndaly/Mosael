"""定时任务只能由主人管理。工具、批准和结果读取共用工作区权限。"""
from __future__ import annotations

import pytest

from app.core.db import SessionLocal
from app.domain.jobs import create_job
from tests.util import fresh_client, second_client


def _call(client, tool, **arguments):
    reply = client.post(f"/api/agent/tools/{tool}", json={"arguments": arguments})
    assert reply.status_code == 200 and "result" in reply.json(), reply.text
    return reply.json()["result"]


def _denied(client, tool, **arguments):
    response = client.post(f"/api/agent/tools/{tool}", json={"arguments": arguments})
    assert response.status_code in (403, 422) or "error" in response.json(), response.text


def _approve(client, opened):
    assert opened["status"] == "pending"
    approved = client.post(f"/api/confirmations/{opened['confirmation_id']}/approve").json()
    assert approved["status"] == "executed", approved.get("error") or approved
    return approved["result"]


def _setup():
    client = fresh_client()
    workspace_id = client.post("/api/workspaces", json={"name": "甲"}).json()["id"]
    workflow = client.post("/api/workflows", json={
        "workspace_id": workspace_id, "name": "测试流",
        "graph": {"nodes": [{"id": "start", "type": "start", "config": {"params": {}}}], "edges": []},
    }).json()
    return client, workspace_id, {
        "workspace_id": workspace_id, "name": "每日整理", "kind": "workflow", "trigger_type": "daily",
        "timezone": "Asia/Shanghai", "schedule": {"time": "09:30"}, "payload": {"workflow_id": workflow["id"]},
    }


def test_create_then_edit_pause_enable_run_and_delete():
    client, ws, data = _setup()
    opened = _call(client, "create_scheduled_task", **data)
    assert "09:30" in opened["summary"] and "测试流" in opened["summary"]
    assert _call(client, "list_scheduled_tasks", workspace_id=ws) == []
    task_id = _approve(client, opened)["task_id"]
    ref = {"workspace_id": ws, "task_id": task_id}
    task, = _call(client, "list_scheduled_tasks", workspace_id=ws)
    assert task["id"] == task_id and task["next_run_at"] is not None
    paused = _approve(client, _call(client, "update_scheduled_task", **ref, enabled=False, name="新名字"))
    assert not paused["enabled"] and not paused["next_run_at"]
    resumed = _approve(client, _call(client, "update_scheduled_task", **ref, enabled=True))
    assert resumed["enabled"] and resumed["next_run_at"]
    run = _approve(client, _call(client, "run_scheduled_task", **ref))
    latest, = _call(client, "list_scheduled_task_runs", **ref)
    assert latest["id"] == run["run_id"] and latest["job_id"] == run["job_id"]
    deleted = _approve(client, _call(client, "delete_scheduled_task", **ref))
    assert deleted["task_id"] == task_id
    assert _call(client, "list_scheduled_tasks", workspace_id=ws) == []


def test_cancellation_rechecks_job_workspace_and_requires_approval():
    client, ws, _ = _setup()
    other = client.post("/api/workspaces", json={"name": "乙"}).json()["id"]
    with SessionLocal() as db:
        queued = create_job(db, workspace_id=ws, kind="workflow", payload={}, created_by=None)
        db.commit()
        job_id = queued.id
    _denied(client, "cancel_job", workspace_id=other, job_id=job_id)
    opened = _call(client, "cancel_job", workspace_id=ws, job_id=job_id)
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "queued"
    assert _approve(client, opened)["status"] == "cancelled"
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "cancelled"
    _denied(client, "cancel_job", workspace_id=ws, job_id=job_id)


def test_workspace_and_owner_checks_apply_before_confirmation():
    client, ws, data = _setup()
    task_id = client.post("/api/scheduled-tasks", json=data).json()["id"]
    other = client.post("/api/workspaces", json={"name": "乙"}).json()["id"]
    _denied(client, "create_scheduled_task", **{**data, "workspace_id": other, "enabled": False})
    _denied(client, "create_scheduled_task", **{**data, "kind": "render", "payload": {"sequence_id": "missing"}})
    mate = second_client("mate")
    client.post(f"/api/workspaces/{ws}/invitations", json={"username": "mate", "role": "editor"})
    invitation = mate.get("/api/invitations").json()["invitations"][0]["id"]
    assert mate.post(f"/api/invitations/{invitation}/accept").status_code == 200
    assert _call(mate, "list_scheduled_tasks", workspace_id=ws)[0]["is_mine"] is False
    for tool in ("update_scheduled_task", "run_scheduled_task", "delete_scheduled_task"):
        values = {"enabled": False} if tool == "update_scheduled_task" else {}
        _denied(client, tool, workspace_id=other, task_id=task_id, **values)
        _denied(mate, tool, workspace_id=ws, task_id=task_id, **values)
    _denied(client, "list_scheduled_task_runs", workspace_id=other, task_id=task_id)


def test_rejects_stale_confirmation_and_empty_update():
    client, ws, data = _setup()
    task_id = client.post("/api/scheduled-tasks", json=data).json()["id"]
    ref = {"workspace_id": ws, "task_id": task_id}
    _denied(client, "update_scheduled_task", **ref)
    opened = _call(client, "run_scheduled_task", **ref)
    assert client.patch(f"/api/scheduled-tasks/{task_id}", json={"name": "已改名"}).status_code == 200
    approved = client.post(f"/api/confirmations/{opened['confirmation_id']}/approve").json()
    assert approved["status"] == "failed"
    assert _call(client, "list_scheduled_task_runs", **ref) == []


def test_webhook_key_never_reaches_model():
    client, ws, data = _setup()
    data.update(trigger_type="webhook", schedule={})
    created = _approve(client, _call(client, "create_scheduled_task", **data))
    assert created["webhook_reset_in_app_required"] is True
    assert "webhook_secret" not in created
    task, = _call(client, "list_scheduled_tasks", workspace_id=ws)
    assert "webhook_secret" not in task and "payload" not in task
    _denied(client, "update_scheduled_task", workspace_id=ws, task_id=task["id"],
            payload={**data["payload"], "webhook_secret": "model-input"})


@pytest.mark.parametrize("changes", [
    {"timezone": "Unknown/User"}, {"schedule": {}},
    {"trigger_type": "weekly", "schedule": {"weekday": 7, "time": "09:30"}},
    {"trigger_type": "once", "schedule": {"run_at": "2027-01-01T09:30"}},
    {"trigger_type": "interval", "schedule": {"seconds": 0}},
    {"name": " "},
])
def test_bad_schedules_cannot_be_proposed(changes):
    client, _, data = _setup()
    _denied(client, "create_scheduled_task", **{**data, **changes})


def test_once_keeps_the_requested_instant():
    client, ws, data = _setup()
    data.update(trigger_type="once", schedule={"run_at": "2031-03-17T12:00:00+08:00"})
    created = _approve(client, _call(client, "create_scheduled_task", **data))
    assert created["next_run_at"] == "2031-03-17T04:00:00"
