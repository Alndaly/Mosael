"""Stability 官方音频接口。目录和请求共用参数范围，避免套用 fal.ai 的参数格式。"""

from typing import Any

# https://docs.stability.ai/api-reference/stable-audio-2/text-to-audio
STABLE_AUDIO_25 = "stable-audio-2.5"
STABLE_AUDIO_3 = "stable-audio-3"
_COMMON: dict[str, Any] = {
    "modes": ["text-to-music", "text-to-bgm", "text-to-sfx"],
    "parameter_keys": ["duration_seconds", "seed", "output_format"],
    "max_prompt_chars": 10_000,
    "duration_seconds": [],
    "min_duration_seconds": 1,
    "default_duration_seconds": 30,
    "parameter_choices": {"output_format": ["wav", "mp3"]},
    "default_output_format": "wav",
}

# https://docs.stability.ai/api-reference/stable-audio/text-to-audio
STABLE_AUDIO_MODELS = {
    STABLE_AUDIO_25: {**_COMMON, "max_duration_seconds": 190},
    STABLE_AUDIO_3: {**_COMMON, "max_duration_seconds": 380},
}
