"""Google AI Studio 原生 Nano Banana 生图与单图编辑。一次同步请求对应一张图片。"""

from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
from PIL import Image

from app.ai.gemini_models import IMAGE_MODELS, IMAGE_RATIOS
from app.ai.providers.adapters.shared.errors import categorized_http_error, upstream_error
from app.ai.providers.adapters.shared.sync_calls import sync_generation_timeout
from app.ai.providers.contracts.generation import (
    REFERENCE_IMAGE,
    GenerationAdapter,
    GenerationAdapterContext,
    GenerationAdapterError,
    GenerationRequest,
    GenerationResult,
    ReportedUsage,
    image_file_to_base64,
    metering_from_request,
    provider_payload_settled,
)
from app.core.http_retry import RetryingClient

_LABEL = "Google Gemini"
_BASE = "https://generativelanguage.googleapis.com/v1"
_MIME = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}


def _image(payload: dict[str, Any]) -> tuple[bytes, str]:
    feedback = payload.get("promptFeedback") or {}
    if isinstance(feedback, dict) and feedback.get("blockReason"):
        raise upstream_error(_LABEL, "content_blocked", feedback["blockReason"])
    candidates = payload.get("candidates")
    if not isinstance(candidates, list):
        raise GenerationAdapterError("providerErr_noImageData", vendor=_LABEL)
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        reason = candidate.get("finishReason")
        if reason in ("SAFETY", "IMAGE_SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT", "RECITATION"):
            raise upstream_error(_LABEL, "content_blocked", reason)
        content = candidate.get("content")
        if not isinstance(content, dict):
            continue
        parts = content.get("parts")
        if not isinstance(parts, list):
            continue
        for part in parts:
            if not isinstance(part, dict) or part.get("thought"):
                continue
            inline = part.get("inlineData") or part.get("inline_data")
            if not isinstance(inline, dict):
                continue
            mime = inline.get("mimeType") or inline.get("mime_type")
            if not isinstance(mime, str) or mime not in _MIME or not isinstance(inline.get("data"), str):
                continue
            try:
                data = base64.b64decode(inline["data"], validate=True)
                with Image.open(BytesIO(data), formats=("PNG", "JPEG", "WEBP")) as image:
                    if Image.MIME.get(image.format) != mime:
                        continue
                    image.verify()
                return data, _MIME[mime]
            except ValueError, OSError, SyntaxError, Image.DecompressionBombError:
                continue
    raise GenerationAdapterError("providerErr_noImageData", vendor=_LABEL)


class GeminiImageAdapter(GenerationAdapter):
    vendor_id = "google"
    media_kind = "image"

    def validate_request(self, request: GenerationRequest) -> None:
        super().validate_request(request)
        params = request.parameters
        if request.kind != self.media_kind or request.model not in IMAGE_MODELS:
            raise GenerationAdapterError("providerErr_generationFailed", vendor=_LABEL, detail="Invalid image model")
        if (
            params.get("resolution", "1K") not in IMAGE_MODELS[request.model]
            or params.get("aspect_ratio", "1:1") not in IMAGE_RATIOS
        ):
            raise GenerationAdapterError(
                "providerErr_generationFailed", vendor=_LABEL, detail="Invalid image dimensions"
            )
        if int(params.get("num_images", 1)) != 1:
            raise GenerationAdapterError("providerErr_numImagesRange", max=1)
        if len(request.sources_for(REFERENCE_IMAGE)) > 1:
            raise GenerationAdapterError("providerErr_tooManyImages", vendor=_LABEL, limit=1)

    def reported_usage(self, raw_usage: dict[str, Any]) -> ReportedUsage:
        usage = raw_usage.get("usageMetadata")
        if not isinstance(usage, dict):
            return ReportedUsage(units={})
        counts = {"input_tokens": usage.get("promptTokenCount"), "output_tokens": usage.get("candidatesTokenCount")}
        return ReportedUsage(units={k: v for k, v in counts.items() if type(v) is int and v >= 0})

    def generate(
        self, request: GenerationRequest, context: GenerationAdapterContext, output_dir: Path
    ) -> GenerationResult:
        if not context.api_key:
            raise GenerationAdapterError("providerErr_apiKeyMissing", vendor=_LABEL)
        self.validate_request(request)
        parts: list[dict[str, Any]] = [{"text": request.prompt}]
        for source in request.sources_for(REFERENCE_IMAGE):
            mime, data = image_file_to_base64(source)
            parts.append({"inlineData": {"mimeType": mime, "data": data}})
        config = {
            "aspectRatio": request.parameters.get("aspect_ratio", "1:1"),
            "imageSize": request.parameters.get("resolution", "1K"),
        }
        payload = {
            "contents": [{"parts": parts}],
            "generationConfig": {"responseModalities": ["TEXT", "IMAGE"], "imageConfig": config},
        }
        # 原生图像使用稳定版路径。仅当使用官方缺省端点时切换版本，自定义代理保持原路径。
        base = (context.base_url or _BASE).rstrip("/")
        if base == "https://generativelanguage.googleapis.com/v1beta":
            base = _BASE
        try:
            with RetryingClient(
                base_url=base,
                headers={"x-goog-api-key": context.api_key},
                timeout=sync_generation_timeout(),
                max_retries=0,
            ) as client:
                response = client.post(f"/models/{request.model}:generateContent", json=payload)
                response.raise_for_status()
                body = response.json()
        except httpx.HTTPError as exc:
            raise categorized_http_error(_LABEL, exc, context.api_key) from exc
        except ValueError as exc:
            raise GenerationAdapterError("providerErr_noImageData", vendor=_LABEL) from exc
        if not isinstance(body, dict):
            raise GenerationAdapterError("providerErr_noImageData", vendor=_LABEL)
        # 同步付费请求返回后，即使图片解码或写盘失败也要保留用量。不要把图片和思考内容存进账单。
        usage = body.get("usageMetadata")
        raw = {"usageMetadata": usage} if isinstance(usage, dict) else {}
        provider_payload_settled(raw)
        data, suffix = _image(body)
        output_dir.mkdir(parents=True, exist_ok=True)
        target = output_dir / f"generated-1.{suffix}"
        target.write_bytes(data)
        return GenerationResult(output_paths=[target], usage=metering_from_request(request), raw_usage=raw)
