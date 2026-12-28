"""OpenAI chat wire protocol. Only ai_chat may send an arbitrary conversation.

The two loopback checks accept a model name and a client, never prompts, private
conversation data, tools or a provider profile. The MLX child receives its route
from the parent so that its isolated interpreter needs no Mosael imports.
"""

from contextlib import AbstractContextManager
from urllib.parse import urlsplit

import httpx

from app.core import http_retry

_PATH = "/chat/completions"
PROBE_TOKEN_LIMIT = 48
LOCAL_CHAT_ROUTE = "/v1" + _PATH


def post_conversation(
    base_url: str,
    payload: dict,
    *,
    headers: dict[str, str],
    client: httpx.Client | None,
    timeout: float,
    max_retries: int | None,
) -> httpx.Response:
    url = base_url.rstrip("/") + _PATH
    if client is not None:
        return client.post(url, headers=headers, json=payload, timeout=timeout)
    return http_retry.post(url, headers=headers, json=payload, timeout=timeout, max_retries=max_retries)


def _local_endpoint(base_url: str) -> str:
    url = urlsplit(base_url)
    if (url.scheme, url.hostname, url.path) != ("http", "127.0.0.1", "/v1") or url.query or url.fragment or url.username:
        raise ValueError("Expected a loopback model service.")
    return base_url + _PATH


def check_local_generation(client: httpx.Client, base_url: str, model: str) -> httpx.Response:
    return client.post(
        _local_endpoint(base_url),
        json={"model": model, "messages": [{"role": "user", "content": "Hi"}], "max_tokens": 1, "stream": False},
        timeout=60,
    )


def time_local_generation(client: httpx.Client, base_url: str, model: str) -> AbstractContextManager[httpx.Response]:
    prompt = "Repeat only this sentence: A small boat crossed the quiet lake."
    return client.stream(
        "POST",
        _local_endpoint(base_url),
        json={
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "max_tokens": PROBE_TOKEN_LIMIT,
            "stream": True,
            "stream_options": {"include_usage": True},
        },
    )
