"""剪口采样、预览基准复用和画质度量。无须浏览器、视频编码器或项目素材。"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import render
from preview import OutputSettings, _check_timing, _frames, _metrics, _plan, _references

OUTPUT = OutputSettings(width=1920, height=1080, fps=30)


def test_jump_cuts_reorder_sources_and_sound_on_the_same_timeline() -> None:
    plan = _plan(seconds=15, output=OUTPUT, layers=True, jump_cuts=True)
    assert plan.timeline_duration == 15
    assert _frames(plan) == [0, 75, 149, 150, 225, 299, 300, 375, 449]
    intervals = [(0, 10, 15), (5, 5, 10), (10, 0, 5)]
    for track in plan.picture.sequence["tracks"][:2]:
        assert [(c["timeline_start"], c["src_in"], c["src_out"]) for c in track["clips"]] == intervals
    assert [(s.start, s.source.src_in, s.source.src_out) for s in plan.sounds] == intervals
    assert all(sound.track_id == "cuts" for sound in plan.sounds)


def test_export_reuses_input_and_probes_before_timing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    source, outputs = tmp_path / "fixture.mp4", tmp_path / "runs"
    source.write_bytes(b"original")
    events = []
    ticks = iter([0, 1, 2, 4])

    def now():
        events.append("clock")
        return next(ticks)

    def export(plan, resolve, target):
        assert resolve("source.mp4") == source
        assert plan.sounds[0].source.src_in == 5
        events.append("render")
        target.write_bytes(b"completed")

    monkeypatch.setattr(render, "time", SimpleNamespace(perf_counter=now))
    monkeypatch.setattr(render, "decodable_codecs", lambda: events.append("decode"))
    monkeypatch.setattr(render, "choose_hardware_encoder", lambda *_: events.append("encode"))
    monkeypatch.setattr(render, "render_film", export)
    monkeypatch.setattr(sys, "argv", [
        "render.py", "--source", str(source), "--output-dir", str(outputs), "--seconds", "10", "--jump-cuts",
    ])
    render.main()
    assert events == ["decode", "encode", "clock", "render", "clock", "clock", "render", "clock"]
    stats = json.loads(capsys.readouterr().out)
    assert stats["wall_seconds"] == 1.5 and stats["runs"] == [1, 2]
    assert stats["ffmpeg_encoder_candidate"] == "libx264"
    assert sorted(path.name for path in outputs.iterdir()) == ["out-0.mp4", "out-1.mp4"]
    (outputs / "out-0.mp4").write_bytes(b"save")
    with pytest.raises(SystemExit):
        render.main()
    assert (outputs / "out-0.mp4").read_bytes() == b"save"
    assert source.read_bytes() == b"original"


def test_presentation_timestamps_may_be_reordered_but_not_duplicated(monkeypatch: pytest.MonkeyPatch) -> None:
    plan = _plan(seconds=0.1, output=OUTPUT, layers=False)
    pts = [0, 2 / 30, 1 / 30]

    def probe(*_):
        return json.dumps({
            "streams": [{"width": 1920, "height": 1080}],
            "packets": [{"pts_time": t} for t in pts],
        })

    monkeypatch.setattr("preview.subprocess.check_output", probe)
    _check_timing(plan, Path("export.mp4"))
    pts[1] = pts[2]
    with pytest.raises(ValueError, match="时间戳"):
        _check_timing(plan, Path("export.mp4"))


def test_identical_images_and_a_one_channel_change() -> None:
    # 非 8 的倍数也要计入边缘。只让红色从 255 变到 0,防止 RGB 被当单通道或 uint8 下溢。
    black = np.zeros((9, 11, 3), dtype=np.uint8)
    red = black.copy()
    red[:, :, 0] = 255
    assert _metrics(red, red) == {"rmse_rgb": 0, "ssim_y": 1}
    result = _metrics(black, red)
    assert result["rmse_rgb"] == pytest.approx(255 / np.sqrt(3))
    assert result["ssim_y"] == pytest.approx(0.01**2 / (0.2126**2 + 0.01**2))
    red[:-1, :, 0] = 0
    assert _metrics(black, red)["ssim_y"] < 1


def test_reference_reuse_requires_identical_source_and_scene(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source, refs = tmp_path / "source.mp4", tmp_path / "refs"
    source.write_bytes(b"first")
    plan = _plan(seconds=10, output=OUTPUT, layers=False, jump_cuts=True)
    frames = _frames(plan)
    captures = []
    monkeypatch.setattr("preview._capture", lambda *args: captures.append(args))
    _references(plan, source, frames, refs)
    _references(plan, source, frames, refs)
    assert len(captures) == 1
    with pytest.raises(ValueError, match="不匹配"):
        _references(_plan(seconds=10, output=OUTPUT, layers=True, jump_cuts=True), source, frames, refs)
    source.write_bytes(b"second")
    with pytest.raises(ValueError, match="不匹配"):
        _references(plan, source, frames, refs)
