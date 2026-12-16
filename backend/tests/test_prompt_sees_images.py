"""系统提示在开工前讲明「这一轮看不看得见图」(ADR 0123)。

看不见图的模型拿到的截图只是一句「未发送」的占位字;不提前讲,它会对着占位字反复截图。
判定规则和 sidecar 拼 `input` 的那条一致:显式值说了算;没带时原生 Provider 交给 pi 的目录(说不准),
OpenAI 兼容端点按保守值只发文字。
"""

from __future__ import annotations

import pytest

from app.core.db import SessionLocal
from app.db.models import AgentSession
from app.domain.agent.prompt import BLIND_MODEL_NOTE, build_system_prompt
from app.domain.providers.runtime import sees_images
from tests.util import fresh_client


@pytest.mark.parametrize(
    ("provider", "expected"),
    [
        ({"vision": True}, True),
        ({"vision": False, "pi_provider": "anthropic"}, False),
        ({"base_url": "https://api.deepseek.com"}, False),
        ({"pi_provider": "kimi-coding"}, None),
        (None, None),
    ],
)
def test_看不看得见图和_sidecar_同一条规则(provider: dict | None, expected: bool | None) -> None:
    assert sees_images(provider) is expected


def test_看不见图才追加那一段_说不准不提() -> None:
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    session_id = client.post(
        "/api/agent/sessions", json={"workspace_id": workspace, "home": {"kind": "studio"}}
    ).json()["id"]
    with SessionLocal() as db:
        session = db.get(AgentSession, session_id)
        assert BLIND_MODEL_NOTE in build_system_prompt(db, session, sees_images=False)
        assert BLIND_MODEL_NOTE not in build_system_prompt(db, session, sees_images=True)
        assert BLIND_MODEL_NOTE not in build_system_prompt(db, session)


def test_操作电脑的路由写在提示里_不许拿脚本代替() -> None:
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    session_id = client.post(
        "/api/agent/sessions", json={"workspace_id": workspace, "home": {"kind": "studio"}}
    ).json()["id"]
    with SessionLocal() as db:
        prompt = build_system_prompt(db, db.get(AgentSession, session_id))
    assert "操作这台电脑" in prompt
    assert "绝不" in prompt and "run_host_code" in prompt
    assert "use_skill" in prompt and "computer-use" in prompt
