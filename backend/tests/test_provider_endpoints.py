"""The menu, the connection owner and the actual chat transport must agree."""

from __future__ import annotations

import httpx
import pytest

from app.ai import model_catalog
from app.core.db import SessionLocal
from app.db.models import ProviderProfile
from app.domain import ai_chat
from app.domain.providers import credentials, health, models, runtime
from app.domain.providers.presets import provider_definition, provider_definitions
from tests.util import fresh_client, stub_client

LOCAL_URLS = {
    "ollama": "http://127.0.0.1:11434/v1",
    "lmstudio": "http://127.0.0.1:1234/v1",
    "vllm": "http://127.0.0.1:8000/v1",
}


def _create(client, vendor, **config):
    return client.post("/api/settings/providers", json={"name": vendor, "vendor": vendor, "config": config})


def test_settings_offer_dedicated_connections_without_leaking_media_capabilities():
    menu = fresh_client().get("/api/settings/provider-vendors").json()
    vendors = {entry["vendor"]: entry for entry in menu}
    assert len(menu) == len(vendors)
    chats = {
        "groq",
        "mistral",
        "cerebras",
        "fireworks",
        "together",
        "nvidia",
        "sambanova",
        "nebius",
        "deepinfra",
        "huggingface",
        "vercel",
        "cohere",
        "azure-openai",
        "cloudflare",
        "zhipu",
        "zai",
        "modelscope",
        "hunyuan",
        "baidu",
        "iflytek",
        "baichuan",
        "stepfun",
        *LOCAL_URLS,
    }
    assert chats <= set(vendors)
    for vendor in chats:
        item = vendors[vendor]
        assert item["auth"] == ["api_key"] and not item["native_chat"]
        assert item["capability_ids"] == ["chat"]
        fields = {field["key"]: field for field in item["fields"]}
        assert fields["api_key"]["secret"] and fields["api_key"]["required"] == (vendor not in LOCAL_URLS)
        assert fields["base_url"]["default"] == item["base_url"]
        assert fields["base_url"]["required"] == (vendor in {"azure-openai", "cloudflare"})
        assert not item["default_model"]
    assert set(vendors["bytedance"]["capability_ids"]) == {"chat", "image", "video"}
    assert models.infer_capabilities("bytedance", "doubao-seedance-2-0-260128") == ["video"]
    assert set(vendors["fal"]["capability_ids"]) == {"image", "video", "audio"}
    assert vendors["elevenlabs"]["capability_ids"] == ["tts"]
    for vendor in ("siliconflow", "minimax"):
        assert {"chat", "tts"} <= set(vendors[vendor]["capability_ids"])


@pytest.mark.parametrize(("vendor", "url"), LOCAL_URLS.items())
def test_keyless_local_model_is_available_only_to_its_owner(vendor, url, monkeypatch):
    monkeypatch.setattr(model_catalog, "cached_model", lambda *a, **kw: None)
    client = fresh_client()
    response = _create(client, vendor, default_model="local/team-model")
    assert response.is_success, response.text
    assert response.json()["is_mine"]
    with SessionLocal() as db:
        profile = db.get(ProviderProfile, response.json()["id"])
        assert credentials.resolve_connection(db, profile, "other") is None
        assert credentials.resolve_connection(db, profile, None) is None
        conn = credentials.resolve_connection(db, profile, profile.owner_user_id)
        assert conn is not None and conn.base_url == url and not conn.api_key
        assert ai_chat.target_for(db, conn).model == "local/team-model"
        assert runtime.sidecar_provider(db, conn, "local/team-model")["base_url"] == url
        profile.enabled = False
        assert credentials.resolve_connection(db, profile, profile.owner_user_id) is None


def test_cloud_key_is_required_at_execution_and_never_echoed():
    client = fresh_client()
    missing = _create(client, "groq")
    assert missing.is_success
    with SessionLocal() as db:
        profile = db.get(ProviderProfile, missing.json()["id"])
        assert credentials.resolve_connection(db, profile, profile.owner_user_id) is None
    for vendor in ["azure-openai", "cloudflare"]:
        assert 400 <= _create(client, vendor, api_key="test-key").status_code < 500
    url = "https://example.openai.azure.com/openai/v1"
    created = _create(client, "azure-openai", base_url=url, api_key="test-do-not-echo", default_model="deployment")
    assert created.is_success and "test-do-not-echo" not in created.text
    assert created.json()["base_url"] == url


