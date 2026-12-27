"""Stable Audio 同步接口。用内存传输核对真实 multipart 请求，避免计费。"""

import base64
from email.parser import BytesParser
from email.policy import default

import httpx
import pytest

from app.ai.providers import get_generation_adapter
from app.ai.providers.contracts.generation import (
    GenerationAdapterContext,
    GenerationAdapterError,
    GenerationRequest,
    RemoteTaskWatch,
    watching_remote_tasks,
)
from app.domain.generation.operations import GenerationDomainError, validate_against_capabilities
from app.domain.generation_catalog import builtin_models_for, known_capabilities_for, profile_id_for

MODEL = "stable-audio-2.5"
CONTEXT = GenerationAdapterContext(None, "stability", "test-only-token")


def test_only_stable_audio_is_registered():
    assert MODEL in builtin_models_for("stability", "audio")
    assert profile_id_for("stability", MODEL, "audio")
    assert get_generation_adapter("stability", "image") is None
    caps = known_capabilities_for("stability", MODEL, "audio")
    assert set(caps["modes"]) == {"text-to-music", "text-to-bgm", "text-to-sfx"}
    for params in ({"duration_seconds": 191}, {"output_format": "flac"}, {"lyrics": "invalid"}):
        with pytest.raises(GenerationDomainError):
            validate_against_capabilities("stability", MODEL, "audio", params, [])


def _mock_api(monkeypatch, respond):
    from app.ai.providers.adapters.stability import audio

    def client(**kwargs):
        assert kwargs.pop("max_retries") == 0
        assert not kwargs["follow_redirects"]
        return httpx.Client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(audio, "RetryingClient", client)
    return get_generation_adapter("stability", "audio")


@pytest.mark.parametrize(("params", "expected", "mime", "body"), [
    ({}, {"duration": "30", "output_format": "wav"}, "audio/wav", b"RIFF\x20\x00\x00\x00WAVEdata"),
    ({"duration_seconds": 190, "seed": 0, "output_format": "mp3"},
     {"duration": "190", "seed": "0", "output_format": "mp3"}, "audio/mpeg", b"ID3mock"),
])
def test_audio_request(monkeypatch, tmp_path, params, expected, mime, body):
    def respond(request):
        assert request.method == "POST"
        assert str(request.url) == "https://api.stability.ai/v2beta/audio/stable-audio-2/text-to-audio"
        assert request.headers["authorization"] == "Bearer test-only-token"
        assert request.headers["accept"] == "audio/*"
        content_type = request.headers["content-type"]
        assert content_type.startswith("multipart/form-data;")
        message = BytesParser(policy=default).parsebytes(f"Content-Type: {content_type}\r\n\r\n".encode() + request.content)
        fields = {
            part.get_param("name", header="content-disposition"): part.get_payload(decode=True).decode()
            for part in message.iter_parts()
        }
        assert fields == {"model": MODEL, "prompt": "溪水", **expected}
        return httpx.Response(200, headers={"content-type": mime, "finish-reason": "SUCCESS", "seed": "42"}, content=body)

    adapter = _mock_api(monkeypatch, respond)
    result = adapter.generate(GenerationRequest("audio", MODEL, "溪水", parameters=params), CONTEXT, tmp_path)
    [output] = result.output_paths
    assert output.suffix == "." + expected["output_format"]
    assert output.read_bytes() == body
    assert result.usage["audios"] == 1 and "audio_seconds" not in result.usage
    assert result.output_parameters[0]["seed"] == 42


@pytest.mark.parametrize("changes", [
    {"model": "unknown"}, {"kind": "image"}, {"prompt": " "}, {"prompt": "X" * 10001},
    {"negative_prompt": "noise"}, {"parameters": {"duration_seconds": True}},
    {"parameters": {"duration_seconds": 191}}, {"parameters": {"seed": 4294967295}},
    {"parameters": {"output_format": "flac"}}, {"parameters": {"lyrics": "x"}},
])
def test_invalid_inputs_never_submit(monkeypatch, tmp_path, changes):
    adapter = _mock_api(monkeypatch, lambda _: pytest.fail("unexpected paid request"))
    request = GenerationRequest(**{"kind": "audio", "model": MODEL, "prompt": "waves", **changes})
    with pytest.raises(GenerationAdapterError):
        adapter.generate(request, CONTEXT, tmp_path)


