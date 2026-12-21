"""艺术字(ADR 0117 §2):花字模板与文字动效的目录、外观读取契约、智能体算子。动效怎么画在前端(textAnimation)。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.db import SessionLocal
from app.db.models import Clip
from app.domain.sequences.clip_properties import clean_effects
from app.domain.sequences.errors import SequenceDomainError
from app.domain.sequences.operations import apply_edit_operations
from app.media import text_looks
from app.media.text_style import read_text_style
from tests.util import fresh_client, insert_asset

_CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"
STYLE_CASES = json.loads((_CONTRACTS / "text-style-cases.json").read_text("utf-8"))


# ───────────────────────────── 目录与契约 ─────────────────────────────


def test_catalog_has_every_kind_and_only_appearance_keys_in_presets() -> None:
    kinds = {one.kind for one in text_looks.animations()}
    assert kinds == {"in", "out", "loop"}
    typewriter = text_looks.animation("typewriter")
    assert typewriter.unit == "char" and typewriter.unit_duration == 0 and not typewriter.keys
    assert all(set(one.style) <= set(text_looks.PRESET_KEYS) for one in text_looks.presets())
    assert len(text_looks.presets()) >= 15 and len(text_looks.animations()) >= 20


@pytest.mark.parametrize("case", STYLE_CASES["cases"], ids=[case["name"] for case in STYLE_CASES["cases"]])
def test_text_style_reads_like_the_frontend(case: dict) -> None:
    assert read_text_style(case["raw"]).view() == case["expect"]


def test_text_style_typography_fields_are_read_and_optional_in_view() -> None:
    raw = {"line_height": 1.6, "max_width": 0.72, "auto_shrink": True}
    style = read_text_style(raw)
    assert style.line_height == 1.6 and style.max_width == 0.72 and style.auto_shrink
    view = style.view()
    assert view["line_height"] == 1.6 and view["max_width"] == 0.72 and view["auto_shrink"] is True
    assert "line_height" not in read_text_style({}).view()


# ───────────────────────────── 写入:清洗与智能体算子 ─────────────────────────────


def test_clean_effects_refuses_an_unknown_or_misplaced_animation() -> None:
    assert clean_effects({"text_animation": {"in": {"id": "pop", "duration": 99}}}) == {"text_animation": {"in": {"id": "pop", "duration": 10.0}}}
    with pytest.raises(SequenceDomainError) as raised:
        clean_effects({"text_animation": {"in": {"id": "fade-out"}}})
    assert "fade-out" in str(raised.value) and "pop" in str(raised.value)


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
    titles = client.post(f"/api/sequences/{seq}/tracks", json={"kind": "video"}).json()
    title_track = next(t["id"] for t in titles["tracks"] if t["kind"] == "video" and t["id"] != video)
    return client, seq, title_track


def _titles(seq: str) -> list[Clip]:
    with SessionLocal() as db:
        return db.query(Clip).filter(Clip.sequence_id == seq, Clip.asset_id.is_(None)).order_by(Clip.timeline_start).all()


def test_insert_title_places_a_styled_animated_title_in_one_step(timeline) -> None:
    client, seq, track = timeline
    with SessionLocal() as db:
        apply_edit_operations(db, seq, [{
            "kind": "insert_title", "track_id": track, "text": "开箱", "timeline_start": 1, "duration": 3,
            "preset": "neon", "style": {"font_size": 96}, "x": 0.5, "y": -0.6, "enter": "pop", "loop": "pulse",
        }])
        db.commit()
    title, = _titles(seq)
    assert title.text_override == "开箱"
    assert title.effects["text_style"]["stroke_color"] == "#00d9ff" and title.effects["text_style"]["font_size"] == 96
    assert "gradient" not in title.effects["text_style"]  # 模板没写的外观项不落库
    assert title.effects["text_animation"] == {"in": {"id": "pop"}, "loop": {"id": "pulse"}}
    assert title.transform["x"] == 0.5 and title.transform["y"] == -0.6
    client.post(f"/api/sequences/{seq}/undo")
    assert _titles(seq) == []


def test_set_text_style_swaps_the_look_but_keeps_font_and_size(timeline) -> None:
    _client, seq, track = timeline
    with SessionLocal() as db:
        apply_edit_operations(db, seq, [{"kind": "insert_title", "track_id": track, "text": "A", "timeline_start": 0, "duration": 2,
                                         "preset": "label-dark", "style": {"font_size": 80, "font_family": "Serif", "letter_spacing": 0.2}}])
        db.commit()
        title_id = _titles(seq)[0].id
        apply_edit_operations(db, seq, [{"kind": "set_text_style", "clip_ids": [title_id], "preset": "sunset", "style": {"stroke_width": 2}}])
        db.commit()
    style = _titles(seq)[0].effects["text_style"]
    assert style["font_size"] == 80 and style["font_family"] == "Serif"
    assert style["gradient"]["from"] == "#ff7a59" and style["stroke_width"] == 2
    assert "box" not in style and "letter_spacing" not in style  # 上一个模板的底框、字间距不残留


def test_an_edit_says_which_clips_it_cut_into(timeline) -> None:
    """主标题和副标题插在同一条轨上、时间重叠:副标题把主标题切成两截。这是覆盖的规矩,但结果得说出来。"""
    _client, seq, track = timeline
    with SessionLocal() as db:
        outcome = apply_edit_operations(db, seq, [
            {"kind": "insert_title", "track_id": track, "text": "主标题", "timeline_start": 1, "duration": 4},
            {"kind": "insert_title", "track_id": track, "text": "副标题", "timeline_start": 2, "duration": 2},
        ])
        assert [(one["text"], one["start"], one["end"], one["left"]) for one in outcome.covered] == [("主标题", 1, 5, [1, 2])]
        gone = apply_edit_operations(db, seq, [{"kind": "insert_title", "track_id": track, "text": "整段盖住", "timeline_start": 0, "duration": 8}])
        assert {one["text"] for one in gone.covered} == {"主标题", "副标题"} and all(one["left"] is None for one in gone.covered)
        assert not apply_edit_operations(db, seq, [{"kind": "insert_title", "track_id": track, "text": "挨着", "timeline_start": 8, "duration": 1}]).covered


def test_set_text_animation_merges_slots_and_none_removes_one(timeline) -> None:
    _client, seq, track = timeline
    with SessionLocal() as db:
        apply_edit_operations(db, seq, [{"kind": "insert_title", "track_id": track, "text": "A", "timeline_start": 0, "duration": 2,
                                         "enter": "slide-up", "exit": "fade-out"}])
        db.commit()
        title_id = _titles(seq)[0].id
        apply_edit_operations(db, seq, [{"kind": "set_text_animation", "clip_ids": [title_id], "exit": "none", "loop": "float",
                                         "enter_duration": 0.8, "enter": "drop"}])
        db.commit()
    assert _titles(seq)[0].effects["text_animation"] == {"in": {"id": "drop", "duration": 0.8}, "loop": {"id": "float"}}


def test_an_unknown_preset_is_refused_with_the_available_ids(timeline) -> None:
    _client, seq, track = timeline
    with SessionLocal() as db, pytest.raises(SequenceDomainError) as raised:
        apply_edit_operations(db, seq, [{"kind": "insert_title", "track_id": track, "text": "A", "timeline_start": 0, "duration": 2,
                                         "preset": "rainbow"}])
    assert "rainbow" in str(raised.value) and "neon" in str(raised.value)


def test_the_catalog_endpoint_serves_presets_and_animations(timeline) -> None:
    client, _seq, _track = timeline
    body = client.get("/api/editing/catalog").json()["text"]
    assert [one["id"] for one in body["presets"]] == [one.id for one in text_looks.presets()]
    pop = next(one for one in body["animations"] if one["id"] == "pop")
    assert pop["kind"] == "in" and pop["keys"][0]["scale"] == 0.4


def test_animate_group_moves_two_titles_around_their_shared_center(timeline) -> None:
    client, seq, track = timeline
    other = next(t["id"] for t in client.post(f"/api/sequences/{seq}/tracks", json={"kind": "video"}).json()["tracks"]
                 if t["id"] not in {track, next(x["id"] for x in client.get(f"/api/sequences/{seq}").json()["tracks"] if x["name"] == "V1")})
    with SessionLocal() as db:
        apply_edit_operations(db, seq, [
            {"kind": "insert_title", "track_id": track, "text": "A", "timeline_start": 0, "duration": 2, "x": -0.4, "y": 0},
            {"kind": "insert_title", "track_id": other, "text": "B", "timeline_start": 0, "duration": 2, "x": 0.4, "y": 0},
        ])
        db.commit()
        ids = [clip.id for clip in _titles(seq)]
        apply_edit_operations(db, seq, [{
            "kind": "animate_group", "clip_ids": ids,
            "transform": {"scale": 1, "keyframes": [{"t": 0, "scale": 1}, {"t": 0.5, "scale": 1.2}, {"t": 1, "scale": 1}]},
        }])
        db.commit()
        clips = sorted(_titles(seq), key=lambda clip: clip.transform["x"])
        assert clips[0].transform["x"] == -0.4 and clips[1].transform["x"] == 0.4
        mid = max(clips[0].transform["keyframes"], key=lambda point: point.get("scale", 0))
        assert mid["scale"] == 1.2 and mid["x"] == -0.48
        mid = max(clips[1].transform["keyframes"], key=lambda point: point.get("scale", 0))
        assert mid["scale"] == 1.2 and mid["x"] == 0.48
    client.post(f"/api/sequences/{seq}/undo")
    with SessionLocal() as db:
        clips = sorted(_titles(seq), key=lambda clip: clip.transform["x"])
        assert all("keyframes" not in clip.transform for clip in clips)


def test_a_group_move_keeps_only_the_keyframes_its_shape_needs(timeline) -> None:
    """镜头 = 组变换烘进每个片段:停着不动的几秒、匀速的一段只留两头,甩过去的那一下照旧是密的。"""
    _client, seq, track = timeline
    with SessionLocal() as db:
        apply_edit_operations(db, seq, [{"kind": "insert_title", "track_id": track, "text": "A", "timeline_start": 0, "duration": 4, "x": 0.5}])
        db.commit()
        title = _titles(seq)[0].id
        apply_edit_operations(db, seq, [{"kind": "animate_group", "clip_ids": [title], "transform": {"keyframes": [
            {"t": 0, "x": 0, "scale": 1}, {"t": 0.5, "x": 0, "scale": 1, "ease": "whip"}, {"t": 0.6, "x": -1, "scale": 1}, {"t": 1, "x": -1, "scale": 1},
        ]}}])
        db.commit()
    points = _titles(seq)[0].transform["keyframes"]
    assert [one["t"] for one in points if one["t"] < 0.5] == [0.0]
    assert [one["t"] for one in points if one["t"] > 0.6] == [1.0]
    assert 5 < len(points) < 80


def test_the_canvas_background_is_kept_until_it_is_changed(timeline) -> None:
    client, seq, _track = timeline
    reframe = lambda **body: client.patch(f"/api/sequences/{seq}/reframe", json={"width": 1920, "height": 1080, "fill_mode": "contain", **body})  # noqa: E731
    assert reframe(background="#F1F2F6").json()["reframe"]["background"] == "#f1f2f6"
    assert reframe(width=1080, height=1920).json()["reframe"]["background"] == "#f1f2f6"
    assert reframe(background="beige").status_code == 422
