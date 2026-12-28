"""异步媒体端点的参数契约。队列提交和生成目录共用同一份，避免给未知端点套用别家的请求体。

依据 https://fal.ai/models/{endpoint_id}/api 和 https://replicate.com/{model}/examples 的官方输入、输出示例。
素材的语义角色、数量和搭配限制也由端点声明。音频时长按工作台的整秒精度取 API 范围内的整数。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.ai.providers.contracts.generation import FIRST_FRAME, LAST_FRAME, MASK, REFERENCE_IMAGE


@dataclass(frozen=True)
class MediaEndpoint:
    kind: str
    profile: str
    capabilities: dict[str, Any]


FLUX = "fal-ai/flux-2/klein/9b"
KLING = "fal-ai/kling-video/v3/standard/text-to-video"
KLING_I2V = "fal-ai/kling-video/v3/standard/image-to-video"
KLING_PRO_I2V = "fal-ai/kling-video/v3/pro/image-to-video"
MUSIC = "fal-ai/stable-audio-25/text-to-audio"
SFX = "fal-ai/elevenlabs/sound-effects/v2"

IMAGE_SIZES = {
    "4:3": "landscape_4_3",
    "3:4": "portrait_4_3",
    "16:9": "landscape_16_9",
    "9:16": "portrait_16_9",
    "1:1": "square_hd",
}

def _kling_i2v(tier: str) -> MediaEndpoint:
    # 画幅跟随首帧。图像输入与文字输入使用两条端点，不能混发 aspect_ratio。
    return MediaEndpoint("video", f"fal-kling-v3-{tier}-i2v", {
        "modes": ["image-to-video", "keyframes-to-video"],
        "parameter_keys": [FIRST_FRAME, LAST_FRAME, "duration_seconds", "generate_audio", "negative_prompt", "cfg_scale"],
        "source_limits": {FIRST_FRAME: 1, LAST_FRAME: 1},
        "requires_source": [[FIRST_FRAME]],
        "max_prompt_chars": 2500,
        "duration_seconds": [],
        "min_duration_seconds": 3,
        "max_duration_seconds": 15,
        "default_duration_seconds": 5,
        "supports_audio": True,
        "supports_generate_audio": True,
        "boolean_parameters": ["generate_audio"],
        "default_generate_audio": True,
        "parameter_schema": {
            "cfg_scale": {"type": "number", "title": "CFG scale", "minimum": 0, "maximum": 1, "default": 0.5},
        },
    })


FAL_MODELS = {
    KLING_I2V: _kling_i2v("standard"),
    KLING_PRO_I2V: _kling_i2v("pro"),
    FLUX: MediaEndpoint("image", "fal-flux-2-klein-9b", {
        "modes": ["text-to-image"],
        "parameter_keys": ["aspect_ratio", "num_images"],
        "aspect_ratios": list(IMAGE_SIZES),
        "default_aspect_ratio": "4:3",
        "max_num_images": 4,
    }),
    KLING: MediaEndpoint("video", "fal-kling-v3-standard-t2v", {
        "modes": ["text-to-video"],
        "parameter_keys": ["duration_seconds", "aspect_ratio", "generate_audio"],
        "max_prompt_chars": 2500,
        "duration_seconds": [],
        "min_duration_seconds": 3,
        "max_duration_seconds": 15,
        "default_duration_seconds": 5,
        "aspect_ratios": ["16:9", "9:16", "1:1"],
        "default_aspect_ratio": "16:9",
        "supports_audio": True,
        "supports_generate_audio": True,
        "boolean_parameters": ["generate_audio"],
        "default_generate_audio": True,
    }),
    MUSIC: MediaEndpoint("audio", "fal-stable-audio-25", {
        "modes": ["text-to-music", "text-to-bgm"],
        "parameter_keys": ["duration_seconds"],
        "duration_seconds": [],
        "min_duration_seconds": 1,
        "max_duration_seconds": 190,
        "default_duration_seconds": 30,
    }),
    SFX: MediaEndpoint("audio", "fal-elevenlabs-sfx-v2", {
        "modes": ["text-to-sfx"],
        "parameter_keys": ["duration_seconds"],
        "max_prompt_chars": 450,
        "duration_seconds": [],
        "min_duration_seconds": 1,
        "max_duration_seconds": 22,
        # 时长可省略，由 ElevenLabs 根据文字决定。
    }),
}

REPLICATE_FLUX = "black-forest-labs/flux-3.1-image"
REPLICATE_KLING = "kwaivgi/kling-v3-video"
REPLICATE_STABLE = "stability-ai/stable-audio-2.5"
KLING_MODES = {"720p": "standard", "1080p": "pro"}

# 同名模型经不同平台的字段与计费不同，各自注册独立档案。
REPLICATE_MODELS = {
    REPLICATE_FLUX: MediaEndpoint("image", "replicate-flux-31-image", {
        "modes": ["text-to-image"],
        "parameter_keys": ["aspect_ratio", "num_images", "resolution"],
        "resolutions": ["1MP", "2MP", "4MP"],
        "default_resolution": "1MP",
        "aspect_ratios": ["1:1", "16:9", "9:16", "4:3", "3:4"],
        "default_aspect_ratio": "1:1",
        "max_num_images": 1,
    }),
    REPLICATE_KLING: MediaEndpoint("video", "replicate-kling-v3", {
        "modes": ["text-to-video"],
        "parameter_keys": ["duration_seconds", "aspect_ratio", "resolution", "generate_audio"],
        "duration_seconds": [],
        "min_duration_seconds": 3,
        "max_duration_seconds": 15,
        "default_duration_seconds": 5,
        "aspect_ratios": ["16:9", "9:16", "1:1"],
        "default_aspect_ratio": "16:9",
        "resolutions": list(KLING_MODES),
        "default_resolution": "720p",
        "supports_audio": True,
        "supports_generate_audio": True,
        "boolean_parameters": ["generate_audio"],
        "default_generate_audio": True,
    }),
    REPLICATE_STABLE: MediaEndpoint("audio", "replicate-stable-audio-25", {
        "modes": ["text-to-music", "text-to-bgm", "text-to-sfx"],
        "parameter_keys": ["duration_seconds"],
        "duration_seconds": [],
        "min_duration_seconds": 1,
        "max_duration_seconds": 190,
        "default_duration_seconds": 30,
    }),
}

# https://api.bfl.ai/openapi.json 的 Flux31ImageInputs、Flux2Inputs。蒙版占用第十张输入图。
BFL_FLUX_PRO = "flux-2-pro"
BFL_MODELS = {
    "flux-3.1-image": MediaEndpoint("image", "bfl-flux-31-image", {
        "modes": ["text-to-image", "image-to-image"],
        "parameter_keys": ["aspect_ratio", "num_images", "resolution", REFERENCE_IMAGE, MASK],
        "source_limits": {REFERENCE_IMAGE: 10, MASK: 1},
        "max_total_sources": 10,
        "requires_companion": {MASK: [REFERENCE_IMAGE]},
        "resolutions": ["1MP", "2MP", "4MP"],
        "default_resolution": "1MP",
        "aspect_ratios": ["1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "21:9", "9:21", "5:4", "4:5"],
        "default_aspect_ratio": "1:1",
        "max_num_images": 1,
    }),
    BFL_FLUX_PRO: MediaEndpoint("image", "bfl-flux-2-pro", {
        "modes": ["text-to-image", "image-to-image"],
        "parameter_keys": [REFERENCE_IMAGE, "num_images", "seed"],
        "source_limits": {REFERENCE_IMAGE: 8},
        "max_num_images": 1,
        "parameter_schema": {"seed": {"type": "integer", "title": "Seed"}},
    }),
}

QUEUE_MODELS = {"fal": FAL_MODELS, "replicate": REPLICATE_MODELS, "bfl": BFL_MODELS}
