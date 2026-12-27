"""MiniMax 大陆站同步语音合成。https://platform.minimax.cn/docs/api-reference/speech-t2a-http"""

from __future__ import annotations

import json
from pathlib import Path

from app.ai.providers.adapters.shared.speech import WavSpeechAdapter
from app.ai.providers.contracts.generation import sanitize_adapter_error
from app.ai.providers.contracts.speech import SpeechSynthesisError, SpeechSynthesisRequest, VoiceOption


class MiniMaxSpeechAdapter(WavSpeechAdapter):
    engine_id = "minimax"
    vendor = "MiniMax"
    endpoint = "https://api.minimax.cn/v1"
    label_key = "ttsProvider_minimax"
    note_key = "ttsProviderNote_minimax"
    MODELS = ("speech-2.8-hd", "speech-2.8-turbo", "speech-2.6-hd", "speech-2.6-turbo")
    native_speed_range = (0.5, 2.0)
    DEFAULT_MODEL = MODELS[0]

    # https://platform.minimax.cn/docs/guides/speech-voice-management
    VOICES = (
        VoiceOption("male-qn-qingse", "青涩青年", languages=("zh-CN",), gender="male"),
        VoiceOption("Chinese (Mandarin)_News_Anchor", "新闻女声", languages=("zh-CN",), gender="female"),
        VoiceOption("Chinese (Mandarin)_Male_Announcer", "播报男声", languages=("zh-CN",), gender="male"),
        VoiceOption("Chinese (Mandarin)_Gentleman", "温润男声", languages=("zh-CN",), gender="male"),
        VoiceOption("Chinese (Mandarin)_Warm_Bestie", "温暖闺蜜", languages=("zh-CN",)),
        VoiceOption("Chinese (Mandarin)_Sweet_Lady", "甜美女声", languages=("zh-CN",), gender="female"),
    )
    DEFAULT_VOICE = VOICES[0].id

    def synthesize(self, request: SpeechSynthesisRequest, out_path: Path) -> None:
        self._post("/t2a_v2", {
            "model": self._model, "text": request.text, "stream": False, "output_format": "hex",
            "voice_setting": {"voice_id": request.voice or self._voice, "speed": self.native_speed(request.speed)},
            "audio_setting": {"format": "wav", "sample_rate": 32000, "channel": 1},
        }, out_path)

    def _audio(self, content: bytes) -> bytes:
        # 业务错误也会返回 HTTP 200。只读内嵌音频，不跟随供应商给出的临时 URL。
        result = json.loads(content)
        status = result.get("base_resp") if isinstance(result, dict) else None
        if not isinstance(status, dict) or "status_code" not in status:
            raise ValueError
        if status["status_code"] != 0:
            detail = f'{status["status_code"]} {status.get("status_msg", "")}'.strip()
            raise SpeechSynthesisError(
                "providerErr_ttsFailed", engine=self.vendor, detail=sanitize_adapter_error(detail, self._key),
            )
        data = result.get("data")
        audio = data.get("audio") if isinstance(data, dict) else None
        return bytes.fromhex(audio) if isinstance(audio, str) else b""
