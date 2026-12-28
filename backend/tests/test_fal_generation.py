"""fal.ai 的付费队列用内存传输模拟，禁止触发真实提交。"""

from pathlib import Path

import httpx
import pytest

from app.ai.providers import get_generation_adapter
from app.ai.providers.adapters.shared import queued_media
from app.ai.providers.contracts.generation import (
    GenerationAdapterContext,
    GenerationAdapterError,
    GenerationRequest,
    RemoteTaskWatch,
    SourceAsset,
    watching_remote_tasks,
)
from app.domain.generation.operations import GenerationDomainError, validate_against_capabilities
from app.domain.generation_catalog import builtin_models_for, known_capabilities_for, profile_id_for

FLUX = "fal-ai/flux-2/klein/9b"
KLING = "fal-ai/kling-video/v3/standard/text-to-video"
I2V = "fal-ai/kling-video/v3/standard/image-to-video"
I2V_PRO = "fal-ai/kling-video/v3/pro/image-to-video"
MUSIC = "fal-ai/stable-audio-25/text-to-audio"
SFX = "fal-ai/elevenlabs/sound-effects/v2"


@pytest.mark.parametrize(("kind", "model", "invalid"), [
    ("image", FLUX, {"num_images": 5}),
    ("image", FLUX, {"aspect_ratio": "10:1"}),
    ("video", KLING, {"duration_seconds": 16}),
    ("video", KLING, {"generate_audio": "false"}),
    ("audio", MUSIC, {"duration_seconds": 191}),
    ("audio", SFX, {"duration_seconds": 23}),
    ("audio", SFX, {"lyrics": "not a song"}),
])
def test_fal_catalog_validates_before_dispatch(kind, model, invalid):
    assert model in builtin_models_for("fal", kind)
    assert profile_id_for("fal", model, kind)
    assert known_capabilities_for("fal", model, kind)
    with pytest.raises(GenerationDomainError):
        validate_against_capabilities("fal", model, kind, invalid, [])


@pytest.mark.parametrize(("kind", "model", "parameters", "payload"), [
    ("image", FLUX, {"num_images": 2, "aspect_ratio": "9:16"}, {"num_images": 2, "image_size": "portrait_16_9"}),
    ("video", KLING, {"duration_seconds": 12, "generate_audio": False, "aspect_ratio": "1:1"},
     {"duration": "12", "generate_audio": False, "aspect_ratio": "1:1"}),
    ("audio", MUSIC, {"duration_seconds": 60}, {"seconds_total": 60}),
    ("audio", SFX, {"duration_seconds": 3}, {"duration_seconds": 3}),
])
def test_fal_queue_and_resume(kind, model, parameters, payload, monkeypatch, tmp_path: Path):
    import json

    from app.ai.providers.adapters.fal import generation as fal
    from app.ai.providers.adapters.shared import polling

    root = "/".join(model.split("/")[:2])
    result = f"/{root}/requests/job-1"
    calls = []
    paths = []
    statuses = iter(["IN_QUEUE", "IN_PROGRESS", "COMPLETED", "COMPLETED"])
    media = "https://v3.fal.media/files/clip"
    key = "fake:local-secret"

    def respond(request):
        assert request.url.host == "queue.fal.run"
        assert request.headers["Authorization"] == f"Key {key}"
        calls.append((request.method, request.url.path))
        if request.method == "POST":
            assert request.url.path == f"/{model}"
            assert json.loads(request.content) == {("text" if model == SFX else "prompt"): "waves", **payload}
            return httpx.Response(200, json={"request_id": "job-1", "status_url": "https://invalid.example/key"})
        if request.url.path == f"{result}/status":
            return httpx.Response(200, json={"status": next(statuses), "response_url": "https://invalid.example/key"})
        assert request.url.path == result
        file = {"url": media}
        return httpx.Response(200, json={"images": [file, file]} if kind == "image" else {kind: file})

    def download(url, target, **kwargs):
        assert url == media and not kwargs.get("trusted_headers")
        target.write_bytes(b"mocked")
        return {"image": "image/png", "video": "video/mp4", "audio": "audio/mpeg"}[kind]

    monkeypatch.setattr(fal, "RetryingClient", lambda **kw: httpx.Client(transport=httpx.MockTransport(respond), **kw))
    monkeypatch.setattr(queued_media, "download_to_path", download)
    monkeypatch.setattr(polling, "_pause", lambda _: None)
    adapter = get_generation_adapter("fal", kind)
    request = GenerationRequest(kind, model, "waves", parameters=parameters)
    context = GenerationAdapterContext(None, "fal", key)
    with watching_remote_tasks(RemoteTaskWatch(paths.append, lambda: False, lambda _: None)):
        generated = adapter.generate(request, context, tmp_path)
    assert paths == [f"{result}/status"]
    assert len(generated.output_paths) == parameters.get("num_images", 1)
    assert all(f.read_bytes() == b"mocked" for f in generated.output_paths)
    assert len(calls) == 5
    adapter.resume(paths[0], request, context, tmp_path)
    assert calls[5:] == [("GET", paths[0]), ("GET", result)]
    with pytest.raises(GenerationAdapterError):
        adapter.resume("https://invalid.example/key", request, context, tmp_path)
    assert len(calls) == 7


