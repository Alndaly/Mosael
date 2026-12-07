from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from app.core.db import Base, engine
from app.db.migrations import init_db
from app.core.db import SessionLocal
from app.db.models import GenerationJob, Job
from tests.util import fresh_client


def _configure(client, vendor: str, name: str, models: list[tuple[str, list[str]]], **config: str) -> str:
    """配一条连接 + 若干模型。生成选项现在完全来自用户配置(不再有内置目录表),
    所以每个用到生成的用例都得先配 —— 这本身就是新语义的一部分:没配过就没得选。"""
    response = client.post(
        "/api/settings/providers", json={"name": name, "vendor": vendor, "config": config}
    )
    assert response.status_code < 300, response.text
    profile = response.json()
    for model_id, caps in models:
        added = client.post(
            f"/api/settings/providers/{profile['id']}/models",
            json={"model_id": model_id, "enabled": True, "capability_ids": caps},
        )
        assert added.status_code < 300, added.text
    return profile["id"]


def reset_db(tmp_path: Path) -> None:
    Base.metadata.drop_all(bind=engine)
    init_db()


def test_generation_job_creates_job_and_generation_record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 不真起生成线程:这条用例断言的是"任务建出来了",而真跑会拿假 key 去打网络,
    # 线程里的异常还会飘到后面的用例里(实测污染了同文件的下一条)。
    monkeypatch.setattr("app.domain.generation.use_cases.start_generation_thread", lambda _generation_id: None)
    client = fresh_client()

    ws = client.post("/api/workspaces", json={"name": "Workspace"}).json()
    _configure(client, "alibaba", "百炼", [("qwen-image-2.0-pro", ["image"])], api_key="k")
    models = client.get("/api/generation/options?kind=image").json()
    assert any(model["model"] == "qwen-image-2.0-pro" for model in models)
    assert all(model["adapter_available"] for model in models)

    res = client.post(
        "/api/generation/jobs",
        json={
            "workspace_id": ws["id"],
            "provider": "alibaba",
            "model": "qwen-image-2.0-pro",
            "kind": "image",
            "prompt": "A clean professional video editor interface",
            "negative_prompt": "blurry",
            "parameters": {"size": "1024x1024"},
        },
    )

    assert res.status_code == 200
    payload = res.json()
    assert payload["job"]["kind"] == "ai_generation"
    assert payload["job"]["status"] == "queued"
    assert payload["generation"]["job_id"] == payload["job"]["id"]
    assert payload["generation"]["request"]["prompt"].startswith("A clean")
    assert payload["generation"]["request"]["negative_prompt"] == "blurry"
    assert payload["generation"]["session_id"] is not None
    assert payload["generation"]["created_at"]
    assert payload["generation"]["updated_at"]


def test_generation_models_expose_provider_specific_parameters() -> None:
    """参数描述符按 (vendor, model, kind) 查静态表 —— 它是关于供应商 API 的知识,
    不是用户配置,所以不该在库里占一行。"""
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})  # 首个账号即实例管理员,配供应商要它
    _configure(client, "openai-compatible", "兼容端点", [("gpt-image-2.6-flare", ["image"])], base_url="http://x/v1", api_key="k", default_model="gpt-image-2.6-flare")
    _configure(client, "alibaba", "百炼", [("qwen-image-2.0-pro", ["image"])], api_key="k")
    by_model = {m["model"]: m for m in client.get("/api/generation/options?kind=image").json()}

    openai_sizes = by_model["gpt-image-2.6-flare"]["capabilities"]["sizes"]
    assert "1024x1024" in openai_sizes
    assert "1024x576" not in openai_sizes

    qwen_caps = by_model["qwen-image-2.0-pro"]["capabilities"]
    assert "reference_image" in qwen_caps["parameter_keys"]
    assert qwen_caps["source_limits"] == {"reference_image": 3}


def test_没配过就没得选() -> None:
    """新语义:生成选项 = 用户配了什么。以前不管配没配,内置目录都会铺一堆出来,
    点下去才发现没有对应的供应商档案。"""
    client = fresh_client()
    assert client.get("/api/generation/options?kind=image").json() == []


