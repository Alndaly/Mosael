"""使用已有转写引擎为音色补上参考文本，供 Qwen3-TTS Base 复刻使用。"""

from __future__ import annotations

import io
import wave


from app.domain.voices import transcription, voices
from app.domain.voices.voice_ref import VoiceRef
from tests.util import fresh_client


def _wav(seconds: float = 8) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x00" * int(16000 * seconds))
    return buf.getvalue()


def _a_voice(client) -> str:
    workspace_id = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    return client.post(
        "/api/voices/upload",
        data={"workspace_id": workspace_id, "name": "我的", "reference_text": "", "consent_kind": "self"},
        files={"file": ("ref.wav", _wav(), "audio/wav")},
    ).json()["id"]


def test_it_fills_in_what_the_reference_says(monkeypatch) -> None:
    monkeypatch.setattr(transcription.asr_models, "resolve_engine_python", lambda _engine: "/usr/bin/python3")
    monkeypatch.setattr(
        transcription, "transcribe_with_engine",
        lambda *_args, **_kwargs: {"segments": [{"start": 0, "end": 3, "text": "今天是个"},
                                                    {"start": 3, "end": 7, "text": "好天气"}]},
    )
    client = fresh_client()
    voice_id = _a_voice(client)

    resp = client.post(f"/api/voices/{voice_id}/recognize-reference")

    assert resp.status_code == 200, resp.text
    assert resp.json()["reference_text"] == "今天是个好天气"


def test_it_says_so_when_transcription_is_not_installed(monkeypatch) -> None:
    """转不了就明说 —— 别留个空文本让合成出去丢人。"""
    #: 哪个本机引擎都没有运行环境、也没有转写插件:挑的那一刻就说缺什么。
    monkeypatch.setattr(transcription.asr_models, "resolve_engine_python", lambda _engine: None)
    client = fresh_client()
    voice_id = _a_voice(client)

    resp = client.post(f"/api/voices/{voice_id}/recognize-reference")

    assert resp.status_code == 422, resp.text
    assert "运行环境" in resp.json()["detail"]


def test_an_empty_result_is_not_written(monkeypatch) -> None:
    """识别出一片空白时别把空文本写回去 —— 那和没识别一样,却看起来像成功了。"""
    monkeypatch.setattr(transcription.asr_models, "resolve_engine_python", lambda _engine: "/usr/bin/python3")
    monkeypatch.setattr(transcription, "transcribe_with_engine", lambda *_args, **_kwargs: {"segments": []})
    client = fresh_client()
    voice_id = _a_voice(client)

    resp = client.post(f"/api/voices/{voice_id}/recognize-reference")

    assert resp.status_code == 422, resp.text
    assert "没听出" in resp.json()["detail"] or "空" in resp.json()["detail"]


def test_a_missing_reference_is_refused() -> None:
    from app.core.db import SessionLocal
    from app.db.models import Voice

    client = fresh_client()
    voice_id = _a_voice(client)
    with SessionLocal() as db:
        db.get(Voice, voice_id).reference_key = "nope/missing.wav"
        db.commit()

    resp = client.post(f"/api/voices/{voice_id}/recognize-reference")

    assert resp.status_code == 422, resp.text


def test_the_recognised_text_actually_unblocks_qwen_clone(monkeypatch) -> None:
    """识别完就该能合成了 —— 这条把功能和它存在的理由连起来。"""
    from app.ai.runtime import tts_models
    from app.core.db import SessionLocal

    monkeypatch.setattr(transcription.asr_models, "resolve_engine_python", lambda _engine: "/usr/bin/python3")
    monkeypatch.setattr(transcription, "transcribe_with_engine", lambda *_args, **_kwargs: {"segments": [{"text": "今天是个好天气"}]})
    monkeypatch.setattr(tts_models, "resolve_engine_python", lambda engine_id: "/usr/bin/python3")
    monkeypatch.setattr(tts_models, "is_installed", lambda engine_id: True)

    client = fresh_client()
    voice_id = _a_voice(client)
    client.post(f"/api/voices/{voice_id}/recognize-reference")

    with SessionLocal() as db:
        job = voices.start_synthesis(db, text="你好", project_id=None, created_by=None,
                                     voice=VoiceRef("builtin:clone", cloned_voice=voice_id, model="qwen-clone"))
    assert job.kind == "tts"