def test_capability_refs_expose_only_the_selected_media_kind():
    from tests.util import fresh_client

    client = fresh_client()
    for kind, expected in (("image", {FLUX}), ("audio", {MUSIC, SFX}), ("video", {KLING, I2V, I2V_PRO})):
        response = client.get(f"/api/generation/capability-refs?kind={kind}")
        assert response.status_code == 200, response.text
        data = response.json()
        models = {row["model"] for row in data["models"] if row["provider"] == "fal"}
        assert models == expected
        profiles = {row["profile"] for row in data["profiles"] if row["profile"].startswith("fal-")}
        assert profiles == {profile_id_for("fal", model, kind) for model in expected}


@pytest.mark.parametrize(("code", "state", "confirmed"), [
    (200, "OK", True),
    (202, "CANCELLATION_REQUESTED", False),
    (400, "ALREADY_COMPLETED", False),
])
def test_fal_cancel_only_counts_confirmed_removal(monkeypatch, code, state, confirmed):
    from app.ai.providers.adapters.fal import generation as fal

    calls = []
    def respond(request):
        assert request.method == "PUT"
        calls.append(str(request.url))
        return httpx.Response(code, json={"status": state})

    monkeypatch.setattr(fal, "RetryingClient", lambda **kw: httpx.Client(transport=httpx.MockTransport(respond), **kw))
    adapter = fal.FalGenerationAdapter("audio")
    context = GenerationAdapterContext(None, "fal", "fake:local")
    request = GenerationRequest("audio", SFX, "waves")
    assert adapter.cancel_remote("/fal-ai/elevenlabs/requests/abc/status", request, context) is confirmed
    assert calls == ["https://queue.fal.run/fal-ai/elevenlabs/requests/abc/cancel"]


