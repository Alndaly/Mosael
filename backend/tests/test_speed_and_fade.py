from __future__ import annotations

from pathlib import Path

from app.media.render_executor import build_ffmpeg_command
from app.media.render_plan import build_render_plan
from tests.util import fresh_client, create_asset

ASSETS = {"a1": {"file_key": "media/a.mp4"}}


def base_clip(**overrides) -> dict:
    clip = {"id": "c1", "asset_id": "a1", "timeline_start": 0, "src_in": 0, "src_out": 8}
    clip.update(overrides)
    return clip


def test_speed_shortens_segment_duration() -> None:
    plan = build_render_plan(
        sequence_id="s", revision=1, width=640, height=360, fps=30,
        clips=[base_clip(speed=2.0)], assets=ASSETS,
    )
    assert plan.video_segments[0].duration == 4.0
    assert plan.timeline_duration == 4.0


def test_fades_clamped_to_clip_duration() -> None:
    plan = build_render_plan(
        sequence_id="s", revision=1, width=640, height=360, fps=30,
        clips=[base_clip(src_out=2, effects={"fade_in": 3.0, "fade_out": 3.0})], assets=ASSETS,
    )
    segment = plan.video_segments[0]
    assert segment.fade_in == segment.fade_out == 1.0


def test_base_clip_gain_and_mute(monkeypatch) -> None:
    """A video-track clip's own audio is mixable: gain → volume filter; muted → silence."""
    monkeypatch.setattr(
        "app.media.render_executor.probe_has_audio_many", lambda paths: {p: True for p in paths}
    )
    plan = build_render_plan(
        sequence_id="s", revision=1, width=640, height=360, fps=30,
        clips=[base_clip(src_out=4, effects={}, gain=0.5)], assets=ASSETS,
    )
    assert plan.video_segments[0].gain == 0.5
    cmd = " ".join(build_ffmpeg_command(plan, lambda key: Path("/tmp") / key, Path("/tmp/o.mp4")))
    assert "volume=0.5," in cmd

    muted = build_render_plan(
        sequence_id="s", revision=1, width=640, height=360, fps=30,
        clips=[base_clip(src_out=4, muted=True)], assets=ASSETS,
    )
    cmd2 = " ".join(build_ffmpeg_command(muted, lambda key: Path("/tmp") / key, Path("/tmp/o.mp4")))
    assert "anullsrc" in cmd2  # muted video clip → silent base segment


def test_video_and_audio_fades_are_independent() -> None:
    plan = build_render_plan(
        sequence_id="s", revision=1, width=640, height=360, fps=30,
        clips=[base_clip(src_out=8, effects={
            "video_fade_in": 1.5, "video_fade_out": 0.0, "fade_in": 0.0, "fade_out": 2.0,
        })], assets=ASSETS,
    )
    segment = plan.video_segments[0]
    assert (segment.video_fade_in, segment.video_fade_out) == (1.5, 0.0)  # picture fade
    assert (segment.fade_in, segment.fade_out) == (0.0, 2.0)  # audio fade, unrelated


def test_ffmpeg_command_contains_speed_and_fades(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.media.render_executor.probe_has_audio_many", lambda paths: {p: True for p in paths}
    )
    # Picture fade (video_fade_*) and audio fade (fade_*) are independent — use different
    # lengths to prove the picture `fade` filter and `afade` don't share a value.
    plan = build_render_plan(
        sequence_id="s", revision=1, width=640, height=360, fps=30,
        clips=[base_clip(speed=3.0, effects={
            "video_fade_in": 0.5, "video_fade_out": 0.5, "fade_in": 0.3, "fade_out": 0.3,
        })], assets=ASSETS,
    )
    command = " ".join(build_ffmpeg_command(plan, lambda key: Path("/tmp") / key, Path("/tmp/out.mp4")))
    assert "(PTS-0.0/TB)/3.0" in command  # 以 trim 起点为 0(见 _video_from)
    assert "atempo=2.0,atempo=1.5" in command
    assert "fade=t=in:st=0:d=0.5" in command  # picture fade uses video_fade_in
    # 8s source at 3x → 2.666667s; picture fade out starts at duration - 0.5
    assert "fade=t=out:st=2.166667:d=0.5" in command
    assert "afade=t=in:st=0:d=0.3" in command  # audio fade uses the separate fade_in
    assert "afade=t=out:st=2.366667:d=0.3" in command


