"""Shared by opt-in, bundled cloud adapters. Standard library only, never log inputs or signed URLs."""

from __future__ import annotations

import json
import os
import re
import secrets
import sys
import time
from pathlib import Path
from urllib import error, parse, request

MIB = 1024 * 1024


class Failure(Exception):
    """Safe to return across the plugin boundary."""


def setting(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, "").strip() or default
    if value is None:
        raise Failure(f"Missing configuration: {name}")
    return value


def identifier(name: str, default: str | None = None) -> str:
    value = setting(name, default)
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,126}", value):
        raise Failure(f"Invalid identifier: {name}")
    return value


def output_dir() -> Path:
    return Path(setting("MOSAEL_PLUGIN_OUTPUT_DIR"))


def read_file(payload, limit_mb: int) -> bytes:
    path = Path(payload["file"])
    if not 0 < path.stat().st_size <= limit_mb * MIB:
        raise Failure(f"Expected a non-empty file up to {limit_mb} MiB.")
    return path.read_bytes()


def check_cancelled():
    flag = os.environ.get("MOSAEL_PLUGIN_CANCEL_FILE")
    if flag and Path(flag).exists():
        raise Failure("Cancelled")


def wait(seconds=2):
    for _ in range(seconds):
        check_cancelled()
        time.sleep(1)


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise Failure("Unexpected redirect from provider.")


def safe_url(url, *, domain):
    parts = parse.urlsplit(url)
    host = parts.hostname or ""
    if (
        parts.scheme != "https"
        or parts.username is not None
        or parts.port not in (443, None)
        or not (host == domain or host.endswith("." + domain))
    ):
        raise Failure("Unexpected result host.")
    return url


def send(url, headers=None, *, data=None, limit=16 * MIB, timeout=180):
    check_cancelled()
    req = request.Request(url, data=data, headers=headers or {})
    with request.build_opener(NoRedirect()).open(req, timeout=timeout) as response:
        raw = response.read(limit + 1)
        if len(raw) > limit:
            raise Failure("Provider response too large.")
        return raw, response.headers


def encode(value):
    return json.dumps(
        value, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def api(url, headers=None, body=None):
    data = None if body is None else encode(body)
    return json.loads(
        send(url, {"Content-Type": "application/json", **(headers or {})}, data=data)[0]
    )


def multipart(content, fields, filename="audio.wav"):
    boundary = secrets.token_hex(24)
    parts = []
    for name, value in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    parts.append(
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode()
    )
    parts.extend([content, f"\r\n--{boundary}--\r\n".encode()])
    return {"Content-Type": "multipart/form-data; boundary=" + boundary}, b"".join(
        parts
    )


def translate(payload, batch, *, count, size):
    lines = payload["texts"]
    target = payload["target"].strip()
    if (
        not target
        or not isinstance(lines, list)
        or not lines
        or not all(isinstance(line, str) for line in lines)
    ):
        raise Failure("Expected a target and text array.")
    output = lines.copy()

    def flush(group):
        values = batch([lines[i] for i in group], target)
        if len(values) != len(group) or any(
            not isinstance(value, str) or not value.strip() for value in values
        ):
            raise Failure("Provider did not return one translation per line.")
        for index, value in zip(group, values):
            output[index] = value

    group, total = [], 0
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        length = len(encode(line)) + 1
        if length > size:
            raise Failure("One line exceeds the provider request limit.")
        if group and (total + length > size or len(group) >= count):
            flush(group)
            group, total = [], 0
        group.append(index)
        total += length
    if group:
        flush(group)
    return {"texts": output}


def run(handler):
    try:
        event = json.load(sys.stdin)
        result = handler(event["tool"], event["input"])
        reply = {"ok": True, "output": result}
    except Failure as exc:
        reply = {"ok": False, "error": str(exc)}
    except error.HTTPError as exc:
        reply = {
            "ok": False,
            "error": f"Provider HTTP {exc.code}. Check the account, region, quota and request.",
        }
    except (OSError, error.URLError):
        reply = {
            "ok": False,
            "error": "Network or file access failed. Check configuration before retrying.",
        }
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        reply = {
            "ok": False,
            "error": "Malformed input or unsupported provider response.",
        }
    print(json.dumps(reply, ensure_ascii=False, allow_nan=False))
