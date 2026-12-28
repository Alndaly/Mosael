"""Exercise the fixed diagnostic and real streaming parser with no network or user data."""

import json

import httpx
import pytest

from app.core.http_retry import RetryingClient
from app.domain.providers import studio_probe
from app.domain.studio_models.tasks import TaskError


def event(**fields):
    return b"data: " + json.dumps(fields, ensure_ascii=False).encode() + b"\r\n\r\n"


def text(content):
    return event(choices=[{"delta": {"content": content}}])


DONE = b"data: [DONE]\n\n"


@pytest.fixture
def service(monkeypatch):
    requests = []
    clock = 0.0
    responses = iter(())

    class Stream(httpx.SyncByteStream):
        def __init__(self, chunks):
            self.chunks = chunks

        def __iter__(self):
            nonlocal clock
            for delay, chunk in self.chunks:
                clock += delay
                yield chunk

    def send(self, request, **kwargs):
        requests.append(request)
        assert not self.follow_redirects and not self.trust_env
        assert not {"authorization", "cookie", "x-api-key"}.intersection(request.headers)
        assert request.url.host == "127.0.0.1"
        item = next(responses)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, list):
            return httpx.Response(200, stream=Stream(item), request=request)
        item.request = request
        return item

    def setup(*chunks, listing=None, reply=None):
        nonlocal responses
        discovery = listing or httpx.Response(200, json={"models": [{"name": "tiny", "details": {"format": "gguf"}}]})
        responses = iter([discovery, reply if reply is not None else list(chunks)])
        return requests

    monkeypatch.setattr(studio_probe, "monotonic", lambda: clock)
    monkeypatch.setattr(RetryingClient, "send", send)
    return setup


def test_only_visible_text_counts_and_real_usage_is_measured(service):
    first = text("你好")
    cut = first.index("你".encode()) + 1
    calls = service(
        (0.01, b": connected\n\n"),
        (0.02, event(choices=[{"delta": {"role": "assistant", "reasoning_content": "hidden"}}])),
        (0.01, text("  ")),
        (0.03, first[:cut]),
        (0.03, first[cut:]),
        (0.1, text("世界")),
        (0.2, event(choices=[], usage={"completion_tokens": 8})),
        (0.1, DONE),
    )
    result = studio_probe.probe("ollama", "tiny")
    assert result == {"first_ms": 100, "elapsed_ms": 500, "tokens_per_second": 16.0}
    discovery, post = calls
    assert discovery.method == "GET" and discovery.url.path == "/api/tags"
    assert post.method == "POST" and str(post.url) == "http://127.0.0.1:11434/v1/chat/completions"
    body = json.loads(post.content)
    assert body["model"] == "tiny" and body["stream"] and body["stream_options"] == {"include_usage": True}
    assert 0 < body["max_tokens"] <= 64
    assert set(body) == {"model", "messages", "max_tokens", "temperature", "stream", "stream_options"}
    (prompt,) = body["messages"]
    assert prompt["role"] == "user" and 0 < len(prompt["content"]) < 160


@pytest.mark.parametrize("usage", [None, {"prompt_tokens": 10}, {"completion_tokens": True}, {"completion_tokens": 0}])
def test_lmstudio_never_estimates_tokens_from_chunks(service, usage):
    listing = httpx.Response(200, json={"models": [{"type": "llm", "format": "mlx", "key": "org/tiny"}]})
    calls = service((0.1, text("hello") + text("!") + event(usage=usage) + DONE), listing=listing)
    result = studio_probe.probe("lmstudio", "org/tiny")
    assert result == {"first_ms": 100, "elapsed_ms": 100, "tokens_per_second": None}
    assert calls[-1].url.port == 1234


@pytest.mark.parametrize(
    ("vendor", "model", "listing", "count"),
    [
        ("https://example.invalid", "tiny", {}, 0),
        ("openai", "tiny", {}, 0),
        ("ollama", "gone", {"models": []}, 1),
        ("ollama", "remote", {"models": [{"name": "remote", "remote_host": "https://example.invalid"}]}, 1),
        ("ollama", "unknown", {"models": [{"name": "unknown"}]}, 1),
        ("ollama", "https://example.invalid", {"models": [{"name": "https://example.invalid", "format": "gguf"}]}, 1),
        ("vllm", "unknown", {"data": [{"id": "unknown"}]}, 1),
    ],
)
def test_unknown_missing_or_relayed_models_never_receive_a_prompt(service, vendor, model, listing, count):
    calls = service(listing=httpx.Response(200, json=listing))
    with pytest.raises(TaskError):
        studio_probe.probe(vendor, model)
    assert len(calls) == count and all(request.method == "GET" for request in calls)


def test_every_run_rechecks_location_and_stops_when_the_service_switches_to_a_relay(service):
    calls = service((0.3, text("ok") + event(choices=[{"finish_reason": "stop"}])))
    assert studio_probe.probe("ollama", "tiny")["first_ms"] == 300
    service(listing=httpx.Response(200, json={"models": [{"name": "tiny", "format": "gguf", "remote_model": "paid"}]}))
    with pytest.raises(TaskError):
        studio_probe.probe("ollama", "tiny")
    assert [request.method for request in calls] == ["GET", "POST", "GET"]


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(307, headers={"location": "https://example.invalid/PRIVATE"}),
        httpx.Response(503, text="PRIVATE"),
        httpx.ReadTimeout("PRIVATE"),
        [(0.1, text(" ") + DONE)],
        [(0.2, event(choices=[{"delta": {"reasoning_content": "PRIVATE"}}]) + DONE)],
        [(0.1, text("ok") + event(error={"message": "PRIVATE"}) + DONE)],
        [(0.1, text("PRIVATE"))],
        [(0.1, b"data: PRIVATE\n\n")],
        [(0.1, b"data: " + b"x" * 300_000)],
        [(90, text("late") + DONE)],
    ],
)
def test_no_retries_redirects_unbounded_or_incomplete_output_and_no_body_leaks(service, reply):
    calls = service(reply=reply)
    with pytest.raises(TaskError) as error:
        studio_probe.probe("ollama", "tiny")
    assert len(calls) == 2 and "PRIVATE" not in str(error.value)
