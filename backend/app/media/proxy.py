"""Proxies for the WebCodecs compositor.

On video import we transcode a lightweight 1080p H.264 proxy with a fixed short
GOP + faststart. The browser compositor decodes THIS (guaranteed-decodable
avc/mp4, cheap to seek) instead of the original, whose codec/container could be
anything. Best-effort — a failed proxy just means that clip falls back to the
`<video>` element path in the preview.

The same pipeline, minus the height cap and at a near-lossless CRF, produces the
**export proxy**: a full-resolution short-GOP variant the offline export
compositor decodes so a single canvas renderer drives both preview and export
(see docs/superpowers/specs/2026-07-27-preview-export-parity-design.md, 路 C).
Built on demand at export time and cache-reused; it is an intermediate that the
final encode re-compresses, hence the low CRF to keep generational loss negligible.

**Audio proxy** (`audio_proxy.m4a`): every sound-bearing asset (video or audio) also gets a small
AAC-LC 48 kHz stereo file. The preview mixer used to fetch the *original* and `decodeAudioData` the
whole thing — an hour-long WAV is hundreds of MB to download and ~1.4 GB of decoded PCM. The
proxy is ~10× smaller on the wire, faststart (the sample table comes first), so the browser reads
the index with a few Range requests and decodes only the stretch of samples it is about to play.

**这个模块只会转码。** 「什么时候该转、转完算不算一次任务成功、素材的状态怎么改」都不在这里
—— 那是业务决策,住在 `domain/assets/proxies.py`。此前它们挤在一起,于是 media 这个适配器
反过来 import 了 domain.jobs:一个只该会干活的层认识了业务,`media` 也就没法脱离任务系统
单独用(想在一个离线脚本里只调 build_proxy,会把 DB 会话和事件总线一起拖进来)。
"""

from __future__ import annotations

import os
import subprocess
import threading
import uuid
from pathlib import Path
from typing import Any, Callable

from app.core.child_process import run_logged
from app.core.config import settings
from app.core.text import blame_line
from app.media.transparency import decoder_args, stacked_filter

PROXY_NAME = "proxy.mp4"
# Height cap for the proxy. The compositor decodes this, not the original. 1080p
# matches a 1080p sequence one-for-one and keeps 4K screen recordings legible;
# the old 720p ceiling was visibly upscaled in the monitor (and worse on Retina).
PROXY_HEIGHT = 1080
# Bump whenever the preview encode recipe changes (height, CRF, GOP, codec).
# Assets record this next to proxy_status; startup reconciliation rebuilds any
# proxy whose recorded spec is older instead of silently serving the old file.
PROXY_SPEC_VERSION = 2
# Full-resolution export proxy (路 C): same short-GOP/no-B-frame recipe, native resolution, and a
# near-visually-lossless CRF because the final export pass re-encodes it — the extra generation must
# not show. Sibling to the asset like the preview proxy; larger, but temporary and cache-reused.
# Bound concurrent ffmpeg transcodes (a startup backfill can queue one job per video at once).
TRANSCODE_SLOTS = threading.Semaphore(2)

AUDIO_PROXY_NAME = "audio_proxy.m4a"
# 48 kHz 是预览 AudioContext 的常见采样率:解出来不用再重采样。立体声保住声像(配乐、空间感),
# 96 kbps 的 AAC-LC 对监听足够,一小时约 43 MB。
AUDIO_PROXY_SAMPLE_RATE = 48_000
AUDIO_PROXY_BITRATE = "96k"


def proxy_path(asset_directory: Path) -> Path:
    return asset_directory / PROXY_NAME


#: 转一份预览代理最多等多久:至少 10 分钟,长片按时长放宽。此前一律 600 秒:实测 4K HEVC 10-bit 约 0.35 秒 / 秒素材,
#: 28 分钟以上的片子永远转不出代理,而失败是终态、手动重试照样超时(MED-7)。
PROXY_TIMEOUT_FLOOR_SECONDS = 600.0
PROXY_TIMEOUT_PER_SOURCE_SECOND = 3.0


def proxy_timeout(duration: float | None) -> float:
    """按素材时长给的转码时限(秒)。时长不知道的按下限。"""
    try:
        seconds = float(duration or 0.0)
    except (TypeError, ValueError):
        seconds = 0.0
    return max(PROXY_TIMEOUT_FLOOR_SECONDS, PROXY_TIMEOUT_PER_SOURCE_SECOND * seconds)


class ProxyTimedOut(RuntimeError):
    """转码在时限内没做完 —— 和「解不开」是两回事:换台快一点的机器、或者等空闲时再试,多半转得出来。"""


class ProxyFailed(RuntimeError):
    """ffmpeg 自己报错退出了。`reason` 是它说明原因的那一行(见 core/text.blame_line),可能为空。"""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _part_path(target: Path) -> Path:
    """一次转码自己的临时文件名。ffmpeg **只写这里**,转完整了才换到 `target` 上。

    此前是把要给人读的 `proxy.mp4` 直接交给 ffmpeg,失败/超时再把它删掉:于是一次重建没转成,
    连**原来那份还能用的**代理一起没了 —— 取消、超时、换个版本重转,三条路都踩得到。而且
    转的过程中,那半截文件就是接口在发的那一份。进程被杀掉时留下的 `*.part.mp4` 在素材目录里,
    删素材时跟着目录一起走,不会出现在任何列表里。
    """
    tag = f"{os.getpid()}-{threading.get_ident()}-{uuid.uuid4().hex[:8]}"
    return target.with_name(f"{target.stem}.{tag}.part{target.suffix}")


