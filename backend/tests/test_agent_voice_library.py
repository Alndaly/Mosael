"""音色参考只在用户确认后创建，跨工作区、代替用户授权和无效上传目标应提前拒绝。"""

from __future__ import annotations

import subprocess

from app.core.config import settings
from app.domain.agent.confirmable.registry import tool_spec
from tests.util import fresh_client, make_voice


def _run(client, tool, **args):
    response = client.post(f"/api/agent/tools/{tool}", json={"arguments": args})
    assert response.status_code == 200, response.text
    return response.json()


def _approve(client, card):
    row = client.post(f"/api/confirmations/{card['result']['confirmation_id']}/approve").json()
    assert row["status"] == "executed", row.get("error")
    return row["result"]


def test_voice_from_audio_needs_a_fresh_declaration_and_can_be_managed(tmp_path):
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "创作"}).json()["id"]
    wav = tmp_path / "sample.wav"
    subprocess.run([settings.ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=frequency=300:duration=7", str(wav)],
                   check=True, capture_output=True)
    media = client.post("/api/assets/import", data={"workspace_id": workspace},
                        files={"file": ("sample.wav", wav.read_bytes(), "audio/wav")}).json()
    args = dict(asset_id=media["id"], name="样音", workspace_id=workspace)
    assert client.post("/api/agent/tools/create_voice", json={"arguments": args}).status_code == 422
    card = _run(client, "create_voice", **args, consent_kind="fictional", reference_text="测试")
    assert _run(client, "list_voices", workspace_id=workspace)["result"] == []
    saved = _approve(client, card)
    voice_args = dict(workspace_id=workspace, voice_id=saved["voice_id"])
    _approve(client, _run(client, "manage_voice", **voice_args, action="update", name="新音色"))
    listed = _run(client, "list_voices", workspace_id=workspace)["result"]
    assert listed[0]["name"] == "新音色"
    assert listed[0]["consent_kind"] == "fictional"
    assert "reference_path" not in listed[0]
    _approve(client, _run(client, "delete_voice", **voice_args))
    assert _run(client, "list_voices", workspace_id=workspace)["result"] == []


def test_voice_actions_require_manual_approval_and_reject_unrelated_scopes():
    client = fresh_client()
    ws, other = (client.post("/api/workspaces", json={"name": name}).json()["id"] for name in ("A", "B"))
    voice = make_voice(ws)
    for tool in ("create_voice", "manage_voice", "delete_voice", "enroll_voice"):
        assert tool_spec(tool).asks_every_time({})
    assert "error" in _run(client, "delete_voice", workspace_id=other, voice_id=voice)
    assert "error" in _run(client, "enroll_voice", workspace_id=ws, voice_id=voice, engine="builtin:edge",
                           connection="not-a-connection", model="invalid")
