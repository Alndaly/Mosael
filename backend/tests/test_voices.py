from __future__ import annotations

import io
import time
import wave

from tests.util import add_provider, fresh_client, synthesize_cloned


#: 8 秒:够得着参考音频的下限(见 voices.REFERENCE_MIN_SECONDS)。此前这里是 1 秒,
#: 而那正是用户那条 2.6 秒音色的同类 —— 测试用的夹具比真实要求还宽,下限就测不出来。
def _tiny_wav(seconds: int = 8) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x00" * 16000 * seconds)
    return buf.getvalue()


def test_voice_upload_list_synthesize_delete() -> None:
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()

    # Upload a reference sample → creates a voice.
    resp = client.post(
        "/api/voices/upload",
        data={"workspace_id": ws["id"], "name": "小明", "reference_text": "你好世界", "consent_kind": "self"},
        files={"file": ("ref.wav", _tiny_wav(), "audio/wav")},
    )
    assert resp.status_code == 200, resp.text
    voice = resp.json()
    assert voice["name"] == "小明" and voice["reference_text"] == "你好世界"

    # It lists.
    voices = client.get(f"/api/voices?workspace_id={ws['id']}").json()
    assert [v["id"] for v in voices] == [voice["id"]]

    # Sample serves.
    sample = client.get(f"/api/voices/{voice['id']}/sample")
    assert sample.status_code == 200 and sample.headers["content-type"] == "audio/wav"

    # 合成:这台机器上没装本地引擎,于是它**当场拒绝**,而不是起一个任务、发一段占位音。
    # (装上引擎后走的是同一个接口,区别只在这一句能不能过。)
    refused = synthesize_cloned(client, voice["id"], "这是一段测试配音。")
    assert refused.status_code == 422, refused.text
    assert "引擎" in refused.json()["detail"]

    # Delete. 没有远端副本,回包里也就没有删不掉的。
    deleted = client.delete(f"/api/voices/{voice['id']}")
    assert deleted.status_code == 200 and deleted.json() == {"remote_failures": []}, deleted.text
    assert client.get(f"/api/voices?workspace_id={ws['id']}").json() == []


def test_voice_from_transcribed_speaker() -> None:
    from app.core.db import SessionLocal
    from app.domain.transcripts.operations import SegmentIn, attach_transcript

    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()
    proj = client.post("/api/projects", json={"workspace_id": ws["id"], "name": "P"}).json()
    asset = client.post(
        "/api/assets/import",
        data={"workspace_id": ws["id"], "project_id": proj["id"]},
        files={"file": ("clip.wav", _tiny_wav(3), "audio/wav")},
    ).json()

    with SessionLocal() as db:
        attach_transcript(
            db,
            asset_id=asset["id"],
            language="zh",
            segments=[
                SegmentIn(start_time=0.0, end_time=1.0, text="你好世界", speaker="SPEAKER_00", tokens=()),
                SegmentIn(start_time=1.0, end_time=2.0, text="欢迎收看", speaker="SPEAKER_00", tokens=()),
            ],
            source="test",
        )
        db.commit()  # 领域函数不提交,测试就是这里的入口

    voice = client.post(
        "/api/voices/from-speaker",
        json={"asset_id": asset["id"], "speaker": "SPEAKER_00", "name": "甲", "consent_kind": "authorized"},
    ).json()
    assert voice["name"] == "甲"
    assert voice["source"] == "speaker"
    assert "你好世界" in voice["reference_text"]


def test_tts_models_listed() -> None:
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})
    rows = client.get("/api/tts/models").json()
    assert {r["id"] for r in rows} == {"f5-tts", "qwen-clone", "qwen-clone-1.7b", "qwen-tts"}
    labels = {row["id"]: row["label"] for row in rows}
    assert labels["qwen-clone"] == "Qwen3-TTS Base 0.6B"
    assert labels["qwen-clone-1.7b"] == "Qwen3-TTS Base 1.7B"
    assert {r["id"]: (r["clones_voices"], r["needs_reference_text"], r["speed_control"]) for r in rows} == {
        "f5-tts": (True, False, "native"),
        "qwen-clone": (True, True, "stretch"),
        "qwen-clone-1.7b": (True, True, "stretch"),
        "qwen-tts": (False, False, "stretch"),
    }


