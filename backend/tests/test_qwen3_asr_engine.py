"""Qwen3-ASR 引擎(ADR 0122):登记、选哪一档、请求里带什么、逐字时间怎么切成分段、删一档不伤另一档。

真跑模型要几个 GB 的权重和 torch,不在单测里;这里钉的是**我们自己写的那部分**。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.ai.runtime import asr_models
from app.ai.runtime.workers import asr as asr_worker


def _item(text: str, start: float, end: float) -> SimpleNamespace:
    return SimpleNamespace(text=text, start_time=start, end_time=end)


# ---------------------------------------------------------------------------
# 登记
# ---------------------------------------------------------------------------
def test_引擎登记在每一处() -> None:
    """依赖、目录条目、本机引擎名单、worker 分发 —— 少一处,症状分别是装不上、看不到、挑不中、跑不了。"""
    from app.domain.voices import transcription

    assert asr_models.ENGINES["qwen3-asr"].module == "qwen_asr"
    assert [one.id for one in asr_models.CATALOG if one.engine == "qwen3-asr"] == ["qwen3-asr-0.6b", "qwen3-asr-1.7b"]
    assert next(iter(transcription.LOCAL_ENGINES)) == "qwen3-asr", "高精度档排第一,装了它的人默认用它"
    assert asr_worker._RUNNERS["qwen3-asr"] is asr_worker.run_qwen3_asr
    assert asr_worker._WARMUPS["qwen3-asr"] is asr_worker.warmup_qwen3_asr


def test_两档共用同一个对齐器() -> None:
    small, large = (entry for entry in asr_models.CATALOG if entry.engine == "qwen3-asr")
    assert small.request["aligner_model"] == large.request["aligner_model"] == asr_models.QWEN3_ALIGNER_REPO
    assert asr_models._QWEN3_ALIGNER in small.sub_models and asr_models._QWEN3_ALIGNER in large.sub_models
    assert small.request["qwen_model"] == "Qwen/Qwen3-ASR-0.6B"
    assert large.request["qwen_model"] == "Qwen/Qwen3-ASR-1.7B"


# ---------------------------------------------------------------------------
# 这次用哪一档
# ---------------------------------------------------------------------------
def test_点名的那一档属于这个引擎才用它(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(asr_models, "_is_installed", lambda entry: False)
    assert asr_models.entry_for_transcribe("qwen3-asr", "qwen3-asr-1.7b").id == "qwen3-asr-1.7b"
    # 点名的是别家的权重:不拿它去猜这一家的分档,用这一家自己的默认档。
    assert asr_models.entry_for_transcribe("qwen3-asr", "whisperx-large-v3").id == "qwen3-asr-0.6b"


def test_没点名时用已经装好的那一档(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(asr_models, "_is_installed", lambda entry: entry.id == "qwen3-asr-1.7b")
    assert asr_models.entry_for_transcribe("qwen3-asr").id == "qwen3-asr-1.7b"


def test_请求里带着模型源与这一档的仓库(monkeypatch: pytest.MonkeyPatch) -> None:
    """权重由 worker 从 HF 取;默认源是 hf-mirror 的那部分用户,huggingface.co 往往是不可达的。"""
    monkeypatch.setattr(asr_models.tts_config, "get", lambda: SimpleNamespace(hf_endpoint="https://hf-mirror.com"))
    entry = next(entry for entry in asr_models.CATALOG if entry.id == "qwen3-asr-1.7b")
    warm, run = asr_models.engine_request(entry, "warmup"), asr_models.engine_request(entry, "transcribe")
    assert warm["action"] == "warmup" and run["action"] == "transcribe"
    assert {key: value for key, value in warm.items() if key != "action"} == {
        key: value for key, value in run.items() if key != "action"
    }, "预热和转写读的必须是同一份"
    # 配的源在前、官方源在后:镜像经代理会 308 跳回官方源,而 huggingface_hub 不跟跨域跳转。
    assert run["hf_endpoints"] == ["https://hf-mirror.com", "https://huggingface.co"]
    assert run["qwen_model"] == "Qwen/Qwen3-ASR-1.7B"


def test_转写把点名的那一档交给_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.domain.voices import transcription

    seen: dict = {}
    monkeypatch.setattr(transcription, "_invoke_asr_worker", lambda _audio, _python, request: seen.update(request) or {})
    monkeypatch.setattr(asr_models.tts_config, "get", lambda: SimpleNamespace(hf_endpoint="https://huggingface.co"))
    transcription.transcribe_with_engine(Path("x.wav"), "python", "qwen3-asr", "zh", model_id="qwen3-asr-1.7b")
    assert seen["provider"] == "qwen3-asr" and seen["action"] == "transcribe"
    assert seen["qwen_model"] == "Qwen/Qwen3-ASR-1.7B" and seen["language"] == "zh"
    assert seen["hf_endpoints"] == ["https://huggingface.co"], "配的就是官方源时不重复试"


# ---------------------------------------------------------------------------
# worker:语种与分段
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(("requested", "expected"), [("zh", "Chinese"), ("zh-CN", "Chinese"), ("EN", "English"),
                                                      ("yue", "Cantonese"), ("", None), ("auto", None), ("xx", None)])
def test_语种代码换成模型认的名字(requested: str, expected: str | None) -> None:
    assert asr_worker.qwen_language(requested) == expected


def test_模型报的语种换回代码() -> None:
    assert asr_worker.qwen_language_code("Chinese") == "zh"
    assert asr_worker.qwen_language_code("Chinese,English") == "zh", "分块语种不同时取第一个"
    assert asr_worker.qwen_language_code("") == ""


def test_中文按句末标点切段_标点留在段文本里() -> None:
    text = "你好,世界。今天天气不错!"
    items = [_item(ch, i * 0.2, i * 0.2 + 0.18) for i, ch in enumerate("你好世界今天天气不错")]
    segments = asr_worker.qwen_segments(text, items)
    assert [one["text"] for one in segments] == ["你好,世界。", "今天天气不错!"]
    assert [len(one["words"]) for one in segments] == [4, 6]
    assert segments[0]["start"] == 0.0 and segments[0]["end"] == pytest.approx(0.78)
    assert segments[1]["start"] == pytest.approx(0.8)


def test_英文保留词间空格_句号收段() -> None:
    text = "Hello there. How are you?"
    words = ["Hello", "there", "How", "are", "you"]
    items = [_item(word, i * 0.5, i * 0.5 + 0.4) for i, word in enumerate(words)]
    segments = asr_worker.qwen_segments(text, items)
    assert [one["text"] for one in segments] == ["Hello there.", "How are you?"]
    assert [w["word"] for w in segments[1]["words"]] == ["How", "are", "you"]


def test_没有标点的长段落按停顿切开() -> None:
    text = "第一句第二句"
    items = [_item(ch, t, t + 0.2) for ch, t in zip("第一句第二句", (0.0, 0.2, 0.4, 3.0, 3.2, 3.4))]
    assert [one["text"] for one in asr_worker.qwen_segments(text, items)] == ["第一句", "第二句"]


def test_没有时间戳时不编分段() -> None:
    assert asr_worker.qwen_segments("什么都没对上", []) == []


# ---------------------------------------------------------------------------
# 删一档不伤另一档
# ---------------------------------------------------------------------------
def test_删掉一档时留着另一档还在用的对齐器(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    hub = tmp_path / "hub"
    for entry in asr_models.CATALOG:
        if entry.engine == "qwen3-asr":
            for sub in entry.sub_models:
                (hub / sub.cache_dir).mkdir(parents=True, exist_ok=True)
                (hub / sub.cache_dir / "model.safetensors").write_bytes(b"w")
    monkeypatch.setattr(asr_models, "_cache_roots", lambda engine: [hub])
    monkeypatch.setattr(asr_models, "MANAGED_ASR_ROOT", tmp_path / "asr")
    monkeypatch.setattr(asr_models, "_is_installed", lambda entry: (hub / entry.sub_models[0].cache_dir).is_dir())
    monkeypatch.setattr(asr_models, "clear_runtime_probes", lambda: None)

    asr_models.remove("qwen3-asr-0.6b")

    assert not (hub / "models--Qwen--Qwen3-ASR-0.6B").exists()
    assert (hub / asr_models._QWEN3_ALIGNER.cache_dir).is_dir(), "1.7B 还装着,对齐器得留着"
    assert (hub / "models--Qwen--Qwen3-ASR-1.7B").is_dir()

    asr_models.remove("qwen3-asr-1.7b")
    assert not (hub / asr_models._QWEN3_ALIGNER.cache_dir).exists(), "最后一档删掉时对齐器一起走"
