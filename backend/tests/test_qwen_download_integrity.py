"""完整走过本机下载判定。替换外部进程和仓库，使用小文件保留真实的散列与隔离路径。"""
from __future__ import annotations

import hashlib
import io
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.ai.runtime import config, qwen_models, tts_models
from app.ai.runtime.download_state import DownloadStore, ProbeCache

CLONE = qwen_models.CLONE_ENGINE_ID
MAIN = "model.safetensors"
CODEC = "speech_tokenizer/model.safetensors"


@pytest.fixture
def download(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """模拟卸载默认引擎后，从 ModelScope 下载所选引擎。"""
    cfg = replace(config.get(), engine="", source="modelscope", python_path="")
    monkeypatch.setattr(config, "get", lambda: cfg)
    monkeypatch.setattr(tts_models.settings, "data_dir", tmp_path)
    monkeypatch.setattr(qwen_models, "MANAGED_QWEN_MODEL", tmp_path / "tts" / "preset")
    monkeypatch.setattr(tts_models, "_store", DownloadStore())
    monkeypatch.setattr(tts_models, "_probes", ProbeCache())
    monkeypatch.setattr(tts_models, "_ffmpeg_runtime_dir", lambda python: "")
    monkeypatch.setattr(tts_models, "probe_interpreter", lambda engine: {"worker_ready": True})
    monkeypatch.setattr(tts_models, "resolve_engine_python", lambda engine: "python")
    captured = {}

    def measure(engine, source, **kwargs):
        captured["source"] = source
        return 100, False

    def spawn(cmd, *, env, **kwargs):
        captured["worker_source"] = env["MOSAEL_MODEL_SOURCE"]
        captured["python"] = cmd[0]
        return SimpleNamespace(stdin=io.StringIO(), poll=lambda: 0)

    monkeypatch.setattr(tts_models, "measured_total", measure)
    monkeypatch.setattr(tts_models, "popen_text", spawn)
    monkeypatch.setattr(tts_models, "ChildProcess", lambda proc: SimpleNamespace(
        raw_lines=lambda: iter(()), finish=lambda timeout: "",
    ))
    for engine, model in qwen_models.MODELS.items():
        files = {}
        for name in model.required_files:
            data = f"{engine}:{name}".encode()
            path = qwen_models.model_dir(engine) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            digest = hashlib.sha256(data).hexdigest() if model.files[name].sha256 else ""
            files[name] = qwen_models.QwenFile(name, len(data), digest)
        monkeypatch.setitem(qwen_models.MODELS, engine, replace(model, files=files))
    return captured


def test_download_uses_the_selected_models_source_even_without_a_default(download):
    tts_models._download_body(CLONE)
    assert download["worker_source"] == download["source"] == "modelscope"
    assert tts_models.is_installed(CLONE)


@pytest.mark.parametrize("engine", [CLONE, "qwen-clone-1.7b", qwen_models.ENGINE_ID])
@pytest.mark.parametrize("name", [MAIN, CODEC])
def test_corrupt_weights_of_the_right_size_are_isolated_on_download_only(download, engine, name, tmp_path):
    others = set(qwen_models.MODELS) - {engine}
    target = qwen_models.model_dir(engine) / name
    expected = target.read_bytes()
    damaged = b"!" * len(expected)
    target.write_bytes(damaged)
    assert tts_models.is_installed(engine)  # 轮询只查文件和大小
    tts_models._run_download(engine)
    failure = tts_models._store.get(engine)
    assert failure is not None and failure.status == "failed"
    assert failure.params["name"] == name
    assert not tts_models.is_installed(engine)
    assert all(tts_models.is_installed(other) for other in others)
    assert any(path.read_bytes() == damaged for path in tmp_path.rglob("*.safetensors"))

    target.write_bytes(expected)
    tts_models._run_download(engine)
    assert tts_models._store.get(engine) is None
    assert tts_models.is_installed(engine)


def test_newly_installed_runtime_wins_over_an_incompatible_custom_interpreter(
    download, tmp_path, monkeypatch,
):
    custom, managed = tmp_path / "custom", tmp_path / "managed"
    custom.touch()
    managed.touch()
    installed = set()
    monkeypatch.setattr(config, "managed_venv_python", lambda engine: managed)
    monkeypatch.setattr(tts_models, "candidate_pythons", lambda engine: [custom, managed])
    monkeypatch.setattr(tts_models, "probe_interpreter", lambda engine: {"worker_ready": False})
    monkeypatch.setattr(tts_models, "resolve_engine_python", tts_models._resolve_engine_python)
    monkeypatch.setattr(tts_models.pip_install, "install", lambda python, *a, **k: installed.add(python))
    monkeypatch.setattr(tts_models, "run_logged", lambda cmd, **k: SimpleNamespace(
        returncode=0 if Path(cmd[0]) in installed else 1,
    ))
    tts_models.clear_runtime_probes()
    try:
        assert tts_models.resolve_engine_python(CLONE) is None
        tts_models._download_body(CLONE)
        assert download["python"] == str(managed)
    finally:
        tts_models.clear_runtime_probes()
