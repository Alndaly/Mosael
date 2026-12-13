"""提示缓存按模型设(ADR 0126 决定 2):设置页改得了、清得掉，设了的值一路到 sidecar 的那一格。

留空 = 自动 —— 不往 sidecar 那份里带这个键(pi 按它的缺省走),和「推理模型」「看图」那几格同一个约定。
"""

from __future__ import annotations

from app.ai.sidecar.pi_client import _provider_frame
from app.core.db import SessionLocal
from app.domain.providers import models as provider_models
from tests.util import fresh_client


def _connection(client) -> str:
    client.post("/api/workspaces", json={"name": "W"})
    return client.post(
        "/api/settings/providers",
        json={
            "name": "端点",
            "vendor": "openai-compatible",
            "config": {"base_url": "http://127.0.0.1:1/v1", "api_key": "k", "default_model": "m"},
        },
    ).json()["id"]


def test_设成长档_一路到_sidecar_清掉回到自动() -> None:
    client = fresh_client()
    profile_id = _connection(client)
    url = f"/api/settings/providers/{profile_id}/models/m"

    patched = client.patch(url, json={"prompt_cache": "long"})
    assert patched.status_code == 200, patched.text
    assert patched.json()["prompt_cache"] == "long"
    with SessionLocal() as db:
        limits = provider_models.runtime_limits(provider_models.get_model(db, profile_id, "m"))
    assert limits["prompt_cache"] == "long"
    assert _provider_frame({"prompt_cache": "long"})["promptCache"] == "long"

    cleared = client.patch(url, json={"prompt_cache": None})
    assert cleared.json()["prompt_cache"] is None
    with SessionLocal() as db:
        assert "prompt_cache" not in provider_models.runtime_limits(provider_models.get_model(db, profile_id, "m"))
    assert _provider_frame({})["promptCache"] is None


def test_不认识的档位进不来() -> None:
    client = fresh_client()
    profile_id = _connection(client)
    response = client.patch(f"/api/settings/providers/{profile_id}/models/m", json={"prompt_cache": "forever"})
    assert response.status_code == 422
