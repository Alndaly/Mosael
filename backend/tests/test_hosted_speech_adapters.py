"""从连接到音频和计量的合成契约。所有网络调用都止于内存中的 HTTP 传输。"""

from __future__ import annotations

import io
import json
import wave

import httpx
import pytest

from app.ai.providers.adapters.elevenlabs.speech import ElevenLabsSpeechAdapter
from app.ai.providers.adapters.minimax.speech import MiniMaxSpeechAdapter
from app.ai.providers.adapters.siliconflow.speech import SiliconFlowSpeechAdapter
from app.ai.providers.contracts.speech import SpeechSynthesisError, SpeechSynthesisRequest, VoiceCatalogContext
from app.core.http_retry import RetryingClient

ENGINES = (ElevenLabsSpeechAdapter, MiniMaxSpeechAdapter, SiliconFlowSpeechAdapter)


def _audio() -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(24000)
        stream.writeframes(b"\x01\x00" * 2400)
    return out.getvalue()


@pytest.fixture
def http(monkeypatch):
    calls = []

    def intercept(handler):
        def send(request):
            calls.append(request)
            return handler(request)

        def client(**kwargs):
            return RetryingClient(transport=httpx.MockTransport(send), **kwargs)

        monkeypatch.setattr("app.ai.providers.adapters.shared.speech.RetryingClient", client)
        return calls

    return intercept


def test_minimax_requests_non_streaming_hex_wav_with_native_speed(http, tmp_path):
    audio = _audio()
    calls = http(lambda _: httpx.Response(200, json={"base_resp": {"status_code": 0}, "data": {"audio": audio.hex()}}))
    out = tmp_path / "voice.wav"
    adapter = MiniMaxSpeechAdapter("test-key", model="speech-2.8-turbo")
    adapter.synthesize(SpeechSynthesisRequest("文字", voice="male-qn-qingse", speed=1.25), out)
    call, = calls
    assert str(call.url) == "https://api.minimax.cn/v1/t2a_v2"
    assert call.headers["authorization"] == "Bearer test-key"
    body = json.loads(call.content)
    assert body["model"] == "speech-2.8-turbo" and body["text"] == "文字"
    assert body["voice_setting"]["voice_id"] == "male-qn-qingse" and body["voice_setting"]["speed"] == 1.25
    assert body["audio_setting"]["format"] == "wav" and body["output_format"] == "hex" and body["stream"] is False
    assert out.read_bytes() == audio


def test_elevenlabs_uses_voice_path_and_its_own_auth_scheme(http, tmp_path):
    calls = http(lambda _: httpx.Response(200, content=_audio()))
    out = tmp_path / "voice.wav"
    adapter = ElevenLabsSpeechAdapter("test-key", base_url="https://proxy.example/path/v1/", model="eleven_flash_v2_5")
    adapter.synthesize(SpeechSynthesisRequest("hello", voice="OZ0L6eISlOejga3XjDFt", speed=1.15), out)
    call, = calls
    assert str(call.url) == "https://proxy.example/path/v1/text-to-speech/OZ0L6eISlOejga3XjDFt?output_format=wav_24000"
    assert call.headers["xi-api-key"] == "test-key" and "authorization" not in call.headers
    body = json.loads(call.content)
    assert body["model_id"] == "eleven_flash_v2_5" and body["voice_settings"]["speed"] == 1.15
    assert out.read_bytes() == _audio()


def test_siliconflow_qualifies_the_voice_with_its_model(http, tmp_path):
    calls = http(lambda _: httpx.Response(200, content=_audio()))
    out = tmp_path / "voice.wav"
    adapter = SiliconFlowSpeechAdapter("test-key")
    adapter.synthesize(SpeechSynthesisRequest("语音合成", voice="alex", speed=1.75), out)
    call, = calls
    assert str(call.url) == "https://api.siliconflow.cn/v1/audio/speech"
    assert call.headers["authorization"] == "Bearer test-key"
    body = json.loads(call.content)
    assert body["voice"] == "FunAudioLLM/CosyVoice2-0.5B:alex" and body["model"] == "FunAudioLLM/CosyVoice2-0.5B"
    assert body["input"] == "语音合成" and body["speed"] == 1.75 and body["response_format"] == "wav"
    assert out.read_bytes() == _audio()


