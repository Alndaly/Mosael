"""下载源应决定实际使用的客户端、模型仓库和版本。"""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.ai.runtime import config as tts_config
from app.ai.runtime import qwen_models, tts_models
from app.ai.runtime.workers import tts as tts_worker


def test_modelscope_is_offered_for_qwen_base() -> None:
    assert "modelscope" in tts_models.sources_for(qwen_models.CLONE_ENGINE_ID)


def test_qwen_base_download_pins_both_repositories() -> None:
    """同名的 0.6B Base 在两个源上有不同的提交，不能跟随默认分支或借用 CustomVoice。"""
    env = {key: value for key, value in tts_models.worker_env().items() if key.startswith("MOSAEL_QWEN_CLONE_")}
    repo = "Qwen/Qwen3-TTS-12Hz-0.6B-Base"

    assert env.get("MOSAEL_QWEN_CLONE_REPO") == repo
    assert env.get("MOSAEL_QWEN_CLONE_MODELSCOPE_REPO") == repo
    assert env.get("MOSAEL_QWEN_CLONE_REVISION") == "5d83992436eae1d760afd27aff78a71d676296fc"
    assert env.get("MOSAEL_QWEN_CLONE_MODELSCOPE_REVISION") == "fda1995a3162ad0488393cc366b82ca59c91c08e"


def test_larger_qwen_base_uses_verified_weights_and_separate_revisions() -> None:
    model = qwen_models.MODELS["qwen-clone-1.7b"]
    assert model.repo == model.modelscope_repo == "Qwen/Qwen3-TTS-12Hz-1.7B-Base"
    assert model.hf_revision == "fd4b254389122332181a7c3db7f27e918eec64e3"
    assert model.modelscope_revision == "dfb4a462f62f8f831ff0ffabf31189fc9d4344fd"
    assert model.total_bytes == 4_544_229_700
    assert model.files["model.safetensors"].sha256 == "38fc7fc51c5e776e840414b6fd443962e9411b9654888fd7913e4da643cb857c"
    assert model.files["speech_tokenizer/model.safetensors"] == qwen_models.CLONE_MODEL.files["speech_tokenizer/model.safetensors"]


def test_modelscope_is_offered_for_f5_too() -> None:
    """这一条推翻了它自己的上一版。

    上一版写的是「ModelScope 对 F5 无效,所以不该列出来」,理由是 F5 还要
    charactr/vocos-mel-24khz 而 ModelScope 上没有它(实测 404,三个命名空间都查过)。
    那个事实没变,但由它推出的结论错了:F5 的**大头**是 1.35 GB 的检查点,
    而它在 AI-ModelScope/F5-TTS 上。在这台 46 KB/s 的网络上,那是八小时和三分钟的区别;
    剩下的 vocos 只有 55 MB,慢也只有二十分钟。

    判据仍然是「选项要么真的改变什么」—— 它改变了那 1.35 GB 的去处,所以它成立。
    "只能供一半"不等于"不该有",要看是哪一半。
    """
    assert "modelscope" in tts_models.sources_for("f5-tts")


def test_every_engine_can_always_fall_back_to_huggingface() -> None:
    """至少留一条谁都能走的路,否则换个引擎就没源可选了。"""
    for engine in tts_models.CATALOG:
        assert "hf" in tts_models.sources_for(engine.id)


def test_the_worker_is_told_which_source_to_use(monkeypatch) -> None:
    """下载跑在 worker 子进程里,它得知道这一次走哪条路。"""
    monkeypatch.setattr(tts_config, "_cached", None, raising=False)
    source = tts_models.worker_env().get("MOSAEL_MODEL_SOURCE")
    assert source in {"hf", "hf-mirror", "modelscope"}


def test_an_inapplicable_source_falls_back_instead_of_failing() -> None:
    """保留引擎支持的源，遇到不支持的组合才回落到 HF。"""
    assert tts_models.effective_source("f5-tts", "modelscope") == "modelscope"
    assert tts_models.effective_source(qwen_models.CLONE_ENGINE_ID, "modelscope") == "modelscope"
    # 引擎不认识时才落回去 —— 这才是这个函数存在的理由。
    assert tts_models.effective_source("nope", "modelscope") == "hf"
    assert tts_models.effective_source("f5-tts", "hf-mirror") == "hf-mirror"


def test_the_engine_list_carries_its_sources() -> None:
    """界面据此渲染下拉,而不是自己猜哪个引擎配哪些源。"""
    row = tts_models.get_status(qwen_models.CLONE_ENGINE_ID)

    assert row["sources"] == list(tts_models.sources_for(qwen_models.CLONE_ENGINE_ID))


def _configure_clone_download(monkeypatch, tmp_path, source: str) -> None:
    """用宿主实际组装的环境变量驱动 worker，避免测试自行补全遗漏的版本或目录。"""
    config = replace(tts_config.get(), engine=qwen_models.CLONE_ENGINE_ID, source=source)
    monkeypatch.setattr(tts_config, "get", lambda: config)
    monkeypatch.setattr(qwen_models, "settings", SimpleNamespace(data_dir=tmp_path))
    for key, value in tts_models.worker_env().items():
        if key == "MOSAEL_MODEL_SOURCE" or key.startswith("MOSAEL_QWEN"):
            monkeypatch.setenv(key, value)


@pytest.mark.parametrize("selected", ["qwen-clone", "qwen-clone-1.7b"])
def test_the_worker_pulls_from_modelscope_when_told_to(monkeypatch, tmp_path, selected) -> None:
    _configure_clone_download(monkeypatch, tmp_path, "modelscope")
    modelscope = Mock()
    huggingface = Mock()
    monkeypatch.setattr(tts_worker, "_modelscope_snapshot", modelscope)
    monkeypatch.setattr(tts_worker, "_hf_snapshot", huggingface)

    tts_worker.fetch_qwen_weights(selected)

    model = qwen_models.MODELS[selected]
    modelscope.assert_called_once_with(
        model.modelscope_repo,
        local_dir=str(qwen_models.model_dir(selected)),
        revision=model.modelscope_revision,
    )
    huggingface.assert_not_called()


@pytest.mark.parametrize("selected", ["qwen-clone", "qwen-clone-1.7b"])
def test_the_worker_pulls_from_huggingface_otherwise(monkeypatch, tmp_path, selected) -> None:
    _configure_clone_download(monkeypatch, tmp_path, "hf")
    modelscope = Mock()
    huggingface = Mock()
    monkeypatch.setattr(tts_worker, "_modelscope_snapshot", modelscope)
    monkeypatch.setattr(tts_worker, "_hf_snapshot", huggingface)

    tts_worker.fetch_qwen_weights(selected)

    model = qwen_models.MODELS[selected]
    huggingface.assert_called_once_with(
        repo_id=model.repo,
        local_dir=str(qwen_models.model_dir(selected)),
        revision=model.hf_revision,
    )
    modelscope.assert_not_called()
