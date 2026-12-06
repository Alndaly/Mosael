"""Google 原生视频:Gemini Omni Flash 经 Interactions API(`POST /v1beta/interactions`)。

Veo 3.1 全系 2026-10-22 在 Gemini API 停服，接替它的 `gemini-omni-1.2-flash` 不走 `predictLongRunning`,
而是 Interactions API 的一次**同步**调用(官方文档 aistudio.google.com/docs/omni,2026-12-06 核):

- 输入是一串有先后的内容:`{type:"image", data, mime_type}` 若干张，最后是 `{type:"text", text}`。
  首帧 / 尾帧**没有字段**,靠图片在数组里的先后(第一张是首帧、第二张是尾帧);参考图同样是一串图片，
  所以有参考图时把 `generation_config.video_config.task` 定成 `reference_to_video`,否则一张参考图会被
  当成首帧。首尾帧走模型默认的推断(文档建议不设 task),和官方示例一致。
- 参数在 `response_format`(`type:"video"`):`aspect_ratio`、`resolution`、`duration`(`"3s"`…`"15s"`)。
  没有 seed、反向提示词与音频输入 —— 描述符不声明它们，这里也就不发。
- 成片走 `delivery:"uri"`(超过 4MB 的视频必须这样，它要求 `store=true`):回包 `steps[]` 里
  `model_output` 的 video 内容给一条 Files API 的下载地址，轮询 `/files/{id}` 到 `ACTIVE` 再下载。
  回包直接带 base64 `data` 时(小视频)就地写盘。

**哪一段可以接着取**(`resume`):生成本身是一次同步请求，断了就没有可接的东西;拿到下载地址之后的
「等文件就绪 → 下载」可以 —— 那时钱已经花了、成片在 Google 那边，轮询路径是 `/files/{id}`。
background 执行模式的文档只列了对话模型和托管智能体,Omni 不在其中，所以不用它。
"""

from __future__ import annotations

import base64
import binascii
import mimetypes
import re
from pathlib import Path
from typing import Any

import httpx

from app.ai.media_transfer import download_to_path, fetch_bytes
from app.ai.providers.adapters.shared.errors import adapter_http_error, http_error_detail
from app.ai.providers.adapters.shared.polling import poll_until_ready
from app.ai.providers.contracts.generation import (
    FIRST_FRAME,
    LAST_FRAME,
    REFERENCE_IMAGE,
    GenerationAdapter,
    GenerationAdapterContext,
    GenerationAdapterError,
    GenerationRequest,
    GenerationResult,
    metering_from_request,
    source_values,
)
from app.core.http_retry import RetryingClient

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
VENDOR_LABEL = "Google Gemini Omni"

#: 生成是一次同步请求，几分钟是常态(时长、分辨率越高越久):读超时给足，连接超时照常。
_GENERATE_TIMEOUT = httpx.Timeout(connect=30.0, read=1200.0, write=120.0, pool=30.0)
_POLL_TIMEOUT = httpx.Timeout(60.0)

#: 输入图片在数组里的先后就是它们的角色(见模块说明):首帧、尾帧、参考图。
_IMAGE_ROLE_ORDER = (FIRST_FRAME, LAST_FRAME, REFERENCE_IMAGE)

_FILE_ID = re.compile(r"files/([^/:?]+)")
_DATA_URL = re.compile(r"^data:(?P<mime>[^;,]+)?(?:;[^,]*)?;base64,(?P<data>.*)$", re.S)


def build_interaction_payload(request: GenerationRequest, images: list[tuple[str, dict[str, str]]]) -> dict[str, Any]:
    """把一次生成翻成 Interactions 请求体。`images` 是 (角色, 内容) 对，已按 `_IMAGE_ROLE_ORDER` 排好、内联成 base64。"""
    response_format: dict[str, Any] = {"type": "video", "delivery": "uri"}
    if request.parameters.get("aspect_ratio"):
        response_format["aspect_ratio"] = str(request.parameters["aspect_ratio"])
    if request.parameters.get("resolution"):
        response_format["resolution"] = str(request.parameters["resolution"])
    if request.parameters.get("duration_seconds"):
        response_format["duration"] = f"{int(float(request.parameters['duration_seconds']))}s"

    payload: dict[str, Any] = {
        "model": request.model,
        "input": [*(part for _role, part in images), {"type": "text", "text": request.prompt}] if images else request.prompt,
        "response_format": response_format,
        # `delivery:"uri"` 由服务端托管文件，要求存下这次交互。
        "store": True,
    }
    if any(role == REFERENCE_IMAGE for role, _part in images):
        payload["generation_config"] = {"video_config": {"task": "reference_to_video"}}
    return payload


def generated_video(interaction: dict[str, Any]) -> dict[str, Any]:
    """从交互回包里取出成片那一格(`steps[]` 里 `model_output` 的 video 内容)。失败、拒绝都在这里报。"""
    if interaction.get("status") == "failed" or interaction.get("errors"):
        raise GenerationAdapterError(
            "providerErr_generationFailed", vendor=VENDOR_LABEL, detail=_errors_text(interaction.get("errors")),
        )
    for step in interaction.get("steps") or []:
        if not isinstance(step, dict) or step.get("type") != "model_output":
            continue
        for content in step.get("content") or []:
            if isinstance(content, dict) and content.get("type") == "video" and (content.get("uri") or content.get("data")):
                return content
    raise GenerationAdapterError("providerErr_noResultUrl", vendor=VENDOR_LABEL)


