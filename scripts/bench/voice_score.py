"""离线评测普通话合成结果，JSON 输出到标准输出，不保存声纹。

需要 Python 3.10+、ffmpeg、numpy、torch、torchaudio、funasr 和 sherpa-onnx。
每个引擎目录提供 timing.json 数组，按生成顺序记录 file、ref、text、s、audio、rtf。
ref 为正整数，对应参考目录中的 r1.wav、r2.wav 等。质量统计包含所有样本，
热运行速度排除每个引擎的第一条。CER 是错误字数与目标字数的比值。
"""

from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import re
import statistics
import subprocess
import sys
import unicodedata
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import numpy as np
    import torch

RATE = 16_000
THREADS = 2


def normalize(text: str) -> str:
    """忽略空格、标点与大小写，不替换同音字、繁简字和数字读法。"""
    return "".join(
        c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum()
    )


def distance(expected: str, actual: str) -> int:
    """字符级 Levenshtein 距离。"""
    prev = list(range(len(actual) + 1))
    for i, left in enumerate(expected, 1):
        row = [i]
        for j, right in enumerate(actual, 1):
            row.append(min(prev[j] + 1, row[-1] + 1, prev[j - 1] + (left != right)))
        prev = row
    return prev[-1]


def read_audio(path: Path) -> np.ndarray:
    import numpy as np

    if not path.is_file():
        raise ValueError(f"找不到音频 {path}")
    result = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostdin",
            "-v",
            "error",
            "-threads",
            "1",
            "-protocol_whitelist",
            "file,pipe",
            "-f",
            "wav",
            "-i",
            str(path.resolve()),
            "-map",
            "0:a:0",
            "-ac",
            "1",
            "-ar",
            str(RATE),
            "-f",
            "f32le",
            "pipe:1",
        ],
        check=True,
        stdout=subprocess.PIPE,
    )
    wave = np.frombuffer(result.stdout, dtype="<f4").copy()
    if (
        wave.size < RATE // 2
        or not np.isfinite(wave).all()
        or np.max(np.abs(wave)) < 1e-5
    ):
        raise ValueError(f"音频不足半秒、静音或存在非有限值 {path}")
    return wave


def split_audio(wave: np.ndarray) -> Iterator[np.ndarray]:
    """长音频在 20–27 秒之间能量最低的 100 毫秒区间中点切分。"""
    import numpy as np

    while len(wave) > RATE * 28:
        start = RATE * 20
        width = RATE // 10
        blocks = wave[start : RATE * 27].reshape(-1, width)
        cut = start + int(np.argmin(np.mean(blocks**2, axis=1))) * width + width // 2
        yield wave[:cut]
        wave = wave[cut:]
    yield wave