@pytest.mark.parametrize(("status", "body"), [(200, b"invalid"), (403, b"test-only-token"), (503, b"test-only-token")])
def test_failed_requests_leave_no_audio_or_secrets(monkeypatch, tmp_path, status, body):
    adapter = _mock_api(monkeypatch, lambda _: httpx.Response(status, headers={"content-type": "audio/wav"}, content=body))
    with pytest.raises(GenerationAdapterError) as exc:
        adapter.generate(GenerationRequest("audio", MODEL, "waves"), CONTEXT, tmp_path)
    assert CONTEXT.api_key not in str(exc.value.params)
    assert not list(tmp_path.iterdir())


def test_audio_3_reuses_only_the_result_id_after_restart(monkeypatch, tmp_path):
    from app.ai.providers.adapters.shared import polling

    monkeypatch.setattr(polling.time, "sleep", lambda _: None)
    generation = "e" * 64
    path = f"/v2beta/audio/results/{generation}"
    seen = []
    receipts = []
    encoded = base64.b64encode(b"ID3mock").decode()

    def respond(request):
        assert request.url.host == "api.stability.ai"
        assert request.headers["authorization"] == "Bearer test-only-token"
        seen.append(request.method)
        if request.method == "POST":
            assert request.url.path == "/v2beta/audio/stable-audio/text-to-audio"
            assert b"stable-audio-3" in request.content and b"380" in request.content
            return httpx.Response(202, json={"id": generation, "url": "https://untrusted.invalid/"})
        assert request.url.path == path and request.headers["accept"] == "application/json"
        if len(seen) == 2:
            return httpx.Response(202, json={"id": generation, "status": "in-progress"})
        return httpx.Response(200, json={"finish_reason": "SUCCESS", "audio": encoded, "seed": 18, "echo": CONTEXT.api_key})

    adapter = _mock_api(monkeypatch, respond)
    assert adapter.supports_resume and "stable-audio-3" in builtin_models_for("stability", "audio")
    request = GenerationRequest("audio", "stable-audio-3", "rain", parameters={"duration_seconds": 380, "output_format": "mp3"})
    with watching_remote_tasks(RemoteTaskWatch(receipts.append, lambda: False, lambda _: None)):
        first = adapter.generate(request, CONTEXT, tmp_path / "first")
    assert receipts == [path]
    resumed = adapter.resume(receipts[0], request, CONTEXT, tmp_path / "resumed")
    assert seen == ["POST", "GET", "GET", "GET"]
    for result in (first, resumed):
        assert result.output_paths[0].read_bytes() == b"ID3mock"
        assert result.output_parameters[0]["seed"] == 18
        assert encoded not in str(result.raw_usage) and CONTEXT.api_key not in str(result.raw_usage)
    for bad_path in ("https://untrusted.invalid/" + generation, path + "?foo", path + "/../x", ""):
        with pytest.raises(GenerationAdapterError):
            adapter.resume(bad_path, request, CONTEXT, tmp_path)
    with pytest.raises(GenerationAdapterError):
        adapter.resume(path, GenerationRequest("audio", MODEL, "waves"), CONTEXT, tmp_path)
    assert len(seen) == 4


@pytest.mark.parametrize("submission", [None, {"id": "../invalid"}, {"id": "e" * 63}])
def test_audio_3_rejects_malformed_receipts(monkeypatch, tmp_path, submission):
    def respond(request):
        assert request.method == "POST"
        return httpx.Response(202, json=submission)

    adapter = _mock_api(monkeypatch, respond)
    with pytest.raises(GenerationAdapterError) as exc:
        adapter.generate(GenerationRequest("audio", "stable-audio-3", "waves"), CONTEXT, tmp_path)
    assert exc.value.key == "providerErr_noTaskId"
