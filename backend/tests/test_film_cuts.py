"""只有源帧跟画笔选的帧一一对应时,才省下逐帧绘制。"""

from __future__ import annotations

from functools import partial
from pathlib import Path

import numpy as np
import pytest

from app.media.film import render
from app.media.film.cuts import direct_cuts, encode_cuts
from app.media.film.work import FilmWork, RenderExecutionError
from tests.film_timeline import audio, draws_film, frame_times, frames, make, probe, sound, still, subtitles, timeline, video
from tests.film_timeline import clip as timeline_clip

clip = partial(timeline_clip, asset_id="a")


def _counter(file: Path, *args: str) -> None:
    """亮度每帧增十级,强制 B 帧打乱包的顺序。"""
    make(file, "-f", "lavfi", "-i", "color=black:s=320x180:r=10:d=2,geq=lum='16+10*N':cb=128:cr=128,"
         "setparams=colorspace=bt709:range=tv:color_primaries=bt709:color_trc=bt709",
         "-c:v", "libx264", "-bf", "3", "-b_strategy", "0", *args)


def test_reordered_frames_and_non_keyframe_cuts(tmp_path: Path) -> None:
    source = tmp_path / "a.mp4"
    _counter(source)
    assert int(probe(source, "stream=has_b_frames")[0]) > 0
    plan = timeline(
        video(clip("a", 0, 0.3, src_in=1.2), clip("b", 0.3, 0.4, src_in=1.5), clip("c", 0.7, 0.3, src_in=0.1)),
        audio(clip("d", 0, 1, asset_id="music")), assets={"a": "a.mp4", "music": "music.wav"},
    )
    work = FilmWork(tmp_path)
    cuts = direct_cuts(plan, tmp_path.joinpath, work)
    assert len(cuts) == 2  # 同一份原片上首尾相连的两刀合并。
    progress = []
    parts = encode_cuts(cuts, plan.output, work, None, progress.append)
    assert progress[-1] == 10
    result = np.concatenate([frames(part) for part in parts])
    expected = frames(source)[[12, 13, 14, 15, 16, 17, 18, 1, 2, 3]]
    assert np.max(np.abs(result - expected)) <= 3
    for part in parts:
        assert probe(part, "stream=color_space,color_range") == ["tv", "bt709"]
        pts = frame_times(part)
        assert pts == pytest.approx(np.arange(len(pts)) / 10)


def test_only_opaque_unmodified_frames_covering_the_whole_timeline_qualify(tmp_path: Path) -> None:
    def no_source(key: str) -> Path:
        pytest.fail(f"画面还得画,不该去读素材 {key}")

    def project(*tracks, **options):
        return timeline(*tracks, assets={"a": "a.mp4", "music": "music.wav"}, **options)

    one = video(clip("a", 0, 1))
    for plan in [
        project(one, ai_label="AI 生成"),
        project(one, subtitles(clip("s", 0, 1, asset_id=None, text_override="字幕"))),
        project(one, video(clip("t", 0, 1))),
        project(one, reframe={"mode": "cover"}),
        project(one, container="webm"),
        project(one, width=640),
        project(one, audio(clip("m", 0, 2, asset_id="music"))),
        project(video(clip("a", 0, 1, speed=0.5))),
        project(video(clip("a", 0, 1, effects={"fade": 0.3}))),
        project(video(clip("a", 0, 1, transform={"scale": 0.9}))),
        project(video(clip("a", 0, 1, src_in=0.05))),
        project(video(clip("a", 0, 1), clip("b", 1.1, 1))),
        project(video(clip("a", 0, 1), clip("b", 0.9, 1))),
    ]:
        assert not direct_cuts(plan, no_source, FilmWork(tmp_path))


@pytest.mark.parametrize("options", [
    ("-vf", "setsar=2"),
    ("-vf", "scale=160:90"),
    ("-colorspace", "smpte170m"),
    ("-vf", "setparams=color_trc=smpte2084"),
    ("-vf", "setparams=color_trc=unknown:color_primaries=unknown"),
    ("-color_range", "pc"),
    ("-vf", "select=not(eq(n\\,4))", "-fps_mode", "vfr"),
    ("-r", "25"),
    ("-output_ts_offset", "1"),
])
def test_sources_that_need_interpretation_go_back_to_the_painter(tmp_path: Path, options: tuple[str, ...]) -> None:
    _counter(tmp_path / "a.mp4", *options)
    plan = timeline(video(clip("v", 0, 1)), assets={"a": "a.mp4"})
    assert not direct_cuts(plan, tmp_path.joinpath, FilmWork(tmp_path))


def test_rotation_and_insufficient_source_frames(tmp_path: Path) -> None:
    _counter(tmp_path / "a.mp4")
    make(tmp_path / "rotated.mp4", "-display_rotation:v:0", "90", "-i", str(tmp_path / "a.mp4"), "-c", "copy")
    for source, length in [("rotated.mp4", 1), ("a.mp4", 2.1)]:
        plan = timeline(video(clip("v", 0, length)), assets={"a": source})
        assert not direct_cuts(plan, tmp_path.joinpath, FilmWork(tmp_path))


