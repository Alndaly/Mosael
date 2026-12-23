"""画一整条片子的过程(media/film/render):进度、取消、硬件编码器不行时改走软件、成败都不留东西、各种格式。"""

from __future__ import annotations

import json
import re
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.domain.render import aigc_metadata
from app.media import video_encoding
from app.media.film import render as film_render
from app.media.film.render import (
    PHASE_ENCODE,
    PHASE_FALLBACK,
    PHASE_FINALIZE,
    PHASE_PREPARE,
    PHASE_REENCODE,
    RenderProgress,
    RenderWatch,
    render_film,
    split_frames,
)
from app.media.film.work import FilmWork, RenderExecutionError
from app.media.render_plan import OutputSettings, RenderPlan, frame_count
from tests.film_timeline import audio, clip, draws_film, film, frame_times, frames, make, picture, probe, sound, subtitles, timeline, video


def _plan(folder: Path, seconds: float = 1.0, **output) -> RenderPlan:
    """一张图,一条声音,一句字幕。"""
    picture(folder / "a.png", (200, 40, 40))
    make(folder / "a.wav", "-f", "lavfi", "-i", "sine=f=440:d=2,volume=4")
    return timeline(
        video(clip("p", 0, seconds, asset_id="p")), audio(clip("s", 0, min(seconds, 2), asset_id="s")),
        subtitles(clip("t", 0, seconds, text_override="字幕")), assets={"p": "a.png", "s": "a.wav"}, **output,
    )


# ---- 分几截画 ----

def test_the_parts_cover_every_frame_once() -> None:
    for total in (1, 59, 60, 119, 120, 1801):
        parts = split_frames(total, 3)
        assert [frame for first, last in parts for frame in range(first, last)] == list(range(total))
        assert len(parts) <= 3 and (len(parts) == 1 or min(last - first for first, last in parts) >= 59)


def test_the_last_bit_of_a_frame_gets_a_frame() -> None:
    plan = timeline(video(clip("t", 0, 1.01, text_override="字")), fps=10)
    assert frame_count(plan) == 11
    assert frame_count(timeline(video(clip("t", 0, 1.0, text_override="字")), fps=10)) == 10


@pytest.mark.parametrize("fps", [24, 25, 29.97, 30, 50, 59.94, 60])
def test_rounding_duration_to_microseconds_never_adds_a_frame(fps: float) -> None:
    for count in range(180, 191):
        exact = timeline(video(clip("t", 0, count / fps, text_override="字")), fps=fps)
        partial = timeline(video(clip("t", 0, count / fps + 0.000002, text_override="字")), fps=fps)
        assert frame_count(exact) == count
        assert frame_count(partial) == count + 1


# ---- 过程 ----

@draws_film
def test_phases_and_progress_are_reported(tmp_path: Path) -> None:
    phases: list[str] = []
    seen: list[RenderProgress] = []
    render_film(_plan(tmp_path, 5, fps=30), lambda key: tmp_path / key, tmp_path / "o.mp4", RenderWatch(phases.append, seen.append))
    assert phases == [PHASE_PREPARE, PHASE_ENCODE, PHASE_FINALIZE]
    assert [one.fraction for one in seen] == sorted(one.fraction for one in seen) and seen[-1].fraction == 1
    assert seen[-1].speed > 0 and seen[-1].eta_seconds == 0


@draws_film
@pytest.mark.parametrize("when", [PHASE_PREPARE, PHASE_ENCODE])
def test_cancelling_stops_it_and_leaves_nothing(tmp_path: Path, when: str) -> None:
    """取消就是停掉这次起的所有东西:不等画完,不当成失败,也不留半截文件。"""
    plan = _plan(tmp_path, 60, fps=60)
    target = tmp_path / "out" / "o.mp4"
    target.parent.mkdir()
    works: list[FilmWork] = []
    timers: list[threading.Timer] = []

    def on_phase(phase: str) -> None:
        if phase == when:
            timers.append(threading.Timer(0.3, works[0].kill))
            timers[0].start()

    with pytest.raises(RenderExecutionError) as caught:
        render_film(plan, lambda key: tmp_path / key, target, RenderWatch(on_phase, on_start=works.append))
    assert caught.value.key == "renderErr_cancelled"
    assert list(target.parent.iterdir()) == []


