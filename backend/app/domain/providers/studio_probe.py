"""Opt-in, fixed local chat benchmark. No profile, API key, history, tools or returned model text."""

import json
from collections.abc import Generator
from time import monotonic
from urllib.parse import urlsplit

import httpx

from app.core.http_retry import RetryingClient
from app.core.outbound_guard import OutboundBlocked
from app.domain.providers import studio_services
from app.domain.studio_models.tasks import TaskError

_PROMPT = "Repeat only this sentence: A small boat crossed the quiet lake."
_MAX_TOKENS = 48
_TIMEOUT = 60


def _events(response: httpx.Response, start: float) -> Generator[bytes]:
    """Bound the stream before line assembly, including a peer that never sends a newline."""
    pending = b""
    size = 0
    for chunk in response.iter_bytes():
        size += len(chunk)
        if size > 256 * 1024 or monotonic() - start > _TIMEOUT:
            raise TaskError("The local model test exceeded its response or time limit.")
        *lines, pending = (pending + chunk).split(b"\n")
        for line in lines:
            if line.startswith(b"data:"):
                yield line[5:].strip()
    if pending.startswith(b"data:"):
        yield pending[5:].strip()


def _measure(response: httpx.Response, start: float) -> dict:
    first = tokens = None
    finished = False
    for data in _events(response, start):
        if data == b"[DONE]":
            finished = True
            break
        if not data:
            continue
        event = json.loads(data)
        if event.get("error"):
            raise TaskError("The local service could not complete the model test.")
        count = (event.get("usage") or {}).get("completion_tokens")
        if type(count) is int and 0 < count <= _MAX_TOKENS:
            tokens = count
        for choice in event.get("choices") or []:
            content = (choice.get("delta") or {}).get("content")
            if first is None and isinstance(content, str) and content.strip():
                first = monotonic() - start
            if choice.get("finish_reason"):
                finished = True
    elapsed = monotonic() - start
    if first is None or not finished:
        raise TaskError("The local model returned no complete text response.")
    # End-to-end throughput includes loading, prefill and decoding. A chunk is not a token.
    return {
        "first_ms": round(first * 1000),
        "elapsed_ms": round(elapsed * 1000),
        "tokens_per_second": round(tokens / elapsed, 2) if tokens and elapsed > 0 else None,
    }


def probe(vendor: str, model: str) -> dict:
    endpoint = studio_services._SERVICES.get(vendor)
    if endpoint is None or not endpoint.local or urlsplit(endpoint.url).hostname != "127.0.0.1":
        raise TaskError("Unknown local service.")
    current = studio_services._probe(endpoint)
    selected = next((row for row in current["models"] if row["id"] == model), None)
    if selected is None or selected["location"] != "local" or "://" in model:
        raise TaskError("Only a confirmed local model can run this test. Refresh the service list.")

    payload = {
        "model": selected["id"],
        "messages": [{"role": "user", "content": _PROMPT}],
        "temperature": 0,
        "max_tokens": _MAX_TOKENS,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    try:
        with RetryingClient(trust_env=False, follow_redirects=False, max_retries=0, timeout=_TIMEOUT) as client:
            start = monotonic()
            with client.stream("POST", endpoint.url + "/chat/completions", json=payload) as response:
                response.raise_for_status()
                return _measure(response, start)
    except httpx.HTTPError, OutboundBlocked, ValueError, TypeError, AttributeError, RecursionError:
        raise TaskError("Local model test failed. Check the local service and its streaming support.") from None