class Scorer:
    def __init__(self, asr_dir: Path, camp_dir: Path, references: Path):
        import sherpa_onnx
        import torch
        from funasr.models.campplus.model import CAMPPlus

        torch.set_num_threads(THREADS)
        self.references = references
        self.speakers: dict[int, torch.Tensor] = {}
        self.sv = CAMPPlus().cpu().eval()
        weights = torch.load(
            camp_dir / "campplus_cn_common.bin", map_location="cpu", weights_only=True
        )
        self.sv.load_state_dict(weights)
        self.asr = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(asr_dir / "model.int8.onnx"),
            tokens=str(asr_dir / "tokens.txt"),
            language="zh",
            use_itn=False,
            sample_rate=RATE,
            feature_dim=80,
            provider="cpu",
            num_threads=THREADS,
            decoding_method="greedy_search",
            debug=False,
        )

    def embedding(self, pieces: list[np.ndarray]) -> torch.Tensor:
        import torch
        from funasr.models.campplus.utils import extract_feature

        with torch.inference_mode():
            vectors = []
            for piece in pieces:
                features = extract_feature([torch.from_numpy(piece)])[0]
                vector = self.sv(features).flatten()
                if not torch.isfinite(vector).all() or vector.norm() < 1e-6:
                    raise ValueError("无法提取有效声纹")
                vectors.append(vector / vector.norm())
            mean = torch.stack(vectors).mean(0)
            if mean.norm() < 1e-6:
                raise ValueError("平均声纹接近零向量")
            return mean / mean.norm()

    def transcribe(self, pieces: list[np.ndarray]) -> str:
        text = []
        for piece in pieces:
            stream = self.asr.create_stream()
            stream.accept_waveform(RATE, piece.tolist())
            self.asr.decode_stream(stream)
            text.append(re.sub(r"<\|.*?\|>", "", stream.result.text or "").strip())
        return "".join(text)

    def score(self, directory: Path, row: dict[str, Any]) -> dict[str, Any]:
        ref, text, name = row["ref"], row["text"], row["file"]
        if (
            type(ref) is not int
            or ref < 1
            or not isinstance(text, str)
            or not normalize(text)
        ):
            raise ValueError(f"参考编号或目标文本无效 {name}")
        path = (directory / name).resolve()
        if (
            not path.is_relative_to(directory.resolve())
            or path.suffix.lower() != ".wav"
        ):
            raise ValueError(f"音频必须是引擎目录下的 WAV 文件 {name}")
        if ref not in self.speakers:
            source = read_audio(self.references / f"r{ref}.wav")
            self.speakers[ref] = self.embedding(list(split_audio(source)))
        wave = read_audio(path)
        pieces = list(split_audio(wave))
        cosine = self.speakers[ref].dot(self.embedding(pieces)).clamp(-1, 1).item()
        transcript = self.transcribe(pieces)
        expected, actual = normalize(text), normalize(transcript)
        edits = distance(expected, actual)
        return {
            "file": name,
            "ref": ref,
            "text": text,
            "asr": transcript,
            "expected_normalized": expected,
            "asr_normalized": actual,
            "seconds": round(len(wave) / RATE, 4),
            "edits": edits,
            "chars": len(expected),
            "cer": round(edits / len(expected), 6),
            "speaker_cosine": round(cosine, 6),
            "s": row["s"],
            "audio": row["audio"],
            "rtf": row["rtf"],
        }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    edits = sum(row["edits"] for row in rows)
    chars = sum(row["chars"] for row in rows)
    warm = rows[1:]
    return {
        "count": len(rows),
        "edits": edits,
        "chars": chars,
        "cer": round(edits / chars, 6),
        "mean_speaker_cosine": round(
            statistics.mean(row["speaker_cosine"] for row in rows), 6
        ),
        "first_seconds": rows[0]["s"],
        "warm_count": len(warm),
        "warm_rtf": round(sum(r["s"] for r in warm) / sum(r["audio"] for r in warm), 6)
        if warm
        else None,
        "warm_median_rtf": round(statistics.median(r["rtf"] for r in warm), 6)
        if warm
        else None,
    }


def evaluate(directory: Path, scorer: Scorer) -> dict[str, Any]:
    timing = directory / "timing.json"
    rows = json.loads(timing.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"需要非空数组 {timing}")
    results = []
    for index, row in enumerate(rows):
        try:
            if any(
                not math.isfinite(row[k]) or row[k] <= 0 for k in ("s", "audio", "rtf")
            ):
                raise ValueError("耗时、音频时长和 RTF 必须是正数")
            results.append(scorer.score(directory, row))
        except (
            KeyError,
            TypeError,
            OSError,
            RuntimeError,
            ValueError,
            subprocess.CalledProcessError,
        ) as error:
            raise ValueError(f"{timing} 第 {index + 1} 项出错，{error}") from error
    return {
        "engine": directory.resolve().name,
        "summary": summarize(results),
        "results": results,
    }


def deny_network(event: str, args: tuple) -> None:
    if event in {
        "socket.connect",
        "socket.getaddrinfo",
        "socket.bind",
        "socket.sendto",
    }:
        raise RuntimeError("评分期间禁止网络访问")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--asr-dir", type=Path, required=True, help="包含 model.int8.onnx 和 tokens.txt"
    )
    parser.add_argument(
        "--camp-dir", type=Path, required=True, help="包含 campplus_cn_common.bin"
    )
    parser.add_argument(
        "--references", type=Path, required=True, help="包含 r1.wav 等参考音频"
    )
    parser.add_argument(
        "engines", type=Path, nargs="+", help="包含 timing.json 和 WAV 文件的引擎目录"
    )
    args = parser.parse_args()
    os.environ.update(
        HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1"
    )
    sys.addaudithook(deny_network)
    try:
        with contextlib.redirect_stdout(sys.stderr):
            scorer = Scorer(args.asr_dir, args.camp_dir, args.references)
            engines = [evaluate(directory, scorer) for directory in args.engines]
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        parser.error(str(error))
    print(
        json.dumps(
            {
                "asr_model": "sherpa-onnx SenseVoice int8 zh ITN off",
                "sv_model": "iic/speech_campplus_sv_zh-cn_16k-common (192d)",
                "sample_rate": RATE,
                "engines": engines,
            },
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )
    )


if __name__ == "__main__":
    main()
