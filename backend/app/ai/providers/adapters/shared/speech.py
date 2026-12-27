"""同步 HTTP 语音合成共用的请求和 WAV 校验。协议字段和音色只在各厂商适配器中定义。"""

from __future__ import annotations

import io
import wave
from pathlib import Path
from typing import Any

import httpx

from app.ai.providers.adapters.shared.errors import http_error_detail
from app.ai.providers.contracts.speech import (
    SPEECH_REQUEST_TIMEOUT_SECONDS,
    SpeechSynthesisError,
    VoiceCatalogContext,
    VoiceOption,
)
from app.core.http_retry import RetryingClient


class WavSpeechAdapter:
    """接收一次非流式合成的完整响应。付费请求走统一的安全重试，校验通过后才写入输出文件。"""

    engine_id: str
    vendor: str
    endpoint: str
    DEFAULT_MODEL: str
    DEFAULT_VOICE: str
    VOICES: tuple[VoiceOption, ...]
    supports_parallel_synthesis = True
    free_of_charge = False
    needs_key = True
    speed_control = "native"
    ellipsis = "literal"
    needs_voice_id = False

    native_speed_range: tuple[float, float]

    def native_speed(self, speed: float) -> float:
        """直接使用适配器时也遵守上游限制。项目中的超限请求由宿主按原速合成后一次变速。"""
        low, high = self.native_speed_range
        return min(high, max(low, speed))

    def __init__(self, api_key: str, voice: str = "", model: str = "", base_url: str = "") -> None:
        self._key = api_key.strip()
        if not self._key:
            raise SpeechSynthesisError("providerErr_ttsKeyMissing", engine=self.vendor)
        self._base = (base_url.strip() or self.endpoint).rstrip("/")
        self._model = model.strip() or self.DEFAULT_MODEL
        self._voice = voice.strip() or self.DEFAULT_VOICE

    @classmethod
    def voices(cls, context: VoiceCatalogContext) -> list[VoiceOption]:
        return list(cls.VOICES)

    def _post(self, path: str, body: dict[str, Any], out_path: Path, *, headers: dict[str, str] | None = None) -> None:
        try:
            with RetryingClient(timeout=SPEECH_REQUEST_TIMEOUT_SECONDS) as client:
                response = client.post(
                    self._base + path, headers=headers or {"Authorization": f"Bearer {self._key}"}, json=body,
                )
                response.raise_for_status()
        except httpx.HTTPError as exc:
            raise SpeechSynthesisError(
                "providerErr_ttsFailed", engine=self.vendor, detail=http_error_detail(exc, self._key),
            ) from None
        try:
            audio = self._audio(response.content)
            if not audio:
                raise SpeechSynthesisError("providerErr_ttsEmptyAudio", engine=self.vendor)
            with wave.open(io.BytesIO(audio), "rb") as stream:
                if not stream.readframes(1):
                    raise SpeechSynthesisError("providerErr_ttsEmptyAudio", engine=self.vendor)
        except (ValueError, EOFError, wave.Error):
            raise SpeechSynthesisError("providerErr_ttsInvalidAudio", engine=self.vendor) from None
        out_path.write_bytes(audio)

    def _audio(self, content: bytes) -> bytes:
        return content