@pytest.mark.parametrize("engine", ENGINES)
def test_missing_key_and_empty_audio_are_not_successes(engine, http, tmp_path):
    with pytest.raises(SpeechSynthesisError):
        engine("  ")
    calls = http(lambda _: httpx.Response(200, content=b""))
    out = tmp_path / "bad.wav"
    with pytest.raises(SpeechSynthesisError):
        engine("test-key").synthesize(SpeechSynthesisRequest("hello"), out)
    assert len(calls) == 1 and not out.exists()
    assert engine.voices(VoiceCatalogContext())[0].id == engine.DEFAULT_VOICE


@pytest.mark.parametrize("vendor, name", [
    ("minimax", "speech-2.6-turbo"),
    ("minimax", "Speech-2.8-HD"),
    ("siliconflow", "FunAudioLLM/CosyVoice2-0.5B"),
])
def test_speech_models_do_not_fall_back_to_chat(vendor, name):
    from app.domain.providers.models import evidenced_capabilities, infer_capabilities

    assert infer_capabilities(vendor, name) == ["tts"]
    assert evidenced_capabilities(vendor, name) == ["tts"]
    assert infer_capabilities(vendor, f"chat/{name}") == []
    assert infer_capabilities(vendor, name + "-experimental") == []


@pytest.mark.parametrize("vendor, name", [("minimax", "MiniMax-M4"), ("siliconflow", "Qwen/Qwen3-8B")])
def test_inferred_speech_does_not_override_declared_chat(vendor, name):
    from app.db.models import ProviderModel, ProviderProfile
    from app.domain.providers.models import evidenced_capabilities, effective_capabilities

    assert evidenced_capabilities(vendor, name) == ["chat"]
    declared = ProviderModel(profile=ProviderProfile(vendor=vendor), model_id="speech-2.8-hd", capability_ids=["chat"])
    assert effective_capabilities(declared) == ["chat"]


@pytest.mark.parametrize("engine", ENGINES)
def test_gateway_timeout_does_not_duplicate_paid_work_or_leak_keys(engine, http, tmp_path):
    calls = http(lambda _: httpx.Response(504, json={"error": "do not reveal test-key"}))
    out = tmp_path / "bad.wav"
    with pytest.raises(SpeechSynthesisError) as failure:
        engine("test-key").synthesize(SpeechSynthesisRequest("hello"), out)
    assert "test-key" not in str(failure.value) and "504" in str(failure.value)
    assert len(calls) == 1 and not out.exists()


@pytest.mark.parametrize("result", [
    {"base_resp": {"status_code": 1004, "status_msg": "rejected test-key"}, "data": {"audio": _audio().hex()}},
    {"base_resp": {"status_code": 0}, "data": {"audio": "not hexadecimal"}},
    {"base_resp": {"status_code": 0}, "data": {"audio": b"<html>no audio</html>".hex()}},
    {"base_resp": {"status_code": 0}, "data": None},
    [],
])
def test_minimax_rejects_business_errors_or_invalid_audio_in_a_200_response(result, http, tmp_path):
    http(lambda _: httpx.Response(200, json=result))
    out = tmp_path / "bad.wav"
    with pytest.raises(SpeechSynthesisError) as failed:
        MiniMaxSpeechAdapter("test-key").synthesize(SpeechSynthesisRequest("hello"), out)
    assert "test-key" not in str(failed.value) and not out.exists()


@pytest.mark.parametrize("model", ["eleven_v3", "eleven_v4", "eleven_v4_turbo"])
def test_expressive_models_leave_speed_to_the_host(model, http, tmp_path):
    calls = http(lambda _: httpx.Response(200, content=_audio()))
    adapter = ElevenLabsSpeechAdapter("test-key", model=model)
    assert adapter.speed_control == "stretch"
    adapter.synthesize(SpeechSynthesisRequest("hello"), tmp_path / "voice.wav")
    assert "voice_settings" not in json.loads(calls[0].content)


def test_voice_id_cannot_change_the_request_path(http, tmp_path):
    calls = http(lambda _: pytest.fail("unexpected request"))
    with pytest.raises(SpeechSynthesisError):
        ElevenLabsSpeechAdapter("test-key").synthesize(SpeechSynthesisRequest("hello", voice="../models"), tmp_path / "bad.wav")
    assert not calls


