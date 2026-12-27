"""Standalone TTS / voice-clone worker (ported from the predecessor project's tts engines).

Runs inside the *TTS interpreter* — a Python that has one of the local engines
installed (F5-TTS or Qwen3-TTS, configured via MOSAEL_TTS_PYTHON,
autodetected from a per-engine venv in dev). Must import nothing from this app at module level
besides the standard library, so the host backend can ship it to a foreign
interpreter.

Zero-shot cloning: synthesis conditions on (reference audio + its transcript)
to speak `text` in that voice. No training.

stdin:  JSON {action: "warmup"|"synthesize", engine, text?, reference_wav?,
              reference_text?, whisper_model?}
argv:   [output_path] — the synthesized WAV (results are files: engines print
        progress bars to stdout).
When the requested engine isn't importable, synthesis raises — it never invents
audio. (Warmup still writes a tiny marker wav; nobody listens to that one.)
The result JSON reports which engine actually ran.
"""
from __future__ import annotations

import json
import math
import os
import struct
import sys
import traceback
import wave
from pathlib import Path
from typing import Any

if __package__:
    from . import f5_driver
    from .parent_watch import watch_parent
    from .line_protocol import KeyedWorkerError, error_event
    from .tts_protocol import QWEN_CUSTOM, QWEN_RUNTIMES, encode_event_line
else:
    # Executed directly by the engine's isolated interpreter; its sys.path only
    # contains this directory, not the application package.
    import f5_driver
    from parent_watch import watch_parent
    from line_protocol import KeyedWorkerError, error_event
    from tts_protocol import QWEN_CUSTOM, QWEN_RUNTIMES, encode_event_line


# ---------------------------------------------------------------------------
# 常驻模式
# ---------------------------------------------------------------------------
#: 每个进程只缓存模型。参考录音和原文随每次请求传入。
_LOADED: dict[str, Any] = {}


def _emit(payload: dict[str, Any]) -> None:
    sys.stdout.write(encode_event_line(payload))
    sys.stdout.flush()


def _progress(phase: str, fraction: float, message: str = "") -> None:
    """报**在做哪一步**,以及一个粗粒度的比例。

    不编细粒度的百分比:LLM 解码的 token 数事先不知道(上限 1023,通常远早于此停),
    拿"当前 token / 上限"当进度,会画出一条永远走不到头的条 —— 那是另一种说谎。
    """
    _emit({"event": "progress", "phase": phase, "fraction": round(fraction, 3), "message": message})


def _estimate_seconds(text: str) -> float:
    # ~4 chars/sec for CJK-ish pacing; clamp to a sane range.
    return max(1.0, min(30.0, len(text.strip()) * 0.22 + 0.6))


