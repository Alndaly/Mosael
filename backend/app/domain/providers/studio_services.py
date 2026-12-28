"""Discover known local APIs only on explicit request. A local URL may still relay to a cloud."""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor

import httpx
from sqlalchemy.orm import Session

from app.core.http_retry import RetryingClient
from app.core.outbound_guard import OutboundBlocked
from app.domain.providers import connections, models, selection
from app.domain.providers.chat_endpoints import CHAT_ENDPOINTS, ChatEndpoint
from app.domain.studio_models import library, runtime
from app.domain.studio_models.runtime import external
from app.domain.studio_models.tasks import Cancelled, Progress, TaskError

_SERVICES = {entry.vendor: entry for entry in CHAT_ENDPOINTS if entry.local}
_NOT_CHAT = re.compile(r"(?:^|[-_/.:])(?:embed(?:ding|dings)?|rerank(?:er)?|whisper|tts)(?:$|[-_/.:])", re.I)


def _read(client: RetryingClient, url: str) -> dict:
    with client.stream("GET", url) as response:
        response.raise_for_status()
        raw = bytearray()
        for part in response.iter_bytes():
            raw.extend(part)
            if len(raw) > 4_000_000:
                raise ValueError("Model list too large")
    return json.loads(raw)


def _models(endpoint: ChatEndpoint) -> list[dict]:
    root = endpoint.url.removesuffix("/v1")
    with RetryingClient(trust_env=False, max_retries=0, timeout=3, follow_redirects=False) as client:
        if endpoint.vendor == "ollama":
            return _normalize(_read(client, root + "/api/tags")["models"], "ollama")
        if endpoint.vendor == "lmstudio":
            try:
                return _normalize(_read(client, root + "/api/v1/models")["models"], "lmstudio")
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code != 404:
                    raise
        return _normalize(_read(client, endpoint.url + "/models")["data"], "compatible")


def _normalize(rows: list, api: str) -> list[dict]:
    if not isinstance(rows, list):
        raise ValueError("Expected a model list.")
    items = {}
    field = {"ollama": "name", "lmstudio": "key", "compatible": "id"}[api]
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get(field), str):
            continue
        model = row[field].strip()
        if not model or not model.isprintable() or len(model) > 240 or _NOT_CHAT.search(model):
            continue
        if api == "lmstudio" and row.get("type") != "llm":
            continue
        details = row.get("details") if isinstance(row.get("details"), dict) else {}
        quantization = row.get("quantization")
        if isinstance(quantization, dict):
            quantization = quantization.get("name")
        if not isinstance(quantization, str):
            quantization = ""
        fmt = str(details.get("format") or row.get("format") or "")
        location = "unknown"
        if row.get("remote_host") or row.get("remote_model") or _is_cloud(model):
            location = "remote"
        elif api in ("ollama", "lmstudio") and fmt.lower() in ("gguf", "mlx", "safetensors"):
            location = "local"
        size = row.get("size") or row.get("size_bytes")
        items[model] = {
            "id": model,
            "location": location,
            "format": fmt,
            "quant": str(details.get("quantization_level") or quantization),
            "size": size if isinstance(size, int) and size >= 0 else 0,
        }
    return list(items.values())


def _is_cloud(name: str) -> bool:
    return bool(re.search(r"(?:^|[:/-])cloud(?:$|[-:])", name, re.I))


def _refused(error: BaseException | None) -> bool:
    # httpx wraps the OS error. httpcore can preserve it only as __context__.
    seen: set[int] = set()
    while error is not None and id(error) not in seen:
        if isinstance(error, OSError):
            return isinstance(error, ConnectionRefusedError)
        seen.add(id(error))
        error = error.__cause__ or error.__context__
    return False


def _probe(endpoint: ChatEndpoint) -> dict:
    info = {"vendor": endpoint.vendor, "label": endpoint.label, "url": endpoint.url, "can_start": False}
    try:
        return {**info, "models": _models(endpoint), "status": "ready"}
    except OutboundBlocked:
        problem = "blocked"
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        if code in {401, 403}:
            problem = "auth"
        elif code == 404:
            problem = "endpoint_missing"
        else:
            problem = "server_error" if code >= 500 else "unsupported"
    except httpx.TimeoutException:
        problem = "timeout"
    except httpx.ConnectError as exc:
        problem = "offline"
        info["can_start"] = _refused(exc) and external.available(endpoint.vendor)
    except httpx.HTTPError:
        problem = "unsupported"
    except ValueError, KeyError, TypeError, AttributeError:
        problem = "unsupported"
    return {**info, "models": [], "status": problem}


def discover() -> list[dict]:
    with ThreadPoolExecutor(max_workers=3, thread_name_prefix="studio-probe") as pool:
        return list(pool.map(_probe, _SERVICES.values()))


def start_service(vendor: str) -> dict:
    return external.start(vendor, lambda: _probe(_SERVICES[vendor]))


