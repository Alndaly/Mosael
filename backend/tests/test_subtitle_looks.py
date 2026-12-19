"""字幕任意位置 + 艺术外观 + 逐框动效(ADR 0117 §3):旧样式的迁移、渲染计划里的打字机与动效、导出时动效字幕单独一路、
智能体的 set_subtitle_style 只改给了的那几项、libass 回落按锚点摆。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import text

from app.core.db import SessionLocal, engine
from app.db.migrations import _migrate_subtitle_style_becomes_text_look, _subtitle_style_becomes_text_look
from app.db.models import Sequence
from app.domain.sequences.errors import SequenceDomainError
from app.domain.sequences.operations import apply_edit_operations
from app.media.render_executor import _build_ass, compose_text_layers
from app.media.render_plan import SUBTITLE_FONT_STACK, build_render_plan, read_subtitle_style
from tests.util import fresh_client


# ───────────────────────────── 迁移 ─────────────────────────────


def test_old_bottom_style_becomes_the_same_picture() -> None:
    style = {"font_size": 32, "color": "#ffffff", "bg_color": "#000000", "bg_opacity": 0.5, "bold": True,
             "position": "bottom", "offset": 8, "show_speaker": False, "font_family": "", "font_id": ""}
    assert _subtitle_style_becomes_text_look(style, 1080)
    assert style["anchor"] == "bottom" and style["y"] == 0.84 and style["x"] == 0.0
    assert style["box"] == {"color": "#000000", "opacity": 0.5, "radius": 0.33, "padding_x": 0.55, "padding_y": 0.16}
    assert style["font_family"] == SUBTITLE_FONT_STACK
    assert not {"position", "offset", "bg_color", "bg_opacity", "show_speaker"} & set(style)
    #: 和新版的默认一模一样:没改过样式的序列迁移前后是同一个画面
    assert read_subtitle_style(style) == read_subtitle_style({})
    assert not _subtitle_style_becomes_text_look(style, 1080)  # 幂等


def test_top_center_and_transparent_old_styles() -> None:
    top = {"position": "top", "offset": 10, "bg_opacity": 0}
    _subtitle_style_becomes_text_look(top, 1080)
    assert (top["anchor"], top["y"], top["box"]) == ("top", -0.8, None) and top["shadow"] == 1.76
    center = {"position": "center", "offset": 10, "font_size": 40}
    _subtitle_style_becomes_text_look(center, 1000)
    assert center["anchor"] == "center" and center["y"] == pytest.approx(10 / 100 * 1.77 * 40 * 2 / 1000)


def test_migration_rewrites_sequences_and_the_undo_journal() -> None:
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    project = client.post("/api/projects", json={"workspace_id": ws, "name": "P"}).json()["id"]
    seq = client.post("/api/sequences", json={"workspace_id": ws, "project_id": project, "name": "S"}).json()["id"]
    old = {"position": "top", "offset": 8, "bg_color": "#112233", "bg_opacity": 0.8, "font_size": 32}
    with engine.begin() as conn:
        conn.execute(text("UPDATE sequences SET subtitle_style = :v WHERE id = :id"), {"v": json.dumps(old), "id": seq})
        conn.execute(text(
            "INSERT INTO sequence_operations (id, workspace_id, sequence_id, revision_before, revision_after, kind, payload, reverted, created_at)"
            " VALUES ('op1', :ws, :seq, 1, 2, 'set_subtitle_style', :payload, 0, CURRENT_TIMESTAMP)"
        ), {"ws": ws, "seq": seq, "payload": json.dumps({"style": old, "previous": {"position": "bottom", "offset": 8}})})
    _migrate_subtitle_style_becomes_text_look()
    _migrate_subtitle_style_becomes_text_look()
    with SessionLocal() as db:
        style = db.get(Sequence, seq).subtitle_style
        payload = db.execute(text("SELECT payload FROM sequence_operations WHERE id = 'op1'")).scalar_one()
    assert style["anchor"] == "top" and style["box"]["color"] == "#112233"
    payload = json.loads(payload) if isinstance(payload, str) else payload
    assert payload["style"]["anchor"] == "top" and payload["previous"]["anchor"] == "bottom"


# ───────────────────────────── 渲染计划与导出 ─────────────────────────────


def _plan(style: dict, cues=(("你好世界", 0.0, 3.0),)):
    return build_render_plan(
        sequence_id="s", revision=1, width=640, height=360, fps=30,
        clips=[{"id": "c", "asset_id": "a", "timeline_start": 0, "src_in": 0, "src_out": 4}],
        assets={"a": {"file_key": "/x.png"}},
        subtitle_clips=[{"id": f"s{i}", "asset_id": None, "timeline_start": start, "src_in": 0, "src_out": length,
                         "text_override": text_} for i, (text_, start, length) in enumerate(cues)],
        subtitle_style=style,
    )


def test_typewriter_subtitles_are_adjacent_still_items() -> None:
    items = _plan({"animation": {"in": {"id": "typewriter", "duration": 1.0}}}).subtitles
    assert [item.glyphs.shown for item in items] == [1, 2, 3, None]
    assert all(item.animation is None for item in items)
    assert round(items[-1].start + items[-1].duration, 6) == 3.0


def test_moving_animation_rides_on_each_frame() -> None:
    items = _plan({"animation": {"in": {"id": "pop"}, "out": {"id": "fade-out"}}},
                  cues=(("一", 0.0, 2.0), ("二", 2.0, 2.0))).subtitles
    assert [item.text for item in items] == ["一", "二"]
    assert all(item.animation is not None and item.animation.entry.id == "pop" for item in items)


def test_animated_subtitles_leave_the_merged_track(tmp_path: Path) -> None:
    plan = _plan({"animation": {"in": {"id": "pop"}}}, cues=(("一", 0.0, 1.0), ("二", 1.0, 1.0)))
    png = tmp_path / "s.png"
    Image.new("RGBA", (100, 40), (255, 255, 255, 255)).save(png)
    layers = compose_text_layers(plan, {"subtitles": [(png, 100, 40, 6)] * 2, "text_overlays": [], "ai_labels": []}, tmp_path)
    assert layers.track is None and [k for k, *_ in layers.subtitle_overlays] == [0, 1]
    _k, _png, size, transform = layers.subtitle_overlays[0]
    #: 变换的中心是按样式摆好的那个位置:框(去掉四周 6px 的边是 88×28)水平居中、下沿在画面 92% 处 → 框左上角 (276, 303),
    #: PNG 左上角再往外 6px 是 (270, 297),中心 (320, 317) → 半帧单位
    assert size == (100, 40)
    assert (transform.x, transform.y) == (0.0, round(317 / 360 * 2 - 1, 6))
    assert {prop for _t, prop, _v in transform.keyframes} == {"scale", "opacity"}


def test_static_subtitles_still_merge_into_one_track(tmp_path: Path) -> None:
    plan = _plan({}, cues=(("一", 0.0, 1.0), ("二", 1.0, 1.0)))
    png = tmp_path / "s.png"
    Image.new("RGBA", (100, 40), (255, 255, 255, 255)).save(png)
    layers = compose_text_layers(plan, {"subtitles": [(png, 100, 40, 6)] * 2, "text_overlays": [], "ai_labels": []}, tmp_path)
    assert layers.track is not None and layers.subtitle_overlays == ()


def test_libass_fallback_places_each_cue_at_the_anchor() -> None:
    ass = _build_ass(_plan({"x": -0.5, "y": -0.5, "anchor": "top", "box": None, "stroke_width": 4}))
    assert "\\an8\\pos(160.0,90.0)" in ass
    assert "Style: Default," in ass and ",1,2," in ass.split("Style: Default,")[1].split("\n")[0]  # BorderStyle 1、描边 2px


# ───────────────────────────── 写入 ─────────────────────────────


@pytest.fixture()
def sequence_id():
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    project = client.post("/api/projects", json={"workspace_id": ws, "name": "P"}).json()["id"]
    return client.post("/api/sequences", json={"workspace_id": ws, "project_id": project, "name": "S"}).json()["id"]


def _style(seq: str) -> dict:
    with SessionLocal() as db:
        return dict(db.get(Sequence, seq).subtitle_style or {})


def test_agent_changes_only_what_it_names(sequence_id) -> None:
    with SessionLocal() as db:
        apply_edit_operations(db, sequence_id, [{"kind": "set_subtitle_style", "preset": "variety", "style": {"font_size": 48},
                                                 "place": "top", "enter": "drop"}])
        db.commit()
        apply_edit_operations(db, sequence_id, [{"kind": "set_subtitle_style", "exit": "fade-out", "x": 0.2}])
        db.commit()
    style = _style(sequence_id)
    assert style["color"] == "#ffe14d" and style["font_size"] == 48 and style["box"] is None  # 模板没有底框
    assert style["anchor"] == "top" and style["y"] == -0.84 and style["x"] == 0.2
    assert style["animation"] == {"in": {"id": "drop"}, "out": {"id": "fade-out"}}
    with SessionLocal() as db:
        apply_edit_operations(db, sequence_id, [{"kind": "set_subtitle_style", "enter": "none"}])
        db.commit()
    assert _style(sequence_id)["animation"] == {"out": {"id": "fade-out"}}


def test_a_loop_or_unknown_animation_is_refused(sequence_id) -> None:
    with SessionLocal() as db, pytest.raises(SequenceDomainError) as raised:
        apply_edit_operations(db, sequence_id, [{"kind": "set_subtitle_style", "enter": "pulse"}])
    assert "pulse" in str(raised.value) and "pop" in str(raised.value)
