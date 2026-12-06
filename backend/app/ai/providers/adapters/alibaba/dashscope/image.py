from __future__ import annotations

from pathlib import Path
from typing import Any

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
    provider_payload_settled,
    source_values,
    metering_from_request,
)
from app.ai.providers.adapters.shared.errors import adapter_http_error
from app.ai.providers.adapters.shared.sync_calls import sync_generation_timeout
from app.ai.providers.adapters.shared.polling import poll_until_ready
from app.ai.media_transfer import download_to_path
from app.ai.providers.adapters.alibaba.dashscope import connection

"""
阿里云百炼生图。两条接口:

· 同步的多模态生成(MULTIMODAL_PATH):Qwen-Image 2.x 一个 id 同时做文生图和参考图编辑 ——
  接口原话 `supports 0~3 image content items. (0 images = T2I mode, 1~3 images = I2I mode)`;
  任何模型挂了参考图也走这条;
· 异步任务(SUBMIT_PATH,提交 → 轮询 /api/v1/tasks/{id}):其余模型的文生图(万相等)。

第一代 qwen-image / -plus / -max 与 qwen-image-edit / -plus 已于 2026-10-10 下线,不再有专门的分支。
"""

SUBMIT_PATH = "/api/v1/services/aigc/text2image/image-synthesis"
MULTIMODAL_PATH = "/api/v1/services/aigc/multimodal-generation/generation"
#: 这一族的文生图也走同步多模态接口(见模块说明)。
QWEN_IMAGE_MULTIMODAL_PREFIX = "qwen-image-"
DEFAULT_MODEL_ID = "qwen-image-2.0-pro"


def build_submit_payload(request: GenerationRequest) -> dict[str, Any]:
    size = str(request.parameters.get("size", "1024*1024")).replace("x", "*")
    payload: dict[str, Any] = {
        "model": request.model,
        "input": {"prompt": request.prompt},
        "parameters": {
            "size": size,
            "n": int(request.parameters.get("num_images", 1)),
        },
    }
    if request.negative_prompt:
        payload["input"]["negative_prompt"] = request.negative_prompt
    if request.parameters.get("seed") is not None:
        payload["parameters"]["seed"] = int(request.parameters["seed"])
    if request.parameters.get("prompt_extend") is not None:
        payload["parameters"]["prompt_extend"] = bool(request.parameters["prompt_extend"])
    return payload


def build_multimodal_payload(request: GenerationRequest, context: GenerationAdapterContext | None = None) -> dict[str, Any]:
    model = resolve_image_model(request, context)
    # 张数由描述符管(qwen-image-2.0-pro 0~3,接口自己报的),
    # 提交前那道统一校验已经拦过。这里再截一刀的话,超出的那几张会被**悄悄丢掉** ——
    # 用户挂了五张、任务成功、结果只用了三张,而界面上什么都没说。
    content: list[dict[str, str]] = [
        {"image": str(one)} for one in source_values(request, REFERENCE_IMAGE)
    ]
    content.append({"text": request.prompt})
    parameters: dict[str, Any] = {
        "n": int(request.parameters.get("num_images", 1)),
        "watermark": False,
    }
    if request.negative_prompt:
        parameters["negative_prompt"] = request.negative_prompt
    if request.parameters.get("seed") is not None:
        parameters["seed"] = int(request.parameters["seed"])
    if request.parameters.get("size"):
        parameters["size"] = str(request.parameters["size"]).replace("x", "*")
    parameters["prompt_extend"] = bool(request.parameters.get("prompt_extend", True))
    return {
        "model": model,
        "input": {"messages": [{"role": "user", "content": content}]},
        "parameters": parameters,
    }


def resolve_image_model(request: GenerationRequest, context: GenerationAdapterContext | None = None) -> str:
    return (request.model or (context.configured_model_id if context else "") or DEFAULT_MODEL_ID).strip()


def uses_multimodal_endpoint(request: GenerationRequest, context: GenerationAdapterContext | None = None) -> bool:
    """挂了参考图，或者模型属于 Qwen-Image 2.x 这一族:走同步多模态接口。"""
    if source_values(request, REFERENCE_IMAGE):
        return True
    return resolve_image_model(request, context).startswith(QWEN_IMAGE_MULTIMODAL_PREFIX)


def resolve_multimodal_base(context: GenerationAdapterContext) -> str:
    """参考图编辑是同步接口,和对话走同一个网关没问题 —— 所以它跟随连接的 base_url(剥掉
    compatible-mode),而不是像异步任务那样只认原生根。"""
    configured = str(context.options.get("qwen_edit_base_url") or context.options.get("generation_base_url") or "").strip()
    return configured.rstrip("/") if configured else connection.native_base(context.base_url)


