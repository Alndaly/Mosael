"""DeepFilterNet:专做语音增强的模型,这几种里效果最好的一个。

跑的是官方发布的 `deep-filter` 二进制(模型编译在里面),由 `runtime/denoise_models` 下载、
校验、放好;这个文件只做"文件在不在"和"把一次请求翻成一次命令行"。为什么不是 Python 包,
见 denoise_models 的说明。

实测(合成语音 + 噪声):一阵一阵的噪声压低约 34 dB(RNNoise 19,内置频谱降噪不到 1),
而说话声的失真是三者里最小的。一段 40 秒的音频 CPU 上 1.3 秒跑完。
代价:它同样把音乐当噪声(一段合成音乐被压到 −69 dB),所以 `auto` 不挑它。

档位落在 `--atten-lim-db` 上:最多压低多少分贝,其余部分和原声混回去。
"""

from __future__ import annotations

import shutil
import subprocess
import wave
from pathlib import Path

from app.ai.providers.contracts.denoise import (
    subprocess_failure,
    DENOISE_TIMEOUT_SECONDS,
    LIGHT,
    MEDIUM,
    STRENGTHS,
    STRONG,
    DenoiseError,
    DenoiseRequest,
)
from app.ai.runtime import denoise_models
from app.core.child_process import run_logged
from app.core.config import settings

#: 100 = 不设上限(二进制自己的默认值)。
_ATTEN_LIMIT_DB = {LIGHT: 12, MEDIUM: 24, STRONG: 100}
#: 模型的原生采样率。先转好再交给它 —— 不让它自己的重采样决定音质。
_MODEL_RATE = 48000
# deep-filter 0.5.6 processes 10 ms hops. --compensate-delay consumes three
# hops at the start and never flushes them at the end.
_HOP = _MODEL_RATE // 100
_LOOKAHEAD = 3 * _HOP


def _copy_frames(reader: wave.Wave_read, writer: wave.Wave_write, count: int) -> None:
    frame_size = reader.getnchannels() * reader.getsampwidth()
    writer.setparams(reader.getparams())
    writer.setnframes(count)
    while count > 0:
        block = reader.readframes(min(count, _MODEL_RATE * 5))
        if not block:
            raise EOFError("Unexpected end of PCM stream")
        writer.writeframesraw(block)
        count -= len(block) // frame_size


def _extend_for_lookahead(source: Path, target: Path) -> int:
    # 全零输入会令引擎跳过推理，直接补静音仍会吞掉最后几个音节。
    # 对末尾做镜像延拓，按帧保留声道顺序，再补齐最后一个不完整的步长。
    with wave.open(str(source), "rb") as reader, wave.open(str(target), "wb") as writer:
        frames = reader.getnframes()
        _copy_frames(reader, writer, frames)
        if not frames:
            return 0
        extra = _LOOKAHEAD + (-frames % _HOP)
        frame_size = reader.getsampwidth() * reader.getnchannels()
        reader.setpos(max(0, frames - extra))
        tail = reader.readframes(extra)
        mirrored = b"".join(tail[i : i + frame_size] for i in range(len(tail) - frame_size, -1, -frame_size))
        writer.writeframes((mirrored * (1 + extra // frames))[:extra * frame_size])
        return frames


def _keep_original_duration(produced: Path, out_path: Path, frames: int) -> None:
    # Most recordings already end on a full hop and need no extra copy.
    result = produced
    with wave.open(str(produced), "rb") as reader:
        if reader.getnframes() < frames:
            raise EOFError("DeepFilterNet returned incomplete audio")
        if reader.getnframes() > frames:
            result = produced.with_name("trimmed.wav")
            with wave.open(str(result), "wb") as writer:
                _copy_frames(reader, writer, frames)
    result.replace(out_path)


class DeepFilterDenoiseAdapter:
    engine_id = denoise_models.DEEPFILTER
    label_key = "denoiseEngine_deepfilternet"
    description_key = "denoiseDesc_deepfilternet"
    strengths = STRENGTHS
    removes_music = True
    setup_hint_key = "denoiseSetup_deepfilternet"

    def runtime_ready(self) -> bool:
        return denoise_models.deepfilter_ready()

    def denoise(self, request: DenoiseRequest, out_path: Path) -> Path:
        binary = denoise_models.deepfilter_path()
        if not binary.is_file():
            raise DenoiseError("providerErr_denoiseDeepfilterMissing")
        work = out_path.parent / f"{out_path.stem}-deepfilter"
        (work / "out").mkdir(parents=True, exist_ok=True)
        # 二进制按**输入文件名**写输出,所以输入放进自己的目录、起一个固定的名字。
        resampled = work / "resampled.wav"
        prepared = work / "input.wav"
        try:
            converted = run_logged(
                [settings.ffmpeg, "-y", "-v", "error", "-i", str(request.audio_path),
                 "-ar", str(_MODEL_RATE), "-c:a", "pcm_s16le", str(resampled)],
                capture_output=True, text=True, timeout=DENOISE_TIMEOUT_SECONDS, what="降噪前转采样率",
            )
            if converted.returncode != 0:
                raise subprocess_failure("providerErr_denoiseConvertFailed", converted.stderr, tool="ffmpeg")
            frames = _extend_for_lookahead(resampled, prepared)
            resampled.unlink()
            result = run_logged(
                [
                    str(binary),
                    # 补偿 STFT 和模型前瞻的延迟 —— 不补的话输出比原声晚几十毫秒,放回视频就对不上口型。
                    "--compensate-delay",
                    "--atten-lim-db", str(_ATTEN_LIMIT_DB[request.strength]),
                    "--output-dir", str(work / "out"),
                    str(prepared),
                ],
                capture_output=True,
                text=True,
                timeout=DENOISE_TIMEOUT_SECONDS,
                what="DeepFilterNet 降噪",
            )
            produced = work / "out" / prepared.name
            if result.returncode != 0 or not produced.is_file():
                raise subprocess_failure("providerErr_denoiseFailed", result.stderr or result.stdout, tool="DeepFilterNet")
            _keep_original_duration(produced, out_path, frames)
            return out_path
        except subprocess.TimeoutExpired as exc:
            raise DenoiseError("providerErr_denoiseTimeout") from exc
        except (EOFError, wave.Error) as exc:
            raise subprocess_failure("providerErr_denoiseFailed", str(exc), tool="DeepFilterNet") from exc
        finally:
            shutil.rmtree(work, ignore_errors=True)
