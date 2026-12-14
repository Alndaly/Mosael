"""评测走接口时的一点公用:非 2xx 一律抛,带上是哪个请求、回了什么 —— 报告里看得出是哪一步没准备成。"""

from __future__ import annotations

from typing import Any

import httpx


def ok(response: httpx.Response) -> Any:
    """这次请求的 JSON;失败就抛。"""
    return _checked(response).json()


def ok_text(response: httpx.Response) -> str:
    """这次请求的正文(导出的 JSONL 这类);失败就抛。"""
    return _checked(response).text


def _checked(response: httpx.Response) -> httpx.Response:
    if response.status_code >= 400:
        raise RuntimeError(f"{response.request.method} {response.request.url.path} → {response.status_code}: {response.text[:300]}")
    return response
