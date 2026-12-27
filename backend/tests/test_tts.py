from __future__ import annotations

import wave
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.ai.runtime.workers import tts as tts_worker
from app.ai.runtime import qwen_models, tts_models
from app.ai.runtime import config as tts_config


def test_tts_catalog_status_shape() -> None:
    rows = tts_models.list_status()
    ids = {r["id"] for r in rows}
    assert {"f5-tts", qwen_models.ENGINE_ID, qwen_models.CLONE_ENGINE_ID} <= ids
    assert "fish-speech" not in ids
    for row in rows:
        assert row["status"] in {"installed", "missing", "downloading", "failed"}
        assert {"id", "label", "detail", "expected_bytes"} <= row.keys()


def test_only_qwen_base_offers_reference_voice_cloning() -> None:
    """选择模型时须能区分需要参考音频原文的 Base 与只提供预置音色的 CustomVoice。"""
    base = tts_models.get_status("qwen-clone")
    custom = tts_models.get_status("qwen-tts")

    assert base["clones_voices"] is True
    assert base["needs_reference_text"] is True
    assert custom["clones_voices"] is False
    assert custom["needs_reference_text"] is False


def test_synthesis_fails_instead_of_inventing_audio(tmp_path) -> None:
    """引擎导不进来时报错。

    此前它会写一段正弦音、返回 "placeholder",而宿主把任务标成成功、把这段音注册成素材 ——
    用户拖上时间线听到的是"嘟——"。合成的输出会进成片,那里不能有不是用户声音的东西。
    """
    out = tmp_path / "out.wav"
    # 同上:断言的是拒绝且不留半个 wav,不是拒绝的方式。
    with pytest.raises(Exception):  # noqa: B017
        tts_worker.synthesize({"engine": "f5-tts", "text": "你好,测试一段语音合成。"}, str(out))
    assert not out.exists()


def test_warmup_still_writes_its_marker(tmp_path) -> None:
    """预热的 wav 没人听 —— 它只是"这一趟跑完了"的痕迹,留着。"""
    out = tmp_path / "marker.wav"
    tts_worker.write_marker_wav(str(out), "预热")
    with wave.open(str(out)) as handle:
        assert handle.getnchannels() == 1
        assert handle.getframerate() == 24000


def test_estimate_scales_with_text() -> None:
    short = tts_worker._estimate_seconds("hi")
    long = tts_worker._estimate_seconds("这是一段明显更长的文本" * 5)
    assert 1.0 <= short < long <= 30.0


def test_qwen_managed_dirs_are_distinct(tmp_path, monkeypatch) -> None:
    """两款模型的目录都由宿主传给 worker，不能把预置音色当成已下载的复刻权重。"""
    monkeypatch.setattr(qwen_models, "settings", SimpleNamespace(data_dir=tmp_path))
    custom = tmp_path / "tts" / qwen_models.MODEL.id
    monkeypatch.setattr(qwen_models, "MANAGED_QWEN_MODEL", custom)
    clone = tmp_path / "tts" / qwen_models.CLONE_MODEL.id

    env = tts_models.worker_env()
    assert clone != custom
    assert Path(env["MOSAEL_QWEN_MODEL_DIR"]) == custom
    assert Path(env["MOSAEL_QWEN_CLONE_MODEL_DIR"]) == clone
    assert qwen_models.model_dir(qwen_models.CLONE_ENGINE_ID) == clone


def test_explicit_python_overrides_managed(tmp_path, monkeypatch) -> None:
    """用户指定的解释器优先，其次才是 Base 自己的托管环境。"""
    engine_id = qwen_models.CLONE_ENGINE_ID
    override = tmp_path / "custom" / "python"
    config = replace(tts_config.get(), engine=engine_id, python_path=str(override))
    monkeypatch.setattr(tts_config, "get", lambda: config)
    monkeypatch.setattr(tts_config, "MANAGED_TTS_ROOT", tmp_path)

    managed = tts_config.managed_venv_python(engine_id)
    assert managed != tts_config.managed_venv_python(qwen_models.ENGINE_ID)
    assert tts_models.candidate_pythons(engine_id)[:2] == [override, managed]


def test_install_base_dependencies_only_into_its_own_environment(tmp_path, monkeypatch) -> None:
    """已装好 CustomVoice 时，补装 Base 的依赖仍应落到独立解释器。"""
    monkeypatch.setattr(tts_config, "MANAGED_TTS_ROOT", tmp_path)
    base_python = tts_config.managed_venv_python("qwen-clone")
    custom_python = tts_config.managed_venv_python("qwen-tts")
    for python in (base_python, custom_python):
        python.parent.mkdir(parents=True, exist_ok=True)
        python.touch()
    tts_models._probes.remember("qwen-clone", None)
    tts_models._probes.remember("qwen-tts", str(custom_python))
    installs = []

    def record_install(python, requirements, **kwargs) -> None:
        installs.append((Path(python), tuple(requirements)))

    monkeypatch.setattr(tts_models.pip_install, "install", record_install)
    tts_models.ensure_engine_runtime("qwen-clone")

    assert base_python != custom_python
    assert installs == [(base_python, qwen_models.PIP_REQUIREMENTS)]


def test_worker_rejects_partial_base_even_with_custom_voice_present(tmp_path, monkeypatch) -> None:
    """Base 缺声码器时须明确报错，不能从另一款 Qwen 模型找替代。"""
    custom = tmp_path / qwen_models.MODEL.id
    clone = tmp_path / qwen_models.CLONE_MODEL.id
    for directory in (clone, custom):
        directory.mkdir()
        (directory / "model.safetensors").touch()
    (custom / "speech_tokenizer").mkdir()
    (custom / "speech_tokenizer/model.safetensors").touch()
    monkeypatch.setenv("MOSAEL_QWEN_MODEL_DIR", str(custom))
    monkeypatch.setenv("MOSAEL_QWEN_CLONE_MODEL_DIR", str(clone))

    assert tts_worker._qwen_model_dir(qwen_models.ENGINE_ID) == custom
    with pytest.raises(tts_worker.KeyedWorkerError) as error:
        tts_worker._qwen_model_dir(qwen_models.CLONE_ENGINE_ID)
    assert error.value.key == "runtimeErr_qwenModelMissing"


def test_removed_engine_cannot_warm_up_or_synthesize(tmp_path) -> None:
    """旧任务不得触发源码下载，也不得悄悄改用另一个引擎。"""
    output = tmp_path / "out.wav"
    for run in (tts_worker.warmup, tts_worker.synthesize):
        with pytest.raises(tts_worker.KeyedWorkerError) as error:
            run({"engine": "fish-speech", "text": "测试"}, str(output))
        assert error.value.key == "voiceErr_unknownCloneModel"
        assert not output.exists()
