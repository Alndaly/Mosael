"""节奏:有没有稳定的拍子、多快、每一拍落在哪一秒、哪几下最重。

起音强度包络(谱通量:每一帧比上一帧多出来的能量)做自相关,在 60–200 BPM 之间找最强的周期,
轻轻偏向 120 BPM(两倍、一半的速度自相关同样强,不偏的话常报成一半)。周期找到之后,拿一把等距的梳子在整段上
滑一遍,周期再微调一点点:对得上起音最多的那个位置就是拍子的位置。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from app.media.listening.spectrum import HOP, RATE, WINDOW, Spectrum

BPM_RANGE = (60.0, 200.0)
#: 自相关峰低于它就说没有稳定的拍子(念白、氛围音乐、乱的那种)。
STEADY_AT = 0.15
#: 最多列几下重音,和两下之间至少隔多久(秒)。
MAX_ACCENTS = 24
ACCENT_GAP = 0.25
#: 一下起音要有最重那几下的多少才算重音。
ACCENT_AT = 0.5


@dataclass(frozen=True)
class Accent:
    time: float
    #: 0..1,1 是全曲最重的一下。
    strength: float


@dataclass(frozen=True)
class Rhythm:
    #: 没有稳定拍子时是 None。
    bpm: float | None
    #: 拍子有多稳:0(没有)到 1(节拍器)。
    steadiness: float
    #: 第一拍在第几秒、两拍隔几秒:第 n 拍 = first_beat + n × beat_seconds。没有稳定拍子时是 None。
    first_beat: float | None = None
    beat_seconds: float | None = None
    #: 最重的那几下(鼓、重击、突然进来的乐器),按时间排。没有稳定拍子的声音也有。
    accents: list[Accent] = field(default_factory=list)


def rhythm(spectrum: Spectrum) -> Rhythm:
    flux = np.diff(np.log1p(spectrum.magnitude * 10), axis=0).clip(min=0).sum(axis=1)
    if len(flux) < spectrum.frames_per_second * 4:
        return Rhythm(bpm=None, steadiness=0.0)
    window = int(spectrum.frames_per_second)
    onset = flux - np.convolve(flux, np.ones(window) / window, mode="same")
    onset = onset.clip(min=0)
    accents = _accents(onset, spectrum.frames_per_second)
    spectrum_of = np.fft.rfft(onset, n=2 * len(onset))
    autocorr = np.fft.irfft(spectrum_of * np.conj(spectrum_of))[: len(onset)]
    if autocorr[0] <= 0:
        return Rhythm(bpm=None, steadiness=0.0)
    autocorr = autocorr / autocorr[0]
    fps = spectrum.frames_per_second
    lags = np.arange(int(fps * 60 / BPM_RANGE[1]), int(fps * 60 / BPM_RANGE[0]) + 1)
    bpms = fps * 60 / lags
    prior = np.exp(-0.5 * (np.log2(bpms / 120.0) / 1.0) ** 2)
    best = int(np.argmax(autocorr[lags] * prior))
    steadiness = float(max(0.0, autocorr[lags[best]]))
    if steadiness < STEADY_AT:
        return Rhythm(bpm=None, steadiness=round(steadiness, 2), accents=accents)
    period, phase = _beats(onset, _refine(autocorr, int(lags[best])))
    beat = period / fps
    return Rhythm(
        bpm=round(60 / beat, 1),
        steadiness=round(min(1.0, steadiness), 2),
        #: 拍子往前推到开头:第一拍在 0 到一拍之间。
        first_beat=round(float(_onset_time(phase) % beat), 3),
        beat_seconds=round(beat, 4),
        accents=accents,
    )


def _refine(autocorr: np.ndarray, lag: int) -> float:
    """抛物线插值:整帧的滞后在 120 BPM 附近一帧差 3 BPM,插一下准到零点几。"""
    if lag <= 0 or lag + 1 >= len(autocorr):
        return float(lag)
    left, centre, right = autocorr[lag - 1], autocorr[lag], autocorr[lag + 1]
    bend = left - 2 * centre + right
    return lag + (0.5 * (left - right) / bend if bend else 0.0)


def _beats(onset: np.ndarray, period: float) -> tuple[float, float]:
    """(周期, 第一拍),单位是帧。周期在 ±1.5% 里微调:一分钟下来 0.1% 的误差就是 60 毫秒,看得出来。"""
    frames = np.arange(len(onset))
    best = (-1.0, period, 0.0)
    for candidate in period * np.linspace(0.985, 1.015, 121):
        phases = np.linspace(0, candidate, 48, endpoint=False)
        teeth = phases[:, None] + candidate * np.arange(int((len(onset) - 1 - candidate) / candidate))
        scores = np.interp(teeth, frames, onset).mean(axis=1)
        at = int(np.argmax(scores))
        best = max(best, (float(scores[at]), float(candidate), float(phases[at])))
    return best[1], best[2]


def _accents(onset: np.ndarray, fps: float) -> list[Accent]:
    top = float(np.max(onset, initial=0.0))
    if top <= 0:
        return []
    gap = max(1, int(fps * ACCENT_GAP))
    found: list[int] = []
    for index in np.argsort(-onset):
        if onset[index] < ACCENT_AT * top or len(found) == MAX_ACCENTS:
            break
        if all(abs(int(index) - other) >= gap for other in found):
            found.append(int(index))
    return [Accent(round(float(_onset_time(index)), 2), round(float(onset[index] / top), 2)) for index in sorted(found)]


def _onset_time(frame: float) -> float:
    """`onset[frame]` 那一下发生在第几秒。谱通量在声音刚进到窗尾时就跳起来,所以按窗尾算,不按窗中心。"""
    return ((frame + 1) * HOP + WINDOW - HOP) / RATE
