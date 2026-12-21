from __future__ import annotations


import pytest
from fastapi.testclient import TestClient

from app.core.db import SessionLocal
from app.db.models import Clip
from app.domain.luts import LutError, parse_cube_size
from app.domain.render import build_plan_for_sequence
from app.media.render_plan import RenderPlanError
from tests.util import fresh_client, insert_asset


def setup_sequence(client: TestClient) -> dict:
    ws = client.post("/api/workspaces", json={"name": "W"}).json()
    project = client.post("/api/projects", json={"workspace_id": ws["id"], "name": "P"}).json()
    return client.post(
        "/api/sequences", json={"workspace_id": ws["id"], "project_id": project["id"], "name": "Main"}
    ).json()


def test_subtitle_track_and_text_clip_lifecycle() -> None:
    client = fresh_client()
    sequence = setup_sequence(client)

    state = client.post(f"/api/sequences/{sequence['id']}/tracks", json={"kind": "subtitle"}).json()
    track = next(t for t in state["tracks"] if t["kind"] == "subtitle")
    assert track["name"] == "S1"

    state = client.post(
        f"/api/sequences/{sequence['id']}/text-clips",
        json={"track_id": track["id"], "text": "大家好", "timeline_start": 1.0, "duration": 2.5},
    ).json()
    clip = next(t for t in state["tracks"] if t["kind"] == "subtitle")["clips"][0]
    assert clip["asset_id"] is None and clip["text_override"] == "大家好"

    state = client.patch(
        f"/api/sequences/{sequence['id']}/clips/{clip['id']}/text", json={"text": "改过的字幕"}
    ).json()
    updated = next(t for t in state["tracks"] if t["kind"] == "subtitle")["clips"][0]
    assert updated["text_override"] == "改过的字幕"

    undone = client.post(f"/api/sequences/{sequence['id']}/undo").json()
    assert next(t for t in undone["tracks"] if t["kind"] == "subtitle")["clips"][0]["text_override"] == "大家好"

    # undo the insert too — clip disappears; redo brings it back with its text
    undone = client.post(f"/api/sequences/{sequence['id']}/undo").json()
    assert next(t for t in undone["tracks"] if t["kind"] == "subtitle")["clips"] == []
    redone = client.post(f"/api/sequences/{sequence['id']}/redo").json()
    assert next(t for t in redone["tracks"] if t["kind"] == "subtitle")["clips"][0]["text_override"] == "大家好"


def test_generate_subtitles_dedupes_identical_cues() -> None:
    """Regression: projectTranscript emits a segment once per clip referencing its asset, so a
    reused/overlapping clip doubles every cue. generate_subtitles must drop exact (start, text)
    duplicates instead of inserting each subtitle twice."""
    client = fresh_client()
    sequence = setup_sequence(client)
    seq_id = sequence["id"]
    state = client.post(f"/api/sequences/{seq_id}/tracks", json={"kind": "subtitle"}).json()
    track = next(t for t in state["tracks"] if t["kind"] == "subtitle")

    res = client.post(
        f"/api/sequences/{seq_id}/subtitles/generate",
        json={
            "track_id": track["id"],
            "cues": [
                {"text": "第一句", "timeline_start": 1.0, "duration": 2.0},
                {"text": "第一句", "timeline_start": 1.0, "duration": 2.0},  # exact dup
                {"text": "第二句", "timeline_start": 3.0, "duration": 2.0},
            ],
        },
    )
    assert res.status_code == 200
    clips = next(t for t in res.json()["tracks"] if t["kind"] == "subtitle")["clips"]
    assert [c["text_override"] for c in clips] == ["第一句", "第二句"]  # dup dropped


def test_subtitle_style_is_undoable() -> None:
    """Regression: set_subtitle_style must be in UNDOABLE_KINDS — otherwise undo silently skips
    it and reverts an unrelated earlier edit (the clip its own op left untouched)."""
    client = fresh_client()
    sequence = setup_sequence(client)
    seq_id = sequence["id"]
    # An earlier undoable edit that must NOT be touched when we undo the style change.
    client.post(f"/api/sequences/{seq_id}/tracks", json={"kind": "subtitle"})

    client.put(f"/api/sequences/{seq_id}/subtitle-style", json={"style": {"font_size": 50}})
    assert client.get(f"/api/sequences/{seq_id}").json()["subtitle_style"]["font_size"] == 50

    undone = client.post(f"/api/sequences/{seq_id}/undo").json()
    assert (undone.get("subtitle_style") or {}).get("font_size") != 50  # the style change reverted
    assert any(t["kind"] == "subtitle" for t in undone["tracks"])  # the earlier track edit untouched


def test_text_clip_allowed_on_video_track_as_title() -> None:
    """花字:video 轨接受文本片段(每条自带样式、transform 定位),区别于字幕轨的统一底部字幕。"""
    client = fresh_client()
    sequence = setup_sequence(client)
    video = next(t for t in sequence["tracks"] if t["kind"] == "video")
    res = client.post(
        f"/api/sequences/{sequence['id']}/text-clips",
        json={"track_id": video["id"], "text": "标题", "timeline_start": 0, "duration": 1},
    )
    assert res.status_code == 200
    updated = res.json()
    clip = next(c for t in updated["tracks"] if t["id"] == video["id"] for c in t["clips"])
    assert clip["text_override"] == "标题" and clip["asset_id"] is None


def test_text_clip_rejected_on_audio_track() -> None:
    client = fresh_client()
    sequence = setup_sequence(client)
    audio = next(t for t in sequence["tracks"] if t["kind"] == "audio")
    res = client.post(
        f"/api/sequences/{sequence['id']}/text-clips",
        json={"track_id": audio["id"], "text": "x", "timeline_start": 0, "duration": 1},
    )
    assert res.status_code == 422


def test_cube_parser_validates_size() -> None:
    good = "TITLE \"x\"\nLUT_3D_SIZE 2\n" + "\n".join(["0 0 0"] * 8)
    assert parse_cube_size(good) == 2

    with pytest.raises(LutError):
        parse_cube_size("# no size here\n0 0 0")
    with pytest.raises(LutError):
        parse_cube_size("LUT_1D_SIZE 16\n0 0 0")
    with pytest.raises(LutError):
        parse_cube_size("LUT_3D_SIZE 4\n0 0 0")  # far too few data rows


@pytest.mark.parametrize("effects", [{"look": {"id": "nope"}}, {"color": {"lut": "ghost"}}])
def test_a_look_that_no_longer_exists_stops_the_export(effects: dict) -> None:
    """调色文件删掉了、滤镜不在目录里:导出前就说,不让片段悄悄以没调过的样子进成片。"""
    client = fresh_client()
    sequence = setup_sequence(client)
    video = next(t for t in sequence["tracks"] if t["kind"] == "video")
    with SessionLocal() as db:
        db.add(Clip(workspace_id=sequence["workspace_id"], sequence_id=sequence["id"], track_id=video["id"], timeline_start=0, src_in=0, src_out=1,
                    asset_id=insert_asset(sequence["workspace_id"], kind="video", name="v", file_key="v.mp4"), effects=effects))
        db.commit()
        with pytest.raises(RenderPlanError):
            build_plan_for_sequence(db, sequence["id"])
