"""ElevenLabs 同步语音合成。https://elevenlabs.io/docs/api-reference/text-to-speech/convert"""

from __future__ import annotations

import re
from pathlib import Path

from app.ai.providers.adapters.shared.speech import WavSpeechAdapter
from app.ai.providers.contracts.speech import SpeechSynthesisError, SpeechSynthesisRequest, VoiceOption


class ElevenLabsSpeechAdapter(WavSpeechAdapter):
    engine_id = "elevenlabs"
    vendor = "ElevenLabs"
    endpoint = "https://api.elevenlabs.io/v1"
    label_key = "ttsProvider_elevenlabs"
    note_key = "ttsProviderNote_elevenlabs"
    MODELS = ("eleven_multilingual_v2", "eleven_flash_v2_5", "eleven_v3", "eleven_v4", "eleven_v4_turbo")
    native_speed_range = (0.7, 1.2)
    DEFAULT_MODEL = MODELS[0]

    # 官方 Infinity 音色。旧 Default 音色将于 2026-12-31 停用，不能继续拿旧示例里的 voice_id。
    # https://elevenlabs.io/docs/help-center/product/voices/my-voices/what-are-default-voices
    VOICES = (
        VoiceOption("OZ0L6eISlOejga3XjDFt", "Talia"),
        VoiceOption("WQP7cQUF5aAS6Axh5yaa", "Elara"),
        VoiceOption("dvbL7qkNGZY1IqPGZAjM", "Elowen"),
        VoiceOption("gOupLcAkjEnguROwi4oS", "Darian"),
        VoiceOption("6WwXjDDEMyNmFG95zycZ", "Eldrin"),
        VoiceOption("ktkP7Nsj67dw2zcplQYt", "Lawrence"),
    )
    DEFAULT_VOICE = VOICES[0].id

    @staticmethod
    def supports_speed_for(model: str) -> bool:
        return model in ("eleven_multilingual_v2", "eleven_flash_v2_5")

    def __init__(self, api_key: str, voice: str = "", model: str = "", base_url: str = "") -> None:
        super().__init__(api_key, voice, model, base_url)
        # v3/v4 没有通用的 speed 控制，交给宿主做一次变速。
        self.speed_control = "native" if self.supports_speed_for(self._model) else "stretch"

    def synthesize(self, request: SpeechSynthesisRequest, out_path: Path) -> None:
        voice = request.voice or self._voice
        if not re.fullmatch(r"[A-Za-z0-9_-]+", voice):
            raise SpeechSynthesisError("providerErr_ttsInvalidVoice", engine=self.vendor)
        body = {"text": request.text, "model_id": self._model}
        if self.speed_control == "native":
            body["voice_settings"] = {"speed": self.native_speed(request.speed)}
        self._post(
            f"/text-to-speech/{voice}?output_format=wav_24000", body, out_path,
            headers={"xi-api-key": self._key, "Accept": "audio/wav"},
        )
