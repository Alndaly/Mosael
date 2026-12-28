"""本机模型发现、授权和当前用户的连接。只替换服务端应答。"""

import httpx
import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.db.models import ProviderProfile, User
from app.domain.agent.host import resolve_chat_provider
from app.domain.providers import models
from app.domain.providers import studio_services as services
from app.domain.studio_models import tasks
from tests.util import fresh_client


@pytest.fixture
def servers(monkeypatch):
    calls = []
    replies = {
        "11434/v1/models": {"data": [{"id": "tiny:latest"}, {"id": "forwarded"}]},
        "11434/api/tags": {
            "models": [
                {"name": "tiny:latest", "details": {"format": "gguf", "quantization_level": "Q4_K_M"}, "size": 45000},
                {"name": "forwarded", "remote_model": "large", "remote_host": "https://example.invalid"},
                {"name": "text-embedding-v1", "details": {"format": "gguf"}},
            ]
        },
        "1234/api/v1/models": {"models": [{"type": "llm", "key": "my-llm"}, {"type": "embedding", "key": "embed"}]},
        "8000/v1/models": {"data": [{"id": "private-model"}]},
    }

    def send(self, request, **kwargs):
        assert request.url.host == "127.0.0.1" and "authorization" not in request.headers
        key = f"{request.url.port}{request.url.path}"
        calls.append(key)
        return (
            httpx.Response(200, json=replies[key], request=request)
            if key in replies
            else httpx.Response(404, request=request)
        )

    monkeypatch.setattr(services.RetryingClient, "send", send)
    return calls, replies


def test_one_action_reuses_personal_connection_and_keeps_defaults(servers):
    fresh_client()
    found = services.discover()
    rows = {m["id"]: m for s in found for m in s["models"]}
    assert set(rows) == {"tiny:latest", "forwarded", "my-llm", "private-model"}
    assert rows["forwarded"]["location"] == "remote"
    assert rows["tiny:latest"]["location"] == "local" and rows["private-model"]["location"] == "unknown"
    with SessionLocal() as db:
        me = db.scalar(select(User)).id
        with pytest.raises(tasks.TaskError):
            services.activate(db, me, "ollama", "forwarded", allow_remote=False)
        first = services.activate(db, me, "ollama", "tiny:latest", allow_remote=False)
        second = services.activate(db, me, "ollama", "tiny:latest", allow_remote=False)
        assert first == second and first["model"] == "tiny:latest"
        assert len(list(db.scalars(select(ProviderProfile).where(ProviderProfile.vendor == "ollama")))) == 1
        assert models.resolve_default(db, "chat", me) is None
        target, model, _ = resolve_chat_provider(db, first["provider_profile_id"], first["model"], user_id=me)
        assert target["base_url"] == "http://127.0.0.1:11434/v1" and model == "tiny:latest"
        assert services.activate(db, me, "ollama", "forwarded", allow_remote=True)["model"] == "forwarded"
        servers[1]["11434/api/tags"]["models"][0]["remote_host"] = "https://example.invalid"
        with pytest.raises(tasks.TaskError):
            services.activate(db, me, "ollama", "tiny:latest", allow_remote=False)


def test_host_and_model_are_revalidated_before_writing(servers):
    fresh_client()
    with SessionLocal() as db:
        me = db.scalar(select(User)).id
        for vendor, model in [("https://example.invalid", "tiny:latest"), ("ollama", "missing")]:
            with pytest.raises(tasks.TaskError):
                services.activate(db, me, vendor, model, allow_remote=True)
        assert db.scalar(select(ProviderProfile).where(ProviderProfile.vendor == "ollama")) is None
    assert servers[0] == ["11434/api/tags"]


def test_ollama_pull_accepts_only_registry_names():
    for name in ("../file", "http://example.org/a", "host:9999/x", "org//x", "unknown:cloud", "model-cloud"):
        with pytest.raises(tasks.TaskError):
            services.pull_name(name)
    assert services.pull_name("qwen2.5:0.5b") == "qwen2.5:0.5b"


