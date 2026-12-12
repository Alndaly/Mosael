"""发布器被回收成「失败」之后又回报了成功:那一单在平台上**确实发出去了**,照实记成功。

此前这是 `_sync_job` 里唯一一处直接给 `job.status` 赋值的地方(棘轮 `REMAINING` 里的豁免)。现在走总线的
`record_late_success`:一条带条件的 UPDATE,只开 `failed → succeeded`。被停下的(cancelled)不改 —— 停下是
人的决定(ADR 0049);已经成功的重复回报什么都不写。
"""

from __future__ import annotations

from app.core.db import SessionLocal
from app.core.unit_of_work import unit_of_work
from app.db.models import Job, PublishAccount, PublishTask
from app.domain.jobs import cancel_job, create_job, finish_job
from tests.util import fresh_client, insert_asset


def _task_with_job(*, job_failed: bool = False, cancelled: bool = False) -> tuple[str, str]:
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    asset = insert_asset(ws, kind="video", name="成片", file_key="media/x.mp4")
    with unit_of_work() as db:
        job = create_job(db, workspace_id=ws, kind="publish", payload={}, created_by=None)
        account = PublishAccount(workspace_id=ws, platform="douyin", name="号")
        db.add(account)
        db.flush()
        task = PublishTask(workspace_id=ws, account_id=account.id, asset_id=asset, title="t", job_id=job.id,
                           status="running")
        db.add(task)
        db.flush()
        job_id, task_id = job.id, task.id
        if job_failed:
            # 回收:发布器超时没动静,任务中心把它判成失败。
            finish_job(db, job, status="failed", error="reaped")
    if cancelled:
        with unit_of_work() as db:
            cancel_job(db, db.get(Job, job_id), by=None)
    return job_id, task_id


def _report_success(task_id: str) -> None:
    from app.domain.publish.worker import _sync_job

    with unit_of_work() as db:
        task = db.get(PublishTask, task_id)
        task.status = "success"
        task.post = {"url": "https://example.com/p/1"}
        _sync_job(db, task)


def _job(job_id: str) -> Job:
    with SessionLocal() as db:
        return db.get(Job, job_id)


def test_回收成失败之后又回报成功_记成功() -> None:
    job_id, task_id = _task_with_job(job_failed=True)
    _report_success(task_id)
    job = _job(job_id)
    assert job.status == "succeeded"
    assert job.progress == 1.0
    assert (job.result or {}).get("post") == {"url": "https://example.com/p/1"}


def test_被停下的发布_迟到的成功推翻不了它() -> None:
    job_id, task_id = _task_with_job(cancelled=True)
    _report_success(task_id)
    assert _job(job_id).status == "cancelled"
