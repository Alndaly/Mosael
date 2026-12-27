"""BFL 图像生成。参数和完整状态枚举来自 https://api.bfl.ai/openapi.json 。

按服务返回的 polling_url 在原区域取回图片。只认官方 API 域名和该任务唯一的查询路径，
避免把 x-key 送往其他主机。产物的短时签名地址交给独立下载器。
"""

from __future__ import annotations

import re
from typing import Any

from app.ai.providers.adapters.shared.polling import poll_until_ready
from app.ai.providers.adapters.shared.queued_media import QueuedMediaAdapter
from app.ai.providers.contracts.generation import GenerationAdapterError, GenerationRequest
from app.core.http_retry import RetryingClient

_API = "https://api.bfl.ai/v1"
_RECEIPT = re.compile(r"https://api(?:\.(?:us|eu))?\.bfl\.ai/v1/get_result\?id=([a-zA-Z0-9_-]{1,128})")


def _receipt_id(path: object) -> str:
    match = _RECEIPT.fullmatch(path) if isinstance(path, str) else None
    if not match:
        raise GenerationAdapterError("providerErr_noTaskId", vendor="BFL")
    return match[1]


class BflImageAdapter(QueuedMediaAdapter):
    supports_resume = True
    vendor_id = "bfl"
    vendor_label = "Black Forest Labs"

    def __init__(self):
        super().__init__("image")

    def client(self, key: str) -> RetryingClient:
        return RetryingClient(base_url=_API, headers={"x-key": key}, timeout=60, follow_redirects=False)

    def submit(self, client: RetryingClient, request: GenerationRequest) -> str:
        body = {
            "prompt": request.prompt,
            "resolution": request.parameters.get("resolution", "1MP"),
            "aspect_ratio": request.parameters.get("aspect_ratio", "1:1"),
            "mode": "quality",
            "output_format": "png",
        }
        submitted = self.read_object(client.post(f"/{request.model}", json=body))
        path = submitted.get("polling_url")
        if _receipt_id(path) != submitted.get("id"):
            raise GenerationAdapterError("providerErr_noTaskId", vendor=self.vendor_label)
        return path

    def check_receipt(self, model: str, path: str) -> None:
        _receipt_id(path)

    def cancel(self, client: RetryingClient, path: str) -> bool:
        # BFL 未公布取消接口。运行器会继续等到终态，在本地已取消时不下载结果。
        return False

    def collect(self, client: RetryingClient, path: str, key: str) -> tuple[list[str], dict[str, Any]]:
        task_id = _receipt_id(path)

        def completed(payload: dict[str, Any]) -> list[str] | None:
            status = payload.get("status")
            if payload.get("id") != task_id:
                self.settle(payload, task_id, "Mismatched task ID", key)
            if status in ("Pending", "Reasoning", "Generating"):
                return None
            result = payload.get("result")
            # Task not found、Request/Content Moderated、No Card Generated 和 Error 均不应继续轮询。
            self.settle(payload, task_id, None if status == "Ready" else status or "Invalid status", key)
            if not isinstance(result, dict) or not result.get("sample"):
                raise GenerationAdapterError("providerErr_noResultUrl", vendor=self.vendor_label)
            return [result["sample"]]

        return poll_until_ready(client, path, completed, vendor=self.vendor_label)