def test_catalog_and_health_use_the_same_elevenlabs_header(monkeypatch):
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs.get("headers")))
        payload = [
            {"model_id": "eleven_multilingual_v2", "can_do_text_to_speech": True},
            {"model_id": "voice-conversion", "can_do_text_to_speech": False},
        ]
        return httpx.Response(200, json=payload, request=httpx.Request("GET", url))

    monkeypatch.setattr(model_catalog, "RetryingClient", stub_client(get=get))
    monkeypatch.setattr(health, "RetryingClient", stub_client(get=get))
    spec = provider_definition("elevenlabs")
    assert spec
    conn = credentials.ResolvedConnection("test", "test", spec.vendor, spec.base_url, "api_key", True, "test-only")
    model_catalog.clear_cache()
    try:
        assert [item.id for item in models.catalog(conn)] == ["eleven_multilingual_v2"]
        assert health.probe(conn).online
        assert calls == [("https://api.elevenlabs.io/v1/models", {"xi-api-key": "test-only"})] * 2
    finally:
        model_catalog.clear_cache()


def test_manual_model_presets_do_not_forge_health_checks(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("must not send credentials to an unsupported endpoint")

    monkeypatch.setattr(health, "RetryingClient", unexpected)
    monkeypatch.setattr(model_catalog, "RetryingClient", unexpected)
    manual = [
        p for p in provider_definitions() if p.model_catalog == "none" and not p.health_path and not p.health_probe
    ]
    assert {"fal", "iflytek"} <= {p.vendor for p in manual}
    for p in manual:
        conn = credentials.ResolvedConnection("test", p.label, p.vendor, p.base_url, "api_key", True, "test-only")
        assert not health.probe(conn).supported
        assert not models.catalog(conn)


def test_chat_endpoints_send_model_path_stream_and_auth_to_configured_host():
    import json

    from app.domain.providers.chat_endpoints import CHAT_ENDPOINTS

    for endpoint in CHAT_ENDPOINTS:
        url = endpoint.url or "https://tenant.example.com/openai/v1"
        target = ai_chat.ChatTarget(
            base_url=url,
            api_key="" if endpoint.local else "test-only",
            model="owner/deployed-model",
            vendor=endpoint.vendor,
        )
        seen = []

        def receive(request, *, seen=seen):
            seen.append(request)
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                text='data: {"choices":[{"delta":{"content":"OK"}}]}\n\ndata: [DONE]\n\n',
            )

        with httpx.Client(transport=httpx.MockTransport(receive)) as client:
            assert ai_chat.chat(target, [{"role": "user", "content": "hello"}], client=client) == "OK"
        (sent,) = seen
        assert str(sent.url) == f"{url}/chat/completions"
        assert sent.headers.get("Authorization") == (None if endpoint.local else "Bearer test-only")
        body = json.loads(sent.content)
        assert body["model"] == target.model and body["stream"] is True


def test_bfl_credit_probe_uses_only_its_own_key_header(monkeypatch):
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs.get("headers")))
        return httpx.Response(200, json={"credits": 0}, request=httpx.Request("GET", url))

    monkeypatch.setattr(health, "RetryingClient", stub_client(get=get))
    p = provider_definition("bfl")
    assert p
    connection = credentials.ResolvedConnection("test", p.label, p.vendor, p.base_url, "api_key", True, "test-only")
    assert health.probe(connection).online
    assert calls == [("https://api.bfl.ai/v1/credits", {"x-key": "test-only"})]


def test_every_builtin_model_is_reachable_from_the_right_settings_section():
    from app.ai.providers import REMOTE_SPEECH_ADAPTERS, get_generation_adapter
    from app.domain.generation_catalog import profile_id_for
    from app.domain.generation_catalog.descriptors.builtin import BUILTIN_MODELS

    for item in BUILTIN_MODELS:
        vendor, kind, model = item["provider"], item["kind"], item["model"]
        preset = provider_definition(vendor)
        assert preset is not None and kind in preset.capability_ids, item["id"]
        assert profile_id_for(vendor, model, kind), item["id"]
        assert models.infer_capabilities(vendor, model) == [kind], item["id"]
    for preset in provider_definitions():
        for kind in set(preset.capability_ids) & {"image", "video", "audio"}:
            assert get_generation_adapter(preset.vendor, kind), (preset.vendor, kind)
        if "tts" in preset.capability_ids:
            assert preset.vendor in REMOTE_SPEECH_ADAPTERS, preset.vendor
