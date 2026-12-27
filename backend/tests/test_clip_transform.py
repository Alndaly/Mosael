from __future__ import annotations

from bisect import bisect_left

import pytest

from app.core.config import settings
from app.core.db import SessionLocal
from app.db.models import Asset, Clip, Font, Project, Sequence, Track, Workspace
from app.domain.render import build_plan_for_sequence
from app.media.easing import EASES
from app.media.paths import font_key
from app.domain.sequences.history import undo
from app.domain.sequences.clip_properties import (
    DetachClipAudio,
    SetClipGain,
    SetClipTransform,
    clean_transform,
    detach_clip_audio,
    set_clip_gain,
    set_clip_transform,
)
from tests.util import fresh_client


def _seq_with_clip(db) -> tuple[Sequence, Clip]:
    ws = Workspace(name="W")
    db.add(ws)
    db.flush()
    pr = Project(workspace_id=ws.id, name="P")
    db.add(pr)
    db.flush()
    seq = Sequence(workspace_id=ws.id, project_id=pr.id, name="S")
    tr = Track(sequence=seq, kind="video", name="V1", position=0)
    db.add_all([seq, tr])
    db.flush()
    clip = Clip(workspace_id=ws.id, sequence_id=seq.id, track_id=tr.id, timeline_start=0, src_in=0, src_out=5)
    db.add(clip)
    db.commit()
    return seq, clip


def test_clean_transform_fills_defaults_and_clamps() -> None:
    assert clean_transform({}) == {"scale": 1.0, "x": 0.0, "y": 0.0, "rotation": 0.0, "opacity": 1.0}
    clamped = clean_transform({"scale": 99, "opacity": 5, "rotation": -999})
    assert clamped["scale"] == 4.0 and clamped["opacity"] == 1.0 and clamped["rotation"] == -180.0


def test_clean_transform_keeps_and_sanitises_keyframes() -> None:
    """打关键帧后 keyframes 必须被保留(否则前端点了钻石像没反应):钳值、丢空点/非法点、按 t 排序。"""
    out = clean_transform({
        "keyframes": [
            {"t": 1.0, "scale": 99},       # 值超界 → 钳到 4.0
            {"t": -0.5, "opacity": 0.3},   # t 超界 → 钳到 0.0
            {"t": 0.5},                     # 纯 t、无属性 → 丢弃
            {"scale": 1.2},                 # 缺 t → 丢弃
            "nope",                         # 非 dict → 丢弃
        ],
    })
    assert out["keyframes"] == [{"t": 0.0, "opacity": 0.3}, {"t": 1.0, "scale": 4.0}]


def test_clean_transform_bakes_easing_into_linear_keyframes() -> None:
    out = clean_transform({
        "keyframes": [
            {"t": 0.0, "scale": 1.0, "ease": "in"},
            {"t": 1.0, "scale": 2.0},
        ],
    })
    points = out["keyframes"]
    assert points[0] == {"t": 0.0, "scale": 1.0}
    assert points[-1] == {"t": 1.0, "scale": 2.0}
    assert all("ease" not in point for point in points)
    middle = next(point for point in points if abs(point["t"] - 0.5) < 1e-6)
    assert middle["scale"] == 1.25  # quadratic ease-in at half way: 1 + 0.25


@pytest.mark.parametrize("ease", sorted(EASES))
def test_baked_easing_stays_on_its_curve(ease: str) -> None:
    """折线离曲线处处不到行程的千分之一:此前一律 16 段,甩镜头最陡处偏 1.6%,两千像素的一甩差三十多像素。"""
    points = clean_transform({"keyframes": [{"t": 0, "x": 0, "ease": ease}, {"t": 1, "x": 1}]})["keyframes"]
    times, values = zip(*((point["t"], point["x"]) for point in points))
    for step in range(1001):
        at = step / 1000
        assert abs(_between(times, values, at) - EASES[ease](at)) < 1e-3
    assert len(points) < 80


def _between(times: tuple[float, ...], values: tuple[float, ...], at: float) -> float:
    right = max(1, bisect_left(times, at))
    t0, t1 = times[right - 1], times[right]
    return values[right - 1] + (values[right] - values[right - 1]) * (at - t0) / (t1 - t0)


def test_stronger_easings_reach_past_the_quadratic_one() -> None:
    """镜头甩过去(whip)几帧里就要走完大半程;back-out 会冲过头再回来。"""
    def at(ease: str, t: float) -> float:
        points = clean_transform({"keyframes": [{"t": 0, "x": 0, "ease": ease}, {"t": 1, "x": 1}]})["keyframes"]
        return next(point["x"] for point in points if abs(point["t"] - t) < 1e-6)

    assert at("whip", 0.25) < at("strong-in-out", 0.25) < at("in-out", 0.25)
    assert at("strong-out", 0.25) > at("out", 0.25)
    assert max(at("back-out", step / 16) for step in range(17)) > 1.05


def test_clean_transform_omits_empty_keyframes() -> None:
    assert "keyframes" not in clean_transform({"scale": 1.2})


def test_set_clip_transform_persists_keyframes_roundtrip() -> None:
    fresh_client()
    with SessionLocal() as db:
        seq, clip = _seq_with_clip(db)
        set_clip_transform(db, seq.id, SetClipTransform(
            clip_id=clip.id,
            transform={"scale": 1.0, "keyframes": [{"t": 1, "x": 1}, {"t": 0, "x": -1}]},
        ))
        db.refresh(clip)
        assert clip.transform["keyframes"] == [{"t": 0.0, "x": -1.0}, {"t": 1.0, "x": 1.0}]


