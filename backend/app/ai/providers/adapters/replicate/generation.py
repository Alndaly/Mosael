"""Replicate 官方模型 Predictions API: https://replicate.com/docs/reference/http

POST /models/{owner}/{model}/predictions。异步提交只存 id，查询、取消均自行构造固定域名下
的路径，不接受来自模型的 urls.get 或 urls.cancel。计时 metrics.predict_time 是处理耗时，不是输出时长。
"""

from __future__ import annotations

import re
from typing import Any

from app.ai.providers.contracts.queue_models import KLING_MODES, REPLICATE_FLUX, REPLICATE_KLING
from app.ai.providers.adapters.shared.polling import poll_until_ready
from app.ai.providers.adapters.shared.queued_media import QueuedMediaAdapter
from app.ai.providers.contracts.generation import GenerationAdapterError, GenerationRequest
from app.core.http_retry import RetryingClient

API = "https://api.replicate.com/v1"
_ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")


def _inputs(request: GenerationRequest) -> dict[str, Any]:
    params = request.parameters
    body: dict[str, Any] = {"prompt": request.prompt}
    if "aspect_ratio" in params:
        body["aspect_ratio"] = params["aspect_ratio"]
    if request.model == REPLICATE_FLUX:
        body.update(mode="quality", resolution=params.get("resolution", "1MP"), output_format="webp")
    if request.model == REPLICATE_KLING:
        body.update(mode=KLING_MODES[params.get("resolution", "720p")], generate_audio=params.get("generate_audio", True))
    if "duration_seconds" in params:
        body["duration"] = int(params["duration_seconds"])
    return body


class ReplicateGenerationAdapter(QueuedMediaAdapter):
    supports_resume = True
    vendor_id = "replicate"
    vendor_label = "Replicate"

    def client(self, key: str) -> RetryingClient:
        return RetryingClient(base_url=API, headers={"Authorization": f"Bearer {key}"}, timeout=60, follow_redirects=False)

    def submit(self, client: RetryingClient, request: GenerationRequest) -> str:
        response = client.post(f"/models/{request.model}/predictions", json={"input": _inputs(request)})
        prediction_id = self.read_object(response).get("id")
        if not isinstance(prediction_id, str) or not _ID.fullmatch(prediction_id):
            raise GenerationAdapterError("providerErr_noTaskId", vendor=self.vendor_label)
        return f"/predictions/{prediction_id}"

    def check_receipt(self, model: str, path: str) -> None:
        if not path.startswith("/predictions/") or not _ID.fullmatch(path.removeprefix("/predictions/")):
            raise GenerationAdapterError("providerErr_noTaskId", vendor=self.vendor_label)

    def cancel(self, client: RetryingClient, path: str) -> bool:
        response = client.post(f"{path}/cancel")
        return response.is_success and self.read_object(response).get("status") == "canceled"

    def collect(self, client: RetryingClient, path: str, key: str) -> tuple[list[str], dict[str, Any]]:
        def completed(payload: dict[str, Any]) -> list[str] | None:
            status = payload.get("status")
            if status in ("starting", "processing"):
                return None
            output = payload.get("output")
            error = payload.get("error") or (None if status == "succeeded" else status or "Invalid status")
            self.settle(payload, path.rsplit("/", 1)[-1], error, key)
            urls = output if isinstance(output, list) else [output]
            if not urls or not all(isinstance(url, str) and url for url in urls):
                raise GenerationAdapterError("providerErr_noResultUrl", vendor=self.vendor_label)
            return urls

        return poll_until_ready(client, path, completed, vendor=self.vendor_label)
