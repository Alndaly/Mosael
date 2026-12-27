"""Stable Audio 2.5 同步生成，3.0 提交后按回执取音频。

https://docs.stability.ai/api-reference/stable-audio-2/text-to-audio
https://docs.stability.ai/api-reference/stable-audio/text-to-audio
https://docs.stability.ai/api-reference/audio-results/fetch-audio-result
"""

from __future__ import annotations

import base64
import re
from pathlib import Path
from typing import Any

import httpx

from app.ai.providers.adapters.shared.errors import categorized_http_error, http_error_detail, upstream_error
from app.ai.providers.adapters.shared.polling import poll_until_ready
from app.ai.providers.contracts.generation import (
    GenerationAdapter,
    GenerationAdapterContext,
    GenerationAdapterError,
    GenerationRequest,
    GenerationResult,
    metering_from_request,
)
from app.ai.stability_models import STABLE_AUDIO_3, STABLE_AUDIO_MODELS
from app.core.http_retry import RetryingClient

VENDOR = "Stability AI"
ORIGIN = "https://api.stability.ai"
RESULT_PREFIX = "/v2beta/audio/results/"
GENERATION_ID = r"[a-zA-Z0-9_-]{64}"
MAX_SEED = 4_294_967_294


def _integer(request: GenerationRequest, name: str, value: object) -> int:
    if isinstance(value, float) and value.is_integer():
        return int(value)
    text = str(value).strip()
    if not text.isdecimal() or len(text) > 10:
        raise GenerationAdapterError("genErr_notInteger", provider=VENDOR, model=request.model, name=name)
    return int(text)


def _fields(request: GenerationRequest) -> dict[str, str]:
    """显式发送 model，省略时上游会使用计费不同的 2.0。"""
    caps = STABLE_AUDIO_MODELS.get(request.model)
    if request.kind != "audio" or caps is None:
        raise upstream_error(VENDOR, "invalid_params", "Unsupported Stable Audio model")
    if not request.prompt.strip():
        raise GenerationAdapterError("providerErr_promptEmpty")
    if len(request.prompt) > caps["max_prompt_chars"]:
        raise upstream_error(VENDOR, "invalid_params", f"prompt > {caps['max_prompt_chars']}")
    params = request.parameters
    if request.sources or request.negative_prompt or request.graph is not None or set(params) - set(caps["parameter_keys"]):
        raise upstream_error(VENDOR, "invalid_params", "Unsupported text-to-audio input")
    duration = _integer(request, "duration_seconds", params.get("duration_seconds", caps["default_duration_seconds"]))
    if not caps["min_duration_seconds"] <= duration <= caps["max_duration_seconds"]:
        raise GenerationAdapterError(
            "providerErr_durationRange", min=caps["min_duration_seconds"], max=caps["max_duration_seconds"],
        )
    output_format = params.get("output_format", caps["default_output_format"])
    formats = caps["parameter_choices"]["output_format"]
    if output_format not in formats:
        raise GenerationAdapterError(
            "genErr_choiceOnly", provider=VENDOR, model=request.model, name="output_format", choices=", ".join(formats),
        )
    fields = {"model": request.model, "prompt": request.prompt, "duration": str(duration), "output_format": output_format}
    if "seed" in params:
        seed = _integer(request, "seed", params["seed"])
        if not 0 <= seed <= MAX_SEED:
            raise upstream_error(VENDOR, "invalid_params", f"seed must be between 0 and {MAX_SEED}")
        fields["seed"] = str(seed)
    return fields


def _check_audio(data: bytes, output_format: str) -> None:
    if output_format == "wav":
        valid = data.startswith(b"RIFF") and data[8:12] == b"WAVE"
    else:
        valid = data.startswith(b"ID3") or (len(data) >= 2 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0)
    if not valid:
        raise GenerationAdapterError("providerErr_noAudioData", vendor=VENDOR)


