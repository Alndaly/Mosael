"""Black Forest Labs 仅使用模拟 HTTP，测区域回执、合规终态及凭据隔离。"""

import json

import httpx
import pytest

from app.ai.providers import get_generation_adapter
from app.ai.providers.contracts.generation import (
    GenerationAdapterContext, GenerationAdapterError, GenerationRequest, RemoteTaskWatch, watching_remote_tasks,
)
from app.domain.billing.price_reference import lookup
from app.domain.generation_catalog import builtin_models_for

MODEL = "flux-3.1-image"
REQUEST = GenerationRequest("image", MODEL, "clouds", parameters={"resolution": "2MP", "aspect_ratio": "3:2"})
CONTEXT = GenerationAdapterContext(None, "bfl", "fake:local")
POLL = "https://api.us.bfl.ai/v1/get_result?id=abc123"


def test_bfl_follows_issued_region_until_ready(monkeypatch, tmp_path):
    from app.ai.providers.adapters.bfl import generation
    from app.ai.providers.adapters.shared import polling, queued_media

    adapter = get_generation_adapter("bfl", "image")
    assert MODEL in builtin_models_for("bfl", "image")
    statuses = iter(["Pending", "Reasoning", "Generating", "Ready", "Ready"])
    receipts, calls = [], []

    def respond(request):
        assert request.headers["x-key"] == CONTEXT.api_key
        calls.append(request.method)
        if request.method == "POST":
            assert str(request.url) == "https://api.bfl.ai/v1/flux-3.1-image"
            assert json.loads(request.content) == {"prompt": "clouds", "aspect_ratio": "3:2", "resolution": "2MP",
                                                  "mode": "quality", "output_format": "png"}
            return httpx.Response(200, json={"id": "abc123", "polling_url": POLL})
        assert str(request.url) == POLL
        return httpx.Response(200, json={"id": "abc123", "status": next(statuses),
                                         "result": {"sample": "https://cdn.example/sample.png"}})

    def download(url, path, **kwargs):
        assert url == "https://cdn.example/sample.png" and not kwargs.get("trusted_headers")
        path.write_bytes(b"mock")
        return "image/png"

    monkeypatch.setattr(generation, "RetryingClient", lambda **kw: httpx.Client(transport=httpx.MockTransport(respond), **kw))
    monkeypatch.setattr(queued_media, "download_to_path", download)
    monkeypatch.setattr(polling, "_pause", lambda _: None)
    with watching_remote_tasks(RemoteTaskWatch(receipts.append, lambda: False, lambda _: None)):
        generated = adapter.generate(REQUEST, CONTEXT, tmp_path)
    assert receipts == [POLL]
    assert generated.output_paths[0].read_bytes() == b"mock"
    assert generated.usage["resolution"] == "2MP"
    assert not adapter.cancel_remote(POLL, REQUEST, CONTEXT)
    adapter.resume(POLL, REQUEST, CONTEXT, tmp_path)
    assert calls == ["POST", "GET", "GET", "GET", "GET", "GET"]
    assert {e.resolution: e.unit_amount_micros for e in lookup("bfl", MODEL)} == {
        "": 30_000, "2mp": 42_000, "4mp": 60_000,
    }


@pytest.mark.parametrize("status", [
    "Task not found", "Request Moderated", "Content Moderated", "No Card Generated", "Error", "Ready", "unknown",
])
def test_bfl_stops_on_moderation_unknown_status_or_missing_media(status, monkeypatch, tmp_path):
    from app.ai.providers.adapters.bfl import generation

    def respond(request):
        return httpx.Response(200, json={"status": status, "id": "abc123"})

    monkeypatch.setattr(generation, "RetryingClient", lambda **kw: httpx.Client(transport=httpx.MockTransport(respond), **kw))
    with pytest.raises(GenerationAdapterError):
        generation.BflImageAdapter().resume(POLL, REQUEST, CONTEXT, tmp_path)


@pytest.mark.parametrize("url", [
    "https://api.us.bfl.ai.evil.example/v1/get_result?id=abc123",
    "https://api.bfl.ai@evil.example/v1/get_result?id=abc123",
    "https://api.bfl.ai/v1/get_result?id=abc123&url=foreign",
    "https://api.bfl.ai/v1/get_result?id=other",
    "http://api.bfl.ai/v1/get_result?id=abc123",
])
def test_bfl_rejects_untrusted_poll_url_on_submit(url, monkeypatch, tmp_path):
    from app.ai.providers.adapters.bfl import generation

    def respond(request):
        assert request.method == "POST"
        return httpx.Response(200, json={"id": "abc123", "polling_url": url})

    monkeypatch.setattr(generation, "RetryingClient", lambda **kw: httpx.Client(transport=httpx.MockTransport(respond), **kw))
    with pytest.raises(GenerationAdapterError):
        generation.BflImageAdapter().generate(REQUEST, CONTEXT, tmp_path)
