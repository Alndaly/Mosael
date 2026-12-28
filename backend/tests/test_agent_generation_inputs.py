"""从工具调用边界检查智能体看到的范围、确认时的选择和最终生成请求。"""

from tests.util import fresh_client


def test_agent_receives_actual_duration_and_count_ranges() -> None:
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"}).raise_for_status()
    profile = client.post("/api/settings/providers", json={
        "name": "fal", "vendor": "fal", "config": {"api_key": "sk-test"},
    })
    assert profile.status_code < 300, profile.text
    for model in (
        "fal-ai/kling-video/v3/standard/text-to-video", "fal-ai/flux-2/klein/9b",
        "fal-ai/elevenlabs/sound-effects/v2",
    ):
        client.post(f"/api/settings/providers/{profile.json()['id']}/models", json={"model_id": model}).raise_for_status()
    response = client.post("/api/agent/tools/list_generation_models", json={"arguments": {}})
    assert response.status_code == 200, response.text
    rows = {row["model"]: row["parameters"] for row in response.json()["result"]}
    assert rows["fal-ai/kling-video/v3/standard/text-to-video"]["duration_seconds"] == {
        "min": 3, "max": 15, "default": 5,
    }
    assert rows["fal-ai/flux-2/klein/9b"]["num_images"] == {"min": 1, "max": 4}
    assert rows["fal-ai/elevenlabs/sound-effects/v2"]["duration_seconds"] == {"min": 1, "max": 22}


def test_agent_can_plan_video_from_source_audio() -> None:
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"}).raise_for_status()
    profile = client.post("/api/settings/providers", json={
        "name": "DashScope", "vendor": "alibaba", "config": {"api_key": "sk-test"},
    }).json()
    client.post(f"/api/settings/providers/{profile['id']}/models", json={"model_id": "wan2.2-s2v"}).raise_for_status()
    response = client.post("/api/agent/tools/list_generation_models", json={"arguments": {"kind": "video"}})
    assert response.status_code == 200, response.text
    video = next(row for row in response.json()["result"] if row["model"] == "wan2.2-s2v")
    assert video["duration_follows"] == "driving_audio"
    assert video["source_duration_seconds"] == {"driving_audio": [1, 20]}


def _audio_workspace():
    from app.core.db import SessionLocal
    from tests.util import add_provider

    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    with SessionLocal() as db:
        add_provider(db, name="First", vendor="elevenlabs", api_key="fake-a", model="eleven_v4", capability_ids=["tts"])
        second = add_provider(db, name="Second", vendor="elevenlabs", api_key="fake-b",
                              model="eleven_v3", capability_ids=["tts"]).id
        db.commit()
    return client, workspace, second


def _invoke(client, name, **arguments):
    response = client.post(f"/api/agent/tools/{name}", json={"arguments": arguments})
    assert response.status_code == 200, response.text
    return response.json()


def _approve_and_read(client, workspace, card_id):
    approved = client.post(f"/api/confirmations/{card_id}/approve").json()
    assert approved["status"] == "executed", approved.get("error")
    jobs = client.get("/api/generation/jobs", params={"workspace_id": workspace}).json()
    return next(row for row in jobs if row["id"] == approved["result"]["generation_id"])


def test_spoken_audio_preserves_selected_target_and_speed_on_approval(monkeypatch):
    monkeypatch.setattr("app.domain.voices.voices.dispatch_job", lambda *args: None)
    client, workspace, second = _audio_workspace()
    result = _invoke(
        client, "generate_audio", workspace_id=workspace, text="朗读", engine="builtin:elevenlabs",
        voice="OZ0L6eISlOejga3XjDFt", connection=second, model="eleven_v3", speed=1.25,
    )
    card = client.get(f"/api/confirmations/{result['result']['confirmation_id']}").json()
    assert card["payload"]["connection"] == second
    assert card["payload"]["speed"] == 1.25
    assert "fake-b" not in str(card)
    row = _approve_and_read(client, workspace, card["id"])
    assert row["provider_profile_id"] == second
    assert row["request"]["voice"]["model"] == "eleven_v3"
    assert row["request"]["speed"] == 1.25