def extract_result_urls(task_payload: dict[str, Any]) -> list[str] | None:
    """终态里的**每一张**产物地址;还没结束回 None,失败自己抛。

    请求里的 `n` 是几,`results` 里就有几条。此前这里 return 第一条就走 —— 用户选了 4 张、
    按 4 张计了费,拿回来一张,而且没有任何地方会报错。
    """
    output = task_payload.get("output") or {}
    urls: list[str] = []
    for choice in output.get("choices") or []:
        message = choice.get("message") if isinstance(choice, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list):
            urls.extend(str(item["image"]) for item in content if isinstance(item, dict) and item.get("image"))
    if urls:
        return urls
    status = output.get("task_status")
    if status == "SUCCEEDED":
        urls = [str(one["url"]) for one in (output.get("results") or []) if isinstance(one, dict) and one.get("url")]
        if not urls:
            raise GenerationAdapterError("providerErr_noResultUrl", vendor="DashScope")
        return urls
    if status in ("FAILED", "CANCELED"):
        raise GenerationAdapterError("providerErr_generationFailed", vendor="DashScope", detail=status)
    return None


def download_results(urls: list[str], output_dir: Path) -> list[Path]:
    """挨个下回来。**文件名带序号** —— 同名的话第二张会把第一张覆盖掉,而两次下载都"成功"。
    产物是预签名的 OSS 地址:不带百炼的鉴权头(见 media_transfer)。"""
    targets = [output_dir / f"generated-{index + 1}.png" for index in range(len(urls))]
    for url, target in zip(urls, targets):
        download_to_path(url, target, timeout=120)
    return targets


class QwenImageAdapter(GenerationAdapter):
    vendor_id = "alibaba"
    media_kind = "image"
    #: 只有**异步**那条会留下可以取回的远端任务;多模态是同步接口,一次请求就给
    #: 结果 —— 它不经过 poll_until_ready,也就不会有回执落库,resume 永远不会被叫到它身上。
    supports_resume = True

    def reported_usage(self, raw_usage: dict[str, Any]) -> ReportedUsage:
        """回包 `usage.image_count`:这一次实际生成(按张计费)了几张。"""
        usage = raw_usage.get("usage") if isinstance(raw_usage, dict) else None
        count = usage.get("image_count") if isinstance(usage, dict) else None
        if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
            return ReportedUsage(units={"images": count})
        return ReportedUsage()

    def generate(self, request: GenerationRequest, context: GenerationAdapterContext, output_dir: Path) -> GenerationResult:
        if not context.api_key:
            raise GenerationAdapterError("providerErr_apiKeyMissing", vendor="DashScope")
        try:
            # URL 与本地素材同属 reference_image(见 uses_multimodal_endpoint):只看 sources_for
            # 会让 URL-only 请求静默走到异步文生图端点，参考图完全没被使用。
            if uses_multimodal_endpoint(request, context):
                headers = {"Authorization": f"Bearer {context.api_key}", "Content-Type": "application/json"}
                with RetryingClient(base_url=resolve_multimodal_base(context), timeout=sync_generation_timeout(), headers=headers) as client:
                    submit = client.post(MULTIMODAL_PATH, json=build_multimodal_payload(request, context))
                    submit.raise_for_status()
                    # 同步接口:回包到手钱就扣了,先交给运行器,下面下载失败也丢不掉。
                    provider_payload_settled(submit.json())
                    urls = extract_result_urls(submit.json())
                    if not urls:
                        raise GenerationAdapterError("providerErr_noResultUrl", vendor="DashScope")
                    targets = download_results(urls, output_dir)
                    return GenerationResult(output_paths=targets, usage=metering_from_request(request), raw_usage=submit.json())

            with connection.async_task_client(context, timeout=30) as client:
                submit = client.post(SUBMIT_PATH, json=build_submit_payload(request))
                submit.raise_for_status()
                task_id = ((submit.json().get("output") or {}).get("task_id")) or ""
                if not task_id:
                    raise GenerationAdapterError("providerErr_noTaskId", vendor="DashScope")
                return self._collect(client, f"/api/v1/tasks/{task_id}", request, output_dir)
        except httpx.HTTPError as exc:
            raise adapter_http_error("DashScope", exc, context.api_key) from exc

    def resume(self, poll_path: str, request: GenerationRequest, context: GenerationAdapterContext, output_dir: Path) -> GenerationResult:
        try:
            with connection.async_task_client(context, timeout=30) as client:
                return self._collect(client, poll_path, request, output_dir)
        except httpx.HTTPError as exc:
            raise adapter_http_error("DashScope", exc, context.api_key) from exc

    def _collect(self, client: RetryingClient, poll_path: str, request: GenerationRequest, output_dir: Path) -> GenerationResult:
        """提交之后的那一半。`generate` 和 `resume` 共用。"""
        urls, poll_payload = poll_until_ready(client, poll_path, extract_result_urls)
        targets = download_results(urls, output_dir)
        return GenerationResult(output_paths=targets, usage=metering_from_request(request), raw_usage=poll_payload)
