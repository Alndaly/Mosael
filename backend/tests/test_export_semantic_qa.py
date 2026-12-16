"""渲染完成后的自动语义视觉质检。"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

from PIL import Image

from app.core.config import settings
from app.core.db import SessionLocal
from app.db.models import Asset
from app.domain import render
from app.domain.agent import receipts
from app.domain.analysis import export_qa
from app.domain.analysis.service import AnalysisError
from tests.util import fresh_client, insert_asset


def test_parse_qa_answer_accepts_fenced_json_and_clamps_issues() -> None:
    answer = """```json
    {"verdict":"fail","summary":"字幕挡住了主体","issues":[
      {"severity":"high","code":"subtitle_occluded","at_seconds":1.2,"note":"底部字幕遮住了人脸"},
      {"severity":"weird","code":"x","note":"n"}
    ]}
    ```"""
    parsed = export_qa.parse_qa_answer(answer)
    assert parsed["verdict"] == "fail"
    assert parsed["issues"][0]["severity"] == "high"
    assert parsed["issues"][0]["at_seconds"] == 1.2
    assert parsed["issues"][1]["severity"] == "low"


def test_review_export_skips_when_no_vision_provider(monkeypatch, tmp_path) -> None:
    client = fresh_client()
    owner = client.get("/api/auth/me").json()["id"]
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    source = settings.media_dir / "test-qa" / f"{uuid4().hex[:8]}.png"
    source.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (32, 32), (10, 10, 10)).save(source)
    asset_id = insert_asset(workspace, kind="image", name="成片", file_key=source.relative_to(settings.data_dir).as_posix())

    def unavailable(*args, **kwargs):
        raise AnalysisError("analysisErr_noVisionProvider")

    monkeypatch.setattr(export_qa, "select_analysis_connection", unavailable)
    with SessionLocal() as db:
        result = export_qa.review_export(db, db.get(Asset, asset_id), owner)
    assert result["status"] == "skipped" and result["reason"] == "no_vision_provider"


def test_review_export_returns_parsed_verdict(monkeypatch, tmp_path) -> None:
    client = fresh_client()
    owner = client.get("/api/auth/me").json()["id"]
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    source = settings.media_dir / "test-qa" / f"{uuid4().hex[:8]}.png"
    source.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (32, 32), (20, 20, 20)).save(source)
    asset_id = insert_asset(workspace, kind="image", name="成片", file_key=source.relative_to(settings.data_dir).as_posix())
    monkeypatch.setattr(export_qa, "select_analysis_connection",
                        lambda *args, **kwargs: SimpleNamespace(vendor="openai"))
    monkeypatch.setattr(export_qa, "billable", lambda *args, **kwargs: __import__("contextlib").nullcontext(None))
    monkeypatch.setattr(export_qa, "call_vision_model", lambda *args, **kwargs: '{"verdict":"pass","summary":"没问题","issues":[]}')
    with SessionLocal() as db:
        result = export_qa.review_export(db, db.get(Asset, asset_id), owner)
    assert result["status"] == "ok" and result["verdict"] == "pass" and result["frames"] == 1


def test_render_review_hook_isolates_errors(monkeypatch) -> None:
    seen = []

    def boom(_db, asset, _actor):
        seen.append(asset.id)
        raise RuntimeError("provider down")

    monkeypatch.setattr(render, "_export_review_hooks", [boom])
    result = render._run_export_review(None, SimpleNamespace(id="a1"), None)  # noqa: SLF001
    assert seen == ["a1"] and result["status"] == "error"


def _render_job(qa: dict) -> SimpleNamespace:
    return SimpleNamespace(
        id="job-1",
        workspace_id="w1",
        kind="render",
        status="succeeded",
        payload={"subject": "成片"},
        result={"asset_id": "a1", "semantic_qa": qa},
        error=None,
        error_key="",
        error_params={},
        message="",
    )


def test_语义质检结论进入任务回执和结构化载荷() -> None:
    job = _render_job({
        "status": "ok",
        "verdict": "warn",
        "summary": "字幕挡住了主体",
        "issues": [{"severity": "high", "code": "subtitle_occluded", "at_seconds": 1.2, "note": "底部字幕遮住人脸"}],
    })
    text = receipts._summarize(job)  # noqa: SLF001
    assert "「成片」已完成,素材 id:a1。" in text
    assert "语义质检 warn" in text and "字幕挡住了主体" in text and "get_job" in text

    payload = receipts.receipt_payload(None, job, subject="成片", asset_ids=["a1"])  # type: ignore[arg-type]
    assert payload["semantic_qa"]["verdict"] == "warn"
    assert payload["semantic_qa"]["issues"][0]["at_seconds"] == 1.2


def test_语义质检通过时也交代一声() -> None:
    job = _render_job({"status": "ok", "verdict": "pass", "summary": "没问题", "issues": []})
    text = receipts._summarize(job)  # noqa: SLF001
    assert text == "「成片」已完成,素材 id:a1。语义质检通过。"
