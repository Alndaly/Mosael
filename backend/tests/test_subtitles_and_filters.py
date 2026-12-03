from __future__ import annotations


from fastapi.testclient import TestClient

from app.media.render_executor import _ASS_FONTSIZE_SCALE, build_ffmpeg_command
from app.media.render_plan import build_render_plan
from tests.util import fresh_client

ASSETS = {"a1": {"file_key": "media/a.mp4"}}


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


def test_plan_collects_subtitles_and_ass_burnin(tmp_path) -> None:
    plan = build_render_plan(
        sequence_id="s", revision=1, width=640, height=360, fps=30,
        clips=[{"id": "c1", "asset_id": "a1", "timeline_start": 0, "src_in": 0, "src_out": 8}],
        assets=ASSETS,
        subtitle_clips=[
            {"id": "t1", "asset_id": None, "timeline_start": 1, "src_in": 0, "src_out": 2, "text_override": "你好"},
            {"id": "t2", "asset_id": None, "timeline_start": 4, "src_in": 0, "src_out": 1.5, "text_override": "world"},
        ],
    )
    assert [(s.start, s.text) for s in plan.subtitles] == [(1.0, "你好"), (4.0, "world")]

    out = tmp_path / "out.mp4"
    command = " ".join(build_ffmpeg_command(plan, lambda key: tmp_path / key, out))
    assert "subtitles=filename=" in command
    ass = (tmp_path / "subtitles.ass").read_text(encoding="utf-8")  # 不给 workdir 时写在成片旁边
    assert "Dialogue: 0,0:00:01.00,0:00:03.00,Default" in ass and "你好" in ass


def test_subtitle_style_flows_into_ass(tmp_path) -> None:
    """subtitle_style → libass 回落的 Style 行(字号、不透明底框、加粗)与每一句的锚点(顶部锚点、离上边 10%)。"""
    plan = build_render_plan(
        sequence_id="s", revision=1, width=1920, height=1080, fps=30,
        clips=[{"id": "c1", "asset_id": "a1", "timeline_start": 0, "src_in": 0, "src_out": 4}],
        assets=ASSETS,
        subtitle_clips=[{"id": "t1", "asset_id": None, "timeline_start": 0, "src_in": 0, "src_out": 2, "text_override": "hi"}],
        subtitle_style={"font_size": 48, "color": "#ff0000", "box": {"color": "#000000", "opacity": 1.0},
                        "bold": True, "anchor": "top", "y": -0.8},
    )
    build_ffmpeg_command(plan, lambda key: tmp_path / key, tmp_path / "out.mp4")
    ass = (tmp_path / "subtitles.ass").read_text(encoding="utf-8")  # 不给 workdir 时写在成片旁边
    style_line = next(line for line in ass.splitlines() if line.startswith("Style: Default"))
    fields = style_line.split(",")
    assert fields[2] == f"{48 * _ASS_FONTSIZE_SCALE:g}"  # Fontsize（ASS 回退按此系数放大以对齐浏览器视觉字号)
    assert fields[3] == "&H000000FF"  # PrimaryColour = red, opaque
    assert fields[7] == "-1"  # Bold
    assert fields[15] == "3"  # BorderStyle = 不透明底框(box.opacity 1.0)
    assert fields[18] == "8"  # Alignment = 顶部居中
    outline = round(48 * _ASS_FONTSIZE_SCALE * 0.12)
    #: 锚点:水平居中、框的上沿在 10% 处(字比框往里收一个 outline)
    assert f"{{\\an8\\pos(960.0,{0.1 * 1080 + outline:.1f})}}hi" in ass


def test_look_in_plan_and_command_comes_before_the_manual_grade(tmp_path) -> None:
    """滤镜库那一级(ADR 0117 §1):按强度换算后进计划,命令里排在片段自己的调色之前;颗粒是一段 noise。"""
    plan = build_render_plan(
        sequence_id="s", revision=1, width=640, height=360, fps=30,
        clips=[{"id": "c1", "asset_id": "a1", "timeline_start": 0, "src_in": 0, "src_out": 8,
                "effects": {"look": {"id": "bw-soft", "intensity": 0.5}, "color": {"brightness": 0.3}}}],
        assets=ASSETS,
    )
    segment = plan.video_segments[0]
    assert segment.look_grade == (("contrast", -0.075), ("fade", 0.075), ("saturation", -0.5))
    assert segment.grain == 0.15
    command = " ".join(build_ffmpeg_command(plan, lambda key: tmp_path / key, tmp_path / "o.mp4"))
    assert "saturation=0.500" in command and "noise=alls=6:allf=t+u" in command
    assert command.index("saturation=0.500") < command.index("noise=alls") < command.index("brightness=0.300")


def test_zero_intensity_look_adds_nothing(tmp_path) -> None:
    plan = build_render_plan(
        sequence_id="s", revision=1, width=640, height=360, fps=30,
        clips=[{"id": "c1", "asset_id": "a1", "timeline_start": 0, "src_in": 0, "src_out": 8,
                "effects": {"look": {"id": "film-kodak", "intensity": 0}}}],
        assets=ASSETS,
    )
    segment = plan.video_segments[0]
    assert (segment.look_grade, segment.look_curves, segment.grain) == ((), (), 0.0)