def file_ready(file_payload: dict[str, Any]) -> bool | None:
    """`/files/{id}` 的轮询判据:`ACTIVE` 就绪、`FAILED` 报错，其余接着等。"""
    state = str(file_payload.get("state") or "")
    if state == "ACTIVE":
        return True
    if state == "FAILED":
        raise GenerationAdapterError(
            "providerErr_generationFailed", vendor=VENDOR_LABEL, detail=_errors_text(file_payload.get("error")),
        )
    return None


def file_poll_path(uri: str) -> str:
    match = _FILE_ID.search(uri)
    if match is None:
        raise GenerationAdapterError("providerErr_noResultUrl", vendor=VENDOR_LABEL)
    return f"/files/{match.group(1)}"


class OmniVideoAdapter(GenerationAdapter):
    vendor_id = "google"
    media_kind = "video"

    supports_resume = True

    def generate(self, request: GenerationRequest, context: GenerationAdapterContext, output_dir: Path) -> GenerationResult:
        try:
            payload = build_interaction_payload(request, _image_parts(request, context.api_key))
            with self._client(context, _GENERATE_TIMEOUT) as client:
                response = client.post("/interactions", json=payload)
                response.raise_for_status()
                interaction = response.json()
            video = generated_video(interaction)
            target = _target(output_dir)
            if video.get("data"):
                target.write_bytes(_decode_video(str(video["data"])))
                return GenerationResult(output_paths=[target], usage=metering_from_request(request), raw_usage=interaction)
            with self._client(context, _POLL_TIMEOUT) as client:
                return self._collect(client, file_poll_path(str(video["uri"])), request, context, output_dir)
        except httpx.HTTPError as exc:
            raise adapter_http_error(VENDOR_LABEL, exc, context.api_key) from exc

    def resume(self, poll_path: str, request: GenerationRequest, context: GenerationAdapterContext, output_dir: Path) -> GenerationResult:
        try:
            with self._client(context, _POLL_TIMEOUT) as client:
                return self._collect(client, poll_path, request, context, output_dir)
        except httpx.HTTPError as exc:
            raise adapter_http_error(VENDOR_LABEL, exc, context.api_key) from exc

    def _client(self, context: GenerationAdapterContext, timeout: httpx.Timeout) -> RetryingClient:
        if not context.api_key:
            raise GenerationAdapterError("providerErr_apiKeyMissing", vendor="Google")
        return RetryingClient(
            base_url=_base_url(context), timeout=timeout, headers={"x-goog-api-key": context.api_key}, follow_redirects=True,
        )

    def _collect(
        self, client: RetryingClient, poll_path: str, request: GenerationRequest,
        context: GenerationAdapterContext, output_dir: Path,
    ) -> GenerationResult:
        """等 Files API 那份成片就绪再下载。`generate` 拿到下载地址之后和 `resume` 共用。"""
        _ready, file_payload = poll_until_ready(client, poll_path, file_ready, vendor=VENDOR_LABEL)
        target = _target(output_dir)
        download_to_path(
            f"{_base_url(context)}{poll_path}:download?alt=media",
            target,
            trusted_base_url=_base_url(context),
            trusted_headers={"x-goog-api-key": context.api_key},
        )
        return GenerationResult(output_paths=[target], usage=metering_from_request(request), raw_usage=file_payload)


def _image_parts(request: GenerationRequest, api_key: str) -> list[tuple[str, dict[str, str]]]:
    """按首帧、尾帧、参考图的先后，把每张输入图内联成 `{type:"image", data, mime_type}`,带着它的角色。"""
    parts: list[tuple[str, dict[str, str]]] = []
    for role in _IMAGE_ROLE_ORDER:
        for value in source_values(request, role):
            mime_type, data = _inline_image(value, api_key)
            parts.append((role, {"type": "image", "data": data, "mime_type": mime_type}))
    return parts


def _inline_image(value: str, api_key: str) -> tuple[str, str]:
    """素材库的图已经是 data URL;外链(用户 / 智能体给的，不可信)取回字节 —— 取的时候不带 Google 的密钥。"""
    match = _DATA_URL.match(value)
    if match is not None:
        return match.group("mime") or "image/png", match.group("data")
    try:
        remote = fetch_bytes(value, timeout=30)
    except httpx.HTTPError as exc:
        raise GenerationAdapterError(
            "providerErr_firstFrameFetchFailed", vendor=VENDOR_LABEL, detail=http_error_detail(exc, api_key),
        ) from exc
    mime_type = remote.content_type or mimetypes.guess_type(value)[0] or "image/png"
    return mime_type, base64.b64encode(remote.data).decode("ascii")


def _decode_video(data: str) -> bytes:
    try:
        return base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise GenerationAdapterError("providerErr_noResultUrl", vendor=VENDOR_LABEL) from exc


def _errors_text(errors: Any) -> str:
    if isinstance(errors, list):
        return "; ".join(_errors_text(one) for one in errors)
    if isinstance(errors, dict):
        return str(errors.get("message") or errors.get("code") or errors)
    return str(errors or "")


def _target(output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir / "generated.mp4"


def _base_url(context: GenerationAdapterContext) -> str:
    return (context.base_url or GEMINI_BASE).rstrip("/")
