"""Official public endpoints. Resolve a single immutable snapshot before selecting quantization."""

from __future__ import annotations

import json
import math
import re
import time
import unicodedata
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlencode, urljoin, urlsplit

import httpx

from app.core.http_retry import RetryingClient
from app.core.outbound_guard import Origin, OutboundBlocked
from app.domain.studio_models.hub.contracts import (
    HubError,
    ModelFile,
    validate_path,
    validate_provider,
    validate_source,
)
from app.domain.studio_models.hub.visual import visual_format

HF = "https://huggingface.co"
MS = "https://modelscope.cn"
_METADATA_BYTES = 4 * 1024 * 1024
_DOMAINS = {
    "huggingface": ("huggingface.co", "hf.co"),
    "modelscope": ("modelscope.cn", "modelscope.ai"),
}


@dataclass(frozen=True, slots=True)
class Snapshot:
    revision: str
    license: str
    mlx: bool
    assets: dict[str, ModelFile]
    visual_format: str | None


def _wait_seconds(headers: httpx.Headers) -> int:
    retry = headers.get("Retry-After", "").strip()
    if retry.isdecimal() and len(retry) < 10:
        return max(1, int(retry))
    if retry:
        try:
            return max(1, math.ceil(parsedate_to_datetime(retry).timestamp() - time.time()))
        except ValueError, TypeError, OverflowError, OSError:
            pass
    # Hugging Face sends the seconds left in the current window as RateLimit: "resolvers";r=0;t=N.
    hint = re.search(r"(?:^|;)\s*t=(\d{1,9})(?:$|[;,])", headers.get("RateLimit", ""))
    return max(1, int(hint[1])) if hint else 5


class RateLimited(HubError):
    def __init__(self, headers: httpx.Headers) -> None:
        self.seconds = _wait_seconds(headers)
        super().__init__(
            f"Model service is rate limited (HTTP 429). Retry in {self.seconds}s. Saved files are retained."
        )


