from __future__ import annotations

import subprocess
import time
from pathlib import Path

from fastapi.testclient import TestClient

from tests.film_timeline import draws_film
from tests.util import fresh_client, create_asset




def setup_project(client: TestClient) -> tuple[dict, dict, dict]:
    ws = client.post("/api/workspaces", json={"name": "W"}).json()
    project = client.post("/api/projects", json={"workspace_id": ws["id"], "name": "P"}).json()
    sequence = client.post(
        "/api/sequences",
        json={"workspace_id": ws["id"], "project_id": project["id"], "name": "Main", "width": 320, "height": 180},
    ).json()
    return ws, project, sequence


def test_add_and_remove_track_with_undo() -> None:
    client = fresh_client()
    _, _, sequence = setup_project(client)

    added = client.post(f"/api/sequences/{sequence['id']}/tracks", json={"kind": "video"}).json()
    names = [track["name"] for track in added["tracks"]]
    assert "V2" in names

    v2 = next(track for track in added["tracks"] if track["name"] == "V2")
    undone = client.post(f"/api/sequences/{sequence['id']}/undo").json()
    assert "V2" not in [track["name"] for track in undone["tracks"]]

    redone = client.post(f"/api/sequences/{sequence['id']}/redo").json()
    assert "V2" in [track["name"] for track in redone["tracks"]]

    removed = client.delete(f"/api/sequences/{sequence['id']}/tracks/{v2['id']}").json()
    assert "V2" not in [track["name"] for track in removed["tracks"]]


def test_set_clip_effects_undoable() -> None:
    client = fresh_client()
    ws, project, sequence = setup_project(client)
    asset = create_asset(client, {"workspace_id": ws["id"], "project_id": project["id"], "kind": "video", "name": "S",
              "file_key": "media/s.mp4", "media_info": {"duration": 5}})
    track = next(t for t in sequence["tracks"] if t["kind"] == "video")
    state = client.post(
        f"/api/sequences/{sequence['id']}/clips",
        json={"track_id": track["id"], "asset_id": asset["id"], "timeline_start": 0, "src_in": 0, "src_out": 5},
    ).json()
    clip = next(t for t in state["tracks"] if t["kind"] == "video")["clips"][0]

    updated = client.patch(
        f"/api/sequences/{sequence['id']}/clips/{clip['id']}/effects",
        json={"effects": {"video_fade_in": 0.5, "ambience": True}},
    ).json()
    updated_clip = next(t for t in updated["tracks"] if t["kind"] == "video")["clips"][0]
    assert updated_clip["effects"]["video_fade_in"] == 0.5
    assert updated_clip["effects"]["ambience"] is True

    undone = client.post(f"/api/sequences/{sequence['id']}/undo").json()
    undone_clip = next(t for t in undone["tracks"] if t["kind"] == "video")["clips"][0]
    assert undone_clip["effects"] == {}


@draws_film
def test_export_with_pip_overlay_and_music(tmp_path: Path) -> None:
    client = fresh_client()
    ws, project, sequence = setup_project(client)

    def import_media(name: str, args: list[str]) -> dict:
        path = tmp_path / name
        subprocess.run(["ffmpeg", "-y", "-v", "error", *args, str(path)], check=True, timeout=60)
        return client.post(
            "/api/assets/import",
            data={"workspace_id": ws["id"], "project_id": project["id"]},
            files={"file": (name, path.read_bytes())},
        ).json()

    base = import_media("base.mp4", ["-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=3",
                                     "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                                     "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"])
    pip = import_media("pip.mp4", ["-f", "lavfi", "-i", "smptebars=size=320x180:rate=30:duration=2",
                                   "-c:v", "libx264", "-pix_fmt", "yuv420p"])
    music = import_media("music.wav", ["-f", "lavfi", "-i", "sine=frequency=880:duration=3"])

    tracks = {track["name"]: track for track in sequence["tracks"]}
    with_v2 = client.post(f"/api/sequences/{sequence['id']}/tracks", json={"kind": "video"}).json()
    v2 = next(track for track in with_v2["tracks"] if track["name"] == "V2")

    client.post(f"/api/sequences/{sequence['id']}/clips",
                json={"track_id": tracks["V1"]["id"], "asset_id": base["id"], "timeline_start": 0, "src_in": 0, "src_out": 3})
    client.post(f"/api/sequences/{sequence['id']}/clips",
                json={"track_id": v2["id"], "asset_id": pip["id"], "timeline_start": 0.5, "src_in": 0, "src_out": 2})
    client.post(f"/api/sequences/{sequence['id']}/clips",
                json={"track_id": tracks["A1"]["id"], "asset_id": music["id"], "timeline_start": 0, "src_in": 0, "src_out": 3})

    job = client.post(f"/api/sequences/{sequence['id']}/export").json()
    deadline = time.time() + 120
    while time.time() < deadline:
        job = client.get(f"/api/jobs/{job['id']}").json()
        if job["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.5)
    assert job["status"] == "succeeded", job.get("error")

    exported = next(a for a in client.get(f"/api/assets?workspace_id={ws['id']}").json()["items"] if a["source"] == "exported")
    assert abs(exported["media_info"]["duration"] - 3.0) < 0.2
