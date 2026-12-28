"""异步媒体端点的提交前校验与出队流程。各平台只实现各自的提交、查询与取消协议。"""

from __future__ import annotations

import re
from abc import abstractmethod
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from PIL import Image

from app.ai.media_transfer import download_to_path
from app.ai.providers.contracts.queue_models import QUEUE_MODELS
from app.ai.providers.adapters.shared.audio_files import audio_suffix
from app.ai.providers.adapters.shared.errors import categorized_http_error
from app.ai.providers.contracts.generation import (
    GenerationAdapter,
    GenerationAdapterContext,
    GenerationAdapterError,
    GenerationRequest,
    GenerationResult,
    allowed_source_url_parameters,
    metering_from_request,
    roles_supplied_via_url,
    sanitize_adapter_error,
)
from app.core.http_retry import RetryingClient
from app.core.outbound_guard import Origin


def image_dimensions(path: Path, vendor: str) -> tuple[int, int]:
    """只在首次提交检查本地图片。轮询重试不应重读原文件。"""
    try:
        with Image.open(path) as image:
            return image.size
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise GenerationAdapterError("providerErr_generationFailed", vendor=vendor, detail="Invalid image") from exc


class QueuedMediaAdapter(GenerationAdapter):
    vendor_label: str

    def __init__(self, media_kind: str):
        self.models = QUEUE_MODELS[self.vendor_id]
        if media_kind not in {endpoint.kind for endpoint in self.models.values()}:
            raise ValueError(f"Unsupported {self.vendor_label} generation kind: {media_kind}")
        self.media_kind = media_kind

    def failure(self, detail: str) -> GenerationAdapterError:
        return GenerationAdapterError("providerErr_generationFailed", vendor=self.vendor_label, detail=detail)

    def read_object(self, response: httpx.Response) -> dict[str, Any]:
        response.raise_for_status()
        try:
            body = response.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise self.failure("Invalid queue response")
        return body

    def validate_request(self, request: GenerationRequest) -> None:
        endpoint = self.models.get(request.model)
        if not endpoint or endpoint.kind != self.media_kind or request.kind != self.media_kind:
            raise self.failure("Unsupported endpoint for this media type")
        if not request.prompt.strip():
            raise GenerationAdapterError("providerErr_promptEmpty")
        caps = endpoint.capabilities
        if caps.get("max_prompt_chars") and len(request.prompt) > caps["max_prompt_chars"]:
            raise self.failure(f"prompt > {caps['max_prompt_chars']}")
        keys = set(caps["parameter_keys"])
        limits = caps.get("source_limits") or {}
        allowed = (keys - set(limits)) | allowed_source_url_parameters(set(limits), request.kind)
        if (request.negative_prompt and "negative_prompt" not in keys) or set(request.parameters) - allowed:
            raise self.failure("Unsupported input for this endpoint")
        counts = roles_supplied_via_url(request.parameters, request.kind)
        counts.update(source.role for source in request.sources)
        if any(n > limits.get(role, 0) for role, n in counts.items()):
            raise self.failure("Unsupported source or too many inputs for this endpoint")
        if caps.get("max_total_sources") and counts.total() > caps["max_total_sources"]:
            raise self.failure("Too many inputs for this endpoint")
        for group in caps.get("requires_source", []):
            if not any(counts[role] for role in group):
                raise self.failure(f"Required input: {' or '.join(group)}")
        for role, others in caps.get("requires_companion", {}).items():
            if counts[role] and not any(counts[other] for other in others):
                raise self.failure(f"{role} requires {' or '.join(others)}")
        for name, value in request.parameters.items():
            if name in ("duration_seconds", "num_images"):
                if not (isinstance(value, float) and value.is_integer()) and not str(value).strip().isdecimal():
                    raise GenerationAdapterError("genErr_notInteger", provider=self.vendor_label, model=request.model, name=name)
                if name == "duration_seconds" and not caps["min_duration_seconds"] <= int(value) <= caps["max_duration_seconds"]:
                    raise GenerationAdapterError(
                        "providerErr_durationRange", min=caps["min_duration_seconds"], max=caps["max_duration_seconds"]
                    )
                if name == "num_images" and not 1 <= int(value) <= caps["max_num_images"]:
                    raise GenerationAdapterError("providerErr_numImagesRange", max=caps["max_num_images"])
            choices = caps.get(f"{name}s") if name in ("aspect_ratio", "resolution") else None
            if choices and value not in choices:
                raise GenerationAdapterError(
                    "genErr_choiceOnly", provider=self.vendor_label, model=request.model, name=name, choices=", ".join(choices),
                )
            if name == "cfg_scale":
                rule = caps["parameter_schema"][name]
                try:
                    valid = not isinstance(value, bool) and rule["minimum"] <= float(value) <= rule["maximum"]
                except (ValueError, TypeError, OverflowError):
                    valid = False
                if not valid:
                    raise self.failure("Invalid cfg_scale")
            if name == "seed" and not (isinstance(value, float) and value.is_integer()) and not re.fullmatch(r"-?\d+", str(value).strip()):
                raise GenerationAdapterError("genErr_notInteger", provider=self.vendor_label, model=request.model, name=name)
            if name == "generate_audio" and not isinstance(value, bool):
                raise GenerationAdapterError("genErr_notBoolean", provider=self.vendor_label, model=request.model, name=name)

    def api_key(self, context: GenerationAdapterContext) -> str:
        key = context.api_key.strip()
        if not key or not key.isascii() or not key.isprintable():
            raise GenerationAdapterError("providerErr_apiKeyMissing", vendor=self.vendor_label)
        return key

    @abstractmethod
    def client(self, key: str) -> RetryingClient:
        """凭据只能发到平台固定地址，不跟随重定向。"""

    @abstractmethod
    def submit(self, client: RetryingClient, request: GenerationRequest) -> str:
        """返回只包含平台路径与任务 ID 的回执。"""

    @abstractmethod
    def check_receipt(self, model: str, path: str) -> None:
        """使用持久化回执之前检查所属端点和路径形状。"""

    @abstractmethod
    def collect(self, client: RetryingClient, path: str, key: str) -> tuple[list[str], dict[str, Any]]:
        """取得产物下载地址和脱敏后的终态回执。"""

    @abstractmethod
    def cancel(self, client: RetryingClient, path: str) -> bool:
        """只有已经确认取消才回 True。"""

    def generate(self, request: GenerationRequest, context: GenerationAdapterContext, output_dir: Path) -> GenerationResult:
        return self._run(request, context, output_dir, None)

    def resume(self, poll_path: str, request: GenerationRequest, context: GenerationAdapterContext, output_dir: Path) -> GenerationResult:
        return self._run(request, context, output_dir, poll_path)

    def cancel_remote(self, poll_path: str, request: GenerationRequest, context: GenerationAdapterContext) -> bool:
        self.validate_request(request)
        self.check_receipt(request.model, poll_path)
        try:
            with self.client(self.api_key(context)) as client:
                return self.cancel(client, poll_path)
        except (httpx.HTTPError, GenerationAdapterError):
            return False

    def _run(
        self, request: GenerationRequest, context: GenerationAdapterContext, output_dir: Path, poll_path: str | None,
    ) -> GenerationResult:
        self.validate_request(request)
        key = self.api_key(context)
        try:
            with self.client(key) as client:
                path = self.submit(client, request) if poll_path is None else poll_path
                self.check_receipt(request.model, path)
                urls, terminal = self.collect(client, path, key)
        except httpx.HTTPError as exc:
            raise categorized_http_error(self.vendor_label, exc, key) from exc

        paths = self._download(urls, output_dir)
        usage = metering_from_request(request)
        if request.kind == "image":
            usage["images"] = len(paths)
            if request.parameters.get("resolution"):
                usage["resolution"] = request.parameters["resolution"]
        return GenerationResult(output_paths=paths, usage=usage, raw_usage=terminal)

    def settle(self, payload: dict[str, Any], request_id: str, error: Any, key: str) -> None:
        # 公共轮询器会将这一份回包交给账本。不可留下上游可能回显的凭据、提示词、临时链接或日志。
        payload.clear()
        payload.update(request_id=request_id, status="failed" if error else "succeeded")
        if error:
            raise self.failure(sanitize_adapter_error(str(error), key))

    def _download(self, urls: list[str], output_dir: Path) -> list[Path]:
        if not urls or len(urls) > (4 if self.media_kind == "image" else 1):
            raise GenerationAdapterError("providerErr_noResultUrl", vendor=self.vendor_label)
        output_dir.mkdir(parents=True, exist_ok=True)
        paths = []
        for index, url in enumerate(urls, start=1):
            if not isinstance(url, str) or not url.startswith("https://") or not urlsplit(url).hostname:
                raise GenerationAdapterError("providerErr_noResultUrl", vendor=self.vendor_label)
            # 走带公网出站检查的独立下载器，既不附加 Key，也不信任产物 URL 中的文件名。
            staged = output_dir / f"generated-{index}.download"
            content_type = download_to_path(url, staged, origin=Origin.GIVEN)
            if self.media_kind == "audio":
                suffix = audio_suffix(url, content_type)
            elif self.media_kind == "image":
                mime = content_type.split(";", 1)[0].strip().lower()
                suffix = {"image/webp": ".webp", "image/jpeg": ".jpg"}.get(mime, ".png")
            else:
                suffix = ".mp4"
            target = staged.with_suffix(suffix)
            staged.replace(target)
            paths.append(target)
        return paths
