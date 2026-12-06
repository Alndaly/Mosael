"""OpenAI 念字改走 Realtime(`gpt-4o-mini-tts` / `tts-1` / `tts-1-hd` 2027-01-06 停服)。

钉住三件事：发出去的三帧(只出音频、关掉断句、要它逐字念)、音频按帧拼成 24kHz 单声道 WAV、
以及被拒 / 出错 / 没出声时报错而不是写一个空文件。WebSocket 用一个按脚本回话的替身。
"""
from __future__ import annotations

import asyncio
import base64
import json
import wave
from pathlib import Path

import pytest

from app.ai.providers.adapters.openai import speech
from app.ai.providers.contracts.speech import SpeechSynthesisError, SpeechSynthesisRequest


def test_realtime_url_follows_the_configured_base() -> None:
    assert speech.realtime_url("", "gpt-realtime-2.1-mini") == "wss://api.openai.com/v1/realtime?model=gpt-realtime-2.1-mini"
    assert speech.realtime_url("http://127.0.0.1:9000/v1/", "m") == "ws://127.0.0.1:9000/v1/realtime?model=m"


def test_session_frames_ask_for_audio_only_and_a_verbatim_reading() -> None:
    update, item, respond = speech.session_events(SpeechSynthesisRequest(text="你好，世界", voice="cedar"))
    session = update["session"]
    assert session["output_modalities"] == ["audio"]
    assert session["audio"]["output"] == {"format": {"type": "audio/pcm", "rate": 24000}, "voice": "cedar"}
    assert session["audio"]["input"]["turn_detection"] is None, "不送麦克风音频，别让服务端断句"
    assert "exactly as written" in session["instructions"]
    assert item["item"]["content"] == [{"type": "input_text", "text": "你好，世界"}]
    assert respond == {"type": "response.create"}
    assert speech.session_events(SpeechSynthesisRequest(text="x"))[0]["session"]["audio"]["output"]["voice"] == "marin"


def test_speed_is_stretched_by_the_host() -> None:
    """Realtime 没有语速参数:由宿主合成后变速，而不是悄悄忽略用户调的语速。"""
    assert speech.OpenAISpeechAdapter.speed_control == "stretch"


class _Socket:
    def __init__(self, replies: list[dict]) -> None:
        self.replies = [json.dumps(one) for one in replies]
        self.sent: list[dict] = []

    async def recv(self) -> str:
        return self.replies.pop(0)

    async def send(self, raw: str) -> None:
        self.sent.append(json.loads(raw))


def _delta(pcm: bytes) -> dict:
    return {"type": "response.output_audio.delta", "delta": base64.b64encode(pcm).decode()}


def _speak(replies: list[dict]) -> tuple[bytes, _Socket]:
    socket = _Socket(replies)
    adapter = speech.OpenAISpeechAdapter(api_key="sk")
    return asyncio.run(adapter._speak(socket, SpeechSynthesisRequest(text="hi"))), socket


def test_audio_deltas_are_joined_until_the_response_is_done(tmp_path: Path) -> None:
    pcm, socket = _speak([
        {"type": "session.created", "session": {"id": "s"}},
        {"type": "session.updated"},
        _delta(b"\x01\x00\x02\x00"),
        {"type": "response.output_audio_transcript.delta", "delta": "hi"},
        _delta(b"\x03\x00"),
        {"type": "response.done", "response": {"status": "completed"}},
    ])
    assert pcm == b"\x01\x00\x02\x00\x03\x00"
    assert [one["type"] for one in socket.sent] == ["session.update", "conversation.item.create", "response.create"]

    out = tmp_path / "line.wav"
    speech._write_wav(out, pcm)
    with wave.open(str(out)) as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes()) == (1, 2, 24000, 3)


@pytest.mark.parametrize("replies", [
    [{"type": "error", "error": {"message": "invalid_api_key"}}],
    [{"type": "session.created"}, {"type": "error", "error": {"message": "rate limited"}}],
    [{"type": "session.created"}, {"type": "response.done", "response": {"status": "failed"}}],
    [{"type": "session.created"}, {"type": "response.done", "response": {"status": "completed"}}],
], ids=["refused-at-connect", "error-mid-way", "response-failed", "no-audio"])
def test_failures_raise_instead_of_writing_an_empty_file(replies: list[dict]) -> None:
    with pytest.raises(SpeechSynthesisError):
        _speak(replies)


# ---------------------------------------------------------------- 存着的数据跟着迁


def test_stored_openai_speech_choices_move_to_realtime() -> None:
    """连接上的旧念字模型行改名;语音对话、配音默认、人物资产里的音色选择换到接替的模型与音色。别家的音色不动。"""
    from sqlalchemy import select, text

    from app.core.db import SessionLocal, engine
    from app.db.migrations import _migrate_openai_speech_moves_to_realtime
    from app.db.models import Entity, ProviderModel
    from tests.util import add_provider, fresh_client

    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    with SessionLocal() as db:
        profile = add_provider(db, name="OpenAI", vendor="openai", api_key="k", model="tts-1-hd", capability_ids=["tts"])
        db.add(ProviderModel(provider_profile_id=profile.id, model_id="gpt-4o-mini-tts", enabled=True, capability_ids=["tts"]))
        db.add(Entity(workspace_id=ws, kind="character", name="旁白", attributes={
            "voice": {"engine": "builtin:openai", "voice": "nova", "model": "gpt-4o-mini-tts"},
        }))
        db.add(Entity(workspace_id=ws, kind="character", name="路人", attributes={
            "voice": {"engine": "builtin:edge", "voice": "nova"},
        }))
        db.commit()
        profile_id = profile.id
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM voice_default_config"))
        conn.execute(text("INSERT INTO voice_default_config (id, updated_at, voice) VALUES ('default', CURRENT_TIMESTAMP, :v)"),
                     {"v": '{"engine": "builtin:openai", "voice": "onyx", "model": "tts-1"}'})

    _migrate_openai_speech_moves_to_realtime()
    _migrate_openai_speech_moves_to_realtime()  # 幂等

    with SessionLocal() as db:
        rows = db.scalars(select(ProviderModel.model_id).where(ProviderModel.provider_profile_id == profile_id)).all()
        assert rows == ["gpt-realtime-2.1-mini"]
        voices = {entity.name: entity.attributes["voice"] for entity in db.scalars(select(Entity))}
        assert voices["旁白"] == {"engine": "builtin:openai", "voice": "marin", "model": "gpt-realtime-2.1-mini"}
        assert voices["路人"] == {"engine": "builtin:edge", "voice": "nova"}, "别家的同名音色不动"
    with engine.connect() as conn:
        stored = conn.execute(text("SELECT voice FROM voice_default_config")).scalar_one()
    assert json.loads(stored) == {"engine": "builtin:openai", "voice": "cedar", "model": "gpt-realtime-2.1-mini"}
