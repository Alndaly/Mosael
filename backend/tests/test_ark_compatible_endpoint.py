"""说火山方舟 /api/v3 协议的连接(官方，或任何兼容它的中转):不去问协议里没有的 `/models`。

两个坏结果:
  去问 `/models` → 方舟协议里没有这个接口，回 404;「添加模型」里于是写着「目录取不到」,像是填错了地址;
  探活打 `/models` → 同一个 404 被说成「离线」,哪怕 Seedance 照常能跑。
判断按协议，不按平台:`GET …/contents/generations/tasks?page_num=1&page_size=1` 是协议自带的只读接口,
官方方舟和兼容中转都有;`…/api/v3/models` 不是。
"""

from __future__ import annotations

import httpx

from app.ai import model_catalog
from app.core.db import SessionLocal
from app.domain.providers import credentials as provider_credentials
from app.domain.providers import health
from tests.util import add_provider, fresh_client, stub_client

RELAY_ARK = "https://ark-relay.example/api/v3"


def _never_ask(monkeypatch) -> None:
    def fake_get(url: str, **_: object) -> httpx.Response:
        raise AssertionError(f"方舟协议没有列模型的接口，不该去问:{url}")

    monkeypatch.setattr(model_catalog, "RetryingClient", stub_client(get=fake_get))


def _ark_relay(client) -> str:
    created = client.post(
        "/api/settings/providers",
        json={"name": "方舟中转", "vendor": "bytedance", "config": {"base_url": RELAY_ARK, "api_key": "k"}},
    )
    assert created.status_code == 200, created.text
    return created.json()["id"]


def test_候选来自内置目录_不去问_models(monkeypatch) -> None:
    _never_ask(monkeypatch)
    model_catalog.clear_cache()
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})
    profile_id = _ark_relay(client)

    rows = client.get(f"/api/settings/providers/{profile_id}/models").json()
    candidates = {row["id"] for row in rows if not row["configured"]}
    assert {"doubao-seedance-2-0-260128", "doubao-seedance-2-5-260628"} <= candidates


def test_不列模型不算目录取不到(monkeypatch) -> None:
    _never_ask(monkeypatch)
    model_catalog.clear_cache()
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})
    profile_id = _ark_relay(client)

    client.get(f"/api/settings/providers/{profile_id}/models")
    assert client.get(f"/api/settings/providers/{profile_id}/catalog-status").json() == {
        "problem": None,
        "status": None,
        "message": None,
    }


def test_探活打只读的任务列表(monkeypatch) -> None:
    fresh_client()
    sent: list[str] = []

    def fake_get(url: str, **_: object) -> httpx.Response:
        sent.append(url)
        return httpx.Response(200, json={"items": [], "total": 0}, request=httpx.Request("GET", url))

    monkeypatch.setattr(health, "RetryingClient", stub_client(get=fake_get))
    with SessionLocal() as db:
        profile = add_provider(db, name="方舟中转", vendor="bytedance", base_url=RELAY_ARK, api_key="k")
        db.commit()
        resolved = provider_credentials.resolve_connection(db, profile, profile.owner_user_id)
    result = health.probe(resolved)
    assert result.online and not result.detail
    assert sent == [f"{RELAY_ARK}/contents/generations/tasks?page_num=1&page_size=1"]
