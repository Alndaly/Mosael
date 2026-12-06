"""Veo 停服(Gemini API,2026-10-22),Google 原生视频换成 Gemini Omni 1.2 Flash:库里存着的 Veo 一起改过去。

用户手里的 Veo 有三种样子:内置目录此前的别名 `veo`、自己加的 `veo-3.1-*` 行、以及存在别处的引用(工作流的生成节点、
生成会话)。只改目录不迁数据的话，那几行模型变成「目录里已不存在」,工作流跑到视频那一步才失败。
"""
from __future__ import annotations

from sqlalchemy import select

from app.core.db import SessionLocal
from app.db.migrations import _migrate_google_veo_becomes_gemini_omni
from app.db.models import (
    GenerationCapabilityDeclaration, GenerationSession, ProviderModel, Workflow, WorkflowRevision,
)
from app.domain.generation_catalog import CAPABILITY_PROFILES
from app.domain.workflows import create_workflow
from app.domain.workflows.templates.full_video import full_video_generation_graph
from app.domain.workflows.templates.model_choice import ModelChoice
from tests.util import add_provider, fresh_client, user_id

OMNI = "gemini-omni-1.2-flash"
CHAT = ModelChoice(profile_id="chat", provider="openai", model="chat-model")
IMAGE = ModelChoice(profile_id="image", provider="bytedance", model="doubao-seedream-5-5-261028")


def test_the_successor_profile_exists_and_the_retired_one_is_gone() -> None:
    assert "google-omni-video" in CAPABILITY_PROFILES
    assert "google-veo-video" not in CAPABILITY_PROFILES


def test_veo_rows_and_references_move_to_omni() -> None:
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    with SessionLocal() as db:
        profile = add_provider(db, name="Google", vendor="google", api_key="k", model="veo", capability_ids=["video"])
        db.add(ProviderModel(provider_profile_id=profile.id, model_id="veo-3.1-fast-generate-preview", enabled=True,
                             capability_ids=["video"], generation_capability_ref="profile:google-veo-video"))
        db.flush()
        alias_row = db.scalar(select(ProviderModel).where(ProviderModel.provider_profile_id == profile.id,
                                                          ProviderModel.model_id == "veo"))
        db.add(GenerationCapabilityDeclaration(provider_model_id=alias_row.id, kind="video",
                                               catalog_ref="profile:google-veo-video"))
        db.add(GenerationSession(workspace_id=ws, owner_user_id=user_id(), provider_profile_id=profile.id,
                                 model="veo", kind="video"))
        workflow = create_workflow(
            db, workspace_id=ws, name="整片", created_by=user_id(),
            graph=full_video_generation_graph(
                chat=CHAT, image=IMAGE, video=ModelChoice(profile_id=profile.id, provider="google", model="veo"),
            ),
        )
        db.commit()
        profile_id, alias_id, workflow_id = profile.id, alias_row.id, workflow.id

    _migrate_google_veo_becomes_gemini_omni()
    _migrate_google_veo_becomes_gemini_omni()  # 幂等

    with SessionLocal() as db:
        rows = list(db.scalars(select(ProviderModel).where(ProviderModel.provider_profile_id == profile_id)))
        assert [row.model_id for row in rows] == [OMNI], "第一个 Veo 原地改名，其余调不通的 Veo 行删掉"
        assert rows[0].id == alias_id, "原地改名:行 id 不变，挂在上面的默认与设置跟着走"
        declaration = db.scalar(select(GenerationCapabilityDeclaration))
        assert declaration.catalog_ref == "profile:google-omni-video"

        session = db.scalar(select(GenerationSession).where(GenerationSession.provider_profile_id == profile_id))
        assert session.model == OMNI

        graph = db.get(Workflow, workflow_id).graph
        assert '"veo"' not in str(graph).replace("'", '"') and OMNI in str(graph)
        latest = db.scalars(select(WorkflowRevision).where(WorkflowRevision.workflow_id == workflow_id)
                            .order_by(WorkflowRevision.revision.desc())).first()
        assert latest.source == "migration" and "下线" in latest.note, "工作流里追加一版修订，说清为什么改"
