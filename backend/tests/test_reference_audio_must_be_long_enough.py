"""克隆参考音频的最短时长须在上传和合成时检查。

旧音色中可能保存了只有两三秒的录音，无法可靠复刻。合成前也须执行同一时长检查，
防止用户等到模型加载和推理结束才发现输出不可用。
"""

from __future__ import annotations

import io
import wave

import pytest

from app.domain.voices import voices
from app.domain.voices import errors
from app.domain.voices.voice_ref import VoiceRef
from tests.util import fresh_client


def _wav(seconds: float) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x00" * int(16000 * seconds))
    return buf.getvalue()


def test_a_two_second_clip_is_refused() -> None:
    """用户那条就是这个长度。"""
    client = fresh_client()
    workspace_id = client.post("/api/workspaces", json={"name": "W"}).json()["id"]

    resp = client.post(
        "/api/voices/upload",
        data={"workspace_id": workspace_id, "name": "太短", "reference_text": "今天是个好天气", "consent_kind": "self"},
        files={"file": ("ref.wav", _wav(2.6), "audio/wav")},
    )

    assert resp.status_code == 422, resp.text
    detail = resp.json()["detail"]
    assert "秒" in detail, detail
    assert "2.6" in detail or "2." in detail, f"没说清他给的是多长:{detail}"


def test_the_message_says_how_long_it_should_be() -> None:
    """拒绝要**能行动**:说清楚要多长,而不是只说"太短"。"""
    with pytest.raises(errors.VoiceError) as caught:
        voices.check_reference_duration(2.6)
    assert "5" in str(caught.value) and "15" in str(caught.value), str(caught.value)


def test_a_long_enough_clip_goes_through() -> None:
    client = fresh_client()
    workspace_id = client.post("/api/workspaces", json={"name": "W"}).json()["id"]

    resp = client.post(
        "/api/voices/upload",
        data={"workspace_id": workspace_id, "name": "够长", "reference_text": "今天是个好天气", "consent_kind": "self"},
        files={"file": ("ref.wav", _wav(8), "audio/wav")},
    )

    assert resp.status_code == 200, resp.text


def test_it_is_refused_before_the_voice_row_exists() -> None:
    """别留下一条注定合成不出东西的音色 —— 它会出现在音色库里,像个能用的选项。"""
    from app.core.db import SessionLocal
    from app.db.models import Voice

    client = fresh_client()
    workspace_id = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    client.post(
        "/api/voices/upload",
        data={"workspace_id": workspace_id, "name": "太短", "reference_text": "x", "consent_kind": "self"},
        files={"file": ("ref.wav", _wav(2.0), "audio/wav")},
    )

    with SessionLocal() as db:
        assert db.query(Voice).count() == 0


def test_an_existing_short_voice_is_flagged_not_silently_used() -> None:
    """库里已经有的短音色(用户那条)不能装作没事 —— 合成前就说清楚。"""
    with pytest.raises(errors.VoiceError) as caught:
        voices.check_reference_duration(2.6)

    assert "秒" in str(caught.value)


def test_synthesis_refuses_an_existing_short_voice(monkeypatch) -> None:
    """库里已经有的短音色(下限是后加的)也要挡在合成之前。

    在加载模型之前发现输入问题，用户可以立即更换录音。
    """
    from app.core.db import SessionLocal
    from app.db.models import Job

    client = fresh_client()
    workspace_id = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    # 绕过上传时的下限,造出一条"历史遗留"的短音色。
    monkeypatch.setattr(voices, "check_reference_duration", lambda seconds: None)
    voice = client.post(
        "/api/voices/upload",
        data={"workspace_id": workspace_id, "name": "历史遗留", "reference_text": "x", "consent_kind": "self"},
        files={"file": ("ref.wav", _wav(2.6), "audio/wav")},
    ).json()
    monkeypatch.undo()

    with SessionLocal() as db:
        before = db.query(Job).count()
        with pytest.raises(errors.VoiceError) as caught:
            voices.start_synthesis(db, text="你好", project_id=None, created_by=None, voice=VoiceRef("builtin:clone", cloned_voice=voice["id"]))
        assert db.query(Job).count() == before, "参考音频太短时不应创建合成任务"

    assert "秒" in str(caught.value)