def test_malformed_items_do_not_hide_usable_models_or_guess_where_they_run(servers):
    _, replies = servers
    replies["1234/api/v1/models"]["models"] = [
        None,
        {"key": 1, "type": "llm"},
        {"key": "mlx", "type": "llm", "format": "mlx", "quantization": "Q4"},
        {"key": "proxy", "type": "llm", "format": "unknown"},
    ]
    found = next(s for s in services.discover() if s["vendor"] == "lmstudio")
    assert [(m["id"], m["location"]) for m in found["models"]] == [("mlx", "local"), ("proxy", "unknown")]
    assert found["models"][0]["quant"] == "Q4"


def test_only_the_final_catalog_404_means_a_missing_endpoint(servers):
    calls, replies = servers
    del replies["1234/api/v1/models"], replies["8000/v1/models"]
    replies["1234/v1/models"] = {"data": [{"id": "test-chat"}]}
    client = fresh_client()
    results = {s["vendor"]: s for s in client.get("/api/studio/models/discover").json()}
    assert results["vllm"]["status"] == "endpoint_missing"
    assert not results["vllm"]["can_start"]
    assert results["lmstudio"]["models"][0]["id"] == "test-chat"
    assert calls.index("1234/api/v1/models") < calls.index("1234/v1/models")


@pytest.mark.parametrize("reply, expected", [
    (401, "auth"), (403, "auth"), (404, "endpoint_missing"), (503, "server_error"),
    (200, "unsupported"), (httpx.ReadTimeout, "timeout"), (httpx.RemoteProtocolError, "unsupported"),
])
def test_a_responding_or_slow_port_does_not_offer_start(monkeypatch, reply, expected):
    def send(self, request, **kwargs):
        if isinstance(reply, int):
            return httpx.Response(reply, json={"unrelated": True}, request=request)
        raise reply("unavailable", request=request)

    monkeypatch.setattr(services.RetryingClient, "send", send)
    row = services._probe(services._SERVICES["ollama"])
    assert row["status"] == expected
    assert not row["can_start"]


def test_unavailable_or_renamed_compatible_model_does_not_create_a_connection(servers):
    _, replies = servers
    replies["11434/v1/models"] = {"data": [{"id": "different"}]}
    client = fresh_client()
    response = client.post("/api/studio/models/connect", json={"vendor": "ollama", "model": "tiny:latest"})
    assert response.status_code == 422
    with SessionLocal() as db:
        assert db.scalar(select(ProviderProfile).where(ProviderProfile.vendor == "ollama")) is None


def test_pull_requires_terminal_success_and_cooperates_with_cancellation(monkeypatch):
    payload = [b'{"completed":10,"total":20}\n', b'{"status":"success"}\n']
    events = []

    def serve(self, request, **kwargs):
        assert str(request.url) == "http://127.0.0.1:11434/api/pull"
        return httpx.Response(200, content=b"".join(payload), request=request)

    monkeypatch.setattr(services.RetryingClient, "send", serve)
    result = services.pull("tiny", lambda *event: events.append(event), lambda: False)
    assert result["model"] == "tiny:latest"
    assert events == [("download", 10, 20)]
    with pytest.raises(tasks.TaskError, match="Cancelled"):
        services.pull("tiny", lambda *_: None, lambda: True)
    payload.pop()
    with pytest.raises(tasks.TaskError, match="confirm"):
        services.pull("tiny", lambda *_: None, lambda: False)


def test_invalid_engine_binding_never_resolves_to_another_service(servers):
    from app.domain.providers import credentials

    fresh_client()
    with SessionLocal() as db:
        owner = db.scalar(select(User)).id
        choice = services.activate(db, owner, "ollama", "tiny:latest", allow_remote=False)
        profile = db.get(ProviderProfile, choice["provider_profile_id"])
        for engine in ("deleted", None):
            profile.extra = {"studio_model": "ms-123", "studio_engine": engine}
            assert credentials.resolve_connection(db, profile, owner) is None
