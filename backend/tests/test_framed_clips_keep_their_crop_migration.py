"""圆角和投影此前把画面裁成画幅的比例。旧片段迁移之后看得见的还是当时那一块(`_migrate_framed_clips_keep_their_crop`)。"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import text

from app.core.db import engine
from app.db.migrations import _migrate_framed_clips_keep_their_crop
from tests.util import fresh_client, insert_asset

SHADOW = {"enabled": True, "opacity": 0.4}


@pytest.fixture()
def clip():
    """1920×1080 的序列里放一段 1080×1920 的竖素材。"""
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    project = client.post("/api/projects", json={"workspace_id": workspace, "name": "P"}).json()["id"]
    sequence = client.post("/api/sequences", json={"workspace_id": workspace, "project_id": project, "name": "S",
                                                   "width": 1920, "height": 1080}).json()["id"]
    track = next(one["id"] for one in client.get(f"/api/sequences/{sequence}").json()["tracks"] if one["name"] == "V1")
    asset = insert_asset(workspace, kind="video", name="tall", file_key="x", media_info={"duration": 30})
    state = client.post(f"/api/sequences/{sequence}/clips", json={
        "track_id": track, "asset_id": asset, "timeline_start": 0, "src_in": 0, "src_out": 2}).json()
    return next(one for one in state["tracks"] if one["id"] == track)["clips"][0]["id"]


def _migrated(clip_id: str, effects: dict, media: tuple[int, int] = (1080, 1920)) -> dict:
    with engine.begin() as conn:
        conn.execute(text("UPDATE clips SET effects = :value WHERE id = :id"), {"value": json.dumps(effects), "id": clip_id})
        conn.execute(text("UPDATE assets SET media_info = :info WHERE id = (SELECT asset_id FROM clips WHERE id = :id)"),
                     {"info": json.dumps({"width": media[0], "height": media[1]}), "id": clip_id})
    _migrate_framed_clips_keep_their_crop()
    _migrate_framed_clips_keep_their_crop()  # 幂等
    with engine.begin() as conn:
        return json.loads(conn.execute(text("SELECT effects FROM clips WHERE id = :id"), {"id": clip_id}).scalar())


def test_a_shadowed_portrait_clip_keeps_the_strip_it_showed(clip) -> None:
    mask = _migrated(clip, {"appearance": {"shadow": SHADOW}, "fade_in": 0.5})
    # 铺满 1920 宽 → 高 3413.33,中间 1080 那一条:上沿 1166.67 / 3413.33 = 0.341797
    assert mask == {"fade_in": 0.5, "appearance": {"shadow": SHADOW, "mask": {
        "shape": "polygon", "points": [[0.0, 0.341797], [1.0, 0.341797], [1.0, 0.658203], [0.0, 0.658203]]}}}


def test_rounded_corners_become_part_of_the_outline(clip) -> None:
    points = _migrated(clip, {"appearance": {"mask": {"shape": "rounded", "radius": 0.1}}})["appearance"]["mask"]["points"]
    assert len(points) == 32
    assert min(y for _, y in points) == pytest.approx(0.341797) and max(y for _, y in points) == pytest.approx(0.658203)
    assert [0.0, 0.341797] not in points, "角是圆的,不该还有直角的点"


@pytest.mark.parametrize(("effects", "media"), [
    ({"appearance": {"shadow": SHADOW}}, (3840, 2160)),  # 比例和画幅一样:两种规则画出来一样
    ({"appearance": {"mask": {"shape": "circle", "radius": 0.5}}}, (1080, 1920)),  # 圆还是从画幅里取
    ({"appearance": {"shadow": SHADOW, "border": {"enabled": True, "width": 4}}}, (1080, 1920)),  # 描边本来就沿着素材的边
    ({"appearance": {"shadow": {"enabled": False}}}, (1080, 1920)),
])
def test_other_clips_are_left_alone(clip, effects, media) -> None:
    assert _migrated(clip, effects, media) == effects