def activate(db: Session, owner_id: str, vendor: str, model: str, *, allow_remote: bool) -> dict:
    """Recheck the live service before enabling one model. Never change global defaults."""
    endpoint = _SERVICES.get(vendor)
    if endpoint is None:
        raise TaskError("Unknown local service.")
    row = next((m for m in _probe(endpoint)["models"] if m["id"] == model), None)
    if row is None:
        raise TaskError("The selected model is no longer available. Refresh the service list.")
    if row["location"] != "local" and not allow_remote:
        raise TaskError("Confirm the inference location before selecting this model.")
    # The native registry also contains models which the OpenAI endpoint cannot
    # serve. Confirm the exact identifier without sending any conversation.
    if vendor in {"ollama", "lmstudio"}:
        try:
            with RetryingClient(trust_env=False, max_retries=0, timeout=5, follow_redirects=False) as client:
                callable_models = _normalize(_read(client, endpoint.url + "/models")["data"], "compatible")
        except (httpx.HTTPError, OutboundBlocked, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise TaskError("The compatible model endpoint is unavailable. Check the local server.") from exc
        if not any(candidate["id"] == model for candidate in callable_models):
            raise TaskError("This model is missing from the compatible endpoint. Load it in the local service first.")
    profiles = selection.list_enabled_connections(db, owner_user_id=owner_id, auth_type="api_key")
    profile = next(
        (
            p
            for p in profiles
            if p.vendor == vendor
            and p.base_url.rstrip("/") == endpoint.url
            and not (p.extra or {}).get("studio_engine")
        ),
        None,
    )
    if profile is None:
        profile = connections.create_connection(
            db,
            owner_user_id=owner_id,
            name=endpoint.label,
            vendor=vendor,
            auth_type="api_key",
            config={"base_url": endpoint.url},
        )
    current = models.get_model(db, profile.id, model)
    if current is not None and "chat" not in models.effective_capabilities(current):
        raise TaskError("This model is configured for a different capability.")
    models.upsert(db, profile, model, enabled=True, capability_ids=None if current else ["chat"])
    return {"provider_profile_id": profile.id, "model": model, "location": row["location"]}


def pull_name(value: str) -> str:
    name = value.strip()
    if (
        len(name) > 160
        or ".." in name
        or _is_cloud(name)
        or not re.fullmatch(r"(?:[A-Za-z0-9][\w.-]*/)?[A-Za-z0-9][\w.-]*(?::[\w.-]+)?", name, re.ASCII)
    ):
        raise TaskError("Enter a local Ollama model tag, for example qwen2.5:0.5b.")
    return name


def pull(name: str, progress: Progress, cancelled: Cancelled) -> dict:
    """Use the Ollama service's own storage, deduplication and resume support."""
    name = pull_name(name)
    endpoint = _SERVICES["ollama"]
    url = endpoint.url.removesuffix("/v1") + "/api/pull"
    try:
        with (
            RetryingClient(timeout=120, trust_env=False, max_retries=0) as client,
            client.stream("POST", url, json={"model": name, "stream": True}) as response,
        ):
            response.raise_for_status()
            for line in response.iter_lines():
                if cancelled():
                    raise TaskError("Cancelled")
                if not line:
                    continue
                item = json.loads(line)
                if item.get("error"):
                    break
                if item.get("status") == "success":
                    return {"vendor": "ollama", "model": name if ":" in name else name + ":latest"}
                progress("download", int(item.get("completed") or 0), int(item.get("total") or 0))
    except (httpx.HTTPError, OutboundBlocked, ValueError, TypeError, AttributeError) as exc:
        raise TaskError("Ollama download failed. Check the service and tag.") from exc
    raise TaskError("Ollama did not confirm the download.")


def _binding(db: Session, owner_id: str, key: str):
    return next(
        (p for p in connections.my_connections(db, owner_id) if (p.extra or {}).get("studio_model") == key), None
    )


def activate_managed(db: Session, owner_id: str, key: str) -> dict:
    item = library.read(owner_id, key)
    if not item.public(owner_id)["running"]:
        raise TaskError("Start this model before selecting it.")
    profile = _binding(db, owner_id, key)
    if profile is None:
        # The provider is a keyless OpenAI-compatible local adapter. The only permanent
        # address is inert: live credentials come from the managed child on each use.
        profile = connections.create_connection(
            db,
            owner_user_id=owner_id,
            name=(item.engine + " · " + item.name)[:120],
            vendor="vllm",
            auth_type="api_key",
            config={"base_url": "http://127.0.0.1:1/v1"},
        )
        profile.extra = {"studio_model": key, "studio_engine": item.engine}
    elif not profile.enabled:
        connections.update_connection(db, profile, user_id=owner_id, enabled=True)
    models.upsert(
        db,
        profile,
        key,
        enabled=True,
        display_name=item.name[:120],
        capability_ids=["chat"],
        **(
            {}
            if models.get_model(db, profile.id, key)
            else {
                "context_window": runtime.status(item.engine).get("context_window") or 16384,
                "max_output_tokens": 2048,
                "vision": False,
            }
        ),
    )
    return {"provider_profile_id": profile.id, "model": key, "location": "local"}


def forget(db: Session, owner_id: str, key: str) -> None:
    item = _binding(db, owner_id, key)
    library.remove(owner_id, key)
    if item:
        connections.delete_connection(db, item)
