"""Phase 3 local feedback tools: probe_media / preview_frames."""

from __future__ import annotations

import base64
import io
import shutil
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image, ImageDraw

from app.core.config import settings
from tests.util import fresh_client, insert_asset

HAS_FFMPEG = shutil.which("ffmpeg") is not None
pytestmark = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")


def _make_video(path: Path) -> None:
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=10:duration=2",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(path),
        ],
        check=True, timeout=60,
    )


def _asset(client, workspace_id: str, source: Path, *, kind: str = "video", name: str = "样片") -> str:
    return insert_asset(
        workspace_id,
        kind=kind,
        name=name,
        file_key=source.relative_to(settings.data_dir).as_posix(),
        media_info={"duration": 2.0},
    )


def test_probe_media_reports_streams_and_optional_loudness(tmp_path: Path) -> None:
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    media = settings.media_dir / "test-feedback" / uuid4().hex[:8]
    media.mkdir(parents=True, exist_ok=True)
    video = media / "clip.mp4"
    _make_video(video)
    asset_id = _asset(client, workspace, video)

    response = client.post(
        "/api/agent/tools/probe_media",
        json={"arguments": {"asset_id": asset_id, "loudness": True}},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "error" not in payload, payload
    result = payload["result"]
    assert result["asset_id"] == asset_id
    assert result["duration_seconds"] == pytest.approx(2.0, abs=0.3)
    assert result["video_streams"][0]["width"] == 320
    assert result["video_streams"][0]["height"] == 180
    assert result["video_streams"][0]["fps"] == pytest.approx(10.0, abs=0.1)
    assert result["audio_streams"][0]["codec"] == "aac"
    assert result["audio_streams"][0]["channels"] >= 1
    assert result["loudness"]["integrated_lufs"] is not None


def test_preview_frames_returns_a_contact_sheet_for_video(tmp_path: Path) -> None:
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    media = settings.media_dir / "test-feedback" / uuid4().hex[:8]
    media.mkdir(parents=True, exist_ok=True)
    video = media / "clip.mp4"
    _make_video(video)
    asset_id = _asset(client, workspace, video)

    response = client.post(
        "/api/agent/tools/preview_frames",
        json={"arguments": {"asset_id": asset_id, "times": [0.2, 1.0, 1.8], "width": 320}},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "error" not in payload, payload
    result = payload["result"]
    assert result["kind"] == "video"
    assert result["count"] == 3
    assert result["times"] == [0.2, 1.0, 1.8]
    assert len(payload["images"]) == 1
    sheet = base64.b64decode(payload["images"][0]["data"])
    assert sheet[:2] == b"\xff\xd8"
    with Image.open(io.BytesIO(sheet)) as image:
        assert image.width == 960  # 3 columns × 320px
        assert image.height > 0


def test_preview_frames_returns_an_image_as_is(tmp_path: Path) -> None:
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    media = settings.media_dir / "test-feedback" / uuid4().hex[:8]
    media.mkdir(parents=True, exist_ok=True)
    picture = media / "pic.png"
    Image.new("RGB", (64, 48), (200, 10, 10)).save(picture)
    asset_id = _asset(client, workspace, picture, kind="image", name="图片")

    response = client.post(
        "/api/agent/tools/preview_frames",
        json={"arguments": {"asset_id": asset_id}},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "error" not in payload, payload
    assert payload["result"]["kind"] == "image"
    assert payload["result"]["count"] == 1
    assert len(payload["images"]) == 1


def test_preview_frames_explains_audio_is_not_visual(tmp_path: Path) -> None:
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    media = settings.media_dir / "test-feedback" / uuid4().hex[:8]
    media.mkdir(parents=True, exist_ok=True)
    audio = media / "voice.m4a"
    audio.write_bytes(b"not really audio")
    asset_id = _asset(client, workspace, audio, kind="audio", name="旁白")

    response = client.post(
        "/api/agent/tools/preview_frames",
        json={"arguments": {"asset_id": asset_id}},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "listen_to_audio" in payload["error"]


def test_preview_frames_renders_a_timeline(tmp_path: Path) -> None:
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    project = client.post("/api/projects", json={"workspace_id": workspace, "name": "P"}).json()
    media = settings.media_dir / "test-feedback" / uuid4().hex[:8]
    media.mkdir(parents=True, exist_ok=True)
    video = media / "clip.mp4"
    _make_video(video)
    asset_id = _asset(client, workspace, video)
    sequence = client.post(
        "/api/sequences",
        json={"workspace_id": workspace, "project_id": project["id"], "name": "主时间线"},
    ).json()
    track = next(track for track in sequence["tracks"] if track["kind"] == "video")
    edited = client.post(
        f"/api/sequences/{sequence['id']}/clips",
        json={"track_id": track["id"], "asset_id": asset_id, "timeline_start": 0, "src_in": 0, "src_out": 2},
    )
    assert edited.status_code == 200, edited.text

    response = client.post(
        "/api/agent/tools/preview_frames",
        json={"arguments": {"sequence_id": sequence["id"], "count": 2, "width": 240}},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "error" not in payload, payload
    result = payload["result"]
    assert result["kind"] == "sequence"
    assert result["sequence_id"] == sequence["id"]
    assert result["count"] == 2
    assert len(result["layout"]) == 2 and result["layout_elsewhere"] == [] and result["beats"] == []
    assert len(payload["images"]) == 1
    assert base64.b64decode(payload["images"][0]["data"])[:2] == b"\xff\xd8"


def test_render_proxy_confirmation_starts_a_compact_480p_export(monkeypatch) -> None:
    from app.domain import render

    captured: dict = {}

    def fake_start_export(db, sequence_id, export_params=None, *, created_by=None):
        captured.update(sequence_id=sequence_id, export_params=export_params, created_by=created_by)
        return type("Job", (), {"id": "preview-job"})()

    monkeypatch.setattr(render, "start_export", fake_start_export)
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    project = client.post("/api/projects", json={"workspace_id": workspace, "name": "P"}).json()
    sequence = client.post(
        "/api/sequences",
        json={"workspace_id": workspace, "project_id": project["id"], "name": "主时间线"},
    ).json()

    card = client.post(
        "/api/confirmations",
        json={"workspace_id": workspace, "tool": "render_proxy", "payload": {"sequence_id": sequence["id"]}},
    )
    assert card.status_code == 200, card.text
    data = card.json()
    assert data["status"] == "pending" and data["permission"] == "render-cost"
    approved = client.post(f"/api/confirmations/{data['id']}/approve").json()
    assert approved["status"] == "executed", approved.get("error")
    assert approved["result"] == {"job_id": "preview-job"}
    assert captured["sequence_id"] == sequence["id"]
    assert captured["export_params"] == {"resolution": "480p", "quality": "compact"}
    assert captured["created_by"] == client.get("/api/auth/me").json()["id"]


def test_preview_frames_grid_overlays_coordinates(tmp_path: Path) -> None:
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    media = settings.media_dir / "test-feedback" / uuid4().hex[:8]
    media.mkdir(parents=True, exist_ok=True)
    video = media / "clip.mp4"
    _make_video(video)
    asset_id = _asset(client, workspace, video)

    plain = client.post(
        "/api/agent/tools/preview_frames",
        json={"arguments": {"asset_id": asset_id, "times": [0.5], "width": 320}},
    )
    grid = client.post(
        "/api/agent/tools/preview_frames",
        json={"arguments": {"asset_id": asset_id, "times": [0.5], "width": 320, "grid": True}},
    )
    assert plain.status_code == 200 and grid.status_code == 200
    plain_image = base64.b64decode(plain.json()["images"][0]["data"])
    grid_image = base64.b64decode(grid.json()["images"][0]["data"])
    assert grid_image[:2] == b"\xff\xd8"
    assert grid_image != plain_image


def test_locate_subjects_tool_returns_focus_for_a_visual_asset(tmp_path: Path) -> None:
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    media = settings.media_dir / "test-feedback" / uuid4().hex[:8]
    media.mkdir(parents=True, exist_ok=True)
    source = media / "subject.png"
    image = Image.new("RGB", (320, 180), (8, 8, 12))
    ImageDraw.Draw(image).rectangle((200, 40, 285, 140), fill=(255, 225, 40))
    image.save(source)
    asset_id = insert_asset(
        workspace, kind="image", name="主体图",
        file_key=source.relative_to(settings.data_dir).as_posix(),
    )
    response = client.post(
        "/api/agent/tools/locate_subjects",
        json={"arguments": {"asset_id": asset_id, "method": "saliency"}},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "error" not in payload, payload
    assert payload["result"]["focus"]["x"] > 0.2
    assert payload["result"]["asset_id"] == asset_id


def test_list_fonts_reports_workspace_fonts_and_default() -> None:
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    response = client.post(
        "/api/agent/tools/list_fonts",
        json={"arguments": {"workspace_id": workspace}},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "error" not in payload, payload
    assert payload["result"]["fonts"] == []
    assert "default" in payload["result"]


def test_review_export_returns_checks_findings_and_grid_sheet(tmp_path: Path) -> None:
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    media = settings.media_dir / "test-feedback" / uuid4().hex[:8]
    media.mkdir(parents=True, exist_ok=True)
    video = media / "clip.mp4"
    _make_video(video)
    asset_id = _asset(client, workspace, video)

    response = client.post(
        "/api/agent/tools/review_export",
        json={"arguments": {"asset_id": asset_id, "count": 3, "width": 320}},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "error" not in payload, payload
    result = payload["result"]
    assert result["technical"]["decode_ok"] is True
    assert result["visual"]["mean_luma"] > 0
    assert isinstance(result["findings"], list)
    assert isinstance(result["summary"], str)
    assert len(payload["images"]) == 1
    assert base64.b64decode(payload["images"][0]["data"])[:2] == b"\xff\xd8"
    assert result["times"] == [pytest.approx(1 / 3, abs=0.01), pytest.approx(1.0, abs=0.01), pytest.approx(5 / 3, abs=0.01)]
