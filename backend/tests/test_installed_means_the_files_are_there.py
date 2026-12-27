"""Qwen Base 的安装状态应逐文件核对，单看总量会把半成品判为可用。"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.ai.runtime import config as tts_config
from app.ai.runtime import qwen_models, tts_models


def _sized(path: Path, size: int) -> None:
    """用稀疏文件模拟真实权重大小，避免分配数 GB 内存。"""
    with path.open("wb") as file:
        file.truncate(size)


def _write_weights(directory: Path, manifest: qwen_models.QwenTtsModel) -> None:
    """按固定版本的清单构造完整权重。"""
    for name, spec in manifest.files.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _sized(path, spec.size)


def _clone_dir(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setattr(qwen_models, "settings", SimpleNamespace(data_dir=tmp_path))
    model = qwen_models.model_dir(qwen_models.CLONE_ENGINE_ID)
    assert model.is_relative_to(tmp_path)
    _write_weights(model, qwen_models.CLONE_MODEL)
    return model


def test_a_partially_written_codec_is_not_installed(tmp_path, monkeypatch) -> None:
    """声码器只写了三分之一，目录总体积已越过旧的 60% 阈值。"""
    model = _clone_dir(tmp_path, monkeypatch)
    codec = model / "speech_tokenizer/model.safetensors"
    _sized(codec, codec.stat().st_size // 3)
    engine = tts_models.MODELS_BY_ID[qwen_models.CLONE_ENGINE_ID]

    assert tts_models._measure(engine) >= engine.expected_bytes * 0.6
    assert tts_models._is_installed(engine) is False


def test_all_inference_files_present_and_whole_is_installed(tmp_path, monkeypatch) -> None:
    _clone_dir(tmp_path, monkeypatch)

    assert tts_models.is_installed(qwen_models.CLONE_ENGINE_ID) is True


def test_a_missing_main_weight_is_not_installed(tmp_path, monkeypatch) -> None:
    """主权重被改名，总体积与完整模型相同，也不能判定已安装。"""
    model = _clone_dir(tmp_path, monkeypatch)
    (model / "model.safetensors").rename(model / "old.safetensors")
    engine = tts_models.MODELS_BY_ID[qwen_models.CLONE_ENGINE_ID]

    assert tts_models._measure(engine) == engine.expected_bytes
    assert tts_models._is_installed(engine) is False


def test_a_missing_codec_is_not_installed(tmp_path, monkeypatch) -> None:
    model = _clone_dir(tmp_path, monkeypatch)
    (model / "speech_tokenizer/model.safetensors").unlink()

    assert tts_models.is_installed(qwen_models.CLONE_ENGINE_ID) is False


def test_only_non_inference_files_may_be_absent(tmp_path, monkeypatch) -> None:
    """单独拷入推理所需文件也可用，缺词表则不行。"""
    model = _clone_dir(tmp_path, monkeypatch)
    (model / "README.md").unlink()
    (model / ".gitattributes").unlink()

    assert tts_models.is_installed(qwen_models.CLONE_ENGINE_ID) is True
    (model / "vocab.json").unlink()
    assert tts_models.is_installed(qwen_models.CLONE_ENGINE_ID) is False


@pytest.mark.parametrize("removed", ["qwen-clone", "qwen-clone-1.7b", "qwen-tts"])
def test_uninstall_preserves_the_other_qwen_weights_and_runtime(tmp_path, monkeypatch, removed) -> None:
    """两种 Base 和预置模型同时安装时，卸载任意一款只应删除它自己的托管文件。"""
    managed = tmp_path / "tts"
    custom = managed / qwen_models.MODEL.id
    monkeypatch.setattr(tts_config, "MANAGED_TTS_ROOT", managed)
    monkeypatch.setattr(qwen_models, "MANAGED_QWEN_MODEL", custom)
    monkeypatch.setattr(qwen_models, "settings", SimpleNamespace(data_dir=tmp_path))
    directories = {key: qwen_models.model_dir(key) for key in qwen_models.MODELS}
    assert len(set(directories.values())) == 3
    for key, path in directories.items():
        assert path.is_relative_to(managed)
        _write_weights(path, qwen_models.MODELS[key])
    for engine_id in directories:
        python = tts_config.managed_venv_python(engine_id)
        python.parent.mkdir(parents=True, exist_ok=True)
        python.touch()
        assert tts_models.is_installed(engine_id)

    tts_models.remove(removed)

    assert not directories[removed].exists()
    assert not tts_config.managed_venv_dir(removed).exists()
    assert not tts_models.is_installed(removed)
    for kept in set(directories) - {removed}:
        assert tts_models.is_installed(kept)
        assert tts_config.managed_venv_python(kept).is_file()


def test_an_in_flight_hf_download_is_not_installed(tmp_path, monkeypatch) -> None:
    """F5 走 HuggingFace 缓存:下载中的 blob 叫 `*.incomplete`,它在就说明还没下完。

    此前只看体积:一个 1.4 GB 的检查点下到 60% 就过线了。
    """
    root = tmp_path / "hub"
    cache = root / "models--SWivid--F5-TTS" / "blobs"
    cache.mkdir(parents=True)
    _sized(cache / "abc", 1_400_000_000)
    (cache / "def.incomplete").write_bytes(b"z" * 1000)
    monkeypatch.setattr(tts_models, "_hf_roots", lambda: [root])

    assert tts_models._is_installed(tts_models.MODELS_BY_ID["f5-tts"]) is False


def test_a_finished_hf_download_is_installed(tmp_path, monkeypatch) -> None:
    root = tmp_path / "hub"
    cache = root / "models--SWivid--F5-TTS" / "blobs"
    cache.mkdir(parents=True)
    _sized(cache / "abc", 1_400_000_000)
    monkeypatch.setattr(tts_models, "_hf_roots", lambda: [root])

    assert tts_models._is_installed(tts_models.MODELS_BY_ID["f5-tts"]) is True