@pytest.mark.parametrize("cause", ["http", "failed", "missing-key", "malformed", "malicious-url", "too-long", "unknown"])
def test_fal_refuses_unsafe_or_failed_requests(monkeypatch, cause, tmp_path):
    from app.ai.providers.adapters.fal import generation as fal

    key = "fake:private-test-key"
    calls = []
    settled = []

    def respond(request):
        calls.append(str(request.url))
        if cause == "http":
            return httpx.Response(401, json={"detail": f"Invalid Key {key}"})
        if request.method == "POST":
            return httpx.Response(200, json={"request_id": "../redirect" if cause == "malformed" else "abc"})
        if request.url.path.endswith("/status"):
            body = {"status": "COMPLETED"}
            if cause == "failed":
                body["error"] = f"Invalid Key {key}"
            return httpx.Response(200, json=body)
        return httpx.Response(200, json={"audio": {"url": "file:///invalid"}})

    monkeypatch.setattr(fal, "RetryingClient", lambda **kw: httpx.Client(transport=httpx.MockTransport(respond), **kw))
    monkeypatch.setattr(queued_media, "download_to_path", lambda *_a, **_kw: pytest.fail("unexpected download"))
    adapter = fal.FalGenerationAdapter("audio")
    context = GenerationAdapterContext(None, "fal", "" if cause == "missing-key" else key, base_url="https://wrong.example")
    request = GenerationRequest("audio", "https://wrong.example" if cause == "unknown" else SFX,
                                "x" * 451 if cause == "too-long" else "waves")
    with watching_remote_tasks(RemoteTaskWatch(lambda _: None, lambda: False, settled.append)):
        with pytest.raises(GenerationAdapterError) as caught:
            adapter.generate(request, context, tmp_path)
    if cause in ("missing-key", "unknown", "too-long"):
        assert not calls
    assert all(url.startswith("https://queue.fal.run/") for url in calls)
    assert key not in str(caught.value)
    assert key not in str(settled)


@pytest.mark.parametrize("model", [I2V, I2V_PRO])
def test_fal_kling_keyframes_share_catalog_and_wire_format(model, tmp_path):
    import base64
    import json

    from PIL import Image

    start = tmp_path / "start.png"
    Image.new("RGB", (600, 300)).save(start)
    end = "https://cdn.example/last.png"
    params = {"last_frame_url": end, "duration_seconds": 15, "generate_audio": False, "cfg_scale": 0}
    validate_against_capabilities("fal", model, "video", params, [{"role": "first_frame"}])
    req = GenerationRequest("video", model, "waves", negative_prompt="noise", parameters=params,
                            sources=(SourceAsset("first_frame", start),))

    def respond(request):
        assert request.url.path == f"/{model}"
        assert json.loads(request.content) == {
            "prompt": "waves", "negative_prompt": "noise", "cfg_scale": 0, "duration": "15",
            "generate_audio": False, "end_image_url": end,
            "start_image_url": "data:image/png;base64," + base64.b64encode(start.read_bytes()).decode(),
        }
        return httpx.Response(200, json={"request_id": "job-2"})

    adapter = get_generation_adapter("fal", "video")
    adapter.validate_request(req)
    with httpx.Client(transport=httpx.MockTransport(respond), base_url="https://queue.fal.run") as client:
        assert adapter.submit(client, req) == "/fal-ai/kling-video/requests/job-2/status"


@pytest.mark.parametrize("params", [
    {}, {"last_frame_url": "https://cdn.example/last.png"},
    {"first_frame_url": ["https://cdn.example/a", "https://cdn.example/b"]},
    {"first_frame_url": "https://cdn.example/a", "cfg_scale": 1.01},
    {"image_url": "https://cdn.example/a", "aspect_ratio": "16:9"},
])
def test_fal_rejects_invalid_keyframes_before_charging(params):
    with pytest.raises(GenerationDomainError):
        validate_against_capabilities("fal", I2V, "video", params, [])
    with pytest.raises(GenerationAdapterError):
        get_generation_adapter("fal", "video").validate_request(GenerationRequest("video", I2V, "test", parameters=params))


@pytest.mark.parametrize("size", [(299, 300), (900, 300)])
def test_fal_checks_local_start_image_before_submit(size, tmp_path):
    from PIL import Image

    first = SourceAsset("first_frame", tmp_path / "source.png")
    Image.new("RGB", size).save(first.path)
    adapter = get_generation_adapter("fal", "video")
    req = GenerationRequest("video", I2V, "waves", sources=(first,))
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("unexpected request"))) as client:
        with pytest.raises(GenerationAdapterError, match="Kling"):
            adapter.submit(client, req)
