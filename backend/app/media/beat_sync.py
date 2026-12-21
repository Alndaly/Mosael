"""画面和音乐对没对上:时间线上每一次「出现新东西」离最近的一拍差多少(ADR 0131)。

只量、不评:说话为主的片子跟着话走,不踩拍完全正常。踩不踩、踩哪几拍由剪的人决定。
拍子来自 `media/listening/rhythm`;没有稳定拍子的声音(念白、音效、氛围)不参与。
"""

from __future__ import annotations

import math
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.media.listening.decode import ListeningError, decode
from app.media.listening.rhythm import Rhythm, rhythm
from app.media.listening.spectrum import spectrum
from app.media.render_plan import RenderPlan, SoundItem
from app.media.scene import Span, shown_spans

#: 短于它的声音是音效,不当配乐(秒)。
SHORTEST_MUSIC = 8.0
#: 离一拍这么近就算踩上了(秒,30 帧的片子两帧)。
ON_BEAT = 0.07
#: 音乐走了这么多拍,画面上什么都没换,就单独列出来。
STILL_BEATS = 8
#: 各列表最多列几条。
MAX_LISTED = 12


def beat_sync(plan: RenderPlan, resolve: Callable[[str], Path]) -> list[dict[str, Any]]:
    """时间线上每一段有稳定拍子的配乐一份报告;没有配乐是空列表。"""
    #: 出现新东西的每一刻:换了画面,或者进来一层、一条标题。开场那一刻不算。
    moments = sorted((span for span in shown_spans(plan.picture) if span.start > 0), key=lambda span: span.start)
    reports = []
    for item in plan.sounds:
        if item.optional or item.duration < SHORTEST_MUSIC:
            continue
        heard = _rhythm_of(resolve(item.source.file_key), item)
        if heard is not None and heard.bpm is not None:
            reports.append(_report(item, heard, moments))
    return reports


def _rhythm_of(path: Path, item: SoundItem) -> Rhythm | None:
    if not path.is_file():
        return None
    try:
        return _measured(path, path.stat().st_mtime_ns, round(item.source.src_in, 3), round(item.duration * item.speed, 3))
    except ListeningError:
        return None


@lru_cache(maxsize=16)
def _measured(path: Path, _modified: int, start: float, seconds: float) -> Rhythm:
    """同一段配乐一次剪辑里会反复看,只解一次。`_modified` 只用来让换过的文件重新量。"""
    return rhythm(spectrum(decode(path, start=start, end=start + seconds).mono_22k))


def _report(item: SoundItem, heard: Rhythm, moments: list[Span]) -> dict[str, Any]:
    assert heard.first_beat is not None and heard.beat_seconds is not None
    beat = heard.beat_seconds / item.speed
    first = item.start + heard.first_beat / item.speed
    end = item.start + item.duration
    inside = [one for one in moments if item.start <= one.start < end]
    offsets = [(one, (one.start - first) - round((one.start - first) / beat) * beat) for one in inside]
    late = [(one, off) for one, off in offsets if abs(off) > ON_BEAT]
    accents = [(item.start + one.time / item.speed, one.strength) for one in heard.accents]
    missed = [pair for pair in accents if not any(abs(one.start - pair[0]) <= ON_BEAT for one in inside)]
    strongest = sorted(sorted(missed, key=lambda pair: -pair[1])[:MAX_LISTED])
    edges = [item.start, *(one.start for one in inside), end]
    still = [(a, b) for a, b in zip(edges, edges[1:], strict=False) if b - a >= STILL_BEATS * beat]
    return {
        "bpm": round(60 / beat, 1),
        "first_beat": round(first, 3),
        "beat_seconds": round(beat, 4),
        "on_beat": len(inside) - len(late),
        "moments": len(inside),
        #: by > 0 是比拍子晚,< 0 是早。
        "off_beat": [{"time": round(one.start, 3), "kind": one.kind, "clip_id": one.clip_id, "by": round(off, 3)}
                     for one, off in late[:MAX_LISTED]],
        "unused_accents": [round(time, 2) for time, _ in strongest],
        "nothing_new": [{"from": round(a, 2), "to": round(b, 2), "beats": math.floor((b - a) / beat)} for a, b in still[:MAX_LISTED]],
    }
