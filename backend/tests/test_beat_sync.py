"""画面踩没踩在拍子上(app/media/beat_sync):用合成的鼓点,拍子在哪一秒是已知的。"""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
import pytest

from app.media.beat_sync import beat_sync
from app.media.listening.rhythm import rhythm
from app.media.listening.spectrum import spectrum
from app.media.render_plan import build_render_plan

RATE = 44_100


def _drums(seconds: float, bpm: float, first: float, rate: int = RATE) -> np.ndarray:
    """一个持续的音加鼓点,每四拍一下重的。"""
    rng = np.random.default_rng(3)
    sound = 0.05 * np.sin(2 * np.pi * 220 * np.arange(int(rate * seconds)) / rate)
    for index, beat in enumerate(np.arange(first, seconds - 0.1, 60 / bpm)):
        at = int(beat * rate)
        sound[at : at + 1500] += (0.5 if index % 4 == 0 else 0.2) * rng.standard_normal(1500) * np.exp(-np.arange(1500) / 400)
    return sound


@pytest.fixture()
def music(tmp_path: Path) -> Path:
    path = tmp_path / "music.wav"
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes((np.clip(_drums(24, 120, 0.2), -1, 1) * 32767).astype("<i2").tobytes())
    return path


def _plan(clips: list[dict], titles: list[dict], audio: dict):
    return build_render_plan(
        sequence_id="s", revision=1, width=1920, height=1080, fps=30, clips=clips, text_overlays=titles,
        audio_clips=[{"id": "m", "asset_id": "music", "timeline_start": 0.0, **audio}],
        assets={"picture": {"file_key": "picture.mp4"}, "music": {"file_key": "music.wav"}},
    )


def _cut(clip_id: str, start: float, end: float) -> dict:
    return {"id": clip_id, "asset_id": "picture", "timeline_start": start, "src_in": 0.0, "src_out": end - start}


@pytest.mark.parametrize(("bpm", "first"), [(120, 0.2), (97, 0.31), (128.5, 0.1), (75, 0.4)])
def test_every_beat_is_located_to_within_a_frame_even_after_a_minute(bpm: float, first: float) -> None:
    heard = rhythm(spectrum(_drums(60, bpm, first, 22_050).astype(np.float32)))
    assert heard.bpm == pytest.approx(bpm, abs=0.2)
    assert heard.first_beat is not None and heard.beat_seconds is not None
    count = round((58 - first) * bpm / 60)
    assert heard.first_beat + count * heard.beat_seconds == pytest.approx(first + count * 60 / bpm, abs=1 / 30)


def test_accents_are_the_heavy_hits() -> None:
    heard = rhythm(spectrum(_drums(20, 120, 0.2, 22_050).astype(np.float32)))
    assert heard.accents
    assert all(min(abs(one.time - heavy) for heavy in np.arange(0.2, 20, 2)) < 0.04 for one in heard.accents if one.strength > 0.9)


def test_off_beat_moments_say_by_how_much_and_long_still_stretches_are_listed(music: Path) -> None:
    title = {"id": "t", "timeline_start": 4.4, "src_in": 0.0, "src_out": 2.0, "text_override": "标题",
             "effects": {"text_animation": {"in": {"id": "typewriter", "duration": 1.0}}}}
    plan = _plan([_cut("a", 0, 4.2), _cut("b", 4.2, 12)], [title], {"src_in": 0.0, "src_out": 12.0})
    [report] = beat_sync(plan, lambda _key: music)
    assert (report["moments"], report["on_beat"]) == (2, 1)
    assert [(one["clip_id"], one["kind"]) for one in report["off_beat"]] == [("t", "title")], "逐字出现的标题只算进场那一下"
    assert report["off_beat"][0]["by"] == pytest.approx(0.2, abs=0.04)
    assert [(one["from"], one["to"]) for one in report["nothing_new"]] == [(0, 4.2), (4.4, 12)]


def test_beats_follow_the_music_clip_when_it_is_moved_and_trimmed(music: Path) -> None:
    """配乐从自己的第 1 秒开始用、放在时间线第 3 秒:素材里 1.2 秒那一拍落在时间线 3.2 秒。"""
    plan = _plan([_cut("a", 0, 5.2), _cut("b", 5.2, 14)], [], {"timeline_start": 3.0, "src_in": 1.0, "src_out": 12.0})
    [report] = beat_sync(plan, lambda _key: music)
    assert report["first_beat"] == pytest.approx(3.2, abs=0.04)
    assert report["off_beat"] == []


def test_short_sounds_are_effects_not_music(music: Path) -> None:
    assert beat_sync(_plan([_cut("a", 0, 5)], [], {"src_in": 0.0, "src_out": 3.0}), lambda _key: music) == []
