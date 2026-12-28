"""fal.ai Queue API: https://fal.ai/docs/documentation/model-apis/inference/queue

提交用完整端点名，查询和取结果只用 owner/app。凭据只随固定队列域名发出，
绝不拿带 Key 的客户端访问回包里的 URL 或数据库里直接取出的地址。
"""

from __future__ import annotations

import re
from typing import Any

from app.ai.providers.contracts.queue_models import FLUX, IMAGE_SIZES, KLING, KLING_I2V, KLING_PRO_I2V, MUSIC, SFX
from app.ai.providers.adapters.shared.polling import poll_until_ready
from app.ai.providers.adapters.shared.queued_media import QueuedMediaAdapter, image_dimensions
from app.ai.providers.contracts.generation import (
    FIRST_FRAME, LAST_FRAME, GenerationAdapterError, GenerationRequest, source_value,
)
from app.core.http_retry import RetryingClient

QUEUE = "https://queue.fal.run"
VENDOR = "fal.ai"
_TASK_ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")


def _payload(request: GenerationRequest) -> dict[str, Any]:
    """只翻译已声明的参数。尤其不能将没有设置音频开关和明确关闭混为一谈。"""
    params = request.parameters
    body: dict[str, Any] = {"text" if request.model == SFX else "prompt": request.prompt}
    if request.model == FLUX:
        if "aspect_ratio" in params:
            body["image_size"] = IMAGE_SIZES[params["aspect_ratio"]]
        if "num_images" in params:
            body["num_images"] = int(params["num_images"])
    elif request.model in (KLING, KLING_I2V, KLING_PRO_I2V):
        if request.model != KLING:
            for source in request.sources:
                width, height = image_dimensions(source.path, VENDOR)
                if min(width, height) < 300 or not 0.4 <= width / height <= 2.5:
                    raise GenerationAdapterError(
                        "providerErr_generationFailed", vendor=VENDOR, detail="Kling: ≥300×300, 0.4 ≤ width/height ≤ 2.5",
                    )
            body["start_image_url"] = source_value(request, FIRST_FRAME)
            if end := source_value(request, LAST_FRAME):
                body["end_image_url"] = end
            if request.negative_prompt:
                body["negative_prompt"] = request.negative_prompt
            if "cfg_scale" in params:
                body["cfg_scale"] = float(params["cfg_scale"])
        if "duration_seconds" in params:
            body["duration"] = str(int(params["duration_seconds"]))
        for name in ("aspect_ratio", "generate_audio"):
            if name in params:
                body[name] = params[name]
    elif "duration_seconds" in params:
        name = "seconds_total" if request.model == MUSIC else "duration_seconds"
        body[name] = int(params["duration_seconds"])
    return body


def _status_path(model: str, request_id: object) -> str:
    if not isinstance(request_id, str) or not _TASK_ID.fullmatch(request_id):
        raise GenerationAdapterError("providerErr_noTaskId", vendor=VENDOR)
    owner, app, _ = model.split("/", 2)
    return f"/{owner}/{app}/requests/{request_id}/status"


class FalGenerationAdapter(QueuedMediaAdapter):
    supports_resume = True
    vendor_id = "fal"
    vendor_label = VENDOR

    def client(self, key: str) -> RetryingClient:
        return RetryingClient(base_url=QUEUE, headers={"Authorization": f"Key {key}"}, timeout=60, follow_redirects=False)

    def submit(self, client: RetryingClient, request: GenerationRequest) -> str:
        submitted = self.read_object(client.post(f"/{request.model}", json=_payload(request)))
        return _status_path(request.model, submitted.get("request_id"))

    def check_receipt(self, model: str, path: str) -> None:
        request_id = path.removesuffix("/status").rsplit("/", 1)[-1]
        if path != _status_path(model, request_id):
            raise GenerationAdapterError("providerErr_noTaskId", vendor=VENDOR)

    def cancel(self, client: RetryingClient, path: str) -> bool:
        response = client.put(f"{path.removesuffix('/status')}/cancel")
        # 202 只表示已发出信号，任务仍可能完成并扣费。
        return response.status_code == 200 and self.read_object(response).get("status") == "OK"

    def collect(self, client: RetryingClient, path: str, key: str) -> tuple[list[str], dict[str, Any]]:
        def completed(payload: dict[str, Any]) -> bool:
            status = payload.get("status")
            if status in ("IN_QUEUE", "IN_PROGRESS"):
                return False
            error = payload.get("error") or (None if status == "COMPLETED" else status or "Invalid status")
            self.settle(payload, path.split("/")[-2], error, key)
            return True

        _, terminal = poll_until_ready(client, path, completed, vendor=VENDOR)
        result = self.read_object(client.get(path.removesuffix("/status")))
        files = result.get("images") if self.media_kind == "image" else [result.get(self.media_kind)]
        if not isinstance(files, list) or not all(isinstance(file, dict) for file in files):
            raise GenerationAdapterError("providerErr_noResultUrl", vendor=VENDOR)
        return [file.get("url") for file in files], terminal