def test_unknown_filter_preset_rejected() -> None:
    import pytest

    from app.media.render_plan import RenderPlanError

    with pytest.raises(RenderPlanError):
        build_render_plan(
            sequence_id="s", revision=1, width=640, height=360, fps=30,
            clips=[{"id": "c1", "asset_id": "a1", "timeline_start": 0, "src_in": 0, "src_out": 8,
                    "effects": {"look": {"id": "nope"}}}],
            assets=ASSETS,
        )


def grade_command(tmp_path, color: dict) -> str:
    plan = build_render_plan(
        sequence_id="s", revision=1, width=640, height=360, fps=30,
        clips=[{"id": "c1", "asset_id": "a1", "timeline_start": 0, "src_in": 0, "src_out": 8,
                "effects": {"color": color}}],
        assets=ASSETS,
    )
    return " ".join(build_ffmpeg_command(plan, lambda key: tmp_path / key, tmp_path / "o.mp4"))


def test_manual_grade_in_plan_and_command(tmp_path) -> None:
    plan = build_render_plan(
        sequence_id="s", revision=1, width=640, height=360, fps=30,
        clips=[{"id": "c1", "asset_id": "a1", "timeline_start": 0, "src_in": 0, "src_out": 8,
                "effects": {"color": {"brightness": 0.5, "contrast": -0.5, "saturation": 2.5}}}],
        assets=ASSETS,
    )
    assert dict(plan.video_segments[0].grade) == {"brightness": 0.5, "contrast": -0.5, "saturation": 1.0}
    command = " ".join(build_ffmpeg_command(plan, lambda key: tmp_path / key, tmp_path / "o.mp4"))
    assert "contrast=0.500" in command and "brightness=0.500" in command and "saturation=2.000" in command


def test_zero_grade_adds_no_filter(tmp_path) -> None:
    plan = build_render_plan(
        sequence_id="s", revision=1, width=640, height=360, fps=30,
        clips=[{"id": "c1", "asset_id": "a1", "timeline_start": 0, "src_in": 0, "src_out": 8}],
        assets=ASSETS,
    )
    command = " ".join(build_ffmpeg_command(plan, lambda key: tmp_path / key, tmp_path / "o.mp4"))
    assert "eq=" not in command and "curves=" not in command


def test_full_grade_field_mapping(tmp_path) -> None:
    # predecessor-project parity: every field family lands in its FFmpeg filter.
    command = grade_command(tmp_path, {
        "exposure": 0.4, "gamma": 0.2, "highlights": 0.5, "blacks": 0.5, "fade": 0.5,
        "temperature": 0.6, "tint": 0.5, "hue": 0.5, "vibrance": 0.5,
        "sharpen": 0.5, "vignette": 0.5,
    })
    assert "brightness=0.200" in command          # exposure folded into brightness factor
    assert "gamma=1.200" in command
    assert "curves=master=" in command            # highlights/blacks/fade tone curve
    assert "hue=h=90.0" in command
    assert "colortemperature=temperature=5000" in command
    assert "vibrance=intensity=1.000" in command
    assert "colorbalance=gm=-0.100" in command
    assert "unsharp=5:5:0.750" in command
    assert "vignette=angle=PI/12.000" in command


def test_lut3d_burned_in_after_grade(tmp_path) -> None:
    plan = build_render_plan(
        sequence_id="s", revision=1, width=640, height=360, fps=30,
        clips=[{"id": "c1", "asset_id": "a1", "timeline_start": 0, "src_in": 0, "src_out": 8,
                "effects": {"color": {"contrast": 0.2, "lut": "lut-1"}}}],
        assets=ASSETS,
        luts={"lut-1": "media/luts/w/lut-1/look.cube"},
    )
    assert plan.video_segments[0].lut == "media/luts/w/lut-1/look.cube"
    command = " ".join(build_ffmpeg_command(plan, lambda key: tmp_path / key, tmp_path / "o.mp4"))
    # lut3d appears, and after the eq= grade in the chain (creative LUT on top).
    assert "lut3d=file=" in command
    assert command.index("eq=") < command.index("lut3d=")


def test_unknown_lut_reference_rejected() -> None:
    import pytest

    from app.media.render_plan import RenderPlanError

    with pytest.raises(RenderPlanError):
        build_render_plan(
            sequence_id="s", revision=1, width=640, height=360, fps=30,
            clips=[{"id": "c1", "asset_id": "a1", "timeline_start": 0, "src_in": 0, "src_out": 8,
                    "effects": {"color": {"lut": "ghost"}}}],
            assets=ASSETS,
        )


def test_cube_parser_validates_size() -> None:
    import pytest

    from app.domain.luts import LutError, parse_cube_size

    good = "TITLE \"x\"\nLUT_3D_SIZE 2\n" + "\n".join(["0 0 0"] * 8)
    assert parse_cube_size(good) == 2

    with pytest.raises(LutError):
        parse_cube_size("# no size here\n0 0 0")
    with pytest.raises(LutError):
        parse_cube_size("LUT_1D_SIZE 16\n0 0 0")
    with pytest.raises(LutError):
        parse_cube_size("LUT_3D_SIZE 4\n0 0 0")  # far too few data rows