@contextmanager
def stream(source: str, url: str, *, offset: int = 0, timeout: float = 25) -> Generator[httpx.Response]:
    """Every redirect passes both the hub-specific host policy and the app's public egress guard."""
    headers = {"Accept-Encoding": "identity"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    try:
        with RetryingClient(timeout=timeout, max_retries=0, origin=Origin.GIVEN) as client:
            for _ in range(6):
                parts = urlsplit(url)
                host = parts.hostname or ""
                if (
                    parts.scheme != "https"
                    or parts.username is not None
                    or parts.port not in (443, None)
                    or not any(host == domain or host.endswith("." + domain) for domain in _DOMAINS[source])
                ):
                    raise HubError("Unexpected model download host.")
                with client.stream("GET", url, headers=headers) as response:
                    if response.is_redirect and response.headers.get("location"):
                        url = urljoin(url, response.headers["location"])
                        continue
                    if response.status_code == 429:
                        raise RateLimited(response.headers)
                    if response.status_code not in (200, 206):
                        raise HubError(f"Model service returned HTTP {response.status_code}. Check public access.")
                    yield response
                    return
        raise HubError("The model service redirected too many times.")
    except httpx.HTTPError, httpx.InvalidURL, OutboundBlocked:
        raise HubError("Cannot reach the model service. Check the network and retry.") from None


def _get(source: str, url: str, *, timeout: float = 8):
    started = time.monotonic()
    data = bytearray()
    with stream(source, url, timeout=timeout) as response:
        for chunk in response.iter_bytes(65536):
            if time.monotonic() - started > 15 or len(data) + len(chunk) > _METADATA_BYTES:
                raise HubError("The repository listing is too large or too slow to read.")
            data.extend(chunk)
    payload = json.loads(data)
    if isinstance(payload, dict) and (payload.get("Success") is False or payload.get("success") is False):
        raise HubError("The requested public model is unavailable.")
    return payload


def _license(row: dict) -> str:
    value = row.get("license") or (row.get("cardData") or {}).get("license")
    if not value:
        value = next((tag[8:] for tag in row.get("tags") or [] if tag.startswith("license:")), "")
    return value[:128] if isinstance(value, str) else ""


def search_models(source: str, query: str, limit: int) -> list[dict]:
    validate_provider(source)
    if not 1 <= limit <= 50 or len(query) > 160:
        raise HubError("Use a shorter query and a result limit between 1 and 50.")
    if source == "modelscope":
        params = urlencode({"search": query.strip(), "page_size": limit, "page_number": 1})
        rows = _get(source, f"{MS}/openapi/v1/models?{params}")["data"]["models"]
    else:
        params = urlencode({"search": query.strip(), "limit": limit})
        rows = _get(source, f"{HF}/api/models?{params}")
    results = []
    for row in rows[:limit]:
        repo = row.get("id") or ""
        try:
            validate_source(source, repo, "")
        except HubError:
            continue
        tags = [tag[:128] for tag in row.get("tags") or [] if isinstance(tag, str)]
        results.append(
            {
                "source": source,
                "repo": repo,
                "downloads": int(row.get("downloads") or 0),
                "likes": int(row.get("likes") or 0),
                "tags": tags[:40],
                "visual": visual_format(row) is not None,
                "license": _license(row),
                "gated": bool(row.get("gated")),
                "author": repo.partition("/")[0],
            }
        )
    return results


def _ms_commit(repo: str) -> str:
    data = _get("modelscope", f"{MS}/api/v1/models/{repo}/revisions")["Data"]["RevisionMap"]
    branches = {row["Revision"]: row["Sha"] for row in data["Branches"]}
    revision = branches.get("master") or branches.get("main")
    if not revision:
        raise HubError("Cannot resolve the default ModelScope branch.")
    validate_source("modelscope", repo, revision)
    return revision


def _entries(source: str, rows: list) -> dict[str, ModelFile]:
    files = {}
    seen = set()
    if not isinstance(rows, list) or len(rows) > 4096:
        raise HubError("The repository has too many files.")
    for row in rows:
        if source == "modelscope":
            if row.get("Type") != "blob":
                continue
            name, digest, blob = row["Path"], row.get("Sha256") or "", ""
            size = row.get("Size")
        else:
            name = row["rfilename"]
            digest = (row.get("lfs") or {}).get("sha256") or ""
            # The Git blob ID of an LFS pointer is NOT a checksum of the weights.
            blob = "" if row.get("lfs") else row.get("blobId") or ""
            size = row.get("size")
        if not name.lower().endswith((".gguf", ".safetensors", ".json", ".txt", ".model", ".jinja")):
            continue
        validate_path(name)
        alias = unicodedata.normalize("NFC", name).casefold()
        if alias in seen:
            raise HubError("Duplicate repository filenames.")
        seen.add(alias)
        if not isinstance(size, int) or not 0 < size < 1 << 43:
            continue
        if not (re.fullmatch("[0-9a-f]{64}", digest) or re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", blob)):
            continue
        files[name] = ModelFile(name, size, digest, blob)
    return files


def _ms_license(repo: str) -> str:
    # This endpoint may contain a whole README, so the ordinary metadata byte limit still applies.
    try:
        return _license(_get("modelscope", f"{MS}/openapi/v1/models/{repo}", timeout=4)["data"])
    except ValueError, TypeError, KeyError, AttributeError:
        return ""


def snapshot(source: str, repo: str, revision: str, *, include_license: bool = False) -> Snapshot:
    validate_source(source, repo, revision)
    if source == "modelscope":
        commit = revision or _ms_commit(repo)
        url = f"{MS}/api/v1/models/{repo}/repo/files?Revision={commit}&Recursive=True"
        rows = _get(source, url)["Data"]["Files"]
        # This endpoint silently truncates large folders. Never construct a partial plan.
        if len(rows) >= 3000:
            raise HubError("ModelScope file list may be incomplete. Choose a smaller repository.")
        files = _entries(source, rows)
        return Snapshot(
            commit, _ms_license(repo) if include_license else "", "mlx" in repo.lower(), files, visual_format({}, files)
        )
    suffix = f"/revision/{revision}" if revision else ""
    model = _get(source, f"{HF}/api/models/{repo}{suffix}?blobs=true")
    commit = model["sha"]
    if not commit or (revision and commit != revision):
        raise HubError("The model revision changed. Refresh the model listing.")
    validate_source(source, repo, commit)
    mlx = "mlx" in repo.lower() or model.get("library_name") == "mlx" or "mlx" in (model.get("tags") or ())
    files = _entries(source, model["siblings"])
    return Snapshot(commit, _license(model), mlx, files, visual_format(model, files))


def download_url(source: str, repo: str, revision: str, path: str) -> str:
    if source == "modelscope":
        params = urlencode({"Revision": revision, "FilePath": path})
        return f"{MS}/api/v1/models/{repo}/repo?{params}"
    return f"{HF}/{repo}/resolve/{revision}/{quote(path)}"
