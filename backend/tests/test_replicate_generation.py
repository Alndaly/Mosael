"""离线验证 Replicate 官方模型的 predictions 协议和计价，不创建远端任务。"""

import json

import httpx
import pytest

from app.ai.providers import get_generation_adapter
from app.ai.providers.contracts.generation import (
    GenerationAdapterContext, GenerationAdapterError, GenerationRequest, RemoteTaskWatch, watching_remote_tasks,
)
from app.domain.billing.price_reference import lookup, lookup_for_relay
from app.domain.generation_catalog import builtin_models_for, profile_id_for

FLUX = "black-forest-labs/flux-3.1-image"
KLING = "kwaivgi/kling-v3-video"
STABLE = "stability-ai/stable-audio-2.5"
KEY = "mock-token-private"
CONTEXT = GenerationAdapterContext(None, "replicate", KEY, base_url="https://unrelated.example")
RECEIPT = "/predictions/abc123"


@pytest.mark.parametrize(("kind", "model", "parameters", "expected"), [
    ("image", FLUX, {"aspect_ratio": "1:1", "resolution": "2MP"},
     {"aspect_ratio": "1:1", "resolution": "2MP", "mode": "quality", "output_format": "webp"}),
    ("video", KLING, {"duration_seconds": 6, "aspect_ratio": "9:16", "generate_audio": False, "resolution": "720p"},
     {"duration": 6, "aspect_ratio": "9:16", "generate_audio": False, "mode": "standard"}),
    ("video", KLING, {"duration_seconds": 10, "generate_audio": True, "resolution": "1080p"},
     {"duration": 10, "generate_audio": True, "mode": "pro"}),
    ("audio", STABLE, {"duration_seconds": 80}, {"duration": 80}),
])
def test_replicate_predictions(kind, model, parameters, expected, monkeypatch, tmp_path):
    from app.ai.providers.adapters.replicate import generation
    from app.ai.providers.adapters.shared import polling, queued_media

    adapter = get_generation_adapter("replicate", kind)
    assert model in builtin_models_for("replicate", kind)
    assert profile_id_for("replicate", model, kind)
    calls, receipts, settled = [], [], []
    output = "https://replicate.delivery/foo/data"
    statuses = iter(["starting", "processing", "succeeded", "succeeded"])

    def respond(req):
        assert req.url.host == "api.replicate.com" and req.headers["Authorization"] == f"Bearer {KEY}"
        calls.append(req.method)
        if req.method == "POST":
            assert req.url.path == f"/v1/models/{model}/predictions"
            assert json.loads(req.content) == {"input": {"prompt": "waves", **expected}}
            return httpx.Response(201, json={"id": "abc123", "urls": {"get": "https://wrong.example"}})
        assert req.url.path == "/v1" + RECEIPT
        return httpx.Response(200, json={
            "status": next(statuses), "output": [output] if kind == "image" else output,
            "logs": KEY, "metrics": {"predict_time": 12.6},
        })

    def download(url, target, **kwargs):
        assert url == output and not kwargs.get("trusted_headers")
        target.write_bytes(b"media")
        return {"image": "image/webp", "audio": "audio/wav", "video": "video/mp4"}[kind]

    monkeypatch.setattr(generation, "RetryingClient", lambda **kw: httpx.Client(transport=httpx.MockTransport(respond), **kw))
    monkeypatch.setattr(queued_media, "download_to_path", download)
    monkeypatch.setattr(polling, "_pause", lambda _: None)
    request = GenerationRequest(kind, model, "waves", parameters=parameters)
    with watching_remote_tasks(RemoteTaskWatch(receipts.append, lambda: False, settled.append)):
        result = adapter.generate(request, CONTEXT, tmp_path)
    assert receipts == [RECEIPT]
    assert KEY not in str(settled) + str(result.raw_usage)
    assert result.output_paths[0].read_bytes() == b"media"
    assert result.output_paths[0].suffix == {"image": ".webp", "video": ".mp4", "audio": ".wav"}[kind]
    if kind == "image":
        assert result.usage["resolution"] == "2MP"
    if kind == "video":
        assert result.usage["video_seconds"] == parameters["duration_seconds"]
    adapter.resume(RECEIPT, request, CONTEXT, tmp_path)
    with pytest.raises(GenerationAdapterError):
        adapter.resume("https://wrong.example", request, CONTEXT, tmp_path)
    assert calls == ["POST", "GET", "GET", "GET", "GET"]


@pytest.mark.parametrize("status", ["canceled", "failed", "aborted", "succeeded"])
def test_replicate_cancel_and_error(monkeypatch, tmp_path, status):
    from app.ai.providers.adapters.replicate import generation

    calls = []
    def respond(req):
        calls.append((req.method, req.url.path))
        return httpx.Response(200, json={"status": status, "error": f"test {KEY}"})

    monkeypatch.setattr(generation, "RetryingClient", lambda **kw: httpx.Client(transport=httpx.MockTransport(respond), **kw))
    request = GenerationRequest("audio", STABLE, "waves")
    adapter = generation.ReplicateGenerationAdapter("audio")
    assert adapter.cancel_remote(RECEIPT, request, CONTEXT) == (status == "canceled")
    with pytest.raises(GenerationAdapterError) as exc:
        adapter.resume(RECEIPT, request, CONTEXT, tmp_path)
    assert KEY not in str(exc.value)
    assert calls == [("POST", "/v1/predictions/abc123/cancel"), ("GET", "/v1/predictions/abc123")]


def test_queue_prices_are_scoped_to_each_gateway_and_its_default_audio_setting():
    for vendor, model, unit, micros in (
        ("replicate", STABLE, "audio", 200_000),
        ("fal", "fal-ai/stable-audio-25/text-to-audio", "audio", 200_000),
        ("fal", "fal-ai/elevenlabs/sound-effects/v2", "audio_second", 2_000),
        ("fal", "fal-ai/kling-video/v3/standard/text-to-video", "video_second", 126_000),
    ):
        assert [(price.billing_unit, price.unit_amount_micros) for price in lookup(vendor, model)] == [(unit, micros)]
        assert lookup_for_relay(model) == []
    assert {entry.resolution: entry.unit_amount_micros for entry in lookup("replicate", KLING)} == {
        "": 252_000, "1080p": 336_000,
    }
    assert {entry.resolution: entry.unit_amount_micros for entry in lookup("replicate", FLUX)} == {
        "": 30_000, "2mp": 42_000, "4mp": 60_000,
    }