def test_retired_clone_job_keeps_its_voice_and_audio_but_requires_reselection() -> None:
    """旧项目可以回放成品。重用原选择合成时必须明确要求重选，不能改写历史或换引擎。"""
    from app.core.db import SessionLocal
    from app.db.models import Job

    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    project = client.post("/api/projects", json={"workspace_id": workspace, "name": "P"}).json()["id"]
    voice = client.post(
        "/api/voices/upload",
        data={"workspace_id": workspace, "name": "我的", "reference_text": "你好", "consent_kind": "self"},
        files={"file": ("ref.wav", _tiny_wav(), "audio/wav")},
    ).json()
    audio = _tiny_wav(3)
    asset = client.post(
        "/api/assets/import",
        data={"workspace_id": workspace, "project_id": project},
        files={"file": ("speech.wav", audio, "audio/wav")},
    ).json()
    choice = {"engine": "builtin:clone", "cloned_voice": voice["id"], "model": "fish-speech"}
    result = {"asset_id": asset["id"], "engine": "fish-speech"}
    with SessionLocal() as db:
        job = Job(workspace_id=workspace, kind="tts", status="succeeded", result=result,
                  payload={"voice": choice, "project_id": project, "text": "你好"})
        db.add(job)
        db.commit()
        url = f"/api/jobs/{job.id}"

    stored = client.get(url).json()
    assert stored["payload"]["voice"] == choice
    response = client.post("/api/tts/synthesize", json={"workspace_id": workspace, **stored["payload"]})
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "重新选择" in detail and "fish-speech" in detail and "Qwen3-TTS Base" in detail
    reread = client.get(url).json()
    assert reread["payload"]["voice"] == choice and reread["result"] == result
    assert client.get(f"/api/assets/{asset['id']}/file").content == audio


def test_retired_clone_default_from_environment_resolves_to_f5(monkeypatch) -> None:
    from app.core.config import Settings

    monkeypatch.setenv("MOSAEL_TTS_ENGINE", "fish-speech")
    assert Settings(_env_file=None).tts_engine == "f5-tts"


def test_tts_config_get_and_update() -> None:
    from app.ai.runtime import config as tts_config
    from app.core.db import SessionLocal
    from app.domain.voices import tts_settings

    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})
    got = client.get("/api/settings/tts").json()
    assert got["engine"] == "f5-tts"
    assert client.get("/api/settings/install-source").json()["model_source"] == "hf-mirror"
    assert "worker_ready" in got

    # 旧版本已保存过 Fish 目录。读取时只替换默认选择，保存新引擎也不应清空这两个字段。
    with SessionLocal() as db:
        row = tts_settings.saved_row(db)
        row.engine = "fish-speech"
        row.fish_repo_dir = "/tmp/fish-speech"
        row.fish_model_dir = "/tmp/s2-pro"
        db.commit()
    tts_config.refresh()
    assert client.get("/api/settings/tts").json()["engine"] == "f5-tts"
    assert client.put("/api/settings/tts", json={"engine": "fish-speech"}).status_code == 422
    with SessionLocal() as db:
        assert tts_settings.saved_row(db).engine == "fish-speech", "读取默认引擎不能改写旧配置"

    saved = client.put("/api/settings/tts", json={"engine": "qwen-clone", "python_path": "/tmp/py"}).json()
    assert saved["engine"] == "qwen-clone"
    assert saved["python_path"] == "/tmp/py"
    assert "fish_repo_dir" not in saved and "fish_model_dir" not in saved
    with SessionLocal() as db:
        row = tts_settings.saved_row(db)
        assert row.fish_repo_dir == "/tmp/fish-speech" and row.fish_model_dir == "/tmp/s2-pro"
    assert tts_config.get().engine == "qwen-clone"  # cache refreshed
    assert not hasattr(tts_config.get(), "fish_repo_dir")
    assert not hasattr(tts_config.get(), "fish_model_dir")
    # invalid engine rejected
    assert client.put("/api/settings/tts", json={"engine": "nope", "source": "hf"}).status_code == 422


def test_存进去了却读不回来的话_保存接口要报错而不是回一个旧值() -> None:
    """「存了、没生效、还回 200」是这个接口最坏的形状 —— 用户看到的是它自己变了回去。

    这里把读取路径**真的**弄坏:把配置来源退回环境变量那份(这正是它装在 lifespan 里、
    而入口不跑 lifespan 时的样子,见 test_ai_is_infrastructure)。写入路径完全正常,
    库里那一行是对的 —— 于是这条断言问的就是那一句:接口肯不肯承认它没生效。
    """
    from app.ai.runtime import config as tts_config
    from app.core.db import SessionLocal
    from app.db.models import TtsConfig

    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})

    wired = tts_config._source
    tts_config.use_source(tts_config._from_env)  # 装配没接上的样子
    try:
        res = client.put("/api/settings/tts", json={"engine": "qwen-clone", "source": "modelscope"})
    finally:
        tts_config.use_source(wired)

    assert res.status_code == 500, res.text
    detail = res.json()["detail"]
    # 报的是**哪个字段、想存什么、读回什么** —— 一句笼统的「保存失败」定位不到读取那一侧。
    assert "engine" in detail and "qwen-clone" in detail and "f5-tts" in detail, detail

    # 而库里那一行是写进去了的:坏的是读取侧,回滚只会把一次正确的写入也扔掉。
    with SessionLocal() as db:
        assert db.get(TtsConfig, "default").engine == "qwen-clone"
    # 接上之后同一份配置就该生效 —— 不需要用户再存一次。
    assert client.get("/api/settings/tts").json()["engine"] == "qwen-clone"


