"""Gemini 原生生图的目录、传输及计费边界。"""

import base64
import json
from io import BytesIO

import httpx
import pytest
from PIL import Image

from app.ai import gemini_models
from app.ai.providers.contracts.generation import (
    REFERENCE_IMAGE, GenerationAdapterContext, GenerationAdapterError, GenerationRequest, SourceAsset,
)
from app.ai.providers.registry import get_generation_adapter
from app.domain.generation_catalog import builtin_models_for, profile_id_for

MODEL = "gemini-nano-banana-3"


def _call(tmp_path, monkeypatch, payload, *, sources=(), parameters=None, model=MODEL):
    calls = []

    def send(client, request, **kwargs):
        calls.append(request)
        return httpx.Response(200, json=payload, request=request)

    monkeypatch.setattr("app.core.http_retry.RetryingClient.send", send)
    adapter = get_generation_adapter("google", "image")
    assert adapter
    request = GenerationRequest("image", model, "西湖", sources=sources, parameters=parameters or {})
    result = adapter.generate(request, GenerationAdapterContext("test", "google", "only-for-google"), tmp_path)
    assert len(calls) == 1
    return result, calls[0]


def test_image_models_never_leak_into_gemini_chat():
    for model in [MODEL, "gemini-nano-banana-2.1", "gemini-3.1-flash-lite-image"]:
        assert model in builtin_models_for("google", "image")
        assert profile_id_for("google", model, "image")
        assert not gemini_models.is_chat_model("models/" + model)
    assert gemini_models.is_chat_model("gemini-3.8-flash")


def test_native_image_request_and_clean_metering(tmp_path, monkeypatch):
    buf = BytesIO()
    Image.new("RGB", (4, 4), "red").save(buf, format="PNG")
    image = buf.getvalue()
    source = tmp_path / "source.png"
    source.write_bytes(image)
    encoded = base64.b64encode(image).decode()
    parts = [
        {"thought": True, "inlineData": {"mimeType": "image/png", "data": "not-a-final-image"}},
        {"text": "caption"}, {"inlineData": {"mimeType": "image/png", "data": encoded}},
    ]
    usage = {"promptTokenCount": 120, "candidatesTokenCount": 600}
    payload = {"candidates": [{"content": {"parts": parts}}], "usageMetadata": usage}
    result, http = _call(tmp_path, monkeypatch, payload, sources=(SourceAsset(REFERENCE_IMAGE, source),),
                         parameters={"aspect_ratio": "16:9", "resolution": "2K"})
    assert http.url == f"https://generativelanguage.googleapis.com/v1/models/{MODEL}:generateContent"
    assert http.headers["x-goog-api-key"] == "only-for-google" and "authorization" not in http.headers
    body = json.loads(http.content)
    assert body["generationConfig"]["imageConfig"] == {"aspectRatio": "16:9", "imageSize": "2K"}
    assert {"inlineData": {"mimeType": "image/png", "data": encoded}} in body["contents"][0]["parts"]
    assert [path.read_bytes() for path in result.output_paths] == [image]
    assert result.raw_usage == {"usageMetadata": usage}


@pytest.mark.parametrize("payload", [
    {"promptFeedback": {"blockReason": "SAFETY"}},
    {"candidates": [{"content": {"parts": [{"text": "no output"}]}}]},
    {"candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": "AAAA"}}]}}]},
])
def test_malformed_or_blocked_response_never_becomes_an_asset(tmp_path, monkeypatch, payload):
    with pytest.raises(GenerationAdapterError):
        _call(tmp_path, monkeypatch, payload)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(("model", "parameters"), [
    ("unknown/model", {}), (MODEL, {"num_images": 2}), ("gemini-3.1-flash-lite-image", {"resolution": "4K"}),
])
def test_no_billed_call_for_invalid_combinations(tmp_path, monkeypatch, model, parameters):
    def fail(*args, **kwargs):
        pytest.fail("invalid inputs must fail before dispatch")
    monkeypatch.setattr("app.core.http_retry.RetryingClient.send", fail)
    adapter = get_generation_adapter("google", "image")
    assert adapter
    with pytest.raises(GenerationAdapterError):
        adapter.generate(GenerationRequest("image", model, "湖", parameters=parameters),
                         GenerationAdapterContext("test", "google", "test-only"), tmp_path)
