"""可灵 4.0 / 4.0 Flash 的原生请求形状(官方 API 参考 kling.ai/document-api/api/video/4-0*,2026-12-06 核)。

和 3.0 同属「新接口」那一代(路径编码模式与型号、`/tasks` 统一查询),但请求体又变了一轮，所以单独成一个模块，
不往 3.0 那几个函数里塞分支:

- **三条路**:`/text-to-video/{型号}`、`/image-to-video/{型号}`、`/omni-video/{型号}`,型号是 `kling-4.0` 或
  `kling-4.0-flash`。
- **文生的提示词在顶层**(`{"prompt": ..., "settings": ...}`);图生与 Omni 才是 `contents` 数组。
- **参考图直接放进 contents**(`type: "refer_image"`,带一个 `id` 供提示词 `@` 点名)—— 不用像 3.0 Omni 那样先建主体。
  有参考图就走 Omni;Omni 也收首帧(4.0 还收尾帧),文档要求首帧排第一、尾帧排最后。
- `settings`:`duration`(整数秒)、`resolution`、`aspect_ratio`(有首帧时不发：图生没有这个字段,Omni 跟随首帧)。
  不发 `audio`:文生 / 图生没有这个字段,Omni 缺省就是 `native`(和画面同出)—— 4.0 没有「不出声」这一档。
- 4.0 Flash 只有 720p、3–20 秒，不收尾帧(描述符不声明，校验器先拦下)。
"""

from __future__ import annotations

from typing import Any

from app.ai.providers.contracts.generation import (
    LAST_FRAME,
    REFERENCE_IMAGE,
    GenerationRequest,
    first_frame_value,
    source_value,
    source_values,
)

V4_MODEL = "kling-4.0"
V4_FLASH_MODEL = "kling-4.0-flash"
_V4_MODELS = (V4_MODEL, V4_FLASH_MODEL)

#: 「参考图 N」在提示词里被点名时用的 id(`@image_1`);文档要求同一任务内唯一。
_REFERENCE_ID = "image_{}"


def is_v4(model: str) -> bool:
    return str(model or "").strip().lower() in _V4_MODELS


def v4_endpoint(request: GenerationRequest, model: str) -> str:
    """有参考图走 Omni,有首帧走图生，否则文生。`model` 是解析后的型号(`kling-4.0` / `kling-4.0-flash`),原样进路径。"""
    if source_values(request, REFERENCE_IMAGE):
        mode = "omni-video"
    elif first_frame_value(request):
        mode = "image-to-video"
    else:
        mode = "text-to-video"
    return f"/{mode}/{str(model).strip().lower()}"


def build_v4_payload(request: GenerationRequest, model: str) -> dict[str, Any]:
    """按 `v4_endpoint` 选中的那条路拼请求体(三条路的形状不同，见模块说明)。"""
    mode = v4_endpoint(request, model).split("/")[1]
    # 有首帧时画幅跟随首帧(图生根本没有这个字段):描述符补上的默认画幅不该把首帧的比例改掉。
    settings = _settings(request, with_aspect_ratio=not first_frame_value(request))
    payload: dict[str, Any] = (
        {"prompt": request.prompt, "settings": settings}
        if mode == "text-to-video"
        else {"contents": _contents(request), "settings": settings}
    )
    if request.parameters.get("external_task_id"):
        payload["options"] = {"external_task_id": str(request.parameters["external_task_id"])}
    return payload


def _contents(request: GenerationRequest) -> list[dict[str, Any]]:
    """提示词、首帧、参考图、尾帧 —— 首帧在图片里排第一、尾帧排最后(Omni 的文档要求)。只给尾帧不成立，不发。"""
    contents: list[dict[str, Any]] = [{"type": "prompt", "text": request.prompt}]
    first_frame = first_frame_value(request)
    if first_frame:
        contents.append({"type": "first_frame", "url": str(first_frame)})
    contents.extend(
        {"type": "refer_image", "url": str(url), "id": _REFERENCE_ID.format(index)}
        for index, url in enumerate(source_values(request, REFERENCE_IMAGE), start=1)
    )
    last_frame = source_value(request, LAST_FRAME)
    if first_frame and last_frame:
        contents.append({"type": "last_frame", "url": str(last_frame)})
    return contents


def _settings(request: GenerationRequest, *, with_aspect_ratio: bool) -> dict[str, Any]:
    """只发用户给了的(描述符补过默认值);缺省交给可灵 —— 它会先看提示词里写的时长、画幅。"""
    settings: dict[str, Any] = {}
    if request.parameters.get("duration_seconds"):
        settings["duration"] = int(float(request.parameters["duration_seconds"]))
    if request.parameters.get("resolution"):
        settings["resolution"] = str(request.parameters["resolution"]).lower()
    if with_aspect_ratio and request.parameters.get("aspect_ratio"):
        settings["aspect_ratio"] = str(request.parameters["aspect_ratio"])
    return settings
