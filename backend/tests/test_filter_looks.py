"""滤镜库(ADR 0117 §1):目录、套 / 清 / 撤销、旧预设迁移。怎么调由前端的着色器说了算(grade/gradeShader)。"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import text

from app.core.db import SessionLocal, engine
from app.db.models import Clip
from app.media.looks import GRADE_FIELDS, catalog
from app.db.migrations import _migrate_clip_filter_becomes_look
from app.domain.sequences.errors import SequenceDomainError
from app.domain.sequences.operations import apply_edit_operations
from tests.util import fresh_client, insert_asset


def test_catalog_is_well_formed_and_covers_the_old_presets() -> None:
    looks = catalog().looks
    assert len(looks) >= 30
    assert {"bw", "warm", "cool", "vivid", "fade"} <= {look.id for look in looks}
    assert all(set(look.grade) <= set(GRADE_FIELDS) for look in looks)
    assert {look.category for look in looks} == {category["id"] for category in catalog().categories}


@pytest.fixture()
def timeline():
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    project = client.post("/api/projects", json={"workspace_id": ws, "name": "P"}).json()["id"]
    seq = client.post("/api/sequences", json={"workspace_id": ws, "project_id": project, "name": "S"}).json()["id"]
    video = next(t["id"] for t in client.get(f"/api/sequences/{seq}").json()["tracks"] if t["name"] == "V1")
    asset = insert_asset(ws, kind="video", name="v", file_key="x", media_info={"duration": 30})
    for start in (0, 5):
        state = client.post(f"/api/sequences/{seq}/clips", json={
            "track_id": video, "asset_id": asset, "timeline_start": start, "src_in": 0, "src_out": 5}).json()
    clips = [clip["id"] for clip in next(t for t in state["tracks"] if t["id"] == video)["clips"]]
    client.patch(f"/api/sequences/{seq}/clips/{clips[0]}/effects", json={"effects": {"color": {"brightness": 0.2}}})
    return client, seq, clips


def _effects(seq: str) -> list[dict]:
    with SessionLocal() as db:
        rows = db.query(Clip).filter(Clip.sequence_id == seq).order_by(Clip.timeline_start).all()
        return [dict(row.effects or {}) for row in rows]


def test_apply_look_to_several_clips_is_one_undo_step_and_keeps_their_own_grade(timeline) -> None:
    client, seq, clips = timeline
    with SessionLocal() as db:
        assert apply_edit_operations(db, seq, [{"kind": "apply_look", "clip_ids": clips, "look": "film-kodak", "intensity": 0.6}]).applied == 1
        db.commit()
    assert _effects(seq) == [
        {"color": {"brightness": 0.2}, "look": {"id": "film-kodak", "intensity": 0.6}},
        {"look": {"id": "film-kodak", "intensity": 0.6}},
    ]
    client.post(f"/api/sequences/{seq}/undo")
    assert _effects(seq) == [{"color": {"brightness": 0.2}}, {}]
    client.post(f"/api/sequences/{seq}/redo")
    with SessionLocal() as db:
        apply_edit_operations(db, seq, [{"kind": "clear_look", "clip_ids": clips[:1]}])
        db.commit()
    assert _effects(seq) == [{"color": {"brightness": 0.2}}, {"look": {"id": "film-kodak", "intensity": 0.6}}]


def test_an_unknown_look_is_refused_with_the_available_ids(timeline) -> None:
    _client, seq, clips = timeline
    with SessionLocal() as db, pytest.raises(SequenceDomainError) as raised:
        apply_edit_operations(db, seq, [{"kind": "apply_look", "clip_ids": clips, "look": "instagram-x"}])
    assert "instagram-x" in str(raised.value) and "film-kodak" in str(raised.value)


def test_the_catalog_endpoint_serves_what_the_renderer_reads(timeline) -> None:
    client, _seq, _clips = timeline
    body = client.get("/api/editing/catalog").json()["looks"]
    assert [look["id"] for look in body["looks"]] == [look.id for look in catalog().looks]
    kodak = next(look for look in body["looks"] if look["id"] == "film-kodak")
    assert kodak["grain"] == 0.35 and kodak["curves"]["r"][0] == [0.0, 0.03]


def test_old_filter_presets_migrate_to_looks_including_the_undo_journal(timeline) -> None:
    """旧的 `effects.filter` 换成 `look`;撤销记录里存着的片段副本一起换,撤一步不会把旧键写回去。"""
    _client, seq, clips = timeline
    with engine.begin() as conn:
        conn.execute(text("UPDATE clips SET effects = :value WHERE id = :id"),
                     {"value": json.dumps({"filter": "warm", "fade_in": 0.5}), "id": clips[1]})
        conn.execute(text("UPDATE clips SET effects = :value WHERE id = :id"), {"value": json.dumps({"filter": ""}), "id": clips[0]})
        conn.execute(text("UPDATE sequence_operations SET payload = :value WHERE id = (SELECT id FROM sequence_operations "
                          "WHERE sequence_id = :seq ORDER BY revision_after DESC LIMIT 1)"),
                     {"value": json.dumps({"clip_id": clips[0], "effects": {"filter": "bw"}, "previous": {"filter": "cool"}}),
                      "seq": seq})
    _migrate_clip_filter_becomes_look()
    assert _effects(seq) == [{}, {"look": {"id": "warm", "intensity": 1.0}, "fade_in": 0.5}]
    with engine.begin() as conn:
        payload = json.loads(conn.execute(text("SELECT payload FROM sequence_operations WHERE sequence_id = :seq "
                                               "ORDER BY revision_after DESC LIMIT 1"), {"seq": seq}).scalar())
    assert payload["effects"] == {"look": {"id": "bw", "intensity": 1.0}}
    assert payload["previous"] == {"look": {"id": "cool", "intensity": 1.0}}
    _migrate_clip_filter_becomes_look()  # 幂等
    assert _effects(seq)[1] == {"look": {"id": "warm", "intensity": 1.0}, "fade_in": 0.5}
