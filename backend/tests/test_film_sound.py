"""成片里的声音(media/sound_mix):摆在哪一刻、多响、谁给谁让路。

多数用例只导出声音(wav):不用起浏览器,而且是无损的,能一个采样一个采样地看。声音走的是同一条混音命令,画面有没有都一样。
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import numpy as np
import pytest

from app.core.config import settings
from app.media.sound_mix import DUCK_GAIN, DUCK_RAMP, MASTER_CEILING, _filter_script_flag, mix_command
from tests.film_timeline import SAMPLE_RATE, audio, clip, draws_film, film, frames, loudness, make, sound, timeline, video

CONTRACT = Path(__file__).resolve().parents[2] / "contracts" / "audio-mix-cases.json"
#: Windows 上一条命令最长这么多个字符(CreateProcess 的上限)。
WINDOWS_COMMAND_LINE_LIMIT = 32767


def tone(target: Path, seconds: float, *, hertz: int = 440, loud: float = 0.2) -> None:
    """一条正弦,峰值 `loud`。扩展名是 mov 时带一条小黑画面(声音仍是无损的)。"""
    sine = ["-f", "lavfi", "-i", f"sine=f={hertz}:d={seconds}:r={SAMPLE_RATE},volume={8 * loud}", "-c:a", "pcm_s16le"]
    black = ["-f", "lavfi", "-i", f"color=black:s=64x36:r=10:d={seconds}"] if target.suffix == ".mov" else []
    make(target, *black, *sine)


def mixed(folder: Path, *tracks, assets: dict[str, str], **output) -> np.ndarray:
    return sound(film(timeline(*tracks, assets=assets, container="wav", **output), folder))


def strength(samples: np.ndarray, hertz: float, start: float, end: float) -> float:
    """[start, end) 这一段里 `hertz` 这个频率有多强。窗口取整数个周期,别的整数频率不会串进来。"""
    part = samples[round(start * SAMPLE_RATE):round(end * SAMPLE_RATE)]
    turns = np.exp(-2j * np.pi * hertz * np.arange(len(part)) / SAMPLE_RATE)
    return float(2 * abs(np.dot(part, turns)) / len(part))


# ---- 和预览同一份契约 ----

CASES = json.loads(CONTRACT.read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_the_mix_is_as_loud_as_the_contract_says(case: dict, tmp_path: Path) -> None:
    """同一份用例也喂给预览的 audioMix。所有声音同频同相,混出来多响就是各路增益之和。"""
    tone(tmp_path / "tone.wav", 8)
    tone(tmp_path / "base.mov", 4)
    def cut(one: dict, asset: str) -> dict:
        return clip("c", 0, 1, asset_id=asset) | {"src_in": 0, **{key: value for key, value in one.items() if key not in ("duck", "solo")}}

    tracks = [audio(cut(one, "tone"), duck=one.get("duck", False), solo=one.get("solo", False)) for one in case["clips"]]
    base = case.get("base")
    if base:
        tracks.append(video(cut({"id": "base", **base}, "base"), duck=base.get("duck", False), solo=base.get("solo", False)))
    #: 片长由它撑着,不出声。
    tracks.append(video(clip("black", 0, 4, asset_id="base", muted=True)))
    heard = mixed(tmp_path, *tracks, assets={"tone": "tone.wav", "base": "base.mov"})
    #: 单声道摊到两个声道,每边低 3 dB。
    unity = 0.2 / np.sqrt(2) / np.sqrt(2)
    for sample in case["samples"]:
        level = loudness(heard, sample["t"] - 0.025, sample["t"] + 0.025) / unity
        assert level == pytest.approx(sum(sample["gains"].values()), abs=0.12), sample["t"]


# ---- 摆在哪一刻 ----

def _blips(target: Path, *, sound_late: float = 0.0, picture_late: float = 0.0) -> None:
    """第 1.0 秒和 2.48 秒各闪一下白、响一声。可以让声音(或画面)那条轨晚开始:轨自己的时间减掉晚的那么多。"""
    def at(late: float, length: float) -> str:
        return "+".join(f"between(t,{moment - late:.3f},{moment - late + length:.3f})" for moment in (1.0, 2.48))

    make(target,
         "-itsoffset", str(picture_late), "-f", "lavfi", "-i",
         f"color=black:s=64x36:r=25:d=4[b];color=white:s=64x36:r=25:d=4[w];[b][w]overlay=enable='{at(picture_late, 0.079)}'",
         "-itsoffset", str(sound_late), "-f", "lavfi", "-i",
         f"sine=f=1000:d=4:r={SAMPLE_RATE},volume='if({at(sound_late, 0.05)},6,0)':eval=frame",
         "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac")


def _rises(levels: np.ndarray, per_second: float) -> list[float]:
    """从没有到有的那些时刻(秒)。"""
    on = levels > levels.max() / 3
    return [float(index / per_second) for index in np.flatnonzero(on & ~np.r_[False, on[:-1]])]


@draws_film
@pytest.mark.parametrize("late", [{}, {"sound_late": 0.5}, {"picture_late": 0.5}], ids=["一起开始", "声音晚开始", "画面晚开始"])
@pytest.mark.parametrize(("src_in", "speed"), [(0.0, 1.0), (0.8, 1.0), (0.8, 2.0)], ids=["从头", "从中间", "从中间加速"])
def test_sound_and_picture_stay_together(tmp_path: Path, late: dict, src_in: float, speed: float) -> None:
    """录屏、AAC 的起始延迟:素材里两条轨常常不是同时开始。按各自的第一帧归零的话,声音会整段提前,口型对不上。"""
    _blips(tmp_path / "a.mp4", **late)
    used = clip("c", 0.4, (3.6 - src_in) / speed, src_in=src_in, speed=speed, asset_id="a")
    made = film(timeline(video(used), assets={"a": "a.mp4"}, size=(64, 36), fps=25), tmp_path)
    expected = [0.4 + (moment - src_in) / speed for moment in (1.0, 2.48)]
    flashes = _rises(frames(made).mean(axis=(1, 2, 3)), 25)
    cells = sound(made)
    cells = np.abs(cells[:len(cells) // 240 * 240]).reshape(-1, 240).max(axis=1)
    beeps = [moment for index, moment in enumerate(_rises(cells, 200)) if index == 0 or moment > expected[0] + 0.3]
    assert flashes == pytest.approx(expected, abs=0.045)
    assert [beeps[0], beeps[-1]] == pytest.approx(expected, abs=0.035)


def test_cuts_play_on_exactly_where_the_source_left_off(tmp_path: Path) -> None:
    """一句话从中间切开、原样接回去:剪口以外每个采样都和没切过一样。剪的地方不在帧格上、也不落在编码的整包上。"""
    tone(tmp_path / "a.wav", 6)
    edges = [0.5, 1.2345, 2.0011, 3.7, 5.1]
    pieces = [clip(f"c{index}", begin - 0.5, end - begin, src_in=begin, asset_id="a") for index, (begin, end) in enumerate(zip(edges, edges[1:]))]
    whole = mixed(tmp_path, audio(clip("w", 0, 4.6, src_in=0.5, asset_id="a")), assets={"a": "a.wav"})
    cut = mixed(tmp_path, audio(*pieces), assets={"a": "a.wav"})
    assert len(cut) == len(whole) == round(4.6 * SAMPLE_RATE)
    away = np.ones(len(whole), bool)
    for edge in edges[1:-1]:
        middle = round((edge - 0.5) * SAMPLE_RATE)
        away[middle - 600:middle + 600] = False
    assert np.abs(cut - whole)[away].max() < 1e-3


def test_a_cut_gets_a_tiny_fade_so_it_does_not_click(tmp_path: Path) -> None:
    """接在一起的两段不是同一个波形时,剪口上会有一声「咔」。"""
    tone(tmp_path / "a.wav", 4, hertz=97)
    #: 前一段停在波峰,后一段从波谷开始。
    top, bottom = 1 + 0.25 / 97, 2 + 0.75 / 97
    heard = mixed(tmp_path, audio(clip("x", 0, top, asset_id="a"), clip("y", top, 1, src_in=bottom, asset_id="a")), assets={"a": "a.wav"})
    joint = round(top * SAMPLE_RATE)
    assert np.abs(np.diff(heard[joint - 2000:joint + 2000])).max() < 0.01


def test_a_clip_from_deep_inside_a_compressed_file_starts_at_full_strength(tmp_path: Path) -> None:
    """快进点后面的头一帧没有前一帧可以叠,解出来缺一截。要从更早的地方解起再切掉。"""
    make(tmp_path / "a.m4a", "-f", "lavfi", "-i", f"sine=f=1000:d=20:r={SAMPLE_RATE},volume=2", "-c:a", "aac")
    heard = mixed(tmp_path, audio(clip("c", 0, 1, src_in=12.0, asset_id="a")), assets={"a": "a.m4a"})
    assert loudness(heard, 0.0, 0.02) == pytest.approx(loudness(heard, 0.4, 0.6), rel=0.05)


def test_the_base_sound_lasts_to_the_end_under_music(tmp_path: Path) -> None:
    """音乐和底轨同时收尾:旧版 ffmpeg 的 amix 在第一路结束时会把还在排队的采样扔掉,片尾半秒只剩音乐。"""
    tone(tmp_path / "base.mov", 4, hertz=440)
    tone(tmp_path / "music.wav", 3, hertz=660)
    heard = mixed(
        tmp_path, video(clip("b", 0, 3, src_in=1.0, asset_id="b")), audio(clip("m", 0.5, 2.5, asset_id="m")),
        assets={"b": "base.mov", "m": "music.wav"},
    )
    assert strength(heard, 440, 2.5, 2.9) > 0.95 * strength(heard, 440, 1.0, 1.4) > 0.05


# ---- 多响 ----

def test_gain_keyframes_fades_and_speed_shape_one_clip(tmp_path: Path) -> None:
    tone(tmp_path / "a.wav", 8)
    flat = mixed(tmp_path, audio(clip("c", 0, 4, asset_id="a")), assets={"a": "a.wav"})
    full = loudness(flat, 1, 3)
    ramp = {"gain_keyframes": [{"t": 0, "gain": 0}, {"t": 0.5, "gain": 1}, {"t": 1, "gain": 1}]}
    risen = mixed(tmp_path, audio(clip("c", 0, 4, asset_id="a", effects=ramp)), assets={"a": "a.wav"})
    assert [loudness(risen, at - 0.05, at + 0.05) / full for at in (0.5, 1.0, 1.5, 3.0)] == pytest.approx([0.25, 0.5, 0.75, 1], abs=0.03)
    faded = mixed(tmp_path, audio(clip("c", 1, 3, asset_id="a", speed=2.0, effects={"fade_in": 1, "fade_out": 1})), assets={"a": "a.wav"})
    assert loudness(faded, 0, 0.95) == 0
    assert [loudness(faded, at - 0.05, at + 0.05) / full for at in (1.5, 2.5, 3.5)] == pytest.approx([0.5, 1, 0.5], abs=0.05)
    #: 变速不变调。
    assert strength(faded, 440, 2.0, 3.0) > 0.12
    assert strength(faded, 880, 2.0, 3.0) < 0.01


def test_hundreds_of_gain_keyframes_still_mix(tmp_path: Path) -> None:
    """ffmpeg 的表达式最多嵌 100 层。"""
    tone(tmp_path / "a.wav", 4)
    points = [{"t": index / 400, "gain": index % 2} for index in range(401)]
    heard = mixed(tmp_path, audio(clip("c", 0, 4, asset_id="a", effects={"gain_keyframes": points})), assets={"a": "a.wav"})
    assert loudness(heard, 0.5, 3.5) == pytest.approx(0.1 / np.sqrt(3), rel=0.05)


def test_stacked_tracks_are_limited_not_clipped(tmp_path: Path) -> None:
    for name, hertz in (("a", 220), ("b", 330), ("c", 440)):
        tone(tmp_path / f"{name}.wav", 6, hertz=hertz, loud=0.6)
    loudest = {"gain_keyframes": [{"t": 0, "gain": 1}, {"t": 1, "gain": 4}]}
    heard = np.abs(mixed(
        tmp_path, *(audio(clip(name, 0, 6, asset_id=name, effects=loudest if name == "c" else {})) for name in "abc"),
        assets={name: f"{name}.wav" for name in "abc"},
    ))
    assert 0.8 < heard.max() <= MASTER_CEILING + 0.02


def test_the_limiter_leaves_quiet_sound_alone(tmp_path: Path) -> None:
    tone(tmp_path / "a.wav", 4, loud=0.25)
    heard = mixed(tmp_path, audio(clip("c", 0, 4, asset_id="a")), assets={"a": "a.wav"})
    assert np.abs(heard[SAMPLE_RATE:3 * SAMPLE_RATE]).max() == pytest.approx(0.25 / np.sqrt(2), rel=0.01)


def test_loudness_is_normalised_only_when_asked(tmp_path: Path) -> None:
    tone(tmp_path / "a.wav", 8, loud=0.03)

    def lufs(**output) -> float:
        made = film(timeline(audio(clip("c", 0, 8, asset_id="a")), assets={"a": "a.wav"}, container="wav", **output), tmp_path)
        told = subprocess.run(
            [settings.ffmpeg, "-hide_banner", "-nostats", "-i", str(made), "-af", "ebur128", "-f", "null", "-"],
            check=True, capture_output=True, text=True,
        ).stderr
        return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", told)[-1])

    assert lufs() < -25
    assert lufs(loudnorm=True) == pytest.approx(-14, abs=1.5)


# ---- 谁给谁让路 ----

@pytest.mark.parametrize("where", ["音乐轨", "底轨自带的声音"])
def test_a_hundred_and_fifty_lines_duck_the_rest(tmp_path: Path, where: str) -> None:
    """译配一集一两百句,一句一个闪避窗口。压下去、抬回来都有一小段斜坡。"""
    lines, every, long = 150, 0.4, 0.2
    seconds = lines * every + 1
    tone(tmp_path / ("rest.wav" if where == "音乐轨" else "rest.mov"), seconds)
    tone(tmp_path / "line.wav", long)
    rest = clip("rest", 0, seconds, asset_id="rest")
    ducked = audio(rest, duck=True) if where == "音乐轨" else video(rest, duck=True)
    spoken = audio(*(clip(f"d{index}", round(1 + index * every, 3), long, asset_id="line", gain=0.001) for index in range(lines)))
    heard = mixed(tmp_path, ducked, spoken, assets={"rest": "rest.wav" if where == "音乐轨" else "rest.mov", "line": "line.wav"})
    full = loudness(heard, 0.4, 0.6)

    def level(at: float) -> float:
        return loudness(heard, at - 0.0025, at + 0.0025) / full

    for index in (0, lines // 2, lines - 1):
        start = 1 + index * every
        assert level(start + long / 2) == pytest.approx(DUCK_GAIN, abs=0.05)
        assert level(start + long + 0.1) == pytest.approx(1, abs=0.05)
        assert DUCK_GAIN + 0.1 < level(start - DUCK_RAMP / 2) < 0.95


def test_ambience_is_heard_but_does_not_push_the_music_down() -> None:
    """雨声、水滴不是说话的人。"""
    plan = timeline(
        video(clip("rain", 0, 4, asset_id="rain", effects={"ambience": True})), audio(clip("m", 0, 4, asset_id="m"), duck=True),
        audio(clip("v", 1, 1, asset_id="v")), assets={"rain": "rain.mp4", "m": "m.wav", "v": "v.wav"},
    )
    assert {item.clip_id: item.duck_windows for item in plan.sounds} == {"rain": (), "m": ((1.0, 2.0),), "v": ()}


def test_solo_and_mute_decide_who_is_heard() -> None:
    assets = {"v": "v.mp4", "a": "a.wav", "b": "b.wav", "p": "p.png"}

    def heard(*tracks: dict) -> set[str]:
        return {item.clip_id for item in timeline(*tracks, assets=assets).sounds}

    base = video(clip("base", 0, 2, asset_id="v"), clip("picture", 2, 2, asset_id="p"))
    voice, music = audio(clip("voice", 0, 2, asset_id="a")), audio(clip("music", 0, 2, asset_id="b"), clip("off", 2, 2, asset_id="b", muted=True))
    assert heard(base, voice, music) == {"base", "voice", "music"}
    assert heard(base, {**voice, "solo": True}, music) == {"voice"}
    assert heard({**base, "muted": True}, voice, music) == {"voice", "music"}


# ---- 命令本身 ----

def test_a_video_without_sound_is_skipped_and_the_rest_is_mixed(tmp_path: Path) -> None:
    make(tmp_path / "silent.mp4", "-f", "lavfi", "-i", "color=black:s=64x36:r=10:d=2", "-pix_fmt", "yuv420p")
    tone(tmp_path / "a.wav", 2)
    assets = {"v": "silent.mp4", "a": "a.wav"}
    assert loudness(mixed(tmp_path, video(clip("v", 0, 2, asset_id="v")), audio(clip("c", 0, 2, asset_id="a")), assets=assets), 0.5, 1.5) > 0.05
    assert np.abs(mixed(tmp_path, video(clip("v", 0, 2, asset_id="v")), assets=assets)).max() == 0


def test_the_command_does_not_grow_with_the_timeline(tmp_path: Path) -> None:
    """滤镜图走文件;同一份素材往后剪的几段共用一路输入。"""
    tone(tmp_path / "a.wav", 60)
    cuts = [clip(f"c{index}", index * 0.2, 0.1, src_in=index * 0.3, asset_id="a") for index in range(150)]
    plan = timeline(audio(*cuts), assets={"a": "a.wav"}, container="wav")
    command = mix_command(plan, lambda key: tmp_path / key, tmp_path / "out.wav", tmp_path, ["-c:a", "pcm_s16le"])
    assert command.count("-i") == 1
    assert sum(len(part) + 1 for part in command) < 2000
    assert (tmp_path / "sound.filters").stat().st_size > WINDOWS_COMMAND_LINE_LIMIT
    subprocess.run(command, check=True, capture_output=True)
    heard = sound(tmp_path / "out.wav")
    assert loudness(heard, 29.83, 29.87) > 0.05
    assert loudness(heard, 29.75, 29.79) < 1e-4


def test_a_jump_backwards_opens_the_file_again(tmp_path: Path) -> None:
    """倒回去用的话,共用一路输入就得把先解出来的声音一直攒着。"""
    tone(tmp_path / "a.wav", 9)
    plan = timeline(audio(clip("x", 0, 1, src_in=6, asset_id="a"), clip("y", 1, 1, src_in=2, asset_id="a")), assets={"a": "a.wav"})
    command = mix_command(plan, lambda key: tmp_path / key, tmp_path / "out.wav", tmp_path, [])
    assert command.count("-i") == 2


def test_this_ffmpeg_reads_the_graph_the_way_we_spell_it(tmp_path: Path) -> None:
    """`-/filter_complex`(7.0 起)和 `-filter_complex_script`(8.0 删了)各认一半版本,选错了整条导出起不来。"""
    script = tmp_path / "graph"
    script.write_text("anullsrc,atrim=0:0.1[a]", encoding="utf-8")
    subprocess.run(
        [settings.ffmpeg, "-v", "error", _filter_script_flag(settings.ffmpeg), str(script), "-map", "[a]", "-f", "null", "-"],
        check=True, capture_output=True,
    )
