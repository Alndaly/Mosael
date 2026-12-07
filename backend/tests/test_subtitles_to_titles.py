"""字幕「转成花字」(ADR 0117 §3):单条字幕要单独的样子时,转成一条外观、位置、动效都照搬的花字,一步撤销。"""

from __future__ import annotations

import pytest

from app.core.db import SessionLocal
from app.db.models import Clip
from app.domain.sequences.operations import apply_edit_operations
from app.domain.sequences.text import subtitle_title_transform
from app.media.render_plan import read_subtitle_style, subtitle_box_origin
from tests.util import fresh_client, insert_asset


@pytest.fixture()
def timeline():
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    project = client.post("/api/projects", json={"workspace_id": ws, "name": "P"}).json()["id"]
    seq = client.post("/api/sequences", json={"workspace_id": ws, "project_id": project, "name": "S"}).json()["id"]
    tracks = client.get(f"/api/sequences/{seq}").json()["tracks"]
    video = next(t["id"] for t in tracks if t["name"] == "V1")
    asset = insert_asset(ws, kind="video", name="v", file_key="x", media_info={"duration": 30})
    client.post(f"/api/sequences/{seq}/clips", json={"track_id": video, "asset_id": asset, "timeline_start": 0, "src_in": 0, "src_out": 10})
    tracks = client.post(f"/api/sequences/{seq}/tracks", json={"kind": "video"}).json()["tracks"]
    titles = next(t["id"] for t in tracks if t["kind"] == "video" and t["id"] != video)
    tracks = client.post(f"/api/sequences/{seq}/tracks", json={"kind": "subtitle"}).json()["tracks"]
    subtitles = next(t["id"] for t in tracks if t["kind"] == "subtitle")
    for text, start in (("第一句", 1.0), ("第二句", 3.0)):
        client.post(f"/api/sequences/{seq}/text-clips",
                    json={"track_id": subtitles, "text": text, "timeline_start": start, "duration": 1.5})
    client.put(f"/api/sequences/{seq}/subtitle-style", json={"style": {
        "color": "#ffd166", "stroke_width": 4, "animation": {"in": {"id": "pop", "duration": 0.4}},
    }})
    return client, seq, titles, subtitles


def _on(seq: str, track_id: str) -> list[Clip]:
    with SessionLocal() as db:
        return db.query(Clip).filter(Clip.sequence_id == seq, Clip.track_id == track_id).order_by(Clip.timeline_start).all()


def test_a_subtitle_becomes_a_title_with_the_same_look_timing_and_animation(timeline) -> None:
    client, seq, titles, subtitles = timeline
    first = _on(seq, subtitles)[0]
    style = client.get(f"/api/sequences/{seq}").json()["subtitle_style"]

    response = client.post(f"/api/sequences/{seq}/subtitles/to-titles", json={"clip_ids": [first.id], "track_id": titles})
    assert response.status_code == 200, response.text

    assert [one.text_override for one in _on(seq, subtitles)] == ["第二句"]
    title, = _on(seq, titles)
    assert (title.text_override, title.timeline_start, title.src_out) == ("第一句", 1.0, 1.5)
    look = title.effects["text_style"]
    assert look["color"] == "#ffd166" and look["stroke_width"] == 4 and look["box"] == style["box"]
    assert look["font_family"] == style["font_family"]  # 字幕的系统黑体跟着走,不换成花字的默认字体
    assert title.effects["text_animation"] == {"in": {"id": "pop", "duration": 0.4}}
    # 底部锚点:框往上长,花字的中心在锚点(y=0.84)之上、仍在画面下半
    assert title.transform["x"] == pytest.approx(0, abs=1e-3) and 0.6 < title.transform["y"] < 0.84

    client.post(f"/api/sequences/{seq}/undo")
    assert [one.text_override for one in _on(seq, subtitles)] == ["第一句", "第二句"]
    assert _on(seq, titles) == []


