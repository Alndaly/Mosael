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


@pytest.mark.parametrize("model", [MODEL, "flux-2-pro"])
def test_bfl_preserves_reference_order_and_separate_mask(model, tmp_path):
    import base64

    from PIL import Image

    from app.ai.providers.contracts.generation import SourceAsset
    from app.domain.generation.operations import validate_against_capabilities

    def asset(name, color):
        path = tmp_path / (name + ".png")
        Image.new("RGB", (64, 64), color).save(path)
        return SourceAsset(name, path)

    reference = asset("reference_image", "red")
    mask = asset("mask", "white")
    first = "https://cdn.example/input.png"
    second = base64.b64encode(reference.path.read_bytes()).decode()
    params = {"reference_image_url": first}
    if model == MODEL:
        sources = (reference, mask)
        expected = {"images": [first, second], "mask": base64.b64encode(mask.path.read_bytes()).decode(),
                    "aspect_ratio": "match_first_image", "resolution": "1MP", "mode": "quality"}
    else:
        sources = (reference,)
        params["seed"] = 0
        expected = {"input_image": first, "input_image_2": second, "seed": 0}
    validate_against_capabilities("bfl", model, "image", params, [{"role": s.role} for s in sources])
    req = GenerationRequest("image", model, "edit", parameters=params, sources=sources)

    def respond(request):
        assert request.url.path == f"/v1/{model}"
        assert json.loads(request.content) == {"prompt": "edit", "output_format": "png", **expected}
        return httpx.Response(200, json={"id": "abc123", "polling_url": POLL})

    adapter = get_generation_adapter("bfl", "image")
    adapter.validate_request(req)
    with httpx.Client(transport=httpx.MockTransport(respond), base_url="https://api.bfl.ai/v1") as client:
        assert adapter.submit(client, req) == POLL


@pytest.mark.parametrize(("model", "references", "masked", "valid"), [
    (MODEL, 10, False, True), (MODEL, 10, True, False), (MODEL, 9, True, True), (MODEL, 0, True, False),
    ("flux-2-pro", 8, False, True), ("flux-2-pro", 9, False, False), ("flux-2-pro", 1, True, False),
])
def test_bfl_mask_counts_toward_input_limit(model, references, masked, valid):
    from app.domain.generation.operations import GenerationDomainError, validate_against_capabilities

    params = {"reference_image_url": [f"https://cdn.example/{i}.png" for i in range(references)]}
    if masked:
        params["mask_url"] = "https://cdn.example/mask.png"
    req = GenerationRequest("image", model, "test", parameters=params)
    adapter = get_generation_adapter("bfl", "image")
    if valid:
        validate_against_capabilities("bfl", model, "image", params, [])
        adapter.validate_request(req)
    else:
        with pytest.raises(GenerationDomainError):
            validate_against_capabilities("bfl", model, "image", params, [])
        with pytest.raises(GenerationAdapterError):
            adapter.validate_request(req)


def test_bfl_mask_must_match_local_target_aspect_ratio(tmp_path):
    from PIL import Image

    from app.ai.providers.contracts.generation import SourceAsset

    reference = SourceAsset("reference_image", tmp_path / "source.png")
    mask = SourceAsset("mask", tmp_path / "mask.png")
    Image.new("RGB", (480, 320)).save(reference.path)
    Image.new("RGB", (320, 320)).save(mask.path)
    adapter = get_generation_adapter("bfl", "image")
    req = GenerationRequest("image", MODEL, "edit", sources=(reference, mask))
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("unexpected request"))) as client:
        with pytest.raises(GenerationAdapterError, match="aspect ratio"):
            adapter.submit(client, req)
