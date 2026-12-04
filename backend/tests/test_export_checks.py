"""导出自检(ADR 0117 §5):成片读完能给出流、黑场和响度,失败不会反过来把导出判失败。"""

from __future__ import annotations

import shutil
import subprocess

import pytest

from app.media.export_checks import check_export


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg required")
def test_自检读出流与黑场并把结果写成人能看的结论(tmp_path) -> None:
    video = tmp_path / "black.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=black:s=64x64:r=10:d=1",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=1:sample_rate=48000", "-shortest",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(video)],
        check=True, capture_output=True, timeout=30,
    )
    check = check_export(video)
    assert check.decode_ok is True
    assert check.duration and check.duration == pytest.approx(1, abs=0.2)
    assert {stream["codec_type"] for stream in check.streams} >= {"video", "audio"}
    assert check.black_spans and check.black_spans[0].start == pytest.approx(0, abs=0.2)
    assert "黑场" in check.summary
    assert check.loudness and "integrated_lufs" in check.loudness


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg required")
def test_只导声音时跳过黑场但仍测响度(tmp_path) -> None:
    audio = tmp_path / "tone.m4a"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.5:sample_rate=48000",
         "-c:a", "aac", str(audio)],
        check=True, capture_output=True, timeout=30,
    )
    check = check_export(audio, audio_only=True)
    assert check.decode_ok is True
    assert check.black_spans == []
    assert check.summary == "检查通过"
