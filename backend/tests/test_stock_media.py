"""网络素材(ADR 0117 §4):适配器归一、每人钥匙、搜索出参不含下载地址、导入带署名。"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from app.core.db import SessionLocal, engine
from app.db.models import StockCredential, User
from app.domain import stock
from app.domain.stock import openverse, pexels
from app.domain.stock.errors import StockError
from app.domain.stock.types import StockItem, StockSearchPage
from tests.util import fresh_client


def test_openverse_normalizes_a_search_result_without_a_key(monkeypatch) -> None:
    captured: dict = {}

    def fake_get_json(url, *, params=None, headers=None, provider, label):
        captured.update(url=url, params=params or {})
        return {
            "page": 1,
            "page_count": 3,
            "results": [
                {
                    "id": "abc",
                    "title": "Rainy street",
                    "url": "https://cdn.example/rain.jpg",
                    "thumbnail": "https://cdn.example/thumb.jpg",
                    "foreign_landing_url": "https://example/photo/abc",
                    "creator": "Ada",
                    "creator_url": "https://example/ada",
                    "license": "by",
                    "license_version": "4.0",
                    "license_url": "https://creativecommons.org/licenses/by/4.0/",
                    "width": 1600,
                    "height": 900,
                }
            ],
        }

    monkeypatch.setattr(openverse, "get_json", fake_get_json)
    page = openverse.OpenverseAdapter().search("rain", "image", 1, "landscape", "")
    item = page.items[0]
    assert captured["params"]["license_type"] == "commercial"
    assert captured["params"]["aspect_ratio"] == "wide"
    assert (item.provider, item.kind, item.title) == ("openverse", "image", "Rainy street")
    assert item.license == "CC BY 4.0"
    assert item.creator == "Ada"
    assert page.has_more is True


def test_openverse_audio_duration_is_converted_from_milliseconds(monkeypatch) -> None:
    monkeypatch.setattr(
        openverse,
        "get_json",
        lambda *args, **kwargs: {
            "page": 1,
            "page_count": 1,
            "results": [
                {
                    "id": "audio-1",
                    "title": "Ambient",
                    "url": "https://cdn.example/a.mp3",
                    "thumbnail": "https://cdn.example/a.jpg",
                    "duration": 264000,
                    "license": "by",
                }
            ],
        },
    )
    item = openverse.OpenverseAdapter().search("ambient", "audio", 1, "", "").items[0]
    assert item.duration == 264


def test_a_provider_that_needs_a_key_says_so_instead_of_guessing() -> None:
    adapter = pexels.PexelsAdapter()
    with pytest.raises(StockError) as caught:
        adapter.search("rain", "video", 1, "", "")
    assert "API Key" in str(caught.value)


def test_keys_are_encrypted_and_listed_as_configured() -> None:
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})

    saved = client.put("/api/settings/stock/pexels", json={"key": "pexels-PLAINTEXT-1234"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["configured"] is True

    providers = client.get("/api/stock/providers").json()
    by_id = {one["id"]: one for one in providers}
    assert by_id["openverse"]["configured"] is True
    assert by_id["pexels"]["configured"] is True
    assert by_id["pixabay"]["configured"] is False

    with engine.begin() as connection:
        stored = connection.execute(
            text("SELECT api_key FROM stock_credentials WHERE provider = 'pexels'")
        ).scalar()
    assert stored and "pexels-PLAINTEXT-1234" not in stored

    with SessionLocal() as db:
        me = db.query(User).order_by(User.created_at).first()
        assert db.get(StockCredential, {"provider": "pexels", "owner_user_id": me.id}).api_key == "pexels-PLAINTEXT-1234"

    cleared = client.delete("/api/settings/stock/pexels")
    assert cleared.status_code == 204
    after = {one["id"]: one for one in client.get("/api/stock/providers").json()}
    assert after["pexels"]["configured"] is False


def test_search_uses_my_key_and_never_returns_the_download_url(monkeypatch) -> None:
    client = fresh_client()
    workspace_id = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    client.put("/api/settings/stock/pexels", json={"key": "my-key"})
    seen: dict = {}

    def fake_search(self, query, kind, page, orientation, api_key):
        seen.update(query=query, kind=kind, api_key=api_key)
        return StockSearchPage(
            page=1,
            has_more=False,
            items=[
                StockItem(
                    id="42",
                    provider="pexels",
                    kind="image",
                    title="Rain",
                    thumbnail_url="https://cdn/thumb.jpg",
                    preview_url="https://cdn/preview.jpg",
                    download_url="https://cdn/original.jpg",
                    creator="Ada",
                    page_url="https://pexels/photo/42",
                    license="Pexels License",
                )
            ],
        )

    monkeypatch.setattr(pexels.PexelsAdapter, "search", fake_search)
    response = client.get(
        "/api/stock/search",
        params={"workspace_id": workspace_id, "query": "rain", "kind": "image", "provider": "pexels"},
    )
    assert response.status_code == 200, response.text
    assert seen == {"query": "rain", "kind": "image", "api_key": "my-key"}
    item = response.json()["items"][0]
    assert "download_url" not in item
    assert item["creator"] == "Ada"


def test_a_missing_key_is_a_clear_error_not_an_empty_page() -> None:
    client = fresh_client()
    workspace_id = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    response = client.get(
        "/api/stock/search",
        params={"workspace_id": workspace_id, "query": "rain", "kind": "video", "provider": "pixabay"},
    )
    assert response.status_code == 422, response.text
    assert "API Key" in response.text


def test_import_hands_the_server_resolved_item_and_attribution_to_the_url_pipeline(monkeypatch) -> None:
    client = fresh_client()
    workspace_id = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    monkeypatch.setattr(
        stock.service,
        "resolve_item",
        lambda db, user_id, provider, item_id, kind="": StockItem(
            id=item_id,
            provider=provider,
            kind="image",
            title="Rain",
            thumbnail_url="https://cdn/thumb.jpg",
            preview_url="https://cdn/preview.jpg",
            download_url="https://cdn/original.jpg",
            creator="Ada",
            page_url="https://pexels/photo/42",
            license="Pexels License",
            license_url="https://www.pexels.com/license/",
        ),
    )
    captured: dict = {}

    def fake_start(db, **kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr("app.domain.assets.from_url.start_url_import", fake_start)
    with SessionLocal() as db:
        me = db.query(User).order_by(User.created_at).first()
        stock.import_item(
            db, me, workspace_id=workspace_id, project_id=None, provider="pexels", item_id="42", kind="image"
        )
    assert captured["kind"] == "image"
    item = captured["items"][0]
    assert item["url"] == "https://cdn/original.jpg"
    assert item["stock"]["creator"] == "Ada"
    assert item["stock"]["page_url"] == "https://pexels/photo/42"