def test_invalid_audio_target_or_speed_does_not_open_a_card():
    client, workspace, second = _audio_workspace()
    arguments = dict(workspace_id=workspace, text="朗读", engine="builtin:elevenlabs",
                     voice="OZ0L6eISlOejga3XjDFt", connection=second)
    for change in ({"speed": 0}, {"speed": 3.1}, {"model": "eleven_v4"}, {"connection": "missing"}):
        assert "error" in _invoke(client, "generate_audio", **{**arguments, **change})


def test_character_voice_keeps_a_selected_model_and_connection():
    client, workspace, second = _audio_workspace()
    hero = client.post("/api/entities", json={"workspace_id": workspace, "name": "阿云", "kind": "character"}).json()
    result = _invoke(client, "set_entity_voice", entity_id=hero["id"], engine="builtin:elevenlabs",
                     voice="OZ0L6eISlOejga3XjDFt", model="eleven_v3", connection=second)
    bound = result["result"]["attributes"]["voice"]
    assert (bound["model"], bound["connection"]) == ("eleven_v3", second)


def test_disabling_confirmed_connection_never_charges_other_account(monkeypatch):
    dispatched = []
    monkeypatch.setattr("app.domain.voices.voices.dispatch_job", lambda *args: dispatched.append(args))
    client, workspace, second = _audio_workspace()
    result = _invoke(
        client, "generate_audio", workspace_id=workspace, text="朗读", engine="builtin:elevenlabs",
        voice="OZ0L6eISlOejga3XjDFt", connection=second, speed=1.25,
    )
    card_id = result["result"]["confirmation_id"]
    card = client.get(f"/api/confirmations/{card_id}").json()
    assert all(item in card["summary"] for item in ("Second", "eleven_v3", "1.25"))
    client.patch(f"/api/settings/providers/{second}", json={"enabled": False}).raise_for_status()
    assert client.post(f"/api/confirmations/{card_id}/approve").json()["status"] == "failed"
    assert not dispatched


def test_read_podcast_preserves_ordered_turns_and_account(monkeypatch):
    monkeypatch.setattr("app.domain.voices.voices.dispatch_job", lambda *args: None)
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    profile = client.post("/api/settings/providers", json={
        "name": "播客 B", "vendor": "volcano-podcast", "config": {"api_key": "fake-token", "appid": "fake-app"},
    }).json()
    listing = _invoke(client, "list_provider_models", capability="podcast")["result"]
    assert listing["connections"] == [{"profile_id": profile["id"], "name": "播客 B"}]
    speakers = [row["id"] for row in listing["speakers"][:2]]
    turns = [{"speaker": 1, "text": "我先说。"}, {"speaker": 1, "text": "我继续。"}, {"speaker": 0, "text": "好。"}]
    given = dict(workspace_id=workspace, mode="read", speakers=speakers, turns=turns, speed=1.15,
                 provider_profile_id=profile["id"])
    result = _invoke(client, "generate_podcast", **given)
    card = client.get(f"/api/confirmations/{result['result']['confirmation_id']}").json()
    assert all(line["text"] in card["summary"] for line in turns)
    row = _approve_and_read(client, workspace, card["id"])
    assert row["provider_profile_id"] == profile["id"]
    assert row["request"]["turns"] == turns
    assert row["request"]["speed"] == 1.15
    for change in ({"text": "不能同时传"}, {"speed": 5}, {"speakers": speakers[:1]}, {"mode": "summarize"},
                   {"provider_profile_id": "missing"}, {"turns": [{"speaker": True, "text": "错"}]}):
        assert "error" in _invoke(client, "generate_podcast", **{**given, **change})
