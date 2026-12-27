"""参考文本的要求由克隆引擎声明。

Qwen3-TTS Base 复刻使用参考录音和对应的原文，缺少原文时须在建任务之前提示。
F5-TTS 能自行转写录音，应继续接受没有参考文本的音色。
"""

from __future__ import annotations

import io
import wave

import pytest

from app.ai.runtime import tts_models
from app.domain.voices import voices
from app.domain.voices import errors
from app.domain.voices.voice_ref import VoiceRef
from tests.util import fresh_client, make_voice, synthesize_cloned


def _wav(seconds: float = 8) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x00" * int(16000 * seconds))
    return buf.getvalue()


def _voice_without_text(client, workspace_id: str = "") -> str:
    workspace_id = workspace_id or client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    return client.post(
        "/api/voices/upload",
        data={"workspace_id": workspace_id, "name": "我的", "reference_text": "", "consent_kind": "self"},
        files={"file": ("ref.wav", _wav(), "audio/wav")},
    ).json()["id"]


def test_qwen_clone_refuses_an_empty_reference_text(monkeypatch) -> None:
    monkeypatch.setattr(tts_models, "resolve_engine_python", lambda engine_id: "/usr/bin/python3")
    monkeypatch.setattr(tts_models, "is_installed", lambda engine_id: True)
    from app.core.db import SessionLocal
    from app.db.models import Job

    client = fresh_client()
    voice_id = _voice_without_text(client)

    with SessionLocal() as db:
        before = db.query(Job).count()
        with pytest.raises(errors.VoiceError) as caught:
            voices.start_synthesis(db, text="你好", project_id=None, created_by=None,
                                   voice=VoiceRef("builtin:clone", cloned_voice=voice_id, model="qwen-clone"))
        assert db.query(Job).count() == before, "缺少必填参考文本时不应创建合成任务"

    message = str(caught.value)
    assert "参考文本" in message, message


def test_qwen_default_requires_the_transcript_before_checking_the_runtime() -> None:
    client = fresh_client()
    voice_id = _voice_without_text(client)
    saved = client.put("/api/settings/tts", json={"engine": "qwen-clone"})
    assert saved.status_code == 200, saved.text
    response = synthesize_cloned(client, voice_id, "你好")
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "Qwen3-TTS Base" in detail and "参考文本" in detail


def test_qwen_clone_refuses_a_voice_whose_recording_is_missing() -> None:
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    voice_id = make_voice(workspace)
    updated = client.patch(f"/api/voices/{voice_id}", json={"reference_text": "你好"})
    assert updated.status_code == 200, updated.text
    response = synthesize_cloned(client, voice_id, "你好", model="qwen-clone")
    assert response.status_code == 422
    assert "参考音频缺失" in response.json()["detail"]


def test_instant_playback_does_not_substitute_a_preset_or_remote_voice(tmp_path) -> None:
    from app.core.db import SessionLocal

    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    voice_id = _voice_without_text(client, workspace)
    with SessionLocal() as db, pytest.raises(errors.VoiceError) as caught:
        voices.speak_to_file(
            db, text="你好", voice=VoiceRef("builtin:clone", cloned_voice=voice_id, model="qwen-clone"),
            speed=1.0, workspace_id=workspace, user_id=None, out_dir=tmp_path,
            source_type="agent_voice", source_id="preview",
        )
    assert caught.value.key == "voiceErr_localCloneNeedsJob"
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("transcript", "second_text", "runtime", "weights", "reason"),
    [
        ("", "字幕", False, False, "参考文本"),
        ("早上好", "字幕", False, True, "运行环境"),
        ("早上好", "字幕", True, False, "模型权重"),
        ("早上好", "مرحبا كيف حالك", True, True, "请换一个引擎"),
    ],
)
@pytest.mark.parametrize("selected", ["qwen-clone", "qwen-clone-1.7b"])
def test_subtitle_batch_checks_the_selected_clone_and_each_line_before_queueing(
    monkeypatch, transcript, second_text, runtime, weights, reason, selected,
) -> None:
    from app.core.db import SessionLocal
    from app.db.models import Job
    from app.domain.voices import subtitle_dub

    monkeypatch.setattr(subtitle_dub, "dispatch_job", lambda *args: None)
    monkeypatch.setattr(
        tts_models, "resolve_engine_python",
        lambda engine: "/usr/bin/python3" if engine != selected or runtime else None,
    )
    monkeypatch.setattr(tts_models, "is_installed", lambda engine: engine != selected or weights)
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    voice_id = _voice_without_text(client, workspace)
    if transcript:
        assert client.patch(f"/api/voices/{voice_id}", json={"reference_text": transcript}).status_code == 200
    project = client.post("/api/projects", json={"workspace_id": workspace, "name": "P"}).json()["id"]
    sequence = client.post("/api/sequences", json={
        "workspace_id": workspace, "project_id": project, "name": "S",
    }).json()
    base = f"/api/sequences/{sequence['id']}"
    tracks = client.post(f"{base}/tracks", json={"kind": "subtitle"}).json()["tracks"]
    track = next(row["id"] for row in tracks if row["kind"] == "subtitle")
    for start, text in [(1.0, "こんにちは"), (4.0, second_text)]:
        created = client.post(f"{base}/text-clips", json={
            "track_id": track, "text": text, "timeline_start": start, "duration": 2.0,
        })
        assert created.status_code == 200, created.text
    with SessionLocal() as db:
        before = db.query(Job).count()
    response = client.post(f"{base}/dub-subtitles", json={
        "track_id": track,
        "voice": {"engine": "builtin:clone", "cloned_voice": voice_id, "model": selected},
    })
    assert response.status_code == 422
    assert reason in response.json()["detail"]
    with SessionLocal() as db:
        assert db.query(Job).count() == before


def test_f5_still_accepts_an_empty_reference_text(monkeypatch) -> None:
    """F5 真的会自己转写 —— 对它承诺是成立的,别一起挡掉。"""
    monkeypatch.setattr(tts_models, "resolve_engine_python", lambda engine_id: "/usr/bin/python3")
    monkeypatch.setattr(tts_models, "is_installed", lambda engine_id: True)
    from app.core.db import SessionLocal

    client = fresh_client()
    voice_id = _voice_without_text(client)

    with SessionLocal() as db:
        job = voices.start_synthesis(db, text="你好", project_id=None, created_by=None,
                                     voice=VoiceRef("builtin:clone", cloned_voice=voice_id, model="f5-tts"))
    assert job.kind == "tts"


def test_the_engines_that_need_it_are_declared_not_hardcoded_at_the_callsite() -> None:
    """哪个引擎需要参考文本,是引擎的属性 —— 写在**引擎目录**里,而不是散在判断里,
    也不是在 voices 里另存一份名单(那份已经收回目录了,见
    test_engine_capabilities_live_in_one_table)。"""
    needing = voices.engines_needing_reference_text()

    assert {"qwen-clone", "qwen-clone-1.7b"} <= needing
    assert "f5-tts" not in needing
