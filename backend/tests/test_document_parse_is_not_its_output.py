"""文档解析读的是原件，没有做出新素材:任务结果不能把原件记成 `asset_id`。

任务结果里的 `asset_id` 读作「这个任务做出来的」(任务中心的「结果」、智能体回答下面的结果区、回执的
`produced_asset_ids` 都按它认)。解析写成它的话，用户自己传的那份文档就被当成解析的产出挂在结果里。
"""
from __future__ import annotations

import time

from sqlalchemy import select

from app.core.db import SessionLocal
from app.db.migrations import _migrate_document_parse_results_name_their_source
from app.db.models import AgentMessage, AgentSession, Job
from app.domain.agent.receipts import produced_asset_ids
from tests.document_samples import pdf_bytes
from tests.util import fresh_client


def test_解析任务的结果记的是原件_不算产出() -> None:
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    made = client.post("/api/assets/import", data={"workspace_id": ws},
                       files={"file": ("brief.pdf", pdf_bytes(["Cover"]), "application/pdf")}).json()
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        with SessionLocal() as db:
            job = db.scalars(select(Job).where(Job.kind == "document_parse")).first()
            if job is not None and job.status in ("succeeded", "failed"):
                break
        time.sleep(0.1)
    assert job.status == "succeeded", job.message
    assert job.result["source_asset_id"] == made["id"] and "asset_id" not in job.result
    assert produced_asset_ids(job) == []


def test_迁移把旧结果与回执里的原件挪开() -> None:
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    with SessionLocal() as db:
        parse = Job(workspace_id=ws, kind="document_parse", status="succeeded",
                    result={"asset_id": "pdf", "extraction_id": "e", "sections": 1})
        render = Job(workspace_id=ws, kind="render", status="succeeded", result={"asset_id": "video"})
        session = AgentSession(workspace_id=ws, title="会话")
        db.add_all([parse, render, session])
        db.flush()
        for job, made in ((parse, "pdf"), (render, "video")):
            db.add(AgentMessage(session_id=session.id, role="job_receipt", content="已完成。",
                                payload={"job_id": job.id, "asset_ids": [made]}))
        db.commit()
        parse_id, render_id = parse.id, render.id

    _migrate_document_parse_results_name_their_source()
    _migrate_document_parse_results_name_their_source()  # 幂等

    with SessionLocal() as db:
        assert db.get(Job, parse_id).result == {"source_asset_id": "pdf", "extraction_id": "e", "sections": 1}
        assert db.get(Job, render_id).result == {"asset_id": "video"}, "别的任务的产出不动"
        receipts = {message.payload["job_id"]: message.payload["asset_ids"]
                    for message in db.scalars(select(AgentMessage).where(AgentMessage.role == "job_receipt"))}
        assert receipts == {parse_id: [], render_id: ["video"]}
