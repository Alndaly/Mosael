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
