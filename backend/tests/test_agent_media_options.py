"""创作工具通过真实的会话入口、确认和任务边界传递用户选项。"""

from __future__ import annotations

from tests.test_confirmations import setup_sequence
from tests.test_transcription_plugins import _setup
from tests.util import fresh_client


def _call(client, tool, **arguments):
    response = client.post(f"/api/agent/tools/{tool}", json={"arguments": arguments})
    assert response.status_code == 200, response.text
    assert "result" in response.json(), response.json()
    return response.json()["result"]


def test_agent_opts_in_to_transcription_plugin_for_one_asset(tmp_path, monkeypatch):
    from app.domain.voices import transcription

    monkeypatch.setattr(transcription, "dispatch_job", lambda db, job, work: None)
    client, workspace, _, plugin, wav = _setup(tmp_path)
    media = client.post("/api/assets/import", data={"workspace_id": workspace},
                        files={"file": ("talk.wav", wav.read_bytes(), "audio/wav")}).json()
    job = _call(client, "transcribe_asset", asset_id=media["id"], engine=plugin, language="en")
    payload = client.get(f"/api/jobs/{job['id']}").json()["payload"]
    assert (payload["provider"], payload["language"]) == (plugin, "en")


def test_agent_exports_with_the_approved_container_and_output_settings(monkeypatch):
    from app.domain import render

    monkeypatch.setattr(render, "dispatch_job", lambda db, job, work: None)
    client = fresh_client()
    ws, _, asset, seq = setup_sequence(client)
    track = next(t for t in seq["tracks"] if t["kind"] == "video")
    args = {"workspace_id": ws["id"], "sequence_id": seq["id"]}
    edit = _call(client, "edit_timeline", **args, operations=[
        {"kind": "insert_clip", "track_id": track["id"], "asset_id": asset["id"],
         "timeline_start": 0, "src_in": 0, "src_out": 5},
    ])
    assert client.post(f"/api/confirmations/{edit['confirmation_id']}/approve").json()["status"] == "executed"
    options = dict(resolution="720p", fps=24, quality="high", format="mov", ai_label=True, loudness_normalize=True)
    card = _call(client, "render_sequence", **args, **options)
    approved = client.post(f"/api/confirmations/{card['confirmation_id']}/approve").json()
    assert approved["status"] == "executed", approved
    job = client.get(f"/api/jobs/{approved['result']['job_id']}").json()
    assert job["payload"]["export_params"] == options
    refused = client.post("/api/confirmations", json={
        "workspace_id": ws["id"], "tool": "render_sequence",
        "payload": {"sequence_id": seq["id"], "fps": 240, "format": "unsupported"},
    })
    assert refused.status_code in (400, 422), refused.text


def test_agent_discovers_and_uses_the_same_provider_as_the_subtitle_editor():
    from tests.test_translation_plugins import _setup as translation_plugin

    client, workspace, _, plugin = translation_plugin()
    choices = _call(client, "list_capability_providers", capability="translation")
    settings = client.get("/api/settings/capabilities").json()
    assert choices == [item for item in settings if item["capability"] == "translation"]
    assert any(item["id"] == plugin and not item["missing"] for item in choices[0]["options"])
    batch = _call(client, "translate_lines", texts=["甲", "", "乙", "甲"], target="en",
                  workspace_id=workspace, engine=plugin)
    assert batch["translations"] == ["[en]甲", "", "[en]乙", "[en]甲"]


def test_agent_dubbing_uses_the_selected_account_model_and_speed(monkeypatch):
    from app.domain.voices import subtitle_dub
    from tests.test_dub_one_track_same_defaults import _two_tracks

    monkeypatch.setattr(subtitle_dub, "dispatch_job", lambda db, job, work: None)
    client = fresh_client()
    sequence, cues = _two_tracks(client)
    workspace = client.get(f"/api/sequences/{sequence}").json()["workspace_id"]
    from app.core.db import SessionLocal
    from tests.util import add_provider

    with SessionLocal() as db:
        accounts = [add_provider(db, name=name, vendor="openai", api_key="sk-test", model="tts-1",
                                 capability_ids=["tts"]).id for name in ("First", "Second")]
        db.commit()
    card = _call(client, "dub_subtitles", workspace_id=workspace, sequence_id=sequence,
                 track_id=next(iter(cues)), engine="builtin:openai", engine_voice="alloy",
                 connection=accounts[1], model="tts-1", speed=1.3, match_duration=False)
    approved = client.post(f"/api/confirmations/{card['confirmation_id']}/approve").json()
    assert approved["status"] == "executed", approved
    payload = client.get(f"/api/jobs/{approved['result']['job_id']}").json()["payload"]
    assert payload["speed"] == 1.3
    assert payload["voice"]["connection"] == accounts[1]
    assert payload["voice"]["model"] == "tts-1"