@pytest.mark.parametrize("engine", ENGINES)
def test_registered_voice_reaches_the_configured_connection_and_books_usage(engine, http, tmp_path):
    from app.core.db import SessionLocal
    from app.db.models import ProviderUsageEvent
    from app.domain.billing.usage import create_pricing_rule
    from app.domain.voices.voice_ref import VoiceRef
    from app.domain.voices.voices import speak_to_file
    from tests.util import add_provider, fresh_client, user_id

    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    vendor = engine.engine_id
    model = engine.MODELS[-1]
    engine_id = f"builtin:{vendor}"
    with SessionLocal() as db:
        profile = add_provider(db, name=vendor, vendor=vendor, base_url="https://proxy.example/custom/v1",
                               api_key="test-key", model=model, capability_ids=["tts"])
        create_pricing_rule(db, provider_profile_id=profile.id, provider=vendor, capability="tts", model=model,
                            billing_unit="character", unit_amount_micros=100, currency="CNY", source="reference")
        db.commit()
        for locale in ("zh", "en"):
            engines = client.get("/api/tts/engines", headers={"Accept-Language": locale}).json()
            row = next(item for item in engines if item["id"] == engine_id)
            assert row["ready"] and row["needs_key"] and engine.DEFAULT_VOICE in row["voices"]
            assert not row["label"].startswith("ttsProvider_") and not row["note"].startswith("ttsProviderNote_")
        audio = _audio()
        if vendor == "minimax":
            calls = http(lambda _: httpx.Response(200, json={"base_resp": {"status_code": 0}, "data": {"audio": audio.hex()}}))
        else:
            calls = http(lambda _: httpx.Response(200, content=audio))
        voice = VoiceRef(engine_id, voice=engine.DEFAULT_VOICE, connection=profile.id)
        out = speak_to_file(db, text="语音", voice=voice, speed=1.0, workspace_id=ws, user_id=user_id(),
                            out_dir=tmp_path, source_type="test", source_id="t")
        db.commit()
        call, = calls
        assert str(call.url).startswith("https://proxy.example/custom/v1/")
        if vendor == "elevenlabs":
            assert call.headers["xi-api-key"] == "test-key"
        else:
            assert call.headers["authorization"] == "Bearer test-key"
        body = json.loads(call.content)
        assert body.get("model_id", body.get("model")) == model
        assert out.suffix == ".wav" and out.read_bytes() == audio
        event = db.query(ProviderUsageEvent).filter(ProviderUsageEvent.capability == "tts").one()
        assert (event.provider, event.provider_profile_id, event.user_id, event.model) == (vendor, profile.id, user_id(), model)
        assert (event.cost_micros, event.currency) == (200, "CNY")


@pytest.mark.parametrize("engine", ENGINES)
def test_rejected_requests_retry_once_via_the_shared_transport(engine, http, monkeypatch, tmp_path):
    from app.core import http_retry
    from tests.util import module_time

    monkeypatch.setattr(http_retry, "time", module_time(sleep=lambda *_args, **_kwargs: None))
    monkeypatch.setattr(http_retry, "_max_retries", 1)
    calls = http(lambda _: httpx.Response(429))
    with pytest.raises(SpeechSynthesisError):
        engine("test-key").synthesize(SpeechSynthesisRequest("hello"), tmp_path / "bad.wav")
    assert len(calls) == 2


@pytest.mark.parametrize("engine", ENGINES)
def test_settings_merge_the_model_catalog_and_preserve_custom_speech_models(engine, monkeypatch):
    from app.ai.model_catalog import CatalogModel
    from app.ai.providers import speech_models
    from app.core.db import SessionLocal
    from app.domain.providers import models
    from tests.util import add_provider, fresh_client

    client = fresh_client()
    vendor = engine.engine_id
    known = speech_models(vendor)
    assert engine.DEFAULT_MODEL in known
    with SessionLocal() as db:
        profile = add_provider(db, name=vendor, vendor=vendor, base_url="https://proxy.example/v1",
                               api_key="test-key", model="my-custom-voice", capability_ids=["tts"])
        db.commit()
        profile_id = profile.id

    live = [CatalogModel(id=engine.DEFAULT_MODEL)]
    if vendor != "elevenlabs":
        live.append(CatalogModel(id="my-chat-model"))
    monkeypatch.setattr(models, "catalog", lambda _connection: live)

    def rows():
        response = client.get(f"/api/settings/providers/{profile_id}/models")
        assert response.is_success
        result = response.json()
        assert len(result) == len({row["id"] for row in result})
        return {row["id"]: row for row in result}

    current = rows()
    assert current["my-custom-voice"]["configured"]
    assert current["my-custom-voice"]["effective_capability_ids"] == ["tts"]
    assert current[engine.DEFAULT_MODEL]["in_catalog"]
    if vendor == "elevenlabs":
        # 账号目录取到了，只提供这把钥匙可以调用的模型。
        assert set(current) == {"my-custom-voice", engine.DEFAULT_MODEL}
    else:
        assert current["my-chat-model"]["effective_capability_ids"] == ["chat"]
        live[:] = [CatalogModel(id="my-chat-model")]
        current = rows()
        assert all(current[model]["effective_capability_ids"] == ["tts"] for model in known)
        assert all(current[model]["in_catalog"] for model in known)
    live.clear()
    if vendor == "elevenlabs":
        monkeypatch.setattr(models, "catalog_problem", lambda _connection: None)
        assert set(rows()) == {"my-custom-voice"}
    monkeypatch.setattr(models, "catalog_problem", lambda _connection: object())
    offline = rows()
    assert set(known) <= set(offline)
    assert offline["my-custom-voice"]["configured"]