def test_engine_list_marks_which_engines_need_a_typed_voice_id() -> None:
    """The panel renders a dropdown or a text field off these two flags, so they are contract."""
    client = fresh_client()
    engines = {item["id"]: item for item in client.get("/api/tts/engines").json()}

    assert engines["builtin:clone"]["needs_key"] is False
    # openai-tts 与 openai-compatible-tts 已并成一个 "openai":前者拆分是"能力要分开"的
    # 产物(能力现在挂模型行),后者存在的唯一理由是"要填自定义 endpoint",而档案本来就有
    # base_url 字段。旧 id 仍能被解析(REMOTE_SPEECH_ADAPTERS 里留作只读别名),但不再出现在列表里。
    assert engines["builtin:openai"]["needs_voice_id"] is False and engines["builtin:openai"]["voices"]
    assert "openai-tts" not in engines and "openai-compatible-tts" not in engines
    # 火山's catalogue is account-specific, but /api/tts/voices always answers with a list —
    # live when AK/SK are configured, built-in otherwise — so the panel offers a dropdown
    # rather than asking the user to type an opaque id.
    assert engines["builtin:volcano"]["needs_voice_id"] is False and engines["builtin:volcano"]["voices"]


def test_自建兼容端点的_base_url_能走到引擎() -> None:
    """A user pointing an OpenAI-compatible TTS profile at a proxy must not have the request
    sent to api.openai.com with a key that is not valid there — a 401 whose cause is invisible."""

    import app.ai.providers as providers
    from app.core.db import SessionLocal

    client = fresh_client()
    workspace_id = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    with SessionLocal() as db:
        add_provider(
            db,
            name="proxy",
            vendor="openai",
            api_key="k",
            base_url="https://proxy.test/v1",
            model="custom-realtime",
        )
        db.commit()

    seen: dict = {}

    def spy(engine, api_key, voice="", model="", base_url=""):
        seen.update(engine=engine, api_key=api_key, model=model, base_url=base_url)
        raise RuntimeError("no network in tests — the constructor arguments are what this asserts")

    saved = providers.build_speech_adapter
    providers.build_speech_adapter = spy
    try:
        res = client.post(
            "/api/tts/synthesize",
            json={
                "workspace_id": workspace_id,
                "text": "hello",
                "voice": {"engine": "builtin:openai", "voice": "alloy"},
            },
        )
        assert res.status_code == 200, res.text
        # Synthesis runs on a job thread; wait for it rather than racing it.
        deadline = time.time() + 30
        while not seen and time.time() < deadline:
            time.sleep(0.02)
    finally:
        providers.build_speech_adapter = saved

    assert seen.get("base_url") == "https://proxy.test/v1", seen
    assert seen.get("api_key") == "k"
    assert seen.get("model") == "custom-realtime"


def test_the_voice_resource_survives_the_hand_off_to_the_job_thread() -> None:
    """火山 needs the voice's family in a synthesis header. Only the account voice list knows it; it travels inside the
    voice choice (`VoiceRef.extra`, ADR 0087) from the request through the job thread to the adapter's request.
    Dropping it anywhere is silent until synthesis fails with an opaque 55000000 — so pin the whole path."""

    import app.ai.providers as providers
    from app.core.db import SessionLocal

    client = fresh_client()
    workspace_id = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    with SessionLocal() as db:
        add_provider(db, name="v", vendor="volcano", api_key="k")
        db.commit()

    seen: dict = {}

    class _Spy:
        free_of_charge = False
        speed_control = "native"
        #: 真实 Adapter 都声明了;这里按「不额外改写」的 Edge 那侧给,测试只关心 voice/extra 的传递。
        ellipsis = "pause"

        def synthesize(self, request, _out):
            seen.update(voice=request.voice, extra=dict(request.extra))
            raise RuntimeError("no network in tests")

    saved = providers.build_speech_adapter
    providers.build_speech_adapter = lambda *args, **kwargs: _Spy()
    try:
        res = client.post(
            "/api/tts/synthesize",
            json={
                "workspace_id": workspace_id,
                "text": "你好",
                "voice": {"engine": "builtin:volcano", "voice": "zh_male_custom_bigtts",
                          "extra": {"resource_id": "seed-icl-2.0"}},
            },
        )
        assert res.status_code == 200, res.text
        deadline = time.time() + 30
        while not seen and time.time() < deadline:
            time.sleep(0.02)
    finally:
        providers.build_speech_adapter = saved

    assert seen == {"voice": "zh_male_custom_bigtts", "extra": {"resource_id": "seed-icl-2.0"}}, seen