@draws_film
def test_a_failed_export_leaves_nothing_and_says_which_file(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    (tmp_path / "a.wav").write_bytes(b"broken")
    target = tmp_path / "out" / "o.mp4"
    target.parent.mkdir()
    with pytest.raises(RenderExecutionError) as caught:
        render_film(plan, lambda key: tmp_path / key, target)
    assert caught.value.key == "renderErr_unreadableSource" and "a.wav" in str(caught.value)
    assert list(target.parent.iterdir()) == []


@draws_film
def test_two_exports_of_one_timeline_do_not_mix(tmp_path: Path) -> None:
    """同一条时间线同时导出两份(不同尺寸):各写各的中转,谁也不碰谁。"""
    plans = {"big": _plan(tmp_path, 2, fps=30), "small": _plan(tmp_path, 2, fps=30, width=160, height=90)}
    failures: list[BaseException] = []

    def export(name: str) -> None:
        try:
            render_film(plans[name], lambda key: tmp_path / key, tmp_path / f"{name}.mp4")
        except BaseException as error:  # noqa: BLE001 — 带回主线程里报
            failures.append(error)

    threads = [threading.Thread(target=export, args=(name,)) for name in plans]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not failures
    assert frames(tmp_path / "big.mp4").shape == (60, 180, 320, 3) and frames(tmp_path / "small.mp4").shape == (60, 90, 160, 3)
    assert not list(tmp_path.glob("film-*"))


# ---- 硬件编码器 ----

@draws_film
def test_an_encoder_that_dies_halfway_is_replaced_by_software(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """自检过了、真编到一半才不行(显卡被别的程序占满):改用软件从头再画一遍,不让导出失败。"""
    monkeypatch.setattr(film_render, "choose_hardware_encoder", lambda output, seconds: "h264_unavailable_hw")
    phases: list[str] = []
    render_film(_plan(tmp_path), lambda key: tmp_path / key, tmp_path / "o.mp4", RenderWatch(on_phase=phases.append))
    assert phases == [PHASE_PREPARE, PHASE_ENCODE, PHASE_FALLBACK, PHASE_FINALIZE]
    assert len(frames(tmp_path / "o.mp4")) == 10


def _encoder(monkeypatch: pytest.MonkeyPatch, name: str | None) -> None:
    monkeypatch.setattr(settings, "hw_encode", True)
    monkeypatch.setattr(video_encoding, "_available_hw_encoder", lambda: name)


def test_hardware_is_used_only_where_it_pays(monkeypatch: pytest.MonkeyPatch) -> None:
    _encoder(monkeypatch, "h264_videotoolbox")
    monkeypatch.setattr(video_encoding, "_hw_encoder_works", lambda encoder, output: True)
    chosen = video_encoding.choose_hardware_encoder
    standard = OutputSettings(width=64, height=36, fps=10, crf=20)
    assert chosen(standard, 60) == "h264_videotoolbox"
    assert chosen(OutputSettings(width=64, height=36, fps=10, crf=18), 60) is None, "「高画质」要的是画质"
    assert chosen(standard, 10) is None, "短片硬件开会话的开销抵掉了它的速度"
    assert chosen(OutputSettings(width=64, height=36, fps=10, container="webm"), 60) is None, "webm 装不了 H.264"
    monkeypatch.setattr(settings, "hw_encode", False)
    assert chosen(standard, 60) is None


def test_an_encoder_that_cannot_start_is_found_out_beforehand(monkeypatch: pytest.MonkeyPatch) -> None:
    """列表里有它、开编那一刻才失败(没显卡的 NVENC):先用小样试,不等整条画了一半才知道。"""
    _encoder(monkeypatch, "h264_unavailable_hw")
    assert video_encoding.choose_hardware_encoder(OutputSettings(width=64, height=36, fps=10), 60) is None
    _encoder(monkeypatch, None)
    assert video_encoding.choose_hardware_encoder(OutputSettings(width=64, height=36, fps=10), 60) is None


def _value(arguments: list[str], flag: str) -> str:
    return arguments[arguments.index(flag) + 1]


def test_each_encoder_gets_the_settings_it_understands() -> None:
    standard = OutputSettings(width=1920, height=1080, fps=30, crf=20)
    software = video_encoding.video_encode_args(standard, None)
    assert (_value(software, "-c:v"), _value(software, "-crf")) == ("libx264", "20")
    webm = video_encoding.video_encode_args(OutputSettings(width=64, height=36, fps=30, crf=20, container="webm"), None)
    assert (_value(webm, "-c:v"), _value(webm, "-crf"), _value(webm, "-b:v")) == ("libvpx-vp9", "30", "0")
    for encoder in video_encoding._HW_ENCODER_PRIORITY:
        arguments = video_encoding.video_encode_args(standard, encoder)
        assert _value(arguments, "-c:v") == encoder and _value(arguments, "-pix_fmt") == "yuv420p" and "-crf" not in arguments
        assert ("-b:v" in arguments) is (encoder != "h264_videotoolbox"), "VideoToolbox 按恒定质量,其余按码率"


def test_the_bitrate_follows_size_frame_rate_and_quality() -> None:
    def kbps(width: int = 1920, height: int = 1080, fps: float = 30, crf: int = 20) -> int:
        return video_encoding.target_bitrate_kbps(OutputSettings(width=width, height=height, fps=fps, crf=crf))

    assert 5000 <= kbps() <= 7500
    assert kbps(3840, 2160) > kbps() > kbps(1280, 720) and kbps(fps=60) > kbps()
    assert kbps(crf=26) == pytest.approx(kbps() / 2, rel=0.05)
    assert kbps(64, 64, 1, 51) >= 500 and kbps(7680, 4320, 60, 0) <= 120_000


def test_videotoolbox_tiers_are_what_they_say(tmp_path: Path) -> None:
    """真编一遍:硬件「标准」「体积小」都不比软件的同一档差。"""
    output = OutputSettings(width=640, height=360, fps=30, crf=20)
    if not video_encoding._hw_encoder_works("h264_videotoolbox", output):
        pytest.skip("这台机器没有能用的 VideoToolbox(-q:v 只有 Apple Silicon 认)")
    make(tmp_path / "a.mp4", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=6", "-vf", "noise=alls=12:allf=t", "-crf", "8", "-pix_fmt", "yuv420p")

    def likeness(crf: int, hardware: str | None) -> float:
        tier = OutputSettings(width=640, height=360, fps=30, crf=crf)
        make(tmp_path / "o.mp4", "-i", str(tmp_path / "a.mp4"), *video_encoding.video_encode_args(tier, hardware))
        told = subprocess.run(
            [settings.ffmpeg, "-i", str(tmp_path / "o.mp4"), "-i", str(tmp_path / "a.mp4"), "-lavfi", "[0:v][1:v]ssim", "-f", "null", "-"],
            capture_output=True, text=True, check=True,
        ).stderr
        return float(re.findall(r"All:(\S+)", told)[-1])

    for crf in (20, 26):
        assert likeness(crf, "h264_videotoolbox") >= likeness(crf, None) - 0.002


# ---- 格式 ----

@draws_film
@pytest.mark.parametrize(("container", "codecs"), [("mp4", ["h264", "aac"]), ("mov", ["h264", "aac"]), ("webm", ["vp9", "opus"])])
def test_video_formats(tmp_path: Path, container: str, codecs: list[str]) -> None:
    made = film(_plan(tmp_path, 3, fps=30, container=container), tmp_path)
    assert probe(made, "stream=codec_name") == codecs
    assert float(probe(made, "format=duration")[0]) == pytest.approx(3, abs=0.05)
    assert len(frames(made)) == 90 and len(sound(made)) == pytest.approx(3 * 48000, abs=2500)


@pytest.mark.parametrize(("container", "codec"), [("mp3", "mp3"), ("wav", "pcm_s16le"), ("m4a", "aac")])
def test_sound_only_formats_need_no_browser(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, container: str, codec: str) -> None:
    monkeypatch.setattr(film_render, "open_film_page", lambda: pytest.fail("只导出声音不用起浏览器"))
    assert probe(film(_plan(tmp_path, container=container), tmp_path), "stream=codec_name") == [codec]


@draws_film
def test_the_ai_mark_in_the_metadata_survives_remuxing(tmp_path: Path) -> None:
    """平台转码、用户自己 `ffmpeg -c copy` 一遍,标准键里的标识都还在。"""
    made = film(_plan(tmp_path, metadata=aigc_metadata(SimpleNamespace(id="seq-1", revision=7))), tmp_path)

    def mark(file: Path) -> dict:
        tags = json.loads(subprocess.run(
            [settings.ffprobe, "-v", "error", "-show_entries", "format_tags", "-of", "json", str(file)], check=True, capture_output=True,
        ).stdout)["format"]["tags"]
        return json.loads(tags["comment"])["AIGC"]

    assert mark(made)["ProduceID"] == "seq-1:7"
    for name, codec in (("remux.mp4", ["-c", "copy"]), ("remux.mov", ["-c", "copy"]), ("again.mp4", ["-c:v", "libx264"])):
        make(tmp_path / name, "-i", str(made), *codec)
        assert mark(tmp_path / name)["Label"] == "1"


def test_single_pass_is_only_for_calibrated_hardware_and_quality() -> None:
    def qp(crf: int = 20, hardware: str | None = "h264_videotoolbox", container: str = "mp4") -> int | None:
        output = OutputSettings(width=1920, height=1080, fps=30, crf=crf, container=container)
        return video_encoding.final_avc_quantizer(output, hardware)

    assert qp() == qp(container="mov") == 24
    assert qp(18) is qp(26) is qp(21) is qp(hardware=None) is qp(hardware="h264_nvenc") is qp(container="webm") is None


def test_final_avc_uses_the_timeline_clock_and_never_reencodes(tmp_path: Path) -> None:
    """Annex B 里的帧率不能决定播放速度,逐包指定时间。"""
    plan = timeline(video(clip("t", 0, 1, text_override="字")), fps=30)
    stream = tmp_path / "page.h264"
    make(stream, "-f", "lavfi", "-i", "testsrc2=s=320x180:r=24", "-frames:v", "30", "-c:v", "libx264", "-bf", "0")
    target = tmp_path / "part.mp4"
    command = film_render._encode_command(plan, "final-h264", "h264_videotoolbox", target)
    assert _value(command, "-c:v") == "copy" and "-vf" not in command
    subprocess.run(command, input=stream.read_bytes(), check=True)
    assert probe(target, "stream=nb_frames,duration") == ["1.000000", "30"]


@draws_film
def test_failed_single_pass_retries_all_parts_with_the_regular_encoder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.media.film.page import FilmPage

    original = FilmPage.frame_format
    asked = []

    def unavailable(self: FilmPage, quantizer: int | None) -> str:
        asked.append(quantizer)
        if quantizer is not None:
            raise RenderExecutionError("renderErr_drawingFailed", reason="Unavailable")
        return original(self, quantizer)

    monkeypatch.setattr(FilmPage, "frame_format", unavailable)
    monkeypatch.setattr(film_render, "final_avc_quantizer", lambda output, hardware: 22)
    phases: list[str] = []
    target = tmp_path / "o.mp4"
    render_film(_plan(tmp_path), lambda key: tmp_path / key, target, RenderWatch(on_phase=phases.append))
    assert asked == [22, None]
    assert phases == [PHASE_PREPARE, PHASE_ENCODE, PHASE_REENCODE, PHASE_FINALIZE]
    assert len(frames(target)) == 10


@draws_film
def test_webcodecs_parts_play_at_the_project_rate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """单次编码、非整秒分段、MOV 封装。真浏览器出帧,检查所有剪口的时钟和画面标记。"""
    plan = _plan(tmp_path, 181 / 24, fps=24, container="mov")
    if not video_encoding._hw_encoder_works("h264_videotoolbox", plan.output):
        pytest.skip("需要 VideoToolbox")
    with film_render.open_film_page() as page:
        page.load(plan, {}, tmp_path.joinpath)
        try:
            page.frame_format(24)
        except RenderExecutionError as error:
            if "Hardware AVC quantizer unavailable" in error.stderr_tail:
                pytest.skip("此浏览器不能按量化参数编码")
            raise
    monkeypatch.setattr(film_render, "choose_hardware_encoder", lambda *_: "h264_videotoolbox")
    target = tmp_path / "clock.mov"
    phases = []
    render_film(plan, tmp_path.joinpath, target, RenderWatch(on_phase=phases.append))
    assert phases == [PHASE_PREPARE, PHASE_ENCODE, PHASE_FINALIZE]
    assert frame_times(target) == pytest.approx([frame / 24 for frame in range(181)], abs=1e-6)
    assert probe(target, "stream=codec_name") == ["h264", "aac"]
    assert probe(target, "stream=color_space,color_range")[:2] == ["tv", "bt709"]