@pytest.mark.parametrize("engine", [ElevenLabsSpeechAdapter, MiniMaxSpeechAdapter])
def test_explicit_tts_deployment_names_are_used_instead_of_the_default_model(engine):
    from app.core.db import SessionLocal
    from app.domain.voices.target import speech_target
    from app.domain.voices.voice_ref import VoiceRef
    from tests.util import add_provider, fresh_client, user_id

    fresh_client()
    with SessionLocal() as db:
        profile = add_provider(db, name="proxy", vendor=engine.engine_id, base_url="https://proxy.example/v1",
                               api_key="test-key", model="my-custom-voice", capability_ids=["tts"])
        choice = VoiceRef(f"builtin:{engine.engine_id}", connection=profile.id)
        _, model = speech_target(db, choice, user_id=user_id())
        assert model == "my-custom-voice"


def test_engine_catalog_describes_speed_for_the_selected_elevenlabs_model():
    from app.core.db import SessionLocal
    from tests.util import add_provider, fresh_client

    client = fresh_client()
    with SessionLocal() as db:
        add_provider(db, name="studio", vendor="elevenlabs", base_url="https://proxy.example/v1",
                     api_key="test-key", model="eleven_v4", capability_ids=["tts"])
        db.commit()
    rows = client.get("/api/tts/engines").json()
    assert next(row for row in rows if row["id"] == "builtin:elevenlabs")["speed_control"] == "stretch"


def test_minimax_never_forwards_an_existing_connections_key_to_a_new_origin(http, tmp_path):
    calls = http(lambda _: httpx.Response(307, headers={"Location": "https://api.minimax.cn/v1/t2a_v2"}))
    adapter = MiniMaxSpeechAdapter("test-key", base_url="https://api.minimaxi.com/v1")
    with pytest.raises(SpeechSynthesisError):
        adapter.synthesize(SpeechSynthesisRequest("hello"), tmp_path / "voice.wav")
    call, = calls
    assert str(call.url) == "https://api.minimaxi.com/v1/t2a_v2"


def test_engine_targets_preserve_connections_models_and_speed_and_exclude_disabled_rows():
    from app.core.db import SessionLocal
    from app.domain.providers import models
    from app.domain.voices.errors import VoiceError
    from app.domain.voices.target import speech_target
    from app.domain.voices.voice_ref import VoiceRef
    from tests.util import add_provider, fresh_client, user_id

    client = fresh_client()
    with SessionLocal() as db:
        a = add_provider(db, name="A", vendor="elevenlabs", api_key="key-a", model="eleven_v4", capability_ids=["tts"])
        b = add_provider(db, name="B", vendor="elevenlabs", api_key="key-b", model="eleven_v3", capability_ids=["tts"])
        models.upsert(db, b, "eleven_multilingual_v2", source="manual", capability_ids=["tts"])
        add_provider(db, name="no key", vendor="elevenlabs")
        add_provider(db, name="disabled", vendor="elevenlabs", api_key="key-d", enabled=False)
        aid, bid = a.id, b.id
        db.commit()

    def row():
        items = client.get("/api/tts/engines").json()
        return next(e for e in items if e["id"] == "builtin:elevenlabs")

    targets = row()["targets"]
    assert {(t["connection"], t["connection_name"], t["model"], t["speed_control"]) for t in targets} == {
        (aid, "A", "eleven_v4", "stretch"),
        (bid, "B", "eleven_multilingual_v2", "native"),
        (bid, "B", "eleven_v3", "stretch"),
    }
    assert "key-b" not in str(targets)
    voice = VoiceRef("builtin:elevenlabs", connection=bid, model="eleven_v3")
    with SessionLocal() as db:
        conn, model = speech_target(db, voice, user_id=user_id())
        assert conn.api_key == "key-b" and model == "eleven_v3"
        for profile_id in (aid, bid):
            for model_row in models.list_models(db, profile_id):
                model_row.enabled = False
        db.commit()
        with pytest.raises(VoiceError):
            speech_target(db, voice, user_id=user_id())
        with pytest.raises(VoiceError):
            speech_target(db, VoiceRef("builtin:elevenlabs"), user_id=user_id())
    assert row()["ready"] is False
    assert row()["targets"] == []