def test_export_plan_carries_clip_transform() -> None:
    """回归:导出计划必须带上 clip 的 transform(含关键帧)。交给渲染的片段曾漏掉 transform,
    导致导出侧一律回落成恒等变换——画面变换、关键帧动画、花字定位全丢,成片与预览严重不符。"""
    fresh_client()
    with SessionLocal() as db:
        seq, clip = _seq_with_clip(db)
        asset = Asset(workspace_id=seq.workspace_id, kind="video", name="v", file_key="media/v.mp4")
        db.add(asset)
        db.flush()
        clip.asset_id = asset.id
        db.commit()
        set_clip_transform(
            db, seq.id,
            SetClipTransform(clip_id=clip.id, transform={"scale": 1.5, "keyframes": [{"t": 0, "x": -1}, {"t": 1, "x": 1}]}),
        )
        plan = build_plan_for_sequence(db, seq.id)
        (shown,) = plan.picture.clips()
        assert shown["transform"]["scale"] == 1.5
        assert [(point["t"], point["x"]) for point in shown["transform"]["keyframes"]] == [(0.0, -1.0), (1.0, 1.0)]


def test_uploaded_font_resolves_for_title_export() -> None:
    """花字选了上传字体:导出计划把 font_id 带上这款字体的文件。"""
    fresh_client()
    with SessionLocal() as db:
        seq, base_clip = _seq_with_clip(db)
        asset = Asset(workspace_id=seq.workspace_id, kind="video", name="v", file_key="media/v.mp4")
        db.add(asset)
        db.flush()
        base_clip.asset_id = asset.id
        font = Font(workspace_id=seq.workspace_id, family="MyBrandFont", original_filename="f.ttf", file_key="")
        db.add(font)
        db.flush()
        font.file_key = font_key(seq.workspace_id, font.id, "f.ttf")
        path = settings.data_dir / font.file_key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fake-font-bytes")
        video_track = next(t for t in seq.tracks if t.kind == "video")
        db.add(Clip(
            workspace_id=seq.workspace_id, sequence_id=seq.id, track_id=video_track.id,
            timeline_start=0, src_in=0, src_out=3, asset_id=None, text_override="标题",
            effects={"text_style": {"font_id": font.id, "font_family": "placeholder"}},
        ))
        db.commit()

        plan = build_plan_for_sequence(db, seq.id)
        assert plan.picture.fonts == {"MyBrandFont": font.file_key}
        path.unlink()
        assert build_plan_for_sequence(db, seq.id).picture.fonts == {}, "文件不在了:和预览一样换成后备字体,不让导出失败"


def test_set_clip_transform_and_undo() -> None:
    fresh_client()
    with SessionLocal() as db:
        seq, clip = _seq_with_clip(db)
        set_clip_transform(db, seq.id, SetClipTransform(clip_id=clip.id, transform={"scale": 1.5, "rotation": 90}))
        db.refresh(clip)
        assert clip.transform["scale"] == 1.5 and clip.transform["rotation"] == 90.0
        undo(db, seq.id)
        db.refresh(clip)
        assert clip.transform == {}  # 恢复到设置前(恒等)


def test_set_clip_gain_mute_and_undo() -> None:
    fresh_client()
    with SessionLocal() as db:
        seq, clip = _seq_with_clip(db)
        assert clip.gain == 1.0 and clip.muted is False
        set_clip_gain(db, seq.id, SetClipGain(clip_id=clip.id, gain=0.4, muted=True))
        db.refresh(clip)
        assert clip.gain == 0.4 and clip.muted is True
        set_clip_gain(db, seq.id, SetClipGain(clip_id=clip.id, gain=99, muted=False))  # clamps to 4
        db.refresh(clip)
        assert clip.gain == 4.0 and clip.muted is False
        undo(db, seq.id)
        db.refresh(clip)
        assert clip.gain == 0.4 and clip.muted is True  # back to the prior state


@pytest.mark.filterwarnings("error::sqlalchemy.exc.SAWarning")
def test_detach_clip_audio_and_undo() -> None:
    fresh_client()
    with SessionLocal() as db:
        seq, clip = _seq_with_clip(db)
        asset = Asset(workspace_id=seq.workspace_id, kind="video", name="v", file_key="media/v.mp4")
        db.add(asset)
        db.flush()
        clip.asset_id = asset.id
        clip.gain = 0.6
        db.commit()

        detach_clip_audio(db, seq.id, DetachClipAudio(clip_id=clip.id))
        db.refresh(seq)
        db.refresh(clip)
        audio_tracks = [t for t in seq.tracks if t.kind == "audio"]
        assert len(audio_tracks) == 1  # created since none existed
        # 撤销前先加载片段列表，删除空轨时不能再级联删除已经撤掉的音频片段。
        detached = audio_tracks[0].clips[0]
        assert detached.asset_id == asset.id and detached.gain == 0.6  # inherits the clip's gain
        assert clip.muted is True  # video clip muted so audio isn't doubled

        undo(db, seq.id)
        db.refresh(seq)
        db.refresh(clip)
        assert [t for t in seq.tracks if t.kind == "audio"] == []  # created track removed
        assert clip.muted is False  # unmuted
