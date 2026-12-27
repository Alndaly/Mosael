"""异步媒体端点的参数契约。队列提交和生成目录共用同一份，避免给未知端点套用别家的请求体。

依据 https://fal.ai/models/{endpoint_id}/api 和 https://replicate.com/{model}/examples 的官方输入、输出示例。
这里只开放文字输入。音频时长按工作台的整秒精度取 API 范围内的整数。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MediaEndpoint:
    kind: str
    profile: str
    capabilities: dict[str, Any]


FLUX = "fal-ai/flux-2/klein/9b"
KLING = "fal-ai/kling-video/v3/standard/text-to-video"
MUSIC = "fal-ai/stable-audio-25/text-to-audio"
SFX = "fal-ai/elevenlabs/sound-effects/v2"

IMAGE_SIZES = {
    "4:3": "landscape_4_3",
    "3:4": "portrait_4_3",
    "16:9": "landscape_16_9",
    "9:16": "portrait_16_9",
    "1:1": "square_hd",
}

FAL_MODELS = {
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

# https://api.bfl.ai/openapi.json 的 Flux31ImageInputs。只开放明确可按档估价的尺寸。
BFL_MODELS = {
    "flux-3.1-image": MediaEndpoint("image", "bfl-flux-31-image", {
        "modes": ["text-to-image"],
        "parameter_keys": ["aspect_ratio", "num_images", "resolution"],
        "resolutions": ["1MP", "2MP", "4MP"],
        "default_resolution": "1MP",
        "aspect_ratios": ["1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "21:9", "9:21", "5:4", "4:5"],
        "default_aspect_ratio": "1:1",
        "max_num_images": 1,
    }),
}

QUEUE_MODELS = {"fal": FAL_MODELS, "replicate": REPLICATE_MODELS, "bfl": BFL_MODELS}
