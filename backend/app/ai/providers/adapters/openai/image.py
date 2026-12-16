from __future__ import annotations

import base64
import mimetypes
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.core.http_retry import RetryingClient

from app.ai.providers.contracts.generation import (
    REFERENCE_IMAGE,
    GenerationAdapter,
    GenerationRequest,
    GenerationResult,
    GenerationAdapterContext,
    GenerationAdapterError,
    ReportedUsage,
    metering_from_request,
    provider_payload_settled,
    source_url_values,
)
from app.ai.providers.adapters.shared.errors import adapter_http_error
from app.ai.providers.adapters.shared.sync_calls import sync_generation_timeout
from app.ai.media_transfer import download_to_path, fetch_bytes

"""
OpenAI Images-compatible adapter:
POST /images/generations → b64_json/url → local image file.
"""

OPENAI_BASE = "https://api.openai.com/v1"


def _count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def image_usage(content: dict[str, Any]) -> ReportedUsage:
    """回包 `usage` 里**实际计费的 token 数**,三种各记一格:

    - `input_tokens` 文字输入(`input_tokens_details.text_tokens`);
    - `image_input_tokens` 参考图输入(`input_tokens_details.image_tokens`);
    - `output_tokens` 输出(几乎全是图像 token)。

    GPT Image 三种 token 三个价(gpt-image-2:文字输入 $5、图像输入 $8、图像输出 $30,每百万),张数和尺寸
    只决定 token 数。只回输入总数、不拆文字 / 图像的端点,整段按文字输入记 —— 拆不出来就不猜。
    不带 usage 的(不少兼容端点)什么都不报,账上照实是未定价。
    """
    usage = content.get("usage") if isinstance(content, dict) else None
    if not isinstance(usage, dict):
        return ReportedUsage()
    output = _count(usage.get("output_tokens"))
    if output is None:
        return ReportedUsage()
    units: dict[str, Any] = {}
    details = usage.get("input_tokens_details")
    text = _count(details.get("text_tokens")) if isinstance(details, dict) else None
    image = _count(details.get("image_tokens")) if isinstance(details, dict) else None
    if text is not None:
        units["input_tokens"] = text
        if image:
            units["image_input_tokens"] = image
    elif (whole := _count(usage.get("input_tokens"))) is not None:
        units["input_tokens"] = whole
    units["output_tokens"] = output
    total = _count(usage.get("total_tokens"))
    if total is not None and total >= output:
        units["total_tokens"] = total
    return ReportedUsage(units=units)


#: 给了才发、原样透传的几项。哪个模型认哪几项由描述符声明(`complexity` 只有 gpt-image-2.6 认),
#: 提交前那道统一校验已经拦过 —— 适配器不按模型名分支。
_PASSTHROUGH_KEYS = ("quality", "background", "output_format", "moderation", "complexity")


def _common_image_fields(parameters: dict[str, Any]) -> dict[str, Any]:
    """OpenAI Images 的通用字段。`resolution` 是宿主词表,兼容网关(Nano Banana 3)叫 `image_size`。"""
    fields: dict[str, Any] = {}
    size = parameters.get("size")
    if size:
        fields["size"] = str(size).replace("*", "x")
    aspect_ratio = parameters.get("aspect_ratio")
    if aspect_ratio:
        fields["aspect_ratio"] = str(aspect_ratio)
    resolution = parameters.get("resolution")
    if resolution:
        fields["image_size"] = str(resolution)
    for key in _PASSTHROUGH_KEYS:
        value = parameters.get(key)
        if value:
            fields[key] = value
    return fields


def build_submit_payload(request: GenerationRequest) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": request.model,
        "prompt": request.prompt,
        "n": int(request.parameters.get("num_images", 1)),
        **_common_image_fields(request.parameters),
    }
    return payload


def build_edit_fields(request: GenerationRequest) -> dict[str, str]:
    fields: dict[str, str] = {
        "model": request.model,
        "prompt": request.prompt,
        "n": str(int(request.parameters.get("num_images", 1))),
    }
    for key, value in _common_image_fields(request.parameters).items():
        fields[key] = str(value)
    return fields


def extract_image_bytes(payload: dict[str, Any]) -> list[bytes]:
    """取回**每一张**内联图。

    请求里的 `n` 是几,`data` 里就有几条。此前这里只读 data[0] —— 用户选了 4 张、按 4 张
    计了费,拿回来一张,而且没有任何地方会报错。
    """
    data = payload.get("data") or []
    entries = [one for one in data if isinstance(one, dict)]
    if not entries:
        raise GenerationAdapterError("providerErr_noImageData", vendor="OpenAI")
    images = [base64.b64decode(str(one["b64_json"])) for one in entries if one.get("b64_json")]
    if not images:
        raise GenerationAdapterError("providerErr_unexpectedUrlResult", vendor="OpenAI")
    return images


