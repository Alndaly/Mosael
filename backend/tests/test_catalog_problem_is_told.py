"""模型目录取不到时，说出为什么;中转不再替端点声称有哪些生成模型。

两个坏结果:
  目录取不到而一声不吭 → 「添加模型」的下拉只剩几项，用户以为端点就这几个模型(实测:密钥失效时只剩 3 个 gpt-image);
  中转摆内置目录 → 每一条 OpenAI 兼容连接都列出 gpt-image-*,哪怕端点根本没有，甚至列出已停服的 gpt-image-2。
"""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import text

from app.ai import model_catalog
from app.ai.model_catalog import CatalogProblem, catalog_problem, clear_cache, fetch_models
from app.core.db import SessionLocal, engine
from app.db.migrations import _migrate_relay_gpt_image_2_names_its_profile
from app.db.models import ProviderModel
from app.domain.generation_catalog import builtin_models_for, capabilities_are_known, known_capabilities_for
from tests.util import add_provider, fresh_client, stub_client


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    clear_cache()
    yield
    clear_cache()


def _answer(monkeypatch, status: int, payload: object = None) -> None:
    def fake_get(url: str, **_: object) -> httpx.Response:
        return httpx.Response(status, json=payload if payload is not None else {}, request=httpx.Request("GET", url))

    monkeypatch.setattr(model_catalog, "RetryingClient", stub_client(get=fake_get))


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (401, CatalogProblem("unauthorized", 401)),
        (403, CatalogProblem("unauthorized", 403)),
        (404, CatalogProblem("not_found", 404)),
        (502, CatalogProblem("http_error", 502)),
    ],
)
def test_取不到时记下状态码对应的原因(monkeypatch, status: int, expected: CatalogProblem) -> None:
    _answer(monkeypatch, status, {"error": "nope"})
    assert fetch_models("http://relay/v1", "k") == [], "取不到时照旧回空列表，调用方自行回退"
    assert catalog_problem("http://relay/v1", "k") == expected


def test_连不上记成_unreachable(monkeypatch) -> None:
    def fake_get(url: str, **_: object) -> httpx.Response:
        raise httpx.ConnectError("refused", request=httpx.Request("GET", url))

    monkeypatch.setattr(model_catalog, "RetryingClient", stub_client(get=fake_get))
    fetch_models("http://relay/v1", "k")
    assert catalog_problem("http://relay/v1", "k") == CatalogProblem("unreachable")


def test_取到了就没有原因(monkeypatch) -> None:
    _answer(monkeypatch, 200, {"data": [{"id": "m"}]})
    fetch_models("http://relay/v1", "k")
    assert catalog_problem("http://relay/v1", "k") is None


def test_换了钥匙不沿用上一把的原因(monkeypatch) -> None:
    """原因跟着 (端点, 钥匙) 走:旧钥匙被拒，不等于新钥匙也被拒。"""
    _answer(monkeypatch, 401)
    fetch_models("http://relay/v1", "old")
    assert catalog_problem("http://relay/v1", "new") is None


def _relay(client, *, name: str = "灵通云") -> str:
    created = client.post(
        "/api/settings/providers",
        json={"name": name, "vendor": "openai-compatible", "config": {"base_url": "http://relay/v1", "api_key": "k"}},
    )
    assert created.status_code == 200, created.text
    return created.json()["id"]


def test_接口把原因写成一句话(monkeypatch) -> None:
    _answer(monkeypatch, 401, {"error": {"message": "The API key doesn't exist."}})
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})
    profile_id = _relay(client)

    status = client.get(f"/api/settings/providers/{profile_id}/catalog-status", headers={"Accept-Language": "zh"}).json()
    assert (status["problem"], status["status"]) == ("unauthorized", 401)
    assert "灵通云" in status["message"] and "401" in status["message"]

    english = client.get(f"/api/settings/providers/{profile_id}/catalog-status", headers={"Accept-Language": "en"}).json()
    assert "key was rejected" in english["message"]


def test_取到目录时接口什么都不说(monkeypatch) -> None:
    _answer(monkeypatch, 200, {"data": [{"id": "deepseek-v4"}]})
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})
    profile_id = _relay(client)
    assert client.get(f"/api/settings/providers/{profile_id}/catalog-status").json() == {
        "problem": None,
        "status": None,
        "message": None,
    }


def test_中转连接的候选只来自端点自己的目录(monkeypatch) -> None:
    """目录取不到时，候选是空的 —— 不再摆出端点未必有的 gpt-image-*。"""
    _answer(monkeypatch, 401)
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})
    profile_id = _relay(client)
    rows = client.get(f"/api/settings/providers/{profile_id}/models").json()
    assert [row["id"] for row in rows if not row["configured"]] == []
    assert builtin_models_for("openai-compatible", "image") == []


def test_端点列出同名的_OpenAI_图像模型时参数照_OpenAI_那一行() -> None:
    """中转在内置目录里不占行，但「同名即同一个模型」:参数不能因此变回「还没认出来」。"""
    assert known_capabilities_for("openai-compatible", "gpt-image-2.6-flare", "image") == known_capabilities_for(
        "openai", "gpt-image-2.6-flare", "image"
    )
    assert known_capabilities_for("openai-compatible", "gpt-image-2", "image") is None, "已停服的那一代不再认"


def test_迁移让中转上已加过的_gpt_image_2_改指能力档案() -> None:
    fresh_client()
    with SessionLocal() as db:
        relay = add_provider(db, name="中转", vendor="openai-compatible", base_url="http://relay/v1", api_key="k")
        db.flush()
        bare = ProviderModel(provider_profile_id=relay.id, model_id="gpt-image-2", capability_ids=["image"])
        pointed = ProviderModel(
            provider_profile_id=relay.id,
            model_id="gpt-image-2-client",
            capability_ids=["image"],
            generation_capability_ref="model:openai-compatible/gpt-image-2",
        )
        other = ProviderModel(provider_profile_id=relay.id, model_id="deepseek-v4", capability_ids=["chat"])
        db.add_all([bare, pointed, other])
        db.commit()
        ids = (bare.id, pointed.id, other.id)

    _migrate_relay_gpt_image_2_names_its_profile()
    _migrate_relay_gpt_image_2_names_its_profile()  # 幂等

    with engine.connect() as conn:
        declarations = conn.execute(
            text("SELECT provider_model_id, kind, catalog_ref FROM generation_capability_declarations")
        ).fetchall()
        legacy = conn.execute(
            text("SELECT generation_capability_ref FROM provider_models WHERE id = :id"), {"id": ids[1]}
        ).scalar_one()
    assert [(row.provider_model_id, row.kind, row.catalog_ref) for row in declarations] == [
        (ids[0], "image", "profile:openai-image")
    ]
    assert legacy == "profile:openai-image"
    assert capabilities_are_known("openai-compatible", "gpt-image-2", "image", ref="profile:openai-image")
