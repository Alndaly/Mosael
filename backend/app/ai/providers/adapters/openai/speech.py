"""OpenAI 念字：经 Realtime API(WebSocket)让 `gpt-realtime-2.1-mini` 把一段文字逐字念出来。

`gpt-4o-mini-tts`、`tts-1`、`tts-1-hd` 连同 `/v1/audio/speech` 这条路 2027-01-06 停服，官方指定的接替者
`gpt-realtime-2.1-mini` 不收 `/v1/audio/speech`,只能走 Realtime(developers.openai.com/api/docs/deprecations,
guides/realtime-conversations,2026-12-06 核)。一次合成就是一场只说一句话的会话:

1. 连 `wss://…/v1/realtime?model=<模型>`(`Authorization: Bearer`),等 `session.created`;
2. `session.update`:只出音频(`output_modalities: ["audio"]`)、PCM16 24kHz、选音色;关掉服务端断句(不送麦克风音频);
   `instructions` 要求逐字念、不增不减 —— 它本质是对话模型，不说清楚就会「回答」这段话;
3. `conversation.item.create` 放进要念的文字,`response.create` 让它开口;
4. 收 `response.output_audio.delta`(base64 PCM)拼起来，到 `response.done` 为止;`status` 不是 `completed` 就算失败。

**语速**:Realtime 的会话配置没有语速参数，所以 `speed_control = "stretch"`,由宿主合成后变速(音高不变)。
"""

from __future__ import annotations

import asyncio
import base64
import json
import wave
from pathlib import Path
from typing import Any

from app.ai.providers.contracts.speech import (
    SPEECH_REQUEST_TIMEOUT_SECONDS,
    SpeechSynthesisError,
    SpeechSynthesisRequest,
    VoiceCatalogContext,
    VoiceOption,
)
from app.core import outbound_proxy
from app.core.outbound_guard import Origin

DEFAULT_VOICE = "marin"
OPENAI_BASE = "https://api.openai.com/v1"

#: Realtime 的输出格式:单声道 16 位小端 PCM,24kHz(文档里的默认档)。
_SAMPLE_RATE = 24_000
_SAMPLE_WIDTH = 2

#: 它是对话模型：不交代清楚，它会接话、解释或翻译这段文字。
_READ_VERBATIM = (
    "You are a text-to-speech voice. Read the user's text aloud exactly as written, word for word, "
    "in the language it is written in. Do not answer, translate, summarize, add or omit anything."
)


def realtime_url(base_url: str, model: str) -> str:
    """连接里填的 HTTP 地址(默认 `https://api.openai.com/v1`)→ 同一处的 Realtime WebSocket 地址。"""
    base = (base_url or OPENAI_BASE).rstrip("/")
    scheme, sep, rest = base.partition("://")
    ws_scheme = {"https": "wss", "http": "ws"}.get(scheme, scheme)
    return f"{ws_scheme}{sep}{rest}/realtime?model={model}"


def session_events(request: SpeechSynthesisRequest) -> list[dict[str, Any]]:
    """一次合成依次发出去的三帧：配会话、放文字、要回答。"""
    return [
        {
            "type": "session.update",
            "session": {
                "type": "realtime",
                "output_modalities": ["audio"],
                "instructions": _READ_VERBATIM,
                "audio": {
                    "input": {"turn_detection": None},
                    "output": {
                        "format": {"type": "audio/pcm", "rate": _SAMPLE_RATE},
                        "voice": request.voice or DEFAULT_VOICE,
                    },
                },
            },
        },
        {
            "type": "conversation.item.create",
            "item": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": request.text}]},
        },
        {"type": "response.create"},
    ]