def write_marker_wav(path: str, text: str, sr: int = 24000) -> None:
    """预热用的占位输出。**只给预热用** —— 预热要的是"权重下下来了没有",它的 wav 没人会听。

    合成不再用它:合成的输出会被注册成素材、拖上时间线、导进成片,那里不能出现一段不是
    用户声音的东西。
    """
    seconds = _estimate_seconds(text)
    total = int(seconds * sr)
    with wave.open(path, "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sr)
        frames = bytearray()
        for i in range(total):
            fade = 1.0 - i / total
            value = int(0.06 * fade * math.sin(2 * math.pi * 196.0 * i / sr) * 32767)
            frames += struct.pack("<h", value)
        handle.writeframes(bytes(frames))


def run_f5(request: dict[str, Any], output_path: str) -> str:
    from f5_tts.api import F5TTS  # heavy, only in the TTS interpreter

    # 同一份权重只加载一次。
    # 缓存键带上权重路径:不带的话,切到日语模型时会命中上一次加载的中英模型 ——
    # 一切正常、只是念出来还是听不懂,而这正是这一整轮要修的那种失败。
    cache_key = f"f5-tts:{request.get('checkpoint') or F5_CHECKPOINT}"
    model = _LOADED.get(cache_key)
    if model is None:
        device = _pick_device()
        _progress("load", 0.1, f"首次加载权重({device})")
        # 走 ModelScope 下下来的那份在我们自己的目录里,F5TTS 不会自己去找 —— 显式指过去。
        # 声码器仍由它自己从 HF 拉(ModelScope 上没有 vocos)。
        announce_f5_fetch(request.get("reference_text") or "")
        managed = os.environ.get("MOSAEL_F5_MODEL_DIR", "").strip()
        # 用**这次请求指定的**那份权重。语言支持是模型的属性,不是引擎的(见 ai/runtime/f5_models);
        # 没指定就还是基础模型 —— 老请求、以及从别处直接调 worker 的路径原样能跑。
        ckpt = Path(managed) / (request.get("checkpoint") or F5_CHECKPOINT) if managed else None
        vocab = Path(managed) / (request.get("vocab") or F5_VOCAB) if managed else None
        if ckpt and ckpt.is_file():
            model = F5TTS(device=device, ckpt_file=str(ckpt),
                          vocab_file=str(vocab) if vocab and vocab.is_file() else "")
        else:
            model = F5TTS(device=device)
        _LOADED[cache_key] = model
    # 长短文本都走同一条路:预处理一次、逐段单独推理、自己拼。为什么不用 `model.infer`,
    # 见 f5_driver 开头 —— 它在 MPS 上把多段并发跑,进程会直接段错误。
    def on_segment(index: int, total: int) -> None:
        label = "生成中" if total == 1 else f"生成中 {index + 1}/{total}"
        _progress("generate", 0.35 + 0.55 * index / total, label)

    audio = f5_driver.synthesize(
        model,
        reference_wav=request["reference_wav"],
        reference_text=request.get("reference_text") or "",  # 空 → F5 自己听写参考音频
        text=request["text"],
        speed=float(request.get("speed") or 1.0),
        on_segment=on_segment,
    )
    model.export_wav(audio, output_path, remove_silence=False)
    return "f5-tts"


def _pick_device() -> str:
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda"
        if torch.backends.mps.is_available():
            return "mps"
    except Exception as exc:  # noqa: BLE001
        # 掉回 CPU 的代价是十倍速度,不是一个细节。此前这里 `pass`,于是"为什么这么慢"
        # 在日志里没有任何线索 —— 而这正是今天查了半天的那类问题。
        print(f"挑选计算设备失败,回落到 CPU(会慢很多):{type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
    return "cpu"


#: Qwen3-TTS 的权重目录与版本由宿主经 env 交给这里 —— worker 跑在引擎自己的解释器里,
#: import 不到本仓库,**不许在那边再抄一份版本号**(那就会漂成 "latest")。
def _qwen_model_dir(engine: str = QWEN_CUSTOM.engine_id) -> Path:
    variable = f"{QWEN_RUNTIMES[engine].env_prefix}_MODEL_DIR"
    configured = os.environ.get(variable, "").strip()
    if configured:
        path = Path(configured).expanduser()
        if (path / "model.safetensors").is_file() and (path / "speech_tokenizer" / "model.safetensors").is_file():
            return path
    raise KeyedWorkerError(
        "runtimeErr_qwenModelMissing",
        f"Qwen3-TTS weights not found for {engine}. Download the selected model under Admin → Engines "
        f"or set {variable} to its local directory.",
    )


def _qwen_device() -> tuple[str, Any]:
    """这台机器上拿什么跑。CUDA 优先(和接 MPS 之前一样),其次 Apple 的 MPS,最后 CPU。

    MPS 于 2026-10-20 在 M4 Max / macOS 27 / torch 2.14.1 / qwen-tts 0.1.1 上**真机验过**
    (docs/validation/2026-10-20-qwen-tts-mps.md):完全贪心解码时与 CPU 逐样本一致
    (最大差 1 个 16-bit LSB),速度约 1.7×(RTF 1.70 → 0.98),首句还要多约 4 s 的
    MPS kernel 冷启动;内存按 12 GB 规划,16 GB 的 Mac 偏紧(16 GB 机器上没验过)。

    dtype **必须 float32**:同一份权重下 MPS 的 bf16 又慢又不一致(同文档 §6.2),
    不要照 CUDA 那支用 bfloat16。

    返回 `(device_map, dtype)`。torch 不在(例如结构化测试里)时返回 CPU + None,让上游用它自己的默认。
    """
    try:
        import torch  # heavy, only in the TTS interpreter
    except Exception as exc:  # noqa: BLE001 — 没 torch 时下面的 import 也会失败,这里只是先挑设备
        print(f"没有 torch,按 CPU 跑(会慢很多):{type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        return "cpu", None
    if torch.cuda.is_available():
        return "cuda:0", torch.bfloat16
    # MPS 只在 CUDA 之后:两种都可用时仍然先 CUDA(那一支的行为没有被这次改动动过)。
    # 回落过一次之后也不会再回到这里 —— 缓存里放的就是 CPU 那份(见 `run_qwen`)。
    if torch.backends.mps.is_available():
        return "mps", torch.float32
    # CPU 用 float32:官方 CPU 指南实测 float16/bfloat16 在 CPU 上要么慢要么精度出问题。
    return "cpu", torch.float32


def _write_wave(path: str, samples: Any, sample_rate: int) -> None:
    """把模型给的 float 波形写成 16-bit PCM wav。

    不用 soundfile:它虽然随 qwen-tts 一起装上了,但这一条路只依赖 stdlib + numpy(qwen-tts 本来就要
    numpy),少一个"能 import 但版本不对"的失败面。
    """
    import numpy as np

    values = np.asarray(samples, dtype=np.float32).reshape(-1)
    pcm = (np.clip(values, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(path, "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(int(sample_rate))
        handle.writeframes(pcm.tobytes())


def _qwen_mps_failure(what: str, exc: BaseException, cost: str) -> None:
    """MPS 真报错:原始原因和栈原样留下,并说清回落 CPU 要付什么代价。**不许静默换设备**。"""
    traceback.print_exc(file=sys.stderr)
    print(
        f"Qwen3-TTS 在 MPS 上{what}失败,回落到 CPU({cost};之后这个引擎进程都用 CPU,"
        f"生成比 MPS 慢约 1.7×)。MPS 不可用的原因:{type(exc).__name__}: {exc}",
        file=sys.stderr,
        flush=True,
    )


def _load_qwen(model_class: Any, path: Path, *, force_cpu: bool = False, size: str = "4.5 GB") -> tuple[Any, str]:
    """按 `_qwen_device()` 挑的设备加载权重;MPS 真报错时回落到 CPU 再加载一次。

    `force_cpu` 是给「MPS 生成时才炸」那条路用的:换 CPU 重载一遍,也不再把同一个坏后端试第二次。
    返回 `(model, device)`:device 让调用方知道这份实例是不是刚在 MPS 上建起来的 ——
    只有那种情况下的第一次生成失败才值得再回落一次(见 `run_qwen`)。
    """
    if force_cpu:
        import torch  # 刚才就在 MPS 上跑过,这个 import 不会失败

        device, dtype = "cpu", torch.float32
    else:
        device, dtype = _qwen_device()
    _progress("load", 0.1, f"首次加载 Qwen3-TTS 权重({device})")
    kwargs: dict[str, Any] = {"device_map": device}
    if dtype is not None:
        kwargs["dtype"] = dtype
    try:
        return model_class.from_pretrained(str(path), **kwargs), device
    except Exception as exc:  # noqa: BLE001 — MPS 是新的失败面,回落是这里行为的一部分
        if device != "mps":
            raise
        _qwen_mps_failure("加载", exc, f"这一次需要重新加载 {size} 权重")
        kwargs["device_map"] = "cpu"
        _progress("load", 0.1, "MPS 不可用,改用 CPU 重新加载")
        return model_class.from_pretrained(str(path), **kwargs), "cpu"


def _qwen_generate(model: Any, request: dict[str, Any], *, clone: bool) -> tuple[Any, int]:
    """一次生成。抽出来是为了「MPS 失败后换 CPU 把同一段再跑一遍」不必把参数抄第二份。"""
    if clone:
        # 只读本机音色库的 WAV。传入波形，避免 SDK 把路径识别成 URL 或 Base64。
        import soundfile as sf

        audio, rate = sf.read(request["reference_wav"], dtype="float32")
        return model.generate_voice_clone(
            text=request["text"],
            language=request.get("language") or "Auto",
            ref_audio=(audio, rate),
            ref_text=request["reference_text"].strip(),
        )
    return model.generate_custom_voice(
        text=request["text"],
        # 上游认 "Auto" 或具体语言名;能确证的语言由宿主算好,拿不准就交 Auto。
        language=request.get("language") or "Auto",
        speaker=request.get("speaker") or "vivian",
    )


def run_qwen(request: dict[str, Any], output_path: str) -> str:
    """Base 使用参考录音与原文，CustomVoice 使用预置音色。每个常驻进程仅复用模型。"""
    engine = request.get("engine", QWEN_CUSTOM.engine_id)
    runtime = QWEN_RUNTIMES[engine]
    if runtime.clones_voices:
        reference = request.get("reference_wav")
        if not reference or not Path(reference).is_file():
            raise KeyedWorkerError("voiceErr_referenceMissing", "Voice reference missing")
        if not (request.get("reference_text") or "").strip():
            raise KeyedWorkerError("voiceErr_referenceTextRequired", "Reference transcript required", label=runtime.label)
    size = os.environ.get(f"{runtime.env_prefix}_SIZE", "" if runtime.clones_voices else "4.5 GB")
    path = _qwen_model_dir(engine)
    cache_key = f"{engine}:{path}"
    from qwen_tts import Qwen3TTSModel  # heavy, only in the TTS interpreter

    model = _LOADED.get(cache_key)
    # 只有「刚在 MPS 上加载好、还没成功生成过」的这一次才值得回落:同一份 MPS 实例之后再报错,
    # 就不再是"MPS 跑不起来",重载一遍只会给错误外面再加一层代价(见 `_qwen_mps_failure`)。
    loaded_on: str | None = None
    if model is None:
        model, loaded_on = _load_qwen(Qwen3TTSModel, path, size=size)
        _LOADED[cache_key] = model
    _progress("generate", 0.35, "生成中")
    try:
        wavs, sample_rate = _qwen_generate(model, request, clone=runtime.clones_voices)
    except Exception as exc:  # noqa: BLE001 — MPS 的失败面要回落,别的照旧往上抛
        if loaded_on != "mps":
            raise
        del model  # 先放开 MPS 实例,别让 CPU 那份和它同时占着内存
        _LOADED.pop(cache_key, None)  # 回落成功后缓存里就是 CPU 那份,后面的请求不会再碰 MPS
        _qwen_mps_failure(
            "生成", exc,
            f"这一次需要重新加载 {size} 权重并再次合成",
        )
        model, _ = _load_qwen(Qwen3TTSModel, path, force_cpu=True)
        _LOADED[cache_key] = model
        _progress("generate", 0.35, "MPS 不可用,改用 CPU 重新生成")
        wavs, sample_rate = _qwen_generate(model, request, clone=runtime.clones_voices)
    if not wavs:
        raise KeyedWorkerError("runtimeErr_qwenNoAudio", "Qwen3-TTS returned no audio")
    _progress("encode", 0.9, "写出音频")
    _write_wave(output_path, wavs[0], int(sample_rate))
    return engine


def synthesize(request: dict[str, Any], output_path: str) -> str:
    """引擎跑不起来就**报错**,不写一段正弦音冒充结果。

    此前这里 catch 一切、写占位音、返回 "placeholder",宿主照样把任务标成成功并把它注册成音频
    素材 —— 用户拖到时间线上听到的是"嘟——"。一段听起来像结果的东西比一条错误难查得多:
    错误会停在任务上,而假结果会一路走到成片里。
    """
    engine = (request.get("engine") or "f5-tts").strip().lower()
    if engine in QWEN_RUNTIMES:
        return run_qwen({**request, "engine": engine}, output_path)
    if engine == "f5-tts":
        return run_f5(request, output_path)
    raise KeyedWorkerError("voiceErr_unknownCloneModel", "Unknown local speech engine", model=engine)


#: F5 在 ModelScope 上的仓库和要取的那两个文件。整仓有五个 1.35 GB 的检查点(不同版本),
#: 只取当前 f5_tts 默认用的那一个 —— 整仓拉是 6.7 GB,而我们只需要其中一份。
F5_MODELSCOPE_REPO = "AI-ModelScope/F5-TTS"
F5_CHECKPOINT = "F5TTS_v1_Base/model_1250000.safetensors"
F5_VOCAB = "F5TTS_v1_Base/vocab.txt"


def _modelscope_file(repo: str, path: str, local_dir: str) -> str:
    from modelscope import snapshot_download  # type: ignore

    root = snapshot_download(repo, local_dir=local_dir, allow_patterns=[path])
    return str(Path(root) / path)


#: F5 还要的声码器。它只在 HuggingFace 上(ModelScope 三个命名空间都是 404)。
F5_VOCODER_CACHE = "models--charactr--vocos-mel-24khz"
#: 参考文本留空时,F5 用它来"自动识别"参考音频 —— 约 1.6 GB,也只在 HuggingFace 上。
F5_ASR_CACHE = "models--openai--whisper-large-v3-turbo"


def _hf_cache_roots() -> list[Path]:
    roots = []
    for env in ("HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE"):
        if os.environ.get(env):
            roots.append(Path(os.environ[env]))
    if os.environ.get("HF_HOME"):
        roots.append(Path(os.environ["HF_HOME"]) / "hub")
    roots.append(Path.home() / ".cache" / "huggingface" / "hub")
    return [r for r in roots if r.is_dir()]


def _hf_cached(cache_dir_name: str) -> bool:
    """这个仓库**真的**在缓存里(有字节,不只是一个空目录)。

    下载中断可能只留下空的 refs/main，因此不能只判断目录是否存在。
    """
    for root in _hf_cache_roots():
        blobs = root / cache_dir_name / "blobs"
        if blobs.is_dir() and any(f.stat().st_size > 1_000_000 for f in blobs.glob("*") if f.is_file()):
            return True
    return False


def announce_f5_fetch(reference_text: str = "") -> None:
    """要下东西就说在**下**,别说成"加载"。

    用户选了 F5,界面十几分钟停在「首次加载权重」,而那段时间进程 CPU 0.1% —— 它在下载
    声码器(约 55 MB;这台机器上 HuggingFace 是 46 KB/s)。两件事的等待理由完全不同:
    加载是本地的、只能等;下载慢是网络问题,用户可以换源、可以先去干别的、可以判断
    "这不正常"。**说成"加载"就把一个可判断的处境变成了不可判断的处境。**
    """
    if not _hf_cached(F5_VOCODER_CACHE):
        _progress("download", 0.08,
                  "正在从 HuggingFace 下载声码器(约 55 MB);网络慢时这一步要十几分钟,只下这一次")
    # "自动识别"听起来是免费的,实际是再下一个 1.6 GB 的模型。**代价要在付出之前说**,
    # 而且要说清怎么绕开 —— 填上参考文本就完全不走这条路。
    if not (reference_text or "").strip() and not _hf_cached(F5_ASR_CACHE):
        _progress("download", 0.08,
                  "参考文本留空,F5 要先下载识别模型(Whisper,约 1.6 GB)来听参考音频说了什么;"
                  "给音色填上参考文本可以完全跳过这一步")


def fetch_f5_weights() -> None:
    """F5 的大文件走 ModelScope,小的(vocos 声码器)仍然走 HF。

    实测这台机器上 HF 和 hf-mirror 都是 46 KB/s,ModelScope ~9 MB/s:1.35 GB 的检查点
    是八小时和三分钟的区别。而 vocos(约 55 MB)在 ModelScope 上没有(AI-ModelScope /
    charactr / iic 三个命名空间都是 404),就算慢也只有二十分钟 —— 留给 f5_tts 自己去拉。

    选 HF 时这里什么都不做:F5TTS 构造时自己会拉,抢着下一份只会下两遍。
    """
    if os.environ.get("MOSAEL_MODEL_SOURCE", "").strip() != "modelscope":
        return
    target = os.environ.get("MOSAEL_F5_MODEL_DIR", "").strip()
    if not target:
        return
    for path in (F5_CHECKPOINT, F5_VOCAB):
        _modelscope_file(F5_MODELSCOPE_REPO, path, target)


def _hf_file(repo: str, path: str, local_dir: str) -> str:
    from huggingface_hub import hf_hub_download  # type: ignore

    return hf_hub_download(repo_id=repo, filename=path, local_dir=local_dir)


def fetch_named_model(request: dict[str, Any]) -> str:
    """按名字拉一份 F5 权重(检查点 + vocab)到托管目录。

    走哪条源由**这一次的请求**说了算:ModelScope 上有就走它(实测比 HF 快两个数量级),
    没有的社区微调只能走 HF。两个文件逐个拉,不拉整仓 —— `Jmica/F5TTS` 整仓有四份检查点,
    而我们只要其中一份。
    """
    target = request.get("target") or os.environ.get("MOSAEL_F5_MODEL_DIR", "").strip()
    if not target:
        raise KeyedWorkerError("runtimeErr_f5NoTarget", "no weights directory was given")
    # 每个模型落进自己的子目录:这些社区权重的 vocab **全叫 vocab.txt**,共用一个目录会互相覆盖。
    subdir = (request.get("subdir") or "").strip()
    if subdir:
        target = str(Path(target) / subdir)
    files = [path for path in (request.get("checkpoint"), request.get("vocab")) if path]
    modelscope_repo = (request.get("modelscope_repo") or "").strip()
    use_modelscope = bool(modelscope_repo) and os.environ.get("MOSAEL_MODEL_SOURCE", "").strip() == "modelscope"
    for index, path in enumerate(files):
        _progress("download", 0.1 + 0.8 * index / max(1, len(files)), f"下载 {path}")
        if use_modelscope:
            _modelscope_file(modelscope_repo, path, target)
        else:
            _hf_file(str(request.get("hf_repo") or ""), path, target)
    _progress("download", 1.0, "下载完成")
    return "f5-tts"


def _modelscope_snapshot(model_id: str, local_dir: str, revision: str = "") -> str:
    from modelscope import snapshot_download  # type: ignore

    # 空 revision 时保持老行为(ModelScope 自己的默认分支),有就钉死。
    if revision:
        return snapshot_download(model_id, local_dir=local_dir, revision=revision)
    return snapshot_download(model_id, local_dir=local_dir)


def _hf_snapshot(**kwargs: Any) -> str:
    from huggingface_hub import snapshot_download  # type: ignore

    return snapshot_download(**kwargs)


def _required_env(name: str, key: str) -> str:
    """宿主没给这一项就**别下** —— 少了 revision 的下载等于去拿 latest,而那会漂。"""
    value = os.environ.get(name, "").strip()
    if not value:
        raise KeyedWorkerError(key, f"{name} is not set by the host")
    return value


def fetch_qwen_weights(engine: str = QWEN_CUSTOM.engine_id) -> None:
    """把 Qwen3-TTS 的**钉住的那一版**权重拉到托管目录。

    两个源各钉各的 revision(HF 是 git commit,ModelScope 是它自己的 revision)—— 宿主经 env
    把两个都交进来,所以这里没有一处会漂成 "latest"。
    """
    prefix = QWEN_RUNTIMES[engine].env_prefix
    target = _required_env(f"{prefix}_MODEL_DIR", "runtimeErr_qwenNoTarget")
    source = os.environ.get("MOSAEL_MODEL_SOURCE", "").strip()
    if source == "modelscope":
        repo = _required_env(f"{prefix}_MODELSCOPE_REPO", "runtimeErr_qwenNoRevision")
        revision = _required_env(f"{prefix}_MODELSCOPE_REVISION", "runtimeErr_qwenNoRevision")
        _progress("download", 0.1, f"下载 {repo}@{revision[:8]}")
        _modelscope_snapshot(repo, local_dir=target, revision=revision)
    else:
        repo = _required_env(f"{prefix}_REPO", "runtimeErr_qwenNoRevision")
        revision = _required_env(f"{prefix}_REVISION", "runtimeErr_qwenNoRevision")
        _progress("download", 0.1, f"下载 {repo}@{revision[:8]}")
        _hf_snapshot(repo_id=repo, revision=revision, local_dir=target)
    _progress("download", 1.0, "下载完成")


def warmup(request: dict[str, Any], output_path: str) -> str:
    """Construct the engine so its weights download; write a tiny marker wav."""
    engine = (request.get("engine") or "f5-tts").strip().lower()
    try:
        if engine in QWEN_RUNTIMES:
            fetch_qwen_weights(engine)
        elif engine == "f5-tts":
            fetch_f5_weights()  # ModelScope 那条路先把大文件拿下来
            from f5_tts.api import F5TTS

            F5TTS(device="cpu")
        else:
            raise KeyedWorkerError("voiceErr_unknownCloneModel", "Unknown local speech engine", model=engine)
        write_marker_wav(output_path, "预热")
        return engine
    except Exception:
        # **不吞**。此前这里 `except Exception: return "placeholder"` —— 退出码 0、stderr 空,
        # 宿主手里两样东西同时为空,只好在界面上猜一句「下载未完成,可能引擎未安装」。
        # 而被扔掉的那句话恰好是唯一有用的:
        #     LocalEntryNotFoundError: ... Please check your connection
        # (实测就是「模型下载源」选的镜像在这台机器上下不动。)
        # 一个吞掉的异常就是一次删掉的证据。
        traceback.print_exc(file=sys.stderr)
        raise


def execute_request(request: dict[str, Any]) -> tuple[str, str]:
    """Dispatch one wire request for both daemon and one-shot execution modes."""
    action = str(request.get("action") or "synthesize").strip().lower()
    if action == "fetch_model":
        return fetch_named_model(request), ""
    output_path = str(request.get("output_path") or "").strip()
    if not output_path:
        raise ValueError(f"TTS worker action {action!r} requires output_path")
    if action == "warmup":
        return warmup(request, output_path), output_path
    if action == "synthesize":
        return synthesize(request, output_path), output_path
    raise ValueError(f"unknown TTS worker action: {action}")


def serve() -> None:
    """按行收请求,权重留在内存里。一个进程只服务一个引擎(两套权重同时挂是 30 GB)。"""
    watch_parent()  # 宿主没了就跟着退(见 workers/parent_watch)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            _progress("load", 0.05, "准备引擎")
            engine_used, output_path = execute_request(request)
            _emit({"event": "done", "engine": engine_used, "output": output_path})
        except Exception as exc:  # noqa: BLE001 — 常驻进程要**活下去**,把失败报回去就行
            traceback.print_exc(file=sys.stderr)
            _emit(error_event(exc))


def main() -> None:
    if "--serve" in sys.argv[1:]:
        serve()
        return
    request = json.loads(sys.stdin.read())
    output_path = sys.argv[1]
    request["output_path"] = output_path
    engine_used, _ = execute_request(request)
    # Sidecar result file so the host knows which engine actually ran.
    with open(output_path + ".json", "w", encoding="utf-8") as handle:
        json.dump({"engine": engine_used}, handle)


if __name__ == "__main__":
    main()