def test_several_subtitles_convert_in_one_undo_step_through_the_agent_op(timeline) -> None:
    client, seq, titles, subtitles = timeline
    ids = [one.id for one in _on(seq, subtitles)]
    with SessionLocal() as db:
        apply_edit_operations(db, seq, [{"kind": "subtitles_to_titles", "clip_ids": ids, "track_id": titles}])
        db.commit()
    assert [one.text_override for one in _on(seq, titles)] == ["第一句", "第二句"]
    assert _on(seq, subtitles) == []
    client.post(f"/api/sequences/{seq}/undo")
    assert len(_on(seq, subtitles)) == 2 and _on(seq, titles) == []


@pytest.mark.parametrize("target", ["subtitles", "the_base_clip"])
def test_only_subtitles_convert_and_only_onto_a_video_track(timeline, target) -> None:
    client, seq, titles, subtitles = timeline
    first = _on(seq, subtitles)[0]
    if target == "subtitles":
        body = {"clip_ids": [first.id], "track_id": subtitles}
    else:
        base = next(one for one in client.get(f"/api/sequences/{seq}").json()["tracks"] if one["name"] == "V1")["clips"][0]
        body = {"clip_ids": [base["id"]], "track_id": titles}
    response = client.post(f"/api/sequences/{seq}/subtitles/to-titles", json=body)
    assert response.status_code == 422
    assert len(_on(seq, subtitles)) == 2


def test_the_title_centre_is_the_subtitle_box_centre() -> None:
    """中心点和导出摆字幕框的是同一个式子:顶部锚点的框往下长,中心在锚点之下。"""
    style = read_subtitle_style({"anchor": "top", "y": -0.8, "box": None, "font_size": 40})
    got = subtitle_title_transform(style, "标题", 1920, 1080)
    box_h = 40 * 1.45
    left, top = subtitle_box_origin(style, 80, box_h, 1920, 1080)
    assert top == round((0.5 - 0.8 * 0.5) * 1080)
    assert got["y"] == pytest.approx(((top + box_h / 2) / 1080 - 0.5) * 2, abs=1e-3)
    assert got["scale"] == 1.0 and got["x"] == pytest.approx(0, abs=1e-3)


def test_a_line_wider_than_the_subtitle_box_is_scaled_into_it() -> None:
    """字幕会折行、花字不会:一句折成两行的长字幕,转过去整体缩到字幕框的最宽,不冲出画面。"""
    style = read_subtitle_style({"font_size": 48})
    got = subtitle_title_transform(style, "很" * 60, 1080, 1920)
    assert 0.1 <= got["scale"] < 0.5


# ───────────────────────────── 场景示意标注(ADR 0117 §6) ─────────────────────────────


def test_an_illustration_note_sits_in_the_top_left_corner_over_the_picture(timeline) -> None:
    client, seq, titles, _subtitles = timeline
    base = next(one for one in client.get(f"/api/sequences/{seq}").json()["tracks"] if one["name"] == "V1")["clips"][0]

    response = client.post(f"/api/sequences/{seq}/clips/illustration-mark",
                           json={"clip_ids": [base["id"]], "track_id": titles, "text": "场景示意"})
    assert response.status_code == 200, response.text

    mark, = _on(seq, titles)
    assert (mark.text_override, mark.timeline_start, mark.src_out) == ("场景示意", 0.0, 10.0)
    style = mark.effects["text_style"]
    assert style["box"]["opacity"] == 0.45 and style["font_size"] == 38  # 1080 × 3.5%
    assert -1 < mark.transform["x"] < -0.7 and -1 < mark.transform["y"] < -0.8  # 左上角,不出画面
    client.post(f"/api/sequences/{seq}/undo")
    assert _on(seq, titles) == []


def test_an_illustration_note_needs_a_picture_clip_under_another_track(timeline) -> None:
    client, seq, titles, subtitles = timeline
    tracks = client.get(f"/api/sequences/{seq}").json()["tracks"]
    v1 = next(one for one in tracks if one["name"] == "V1")
    cue = _on(seq, subtitles)[0]
    for body in ({"clip_ids": [cue.id], "track_id": titles}, {"clip_ids": [v1["clips"][0]["id"]], "track_id": v1["id"]}):
        response = client.post(f"/api/sequences/{seq}/clips/illustration-mark", json={**body, "text": "示意"})
        assert response.status_code == 422
    assert _on(seq, titles) == []