def _still_wanted(check: Callable[[], None] | None) -> None:
    """收尾之前问一句「还有人要吗」。

    **转码不该认识任务系统**(这个模块的说明就是这么定的,见文件头):所以 `check` 是调用方传进来的,
    领域那边给的是 jobs.ensure_wanted。被取消时它抛 JobCancelled —— 产出不发布、旧代理不动、
    也不把「转坏了」记到素材上。
    """
    if check is not None:
        check()


def _publish(part: Path, target: Path) -> bool:
    """换上刚转好的那一份。`os.replace` 在同一个目录里是原子的:读的人要么看见旧代理,要么看见新的。"""
    try:
        os.replace(part, target)
    except OSError:
        part.unlink(missing_ok=True)
        return False
    return target.is_file()


def build_proxy(
    source: Path,
    target: Path,
    *,
    transparent: dict[str, Any] | None = None,
    timeout: float = PROXY_TIMEOUT_FLOOR_SECONDS,
    on_child: Callable[[subprocess.Popen], Any] | None = None,
    still_wanted: Callable[[], None] | None = None,
) -> bool:
    """Transcode the H.264 short-GOP faststart preview proxy. Returns success.

    `transparent`:素材带透明度时它的画面流(见 media/transparency),代理就拆成颜色、透明度上下两半。

    超时抛 `ProxyTimedOut`,ffmpeg 自己报错退出时抛 `ProxyFailed`(带着它说明原因的那一行)—— 两种都
    **不会动 `target`**:新的一份先写在别处,成了才换上去(见 `_part_path` / `_publish`)。

    `on_child` 在 ffmpeg 起来的那一刻交给调用方:任务取消要掐得掉它,而掐得掉的前提是它登记在这个任务上
    (见 jobs.register_job_child)。`still_wanted` 在收尾前问一次(领域传 jobs.ensure_wanted),被取消就抛
    JobCancelled,不发布产出。"""

    # Cap height (even width via -2), never upscaling — yuv420p needs even dimensions either way.
    scale = f"scale=-2:'min({PROXY_HEIGHT},ih)'"
    part = _part_path(target)
    args = [
        settings.ffmpeg, "-y", "-v", "error",
        *(decoder_args(transparent) if transparent else []),
        "-i", str(source),
        "-vf", stacked_filter(scale) if transparent else scale,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        # Fixed 30-frame GOP (a keyframe every 30 frames, no scene-cut keyframes)
        # → the compositor can seek to a nearby sync sample cheaply.
        "-g", "30", "-keyint_min", "30", "-sc_threshold", "0",
        # No B-frames: decode order == presentation order (cts == dts), so the
        # WebCodecs compositor never has to reorder frames — seeking is trivial.
        "-bf", "0",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        "-c:a", "aac", "-b:a", "128k",
        str(part),
    ]
    try:
        run_logged(args, check=True, capture_output=True, timeout=timeout, what="代理转码", on_child=on_child)
    except subprocess.TimeoutExpired as exc:
        part.unlink(missing_ok=True)
        _still_wanted(still_wanted)
        raise ProxyTimedOut(f"proxy transcode did not finish within {timeout:.0f}s") from exc
    except subprocess.CalledProcessError as exc:
        part.unlink(missing_ok=True)
        # 取消时 ffmpeg 是我们自己掐的,非零退出码不是素材的错:先问一句,是取消就让 JobCancelled 冒上去,
        # 别把一个已经没人要的转码记成「素材转坏了」。
        _still_wanted(still_wanted)
        said = exc.stderr.decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        raise ProxyFailed(blame_line(said)) from exc
    except Exception:
        part.unlink(missing_ok=True)
        _still_wanted(still_wanted)
        return False
    try:
        _still_wanted(still_wanted)  # 转完了,但已经没人要了:产出不发布
    except Exception:
        part.unlink(missing_ok=True)
        raise
    return _publish(part, target)


def audio_proxy_path(asset_directory: Path) -> Path:
    return asset_directory / AUDIO_PROXY_NAME


def build_audio_proxy(
    source: Path,
    target: Path,
    *,
    on_child: Callable[[subprocess.Popen], Any] | None = None,
    still_wanted: Callable[[], None] | None = None,
) -> bool:
    """Transcode the preview audio proxy (first audio stream only). Returns success.

    Callers check `probe_has_audio` first: a source with no audio stream is not a failure, it is
    a silent asset, and must be recorded as such rather than retried.

    和画面代理同一条规矩:写在自己的临时文件里,成了才换到 `target` 上 —— 重建失败不会把还能用的
    那份音频代理删掉。`on_child` / `still_wanted` 的用处见 `build_proxy`。
    """
    part = _part_path(target)
    args = [
        settings.ffmpeg, "-y", "-v", "error",
        "-i", str(source),
        "-map", "0:a:0", "-vn", "-sn", "-dn",
        "-ac", "2", "-ar", str(AUDIO_PROXY_SAMPLE_RATE),
        "-c:a", "aac", "-b:a", AUDIO_PROXY_BITRATE,
        # moov first: the browser reads the sample table with a couple of small Range requests
        # and then fetches only the byte ranges of the samples it is about to decode.
        "-movflags", "+faststart",
        str(part),
    ]
    try:
        run_logged(args, check=True, capture_output=True, timeout=1800, what="音频代理转码", on_child=on_child)
    except Exception:
        part.unlink(missing_ok=True)
        _still_wanted(still_wanted)
        return False
    try:
        _still_wanted(still_wanted)
    except Exception:
        part.unlink(missing_ok=True)
        raise
    return _publish(part, target)


__all__ = [
    "AUDIO_PROXY_NAME", "PROXY_NAME", "PROXY_HEIGHT", "TRANSCODE_SLOTS",
    "audio_proxy_path", "build_audio_proxy", "build_proxy", "proxy_path",
]