def test_generation_sessions_scope_jobs_and_can_be_managed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.domain.generation.use_cases.start_generation_thread", lambda _generation_id: None)
    client = fresh_client()

    ws = client.post("/api/workspaces", json={"name": "Workspace"}).json()
    _configure(client, "alibaba", "百炼", [("qwen-image-2.0-pro", ["image"])], api_key="k")
    session = client.post("/api/generation/sessions", json={"workspace_id": ws["id"], "title": "海边女孩"}).json()
    res = client.post(
        "/api/generation/jobs",
        json={
            "workspace_id": ws["id"],
            "session_id": session["id"],
            "provider": "alibaba",
            "model": "qwen-image-2.0-pro",
            "kind": "image",
            "prompt": "海边女孩",
            "parameters": {"size": "1024x1024"},
        },
    )

    assert res.status_code == 200
    generation = res.json()["generation"]
    assert generation["session_id"] == session["id"]
    scoped = client.get(f"/api/generation/jobs?workspace_id={ws['id']}&session_id={session['id']}").json()
    assert [item["id"] for item in scoped] == [generation["id"]]

    profile = client.post(
        "/api/settings/providers",
        json={
            "name": "OpenAI compatible",
            "vendor": "openai-compatible",
            "config": {
                "api_key": "sk-test",
                "base_url": "https://example.test/v1",
                "default_model": "gpt-image-2",
            },
        },
    ).json()
    renamed = client.patch(f"/api/generation/sessions/{session['id']}", json={"title": "女孩分镜"}).json()
    assert renamed["title"] == "女孩分镜"
    configured = client.patch(
        f"/api/generation/sessions/{session['id']}",
        json={"provider_profile_id": profile["id"], "model": "gpt-image-2", "kind": "image"},
    ).json()
    assert configured["provider_profile_id"] == profile["id"]
    assert configured["model"] == "gpt-image-2"
    assert client.delete(f"/api/generation/sessions/{session['id']}").status_code == 204
    assert client.get(f"/api/generation/jobs?workspace_id={ws['id']}&session_id={session['id']}").status_code == 404


def test_generation_jobs_are_listed_by_job_created_time_not_uuid() -> None:
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "Workspace"}).json()
    session = client.post("/api/generation/sessions", json={"workspace_id": ws["id"], "title": "顺序"}).json()

    with SessionLocal() as db:
        db.add_all(
            [
                Job(
                    id="job-old",
                    workspace_id=ws["id"],
                    kind="ai_generation",
                    status="succeeded",
                    created_at=datetime(2026, 1, 1, 10, 0, 0),
                ),
                Job(
                    id="job-new",
                    workspace_id=ws["id"],
                    kind="ai_generation",
                    status="succeeded",
                    created_at=datetime(2026, 1, 1, 10, 1, 0),
                ),
            ]
        )
        db.flush()
        db.add_all(
            [
                GenerationJob(
                    id="a-old",
                    workspace_id=ws["id"],
                    session_id=session["id"],
                    job_id="job-old",
                    provider="alibaba",
                    model="qwen-image-2.0-pro",
                    kind="image",
                    request={"prompt": "old"},
                ),
                GenerationJob(
                    id="z-new",
                    workspace_id=ws["id"],
                    session_id=session["id"],
                    job_id="job-new",
                    provider="alibaba",
                    model="qwen-image-2.0-pro",
                    kind="image",
                    request={"prompt": "new"},
                ),
            ]
        )
        db.commit()

    scoped = client.get(f"/api/generation/jobs?workspace_id={ws['id']}&session_id={session['id']}").json()

    assert [item["request"]["prompt"] for item in scoped] == ["old", "new"]


def test_scheduled_task_run_creates_job(tmp_path: Path) -> None:
    client = fresh_client()

    ws = client.post("/api/workspaces", json={"name": "Workspace"}).json()
    task = client.post(
        "/api/scheduled-tasks",
        json={
            "workspace_id": ws["id"],
            "name": "Nightly render",
            "kind": "render",
            "trigger_type": "interval",
            "schedule": {"seconds": 3600},
            "payload": {"sequence_id": "seq_1"},
        },
    ).json()

    assert task["next_run_at"] is not None

    res = client.post(f"/api/scheduled-tasks/{task['id']}/run")
    assert res.status_code == 200
    payload = res.json()
    assert payload["run"]["scheduled_task_id"] == task["id"]
    assert payload["job"]["kind"] == "render"
    assert payload["job"]["payload"]["scheduled_task_id"] == task["id"]