def test_set_clip_speed_api_with_undo() -> None:
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()
    project = client.post("/api/projects", json={"workspace_id": ws["id"], "name": "P"}).json()
    asset = create_asset(client, {"workspace_id": ws["id"], "project_id": project["id"], "kind": "video", "name": "S",
              "file_key": "media/s.mp4", "media_info": {"duration": 10}})
    sequence = client.post(
        "/api/sequences", json={"workspace_id": ws["id"], "project_id": project["id"], "name": "Main"}
    ).json()
    track = next(t for t in sequence["tracks"] if t["kind"] == "video")
    state = client.post(
        f"/api/sequences/{sequence['id']}/clips",
        json={"track_id": track["id"], "asset_id": asset["id"], "timeline_start": 0, "src_in": 0, "src_out": 8},
    ).json()
    clip = next(t for t in state["tracks"] if t["kind"] == "video")["clips"][0]

    state = client.patch(f"/api/sequences/{sequence['id']}/clips/{clip['id']}/speed", json={"speed": 2.0}).json()
    updated = next(t for t in state["tracks"] if t["kind"] == "video")["clips"][0]
    assert updated["speed"] == 2.0

    assert client.patch(
        f"/api/sequences/{sequence['id']}/clips/{clip['id']}/speed", json={"speed": 9.0}
    ).status_code == 422

    undone = client.post(f"/api/sequences/{sequence['id']}/undo").json()
    assert next(t for t in undone["tracks"] if t["kind"] == "video")["clips"][0]["speed"] == 1.0


def test_audio_overlay_fades_in_command(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.media.render_executor.probe_has_audio_many", lambda paths: {p: True for p in paths}
    )
    plan = build_render_plan(
        sequence_id="s", revision=1, width=640, height=360, fps=30,
        clips=[base_clip()], assets={**ASSETS, "a2": {"file_key": "media/b.m4a"}},
        audio_clips=[{"id": "c2", "asset_id": "a2", "timeline_start": 1, "src_in": 0, "src_out": 4,
                      "gain": 0.8, "effects": {"fade_out": 1.0}}],
    )
    command = " ".join(build_ffmpeg_command(plan, lambda key: Path("/tmp") / key, Path("/tmp/out.mp4")))
    assert "afade=t=out:st=3.0:d=1.0" in command


def _cmd_for_fill(fill_mode: str, monkeypatch) -> str:
    monkeypatch.setattr(
        "app.media.render_executor.probe_has_audio_many", lambda paths: {p: True for p in paths}
    )
    from app.media.render_executor import build_ffmpeg_command
    from pathlib import Path as _P
    plan = build_render_plan(
        sequence_id="s", revision=1, width=1080, height=1920, fps=30,
        clips=[base_clip()], assets=ASSETS, fill_mode=fill_mode,
    )
    return " ".join(build_ffmpeg_command(plan, lambda k: _P("/media") / k, _P("/out.mp4")))


def test_fill_mode_cover_crops(monkeypatch) -> None:
    cmd = _cmd_for_fill("cover", monkeypatch)
    assert "force_original_aspect_ratio=increase" in cmd and "crop=1080:1920" in cmd


def test_fill_mode_contain_letterboxes(monkeypatch) -> None:
    cmd = _cmd_for_fill("contain", monkeypatch)
    assert "force_original_aspect_ratio=decrease" in cmd and "pad=1080:1920" in cmd


def test_fill_mode_blur_has_blurred_background(monkeypatch) -> None:
    cmd = _cmd_for_fill("blur", monkeypatch)
    assert "gblur" in cmd and "split=2" in cmd


def test_upper_tracks_keep_speed_and_all_visual_effects(monkeypatch):
    monkeypatch.setattr("app.media.render_executor.probe_has_audio_many", lambda paths: {p: True for p in paths})
    clip = base_clip(id="upper", timeline_start=2, speed=2, effects={
        "look": {"id": "bw", "intensity": 1.0}, "color": {"brightness": 0.3, "lut": "lut1"},
        "video_fade_in": 0.5, "video_fade_out": 1,
    })
    plan = build_render_plan(sequence_id="s", revision=1, width=320, height=180, fps=30,
        clips=[base_clip(src_out=1)], overlay_clips=[clip], audio_clips=[clip], assets=ASSETS,
        luts={"lut1": "test.cube"})
    upper = plan.overlays[0]
    assert upper.duration == plan.audio_overlays[0].duration == 4
    assert upper.speed == plan.audio_overlays[0].speed == 2
    assert upper.look_grade == (("contrast", 0.1), ("saturation", -1.0))
    assert upper.grade == (("brightness", 0.3),) and upper.lut == "test.cube"
    assert plan.timeline_duration == 6
    cmd = build_ffmpeg_command(plan, lambda key: Path("/tmp") / key, Path("/tmp/o.mp4"), force_software=True)
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "(PTS-0.0/TB)/2.0" in graph and "atempo=2.0" in graph
    assert "saturation=0.000" in graph and "lut3d=" in graph
    assert graph.index("saturation=0.000") < graph.index("brightness=0.300")
    assert "fade=t=out:st=3.0:d=1.0" in graph
    assert graph.index("fade=t=out:st=3.0:d=1.0") < graph.index("setpts=round(PTS+2.0/TB)")


def test_subtitle_tail_extends_picture_and_audio():
    plan = build_render_plan(sequence_id="s", revision=1, width=320, height=180, fps=30,
        clips=[base_clip(src_out=1)], assets=ASSETS,
        subtitle_clips=[{"id": "sub", "timeline_start": 2, "src_in": 0, "src_out": 3, "text_override": "tail"}])
    assert plan.timeline_duration == 5
    assert plan.video_segments[-1].kind == "gap" and plan.video_segments[-1].duration == 4