def _receipt(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        body = None
    task_id = body.get("id") if isinstance(body, dict) else None
    if response.status_code != 202 or not isinstance(task_id, str) or not re.fullmatch(GENERATION_ID, task_id):
        raise GenerationAdapterError("providerErr_noTaskId", vendor=VENDOR)
    return RESULT_PREFIX + task_id


def _collect(payload: dict[str, Any]) -> tuple[bytes, str] | None:
    """3.0 用 JSON 轮询。公共轮询器会记终态，音频和上游回显不能写到账本里。"""
    if payload.get("status") == "in-progress":
        return None
    encoded, seed, reason = payload.get("audio"), payload.get("seed"), payload.get("finish_reason")
    payload.clear()
    if reason != "SUCCESS" or not isinstance(encoded, str):
        raise GenerationAdapterError("providerErr_noAudioData", vendor=VENDOR)
    payload["finish_reason"] = reason
    try:
        return base64.b64decode(encoded, validate=True), str(seed)
    except ValueError as exc:
        raise GenerationAdapterError("providerErr_noAudioData", vendor=VENDOR) from exc


class StableAudioAdapter(GenerationAdapter):
    vendor_id = "stability"
    media_kind = "audio"
    supports_resume = True

    def validate_request(self, request: GenerationRequest) -> None:
        _fields(request)
        super().validate_request(request)

    def generate(self, request: GenerationRequest, context: GenerationAdapterContext, output_dir: Path) -> GenerationResult:
        return self._run(request, context, output_dir, None)

    def resume(
        self, poll_path: str, request: GenerationRequest, context: GenerationAdapterContext, output_dir: Path,
    ) -> GenerationResult:
        if request.model != STABLE_AUDIO_3 or not re.fullmatch(RESULT_PREFIX + GENERATION_ID, poll_path):
            raise GenerationAdapterError("providerErr_noTaskId", vendor=VENDOR)
        return self._run(request, context, output_dir, poll_path)

    def _run(
        self, request: GenerationRequest, context: GenerationAdapterContext, output_dir: Path, poll_path: str | None,
    ) -> GenerationResult:
        fields = _fields(request)
        key = context.api_key.strip()
        if not key or not key.isascii() or not key.isprintable():
            raise GenerationAdapterError("providerErr_apiKeyMissing", vendor=VENDOR)
        # POST 超时后重新提交可能产生第二次扣费。只有轮询可以自动重试。
        headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
        files = {name: (None, value) for name, value in fields.items()}
        raw: dict[str, Any] = {}
        try:
            with RetryingClient(base_url=ORIGIN, headers=headers, timeout=600, max_retries=0, follow_redirects=False) as client:
                if request.model == STABLE_AUDIO_3:
                    if poll_path is None:
                        response = client.post("/v2beta/audio/stable-audio/text-to-audio", files=files, headers={"Accept": "audio/*"})
                        response.raise_for_status()
                        poll_path = _receipt(response)
                    (data, seed), raw = poll_until_ready(client, poll_path, _collect, vendor=VENDOR, interval=10)
                else:
                    response = client.post("/v2beta/audio/stable-audio-2/text-to-audio", files=files, headers={"Accept": "audio/*"})
                    response.raise_for_status()
                    if response.status_code != 200 or response.headers.get("finish-reason", "SUCCESS") != "SUCCESS":
                        raise GenerationAdapterError("providerErr_noAudioData", vendor=VENDOR)
                    data, seed = response.content, response.headers.get("seed", "")
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 403:
                raise upstream_error(VENDOR, "content_blocked", http_error_detail(exc, key)) from exc
            raise categorized_http_error(VENDOR, exc, key) from exc
        except httpx.HTTPError as exc:
            raise categorized_http_error(VENDOR, exc, key) from exc

        _check_audio(data, fields["output_format"])
        output_dir.mkdir(parents=True, exist_ok=True)
        path = output_dir / f"generated.{fields['output_format']}"
        path.write_bytes(data)
        actual = {**request.parameters, "duration_seconds": int(fields["duration"]), "output_format": fields["output_format"]}
        if seed.isdecimal() and len(seed) <= 10 and int(seed) <= MAX_SEED:
            actual["seed"] = int(seed)
        return GenerationResult(output_paths=[path], usage=metering_from_request(request), raw_usage=raw, output_parameters=[actual])
