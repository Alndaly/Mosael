"""导出自检(ADR 0117 §5):成片写完后独立读一遍,把「能不能完整解码、有没有黑场、响度多少」写进任务结论。

检查**不改变成片**,也不会因为发现黑场就判导出失败 —— 用户要的是这份片子,自检是结论里的一行提醒。
只有解码错误才说明文件本身有问题,仍然保留成片,由界面/智能体决定怎么处理。
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from app.core.child_process import run_logged
from app.core.config import settings

logger = logging.getLogger(__name__)

#: 黑场过滤:至少 0.1 秒、亮度低于 10% 才算;短视频里一次闪黑也会被记下来。
BLACK_MIN_DURATION = 0.1
BLACK_PIXEL_THRESHOLD = 0.10
#: 最多记这么多段黑场;几百处黑场的长片只需要知道「有很多」,不需要把整个日志塞进任务行。
MAX_BLACK_SPANS = 20
_CHECK_TIMEOUT = 180


@dataclass(frozen=True)
class BlackSpan:
    start: float
    end: float
    duration: float


@dataclass(frozen=True)
class ExportCheck:
    """一次导出自检的结果。`summary` 是给人看的一句话,其余字段留给界面/智能体细看。"""

    decode_ok: bool
    duration: float | None = None
    streams: list[dict[str, Any]] = field(default_factory=list)
    black_spans: list[BlackSpan] = field(default_factory=list)
    loudness: dict[str, float] | None = None
    summary: str = ""
    error: str = ""

    def as_result(self) -> dict[str, Any]:
        return asdict(self)


def check_export(path: Path, *, audio_only: bool = False) -> ExportCheck:
    """读一遍成片。任何一步跑不起来都只写进 `error` / `summary`,不抛给导出任务。"""
    probe = _probe(path)
    streams = list(probe.get("streams") or [])
    duration = _float((probe.get("format") or {}).get("duration"))
    errors: list[str] = []
    if not streams:
        errors.append("读不到音视频流")

    decode_ok = _decode(path)
    if not decode_ok:
        errors.append("解码失败")

    black_spans: list[BlackSpan] = []
    if not audio_only:
        black_spans = _black_spans(path, errors)
    loudness = _loudness(path, errors)

    if not decode_ok:
        summary = "解码失败"
    elif black_spans:
        summary = f"检查到 {len(black_spans)} 处黑场"
    else:
        summary = "检查通过"
    return ExportCheck(
        decode_ok=decode_ok,
        duration=duration,
        streams=streams,
        black_spans=black_spans,
        loudness=loudness,
        summary=summary,
        error="；".join(errors),
    )


def _run(args: list[str], what: str) -> tuple[int, str]:
    result = run_logged(
        args,
        what=what,
        check=False,
        capture_output=True,
        text=True,
        timeout=_CHECK_TIMEOUT,
        level=logging.DEBUG,
    )
    return result.returncode, (result.stderr or "") + (result.stdout or "")


def _probe(path: Path) -> dict[str, Any]:
    code, output = _run(
        [
            settings.ffprobe,
            "-v", "error",
            "-show_entries", "format=duration:stream=index,codec_type,codec_name,width,height,r_frame_rate,channels,sample_rate,duration",
            "-of", "json",
            str(path),
        ],
        "导出自检:读取流信息",
    )
    if code != 0:
        return {}
    try:
        return json.loads(output)
    except json.JSONDecodeError:
        return {}


def _decode(path: Path) -> bool:
    code, _ = _run(
        [settings.ffmpeg, "-hide_banner", "-nostats", "-v", "error", "-xerror", "-i", str(path),
         "-map", "0:v?", "-map", "0:a?", "-f", "null", "-"],
        "导出自检:完整解码",
    )
    return code == 0


_BLACK_RE = re.compile(r"black_start:\s*([0-9.]+)\s+black_end:\s*([0-9.]+)\s+black_duration:\s*([0-9.]+)")


def _black_spans(path: Path, errors: list[str]) -> list[BlackSpan]:
    code, output = _run(
        [settings.ffmpeg, "-hide_banner", "-nostats", "-v", "info", "-i", str(path),
         "-vf", f"blackdetect=d={BLACK_MIN_DURATION}:pix_th={BLACK_PIXEL_THRESHOLD}",
         "-an", "-f", "null", "-"],
        "导出自检:黑场扫描",
    )
    if code != 0:
        errors.append("黑场扫描失败")
        return []
    spans: list[BlackSpan] = []
    for match in _BLACK_RE.finditer(output):
        start, end, duration = (float(part) for part in match.groups())
        spans.append(BlackSpan(start=round(start, 3), end=round(end, 3), duration=round(duration, 3)))
        if len(spans) >= MAX_BLACK_SPANS:
            break
    return spans


_I_RE = re.compile(r"I:\s*(-?[0-9.]+)\s+LUFS")
_PEAK_RE = re.compile(r"Peak:\s*(-?[0-9.]+)\s+dBFS")


def _loudness(path: Path, errors: list[str]) -> dict[str, float] | None:
    code, output = _run(
        [settings.ffmpeg, "-hide_banner", "-nostats", "-v", "info", "-i", str(path),
         "-filter_complex", "ebur128=peak=true", "-f", "null", "-"],
        "导出自检:响度测量",
    )
    if code != 0:
        errors.append("响度测量失败")
        return None
    integrated = _I_RE.findall(output)
    peaks = _PEAK_RE.findall(output)
    if not integrated:
        return None
    loudness = {"integrated_lufs": round(float(integrated[-1]), 2)}
    if peaks:
        loudness["true_peak_dbfs"] = round(float(peaks[-1]), 2)
    return loudness


def _float(value: object) -> float | None:
    try:
        return round(float(value), 3)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


__all__ = ["BlackSpan", "ExportCheck", "check_export"]
