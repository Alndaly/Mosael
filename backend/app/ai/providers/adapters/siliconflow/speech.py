"""硅基流动的 CosyVoice2 预置音色。https://docs.siliconflow.cn/docs/api/audio-speech-post"""

from __future__ import annotations

from pathlib import Path

from app.ai.providers.adapters.shared.speech import WavSpeechAdapter
from app.ai.providers.contracts.speech import SpeechSynthesisError, SpeechSynthesisRequest, VoiceOption

_MODEL = "FunAudioLLM/CosyVoice2-0.5B"


class SiliconFlowSpeechAdapter(WavSpeechAdapter):
    engine_id = "siliconflow"
    vendor = "SiliconFlow"
    endpoint = "https://api.siliconflow.cn/v1"
    label_key = "ttsProvider_siliconflow"
    note_key = "ttsProviderNote_siliconflow"
    MODELS = (_MODEL,)
    MODEL_PREFIXES = (_MODEL.lower(),)
    native_speed_range = (0.25, 4.0)
    DEFAULT_MODEL = _MODEL

    # https://docs.siliconflow.cn/docs/userguide/capabilities/text-to-speech
    VOICES = tuple(
        VoiceOption(name, name.title(), gender=gender, models=(_MODEL,))
        for gender, names in (("male", ("alex", "benjamin", "charles", "david")),
                              ("female", ("anna", "bella", "claire", "diana")))
        for name in names
    )
    DEFAULT_VOICE = VOICES[0].id

    def synthesize(self, request: SpeechSynthesisRequest, out_path: Path) -> None:
        voice = request.voice or self._voice
        if self._model != self.DEFAULT_MODEL or voice not in {option.id for option in self.VOICES}:
            raise SpeechSynthesisError("providerErr_ttsInvalidVoice", engine=self.vendor)
        self._post("/audio/speech", {
            "model": self._model, "input": request.text, "voice": f"{self._model}:{voice}",
            "response_format": "wav", "sample_rate": 24000, "speed": self.native_speed(request.speed),
        }, out_path)