class Utterance:
    """一句话的服务端事件累加器:`feed` 逐帧喂，念完了回 True,出错、被拒、没念出声就结束都抛错。"""

    def __init__(self) -> None:
        self.pcm = bytearray()

    def feed(self, event: dict[str, Any]) -> bool:
        kind = event.get("type")
        if kind == "error":
            error = event.get("error") or {}
            raise SpeechSynthesisError("providerErr_ttsFailed", engine="OpenAI", detail=str(error.get("message") or error))
        if kind == "response.output_audio.delta":
            self.pcm.extend(base64.b64decode(event.get("delta") or ""))
            return False
        if kind != "response.done":
            return False
        response = event.get("response") or {}
        if response.get("status") != "completed":
            detail = json.dumps(response.get("status_details") or response.get("status"), ensure_ascii=False)
            raise SpeechSynthesisError("providerErr_ttsFailed", engine="OpenAI", detail=detail)
        if not self.pcm:
            raise SpeechSynthesisError("providerErr_ttsFailed", engine="OpenAI", detail="no audio")
        return True


class OpenAISpeechAdapter:
    """OpenAI 的 Realtime 念字。内置音色，没有参考音频，没有本地模型。"""

    #: 引擎 id **就是 vendor id**(domain/voices/voices.py 拿 engine 去 resolve_connection)。
    engine_id = "openai"
    DEFAULT_MODEL = "gpt-realtime-2.1-mini"
    label_key = "ttsProvider_openai"
    supports_parallel_synthesis = True
    free_of_charge = False
    #: Realtime 文档列的内置音色(guides/realtime-conversations「Voice options」);官方推荐 marin / cedar。
    VOICES = ("marin", "cedar", "alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse")
    needs_key = True
    speed_control = "stretch"
    #: 没在真机上确认它把 `……` 当停顿，按「会念出来」这一侧处理(见 ai/speech_text)。
    ellipsis = "literal"
    needs_voice_id = False
    note_key = "ttsProviderNote_openai"

    @classmethod
    def voices(cls, context: VoiceCatalogContext) -> list[VoiceOption]:
        # OpenAI 的音色多语言、文档也不标性别：只给 id,不替它补。
        return [VoiceOption(voice, voice) for voice in cls.VOICES]

    def __init__(self, api_key: str, model: str = DEFAULT_MODEL, base_url: str = "") -> None:
        if not api_key:
            raise SpeechSynthesisError("providerErr_ttsKeyMissing", engine="OpenAI")
        self._key = api_key
        self._model = model or self.DEFAULT_MODEL
        self._base = base_url

    def synthesize(self, request: SpeechSynthesisRequest, out_path: Path) -> None:
        # WebSocket 也过出站检查：经守卫代理连过去(core/outbound_proxy),地址是连接里填的(或默认的)。
        with outbound_proxy.ticket(Origin.CONFIGURED) as issued:
            try:
                pcm = asyncio.run(self._converse(request, proxy=issued.url))
            except SpeechSynthesisError:
                raise
            except Exception as exc:
                if issued.refused is not None:
                    raise issued.refused from None
                raise SpeechSynthesisError("providerErr_ttsFailed", engine="OpenAI", detail=str(exc)) from exc
        _write_wav(out_path, pcm)

    async def _converse(self, request: SpeechSynthesisRequest, *, proxy: str) -> bytes:
        import websockets

        headers = {"Authorization": f"Bearer {self._key}"}
        url = realtime_url(self._base, self._model)
        async with websockets.connect(url, additional_headers=headers, max_size=None, proxy=proxy) as socket:
            return await asyncio.wait_for(self._speak(socket, request), SPEECH_REQUEST_TIMEOUT_SECONDS)

    async def _speak(self, socket: Any, request: SpeechSynthesisRequest) -> bytes:
        utterance = Utterance()
        created = json.loads(await socket.recv())
        if created.get("type") != "session.created":
            utterance.feed(created)
            raise SpeechSynthesisError("providerErr_ttsFailed", engine="OpenAI", detail=str(created.get("type")))
        for event in session_events(request):
            await socket.send(json.dumps(event, ensure_ascii=False))
        while not utterance.feed(json.loads(await socket.recv())):
            pass
        return bytes(utterance.pcm)


def _write_wav(out_path: Path, pcm: bytes) -> None:
    with wave.open(str(out_path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(_SAMPLE_WIDTH)
        wav.setframerate(_SAMPLE_RATE)
        wav.writeframes(pcm)