class OpenAIImageAdapter(GenerationAdapter):
    #: 见 build_submit_payload:`n` 恒发(默认 1,和今天一样),其余几项**给了才发**,
    #: `size` 同理。整段代码只把 request.model 放进 payload,从不按它分支 ——
    #: 所以这个面对任何模型名都成立,包括我们没见过的。
    parameter_surface = ("num_images", "size", *_PASSTHROUGH_KEYS)
    surface_depends_on_model = False

    media_kind = "image"

    def __init__(self, vendor_id: str = "openai") -> None:
        self.vendor_id = vendor_id

    def reported_usage(self, raw_usage: dict[str, Any]) -> ReportedUsage:
        return image_usage(raw_usage)

    def generate(self, request: GenerationRequest, context: GenerationAdapterContext, output_dir: Path) -> GenerationResult:
        if not context.api_key:
            raise GenerationAdapterError("providerErr_apiKeyMissing", vendor="OpenAI")
        base_url = (context.base_url or OPENAI_BASE).rstrip("/")
        headers = {"Authorization": f"Bearer {context.api_key}"}
        try:
            with RetryingClient(base_url=base_url, timeout=sync_generation_timeout(), headers=headers) as client:
                references = request.sources_for(REFERENCE_IMAGE)
                reference_urls = source_url_values(request.parameters, REFERENCE_IMAGE, request.kind)
                if references or reference_urls:
                    files = []
                    handles = []
                    try:
                        # 张数由描述符管(见 domain/generation_catalog 的 source_limits),
                        # 提交前那道统一校验已经拦过。这里再截一刀的话,超出的那几张会被
                        # 悄悄丢掉 —— 任务照样成功,只是用的图和用户挂的不一样。
                        for index, url in enumerate(reference_urls, start=1):
                            remote = fetch_bytes(url)
                            name = Path(urlsplit(url).path).name or f"reference-{index}"
                            mime_type = remote.content_type or mimetypes.guess_type(name)[0] or "image/png"
                            files.append(("image[]", (name, remote.data, mime_type)))
                        for path in references:
                            handle = path.open("rb")
                            handles.append(handle)
                            mime_type = mimetypes.guess_type(path.name)[0] or "image/png"
                            files.append(("image[]", (path.name, handle, mime_type)))
                        response = client.post("/images/edits", data=build_edit_fields(request), files=files)
                    finally:
                        for handle in handles:
                            handle.close()
                else:
                    response = client.post("/images/generations", json=build_submit_payload(request))
                response.raise_for_status()
                content = response.json()
                # 回包到手钱就扣了:先交给运行器,下面取图失败也丢不掉这份用量。
                provider_payload_settled(content)
                data = [one for one in (content.get("data") or []) if isinstance(one, dict)]
                #: 两种回法:外链和内联 base64。**都要全取** —— n 是几就有几条,
                #: 只取第一条的话后面那几张连同它们的钱一起消失。
                images: list[bytes | str] = []
                for one in data:
                    if one.get("b64_json"):
                        images.append(base64.b64decode(str(one["b64_json"])))
                    elif one.get("url"):
                        images.append(str(one["url"]))
                if not images:
                    raise GenerationAdapterError("providerErr_noImageData", vendor="OpenAI")
                output_dir.mkdir(parents=True, exist_ok=True)
                suffix = str(request.parameters.get("output_format") or "png").lower().lstrip(".")
                if suffix not in {"png", "jpg", "jpeg", "webp"}:
                    suffix = "png"
                #: 文件名带序号 —— 同名的话第二张会把第一张覆盖掉,而两次写入都"成功"。
                targets = [output_dir / f"generated-{index + 1}.{suffix}" for index in range(len(images))]
                for target, image in zip(targets, images):
                    if isinstance(image, bytes):
                        target.write_bytes(image)
                    else:
                        # Provider results are commonly pre-signed object-storage URLs. Never reuse the
                        # API client carrying the OpenAI bearer token. 走 download_to_path:断了接着下,
                        # 接不上抛 MediaDownloadError(运行器说「已经生成好了,只是没取回来」,不说「OpenAI 请求失败」)。
                        download_to_path(image, target, timeout=120)
                return GenerationResult(output_paths=targets, usage=metering_from_request(request), raw_usage=content)
        except httpx.HTTPError as exc:
            raise adapter_http_error("OpenAI", exc, context.api_key) from exc
