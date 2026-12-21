"""静音 video 轨:画面留下,声音去掉。

回归。轨道头的静音按钮是**喇叭**图标(`Volume2`/`VolumeX`,文案 trackMute),语义只关音频——
预览一直是这么做的(WebAudioMixer 按 trackMuted 归零增益,画面照旧)。但导出侧把静音轨整个
从 overlay 里剔除了,于是「给画中画轨静音」在成片里表现为**那层画面凭空消失**,而预览里它
还好好地显示着。两侧各有绿测试、断言相反,谁都没发现。

画面由前端的画笔画(`sceneLayersAt`),声音由后端混(`heard_clips`);这里守的是两边拿到的是同一条规则:
静音的轨画面还在,声音没了。花字同理(contracts/text-layer-cases.json);字幕不显示用的是字幕轨的「隐藏」,不是静音。
"""

from __future__ import annotations

import pytest

from app.core.db import SessionLocal
from app.db.models import Asset, Clip, Project, Sequence, Track, Workspace
from app.domain.render import build_plan_for_sequence
from app.media.scene import shown_spans, text_layers
from tests.util import fresh_client


def _sequence(*tracks: dict) -> str:
    """几条轨,上面的在前。每条:kind、clips([(文字或 None, 几秒)]),其余是轨道上的开关。没有文字的片段是一段视频。"""
    with SessionLocal() as db:
        workspace = Workspace(name="W")
        db.add(workspace)
        db.flush()
        project = Project(workspace_id=workspace.id, name="P")
        db.add(project)
        db.flush()
        asset = Asset(workspace_id=workspace.id, project_id=project.id, name="v.mp4", kind="video", file_key="v.mp4")
        sequence = Sequence(workspace_id=workspace.id, project_id=project.id, name="S")
        db.add_all([asset, sequence])
        db.flush()
        for position, one in enumerate(tracks):
            clips = one.pop("clips", [])
            track = Track(sequence=sequence, name=f"T{position}", position=position, **one)
            db.add(track)
            db.flush()
            for text, seconds in clips:
                db.add(Clip(workspace_id=workspace.id, sequence_id=sequence.id, track_id=track.id, timeline_start=0, src_in=0,
                            src_out=seconds, asset_id=None if text else asset.id, text_override=text))
        db.commit()
        return sequence.id


def _plan(*tracks: dict):
    fresh_client()
    sequence_id = _sequence(*tracks)
    with SessionLocal() as db:
        return build_plan_for_sequence(db, sequence_id)


@pytest.mark.parametrize(("muted", "heard"), [(False, 2), (True, 1)])
def test_a_muted_picture_in_picture_keeps_its_picture(muted: bool, heard: int) -> None:
    plan = _plan({"kind": "video", "muted": muted, "clips": [(None, 4)]}, {"kind": "video", "clips": [(None, 8)]})
    assert [(span.kind, span.end) for span in shown_spans(plan.picture)] == [("cut", 8), ("layer", 4)]
    assert len(plan.sounds) == heard


def test_a_muted_base_track_keeps_its_picture() -> None:
    plan = _plan({"kind": "video", "muted": True, "clips": [(None, 5)]})
    assert [span.kind for span in shown_spans(plan.picture)] == ["cut"] and plan.sounds == ()


def test_an_empty_track_at_the_bottom_changes_nothing() -> None:
    plan = _plan({"kind": "video", "clips": [(None, 6)]}, {"kind": "video"})
    assert [(span.kind, span.end) for span in shown_spans(plan.picture)] == [("cut", 6)] and plan.timeline_duration == 6


def test_muting_is_about_sound_and_hiding_is_about_subtitles() -> None:
    plan = _plan({"kind": "video", "muted": True, "clips": [(None, 5), ("标题", 2)]}, {"kind": "subtitle", "hidden": True, "clips": [("字幕", 2)]})
    texts = text_layers(plan.picture.sequence["tracks"])
    assert [clip["text_override"] for clip in texts.titles] == ["标题"] and texts.subtitles == []
    assert plan.sounds == ()


def test_a_hidden_subtitle_does_not_make_the_film_longer() -> None:
    shown, hidden = (_plan({"kind": "video", "clips": [(None, 2)]}, {"kind": "subtitle", "hidden": flag, "clips": [("字幕", 5)]}) for flag in (False, True))
    assert (shown.timeline_duration, hidden.timeline_duration) == (5, 2)
