from __future__ import annotations

from tests.util import fresh_client, create_asset


def test_set_clip_speed_api_with_undo() -> None:
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()
    project = client.post("/api/projects", json={"workspace_id": ws["id"], "name": "P"}).json()
    asset = create_asset(client, {"workspace_id": ws["id"], "project_id": project["id"], "kind": "video", "name": "S",
              "file_key": "media/s.mp4", "media_info": {"duration": 10}})
    sequence = client.post(
        "/api/sequences", json={"workspace_id": ws["id"], "project_id": project["id"], "name": "Main"}
    ).json()
    track = next(t for t in sequence["tracks"] if t["kind"] == "video")
    state = client.post(
        f"/api/sequences/{sequence['id']}/clips",
        json={"track_id": track["id"], "asset_id": asset["id"], "timeline_start": 0, "src_in": 0, "src_out": 8},
    ).json()
    clip = next(t for t in state["tracks"] if t["kind"] == "video")["clips"][0]

    state = client.patch(f"/api/sequences/{sequence['id']}/clips/{clip['id']}/speed", json={"speed": 2.0}).json()
    updated = next(t for t in state["tracks"] if t["kind"] == "video")["clips"][0]
    assert updated["speed"] == 2.0

    assert client.patch(
        f"/api/sequences/{sequence['id']}/clips/{clip['id']}/speed", json={"speed": 9.0}
    ).status_code == 422

    undone = client.post(f"/api/sequences/{sequence['id']}/undo").json()
    assert next(t for t in undone["tracks"] if t["kind"] == "video")["clips"][0]["speed"] == 1.0