def test_clearing_finished_jobs_keeps_generation_history() -> None:
    """生成记录是创作历史:任务行没了(老版本的「清空已结束」真删过;保留清理不删生成记录指着的,ADR 0050),记录必须还在
    (job_id 置空),会话列表接口也仍要返回它。曾因 CASCADE 全部丢失。"""
    from app.domain.jobs import create_job
    from app.domain.jobs.retention import delete_jobs
    from app.db.models import GenerationSession, User

    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()

    with SessionLocal() as db:
        # 会话得有主人 —— 没有主人的会话谁都看不见(见 domain/sharing)。
        me = db.query(User).order_by(User.created_at).first()
        session = GenerationSession(workspace_id=ws["id"], title="夜景素材", owner_user_id=me.id)
        db.add(session)
        db.flush()
        job = create_job(db, workspace_id=ws["id"], kind="ai_generation", payload={}, created_by=None, message="done")
        job.status = "succeeded"
        generation = GenerationJob(
            workspace_id=ws["id"], session_id=session.id, job_id=job.id,
            provider="volcengine", model="doubao-seedance", kind="video", request={"prompt": "海边"},
        )
        db.add(generation)
        db.commit()
        session_id, generation_id = session.id, generation.id

    with SessionLocal() as db:
        assert delete_jobs(db, [job.id]) == 1
        db.commit()

    listed = client.get(f"/api/generation/jobs?workspace_id={ws['id']}&session_id={session_id}").json()
    assert [g["id"] for g in listed] == [generation_id]
    assert listed[0]["job_id"] is None  # job 没了,记录还在


def test_generation_jobs_surface_cost(tmp_path: Path) -> None:
    """生成结果带出计费:有已知费用显金额;有事件但无定价显 unknown;无事件为空。"""
    from app.domain.billing.usage import record_usage

    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()
    with SessionLocal() as db:
        g1 = GenerationJob(workspace_id=ws["id"], provider="alibaba", model="qwen-image-2.0-pro", kind="image", request={"prompt": "a"})
        g2 = GenerationJob(workspace_id=ws["id"], provider="x", model="y", kind="image", request={"prompt": "b"})
        g3 = GenerationJob(workspace_id=ws["id"], provider="x", model="z", kind="image", request={"prompt": "c"})
        db.add_all([g1, g2, g3])
        db.flush()
        record_usage(db, user_id=None, workspace_id=ws["id"], capability="image", operation="generation_job",
                     source_type="generation_job", source_id=g1.id, idempotency_key=f"generation:{g1.id}:succeeded",
                     cost_micros=12345, currency="CNY", cost_confidence="estimated")
        record_usage(db, user_id=None, workspace_id=ws["id"], capability="image", operation="generation_job",
                     source_type="generation_job", source_id=g2.id, idempotency_key=f"generation:{g2.id}:succeeded",
                     cost_micros=None, currency="CNY")
        db.commit()
        ids = (g1.id, g2.id, g3.id)

    jobs = {j["id"]: j for j in client.get(f"/api/generation/jobs?workspace_id={ws['id']}").json()}
    assert jobs[ids[0]]["costs"] == [{"currency": "CNY", "micros": 12345}] and jobs[ids[0]]["cost_confidence"] == "estimated"
    assert jobs[ids[1]]["costs"] == [] and jobs[ids[1]]["cost_confidence"] == "unknown"
    assert jobs[ids[2]]["costs"] == [] and jobs[ids[2]]["cost_confidence"] is None




def test_设置页加了什么_生成页就有什么() -> None:
    """这条钉住这次重构的目的:两个页面同一个来源。

    以前生成页看 generation_models(内置目录)、设置页看 provider_models,于是有的模型只在生成页
    出现(ComfyUI 当年还是个叫 `workflow` 的假模型 id),而设置页里新加的模型进不了生成页。
    """
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})
    profile_id = _configure(
        client, "openai-compatible", "中转", [],
        base_url="https://relay.example/v1", api_key="sk-test", default_model="my-image-alias",
    )
    # 中转上的别名目录认不出来:没标能力之前它只当对话模型,不进生成页(生成能力要有证据)。
    assert client.get("/api/generation/options?kind=image").json() == []
    client.patch(f"/api/settings/providers/{profile_id}/models/my-image-alias", json={"capability_ids": ["image"]})

    options = client.get("/api/generation/options?kind=image").json()
    assert [(o["provider_profile_id"], o["model"]) for o in options] == [(profile_id, "my-image-alias")]

    # 在设置里停用 → 生成页立刻没有了(同一个来源的直接后果)
    client.patch(
        f"/api/settings/providers/{profile_id}/models/my-image-alias", json={"enabled": False}
    )
    assert client.get("/api/generation/options?kind=image").json() == []


def test_描述符按模型查_查不到给不猜参数的保守兜底() -> None:
    """目录外模型仍能提交提示词，但不能继承别的型号或被伪造一组参数。"""
    from app.domain.generation_catalog import capabilities_for

    assert capabilities_for("bytedance", "doubao-seedance-2-0-260128", "video")["resolutions"]
    # 完全不认识的 vendor
    assert capabilities_for("nobody", "x", "image") == {
        "modes": ["text-to-image"],
        "parameter_keys": [],
    }
    assert capabilities_for("nobody", "x", "video") == {
        "modes": ["text-to-video"],
        "parameter_keys": [],
    }