def test_tts_voice_catalog_uses_only_requested_connection(monkeypatch):
    from app.ai.providers.adapters.bytedance.volcano.speech import VolcanoSpeechAdapter
    from tests.util import add_provider, fresh_client
    from app.core.db import SessionLocal

    client = fresh_client()
    with SessionLocal() as db:
        add_provider(db, name="first", vendor="volcano", api_key="one", extra={"app_id": "1"})
        second = add_provider(db, name="second", vendor="volcano", api_key="two", extra={"app_id": "2"})
        second_id = second.id
        db.commit()
    calls = []
    monkeypatch.setattr(VolcanoSpeechAdapter, "voices", staticmethod(lambda ctx: calls.append(ctx.connection_extra) or []))
    params = {"engine": "builtin:volcano", "connection": second_id}
    assert client.get("/api/tts/voices", params=params).is_success
    assert calls == [{"app_id": "2"}]
    assert client.get("/api/tts/voices", params={**params, "connection": "unavailable"}).json() == []
    assert len(calls) == 1


@pytest.mark.parametrize(("requested", "upstream", "local"), [(1.2, 1.2, []), (1.5, 1.0, [1.5]), (0.5, 1.0, [0.5])])
def test_speed_outside_the_provider_range_is_applied_once_by_the_host(
    requested, upstream, local, http, tmp_path, monkeypatch,
):
    from app.core.db import SessionLocal
    from app.domain.voices import voices
    from app.domain.voices.voice_ref import VoiceRef
    from tests.util import add_provider, fresh_client, user_id

    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "Speed"}).json()["id"]
    calls = http(lambda _: httpx.Response(200, content=_audio()))
    adjustments = []
    monkeypatch.setattr(voices, "stretch_in_place", lambda path, speed: adjustments.append(speed))
    with SessionLocal() as db:
        profile = add_provider(db, name="Narrator", vendor="elevenlabs", api_key="test-key")
        choice = VoiceRef("builtin:elevenlabs", voice=ElevenLabsSpeechAdapter.DEFAULT_VOICE, connection=profile.id)
        voices.speak_to_file(db, text="语速", voice=choice, speed=requested, workspace_id=workspace,
                             user_id=user_id(), out_dir=tmp_path, source_type="test", source_id="t")
    call, = calls
    assert json.loads(call.content)["voice_settings"]["speed"] == upstream
    assert adjustments == local


def test_speech_readiness_and_unpinned_synthesis_choose_the_same_usable_account():
    from app.core.db import SessionLocal
    from app.domain.providers import models
    from app.domain.voices.engine_catalog import speaking_engines
    from app.domain.voices.errors import VoiceError
    from app.domain.voices.target import speech_target
    from app.domain.voices.voice_ref import VoiceRef
    from tests.util import add_provider, fresh_client, user_id

    client = fresh_client()
    engine = "builtin:elevenlabs"

    def settings_ready():
        state = client.get("/api/settings/capabilities").json()
        choices = next(row["options"] for row in state if row["capability"] == "speech")
        return not next(item["missing"] for item in choices if item["id"] == engine)

    with SessionLocal() as db:
        inactive = add_provider(db, name="empty", vendor="elevenlabs")
        account = add_provider(db, name="studio", vendor="elevenlabs", api_key="private-api-key",
                               model="eleven_v3", capability_ids=["tts"])
        db.commit()
        assert settings_ready()
        agent = next(e for e in speaking_engines(db, user_id(), "") if e["id"] == engine)
        assert agent["targets"] == [{"connection": account.id, "connection_name": "studio",
                                     "model": "eleven_v3", "speed_control": "stretch"}]
        assert agent["speed_control"] == "stretch"
        assert "private-api-key" not in str(agent)
        conn, model = speech_target(db, VoiceRef(engine), user_id=user_id())
        assert (conn.id, model) == (account.id, "eleven_v3")
        with pytest.raises(VoiceError):
            speech_target(db, VoiceRef(engine, connection=inactive.id), user_id=user_id())

        inactive.enabled = False
        models.get_model(db, account.id, "eleven_v3").enabled = False
        db.commit()
        assert not settings_ready()
        agent = next(e for e in speaking_engines(db, user_id(), "") if e["id"] == engine)
        assert not agent["ready"] and agent["targets"] == []
