"""用真实的常驻 TTS 进程离线复测。用法见 docs/validation/2026-12-28-voice-clone.md。

需要 POSIX、已安装引擎的解释器及本地权重。输出目录必须是新的，避免混入上次的 WAV。
"""

from __future__ import annotations

import argparse
import json
import os
import resource
import signal
import subprocess
import sys
import time
import wave
from pathlib import Path

WORKERS = Path(__file__).resolve().parents[2] / "backend/app/ai/runtime/workers"
sys.path.insert(0, str(WORKERS))
from tts_protocol import EVENT_PREFIX, QWEN_RUNTIMES, decode_event_line

TRANSCRIPTS = {
    2: "对，这就是我，万人敬仰的太乙真人。",
    3: "雨过天晴，路旁的树叶上挂着水珠。远处的小船慢慢靠近了码头。",
}
SHORT = (
    "春天来了，院子里的桃花开了。",
    "剪辑完成后，请检查字幕和声音是否同步。",
    "今天下午三点，我们在图书馆门口见，记得带上那本蓝色的书。",
)
SUITES = {
    "short": [(ref, text) for text in SHORT for ref in (3, 2)] + [(3, SHORT[0])],
    "long": [
        (3, SHORT[0]),
        (
            2,
            "沿着长长的河堤往前走，经过银行后向右转。路口正在施工，请重新选择一条安全的路线。",
        ),
        (
            3,
            "剪辑完成以后，先把背景音乐调低一些，再检查旁白和画面是否同步。确认没有问题，就把完整的视频导出，发给负责审核的同事。",
        ),
    ],
}


def synthesize(
    worker: subprocess.Popen[str],
    engine: str,
    ref: int,
    source: Path,
    text: str,
    wav: Path,
) -> None:
    assert worker.stdin and worker.stdout
    request = {
        "engine": engine,
        "text": text,
        "reference_wav": str(source),
        "reference_text": TRANSCRIPTS[ref],
        "output_path": str(wav),
        "language": "Auto",
        "speed": 1.0,
    }
    print(json.dumps(request), file=worker.stdin, flush=True)
    for line in worker.stdout:
        # 某些库的进度条没有换行。
        if EVENT_PREFIX not in line:
            continue
        event = decode_event_line(line[line.index(EVENT_PREFIX) :])
        if event and event["event"] == "error":
            raise RuntimeError(event["message"])
        if event and event["event"] == "done":
            if event["engine"] != engine or Path(event["output"]) != wav:
                raise RuntimeError("引擎或输出文件与请求不符")
            return
    raise RuntimeError("工作进程提前退出")


def timeout(*_) -> None:
    raise TimeoutError("单句超时")


def benchmark(args: argparse.Namespace) -> None:
    dest = args.output.resolve()
    dest.mkdir(mode=0o700, parents=True, exist_ok=False)
    env = {
        key: os.environ[key]
        for key in ("HOME", "PATH", "TMPDIR", "LANG", "HF_HOME", "DYLD_LIBRARY_PATH")
        if key in os.environ
    }
    env.update(
        PYTORCH_ENABLE_MPS_FALLBACK="1",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        TOKENIZERS_PARALLELISM="false",
    )
    env[args.variable] = str(args.model_dir.resolve())
    if args.source_dir:
        env["MOSAEL_FISH_REPO_DIR"] = str(args.source_dir.resolve())
    rows = []
    signal.signal(signal.SIGALRM, timeout)
    start = time.monotonic()
    worker = subprocess.Popen(
        [str(args.python), "-u", str(args.worker), "--serve"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env=env,
        start_new_session=True,
    )
    try:
        for index, (ref, text) in enumerate(SUITES[args.suite]):
            wav = dest / f"{index}.wav"
            if index:
                start = time.monotonic()
            signal.alarm(args.timeout)
            synthesize(
                worker,
                args.engine,
                ref,
                args.references.resolve() / f"r{ref}.wav",
                text,
                wav,
            )
            signal.alarm(0)
            elapsed = time.monotonic() - start
            with wave.open(str(wav)) as audio:
                seconds = audio.getnframes() / audio.getframerate()
            if not seconds:
                raise ValueError("音频为空")
            rows.append(
                {
                    "file": wav.name,
                    "ref": ref,
                    "text": text,
                    "s": elapsed,
                    "audio": seconds,
                    "rtf": elapsed / seconds,
                }
            )
            print(
                f"{wav.name}  {elapsed:.2f} s / {seconds:.2f} s  RTF {elapsed / seconds:.3f}",
                flush=True,
            )
    finally:
        signal.alarm(0)
        if worker.poll() is None:
            os.killpg(worker.pid, signal.SIGTERM)
            try:
                worker.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(worker.pid, signal.SIGKILL)
                worker.wait()
    (dest / "timing.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    print(f"Peak RSS {peak / (2**30 if sys.platform == 'darwin' else 2**20):.2f} GiB")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    variables = {
        **{
            spec.engine_id: f"{spec.env_prefix}_MODEL_DIR"
            for spec in QWEN_RUNTIMES.values()
            if spec.clones_voices
        },
        "f5-tts": "MOSAEL_F5_MODEL_DIR",
        "fish-speech": "MOSAEL_FISH_MODEL_DIR",
    }
    parser.add_argument("--engine", required=True, choices=variables)
    parser.add_argument("--worker", type=Path, default=WORKERS / "tts.py")
    parser.add_argument("--python", type=Path, required=True)
    parser.add_argument("--references", type=Path, required=True)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument(
        "--source-dir", type=Path, help="仅用于带独立源码目录的旧版基线"
    )
    parser.add_argument("--suite", choices=SUITES, default="short")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=250)
    args = parser.parse_args()
    if args.timeout <= 0 or not args.model_dir.is_dir():
        parser.error("请提供正数超时时间和有效权重目录")
    for ref in TRANSCRIPTS:
        if not (args.references / f"r{ref}.wav").is_file():
            parser.error(f"缺少参考录音 r{ref}.wav")
    args.variable = variables[args.engine]
    benchmark(args)


if __name__ == "__main__":
    main()