def test_cancel_is_not_a_request_to_switch_renderers(tmp_path: Path) -> None:
    plan = timeline(video(clip("v", 0, 1)), assets={"a": "a.mp4"})
    work = FilmWork(tmp_path)
    work.kill()
    with pytest.raises(RenderExecutionError) as cancelled:
        direct_cuts(plan, tmp_path.joinpath, work)
    assert cancelled.value.key == "renderErr_cancelled"


def test_many_one_frame_cuts_keep_their_timestamps_audio_and_metadata_after_retry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """24 fps 的单帧剪口无法用整毫秒表达。分组封装再连接时,每一帧仍须对齐。"""
    source = tmp_path / "a.mp4"
    make(source, "-f", "lavfi", "-i", "color=black:s=64x36:r=24:d=1,geq=lum='16+3*N':cb=128:cr=128,"
         "setparams=colorspace=bt709:range=tv:color_primaries=bt709:color_trc=bt709", "-c:v", "libx264")
    make(tmp_path / "music.wav", "-f", "lavfi", "-i", "sine=frequency=440:duration=1")
    order = [(i * 13 + 7) % 24 for i in range(24)]
    plan = timeline(
        video(*(clip(str(i), i / 24, 1 / 24, src_in=n / 24, muted=True) for i, n in enumerate(order))),
        audio(clip("d", 0, 1, asset_id="music")), assets={"a": "a.mp4", "music": "music.wav"},
        size=(64, 36), fps=24, metadata=(("comment", "AIGC"),),
    )
    monkeypatch.setattr(render, "decodable_codecs", lambda: pytest.fail("纯剪不应启动浏览器"))
    monkeypatch.setattr(render, "choose_hardware_encoder", lambda *_: "h264_unavailable_hw")
    phases, progress = [], []
    watch = render.RenderWatch(on_phase=phases.append, on_progress=lambda p: progress.append(p.fraction))
    target = tmp_path / "out.mp4"
    render.render_film(plan, tmp_path.joinpath, target, watch)
    assert phases == [render.PHASE_PREPARE, render.PHASE_ENCODE, render.PHASE_FALLBACK, render.PHASE_FINALIZE]
    assert progress == sorted(progress) and progress[-1] == 1
    assert np.max(np.abs(frames(target) - frames(source)[order])) <= 3
    assert np.max(np.abs(sound(target))) > 0.05
    assert probe(target, "format_tags=comment") == ["AIGC"]
    assert frame_times(target) == pytest.approx(np.arange(24) / 24, abs=1e-6)


@draws_film
def test_untagged_video_matches_the_painter(tmp_path: Path) -> None:
    """刻意挑了 BT.601 和 BT.709 差十多级的橙色。"""
    make(tmp_path / "a.mp4", "-f", "lavfi", "-i", "color=black:s=1280x720:r=10:d=0.1,geq=lum=106:cb=92:cr=191", "-c:v", "libx264")
    plan = timeline(video(clip("v", 0, 0.1)), assets={"a": "a.mp4"}, size=(1280, 720))
    reference = still(plan, tmp_path, 0)
    work = FilmWork(tmp_path)
    cuts = direct_cuts(plan, tmp_path.joinpath, work)
    part, = encode_cuts(cuts, plan.output, work, None, lambda _: None)
    assert probe(part, "stream=color_range,color_space,color_transfer,color_primaries") == ["tv", "bt709", "bt709", "bt709"]
    # 两份视频交给同一浏览器解码，避免把 FFmpeg 8 和 Chromium 的 RGB 取整差算成导出误差。
    exported = timeline(video(clip("result", 0, 0.1)), assets={"a": part.name}, size=(1280, 720))
    assert np.max(np.abs(still(exported, tmp_path, 0) - reference)) <= 3


def test_default_sequence_is_eligible(tmp_path: Path) -> None:
    """实际新建序列和片段的默认参数也允许直接编码。"""
    from app.core.db import SessionLocal
    from app.domain.render import build_plan_for_sequence
    from tests.util import fresh_client, insert_asset

    _counter(tmp_path / "a.mp4")
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    project = client.post("/api/projects", json={"workspace_id": workspace, "name": "P"}).json()["id"]
    sequence = client.post("/api/sequences", json={
        "workspace_id": workspace, "project_id": project, "name": "S", "width": 320, "height": 180, "fps": 10,
    }).json()
    track = next(track["id"] for track in sequence["tracks"] if track["kind"] == "video")
    asset = insert_asset(workspace, kind="video", name="a", file_key="a.mp4", media_info={"duration": 2})
    client.post(f"/api/sequences/{sequence['id']}/clips", json={
        "track_id": track, "asset_id": asset, "timeline_start": 0, "src_in": 0, "src_out": 1,
    }).raise_for_status()
    with SessionLocal() as db:
        plan = build_plan_for_sequence(db, sequence["id"])
    assert direct_cuts(plan, tmp_path.joinpath, FilmWork(tmp_path))
