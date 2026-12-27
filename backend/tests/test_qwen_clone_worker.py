"""复刻和预置两条推理路径不能串音色。只在真实模型和外部解码库处使用替身。"""
from __future__ import annotations

import sys
from types import SimpleNamespace
import wave

import numpy as np
import pytest

from app.ai.runtime.workers import tts
from app.ai.runtime.workers.line_protocol import KeyedWorkerError


@pytest.mark.parametrize(("engine", "variable"), [
    ("qwen-clone", "MOSAEL_QWEN_CLONE_MODEL_DIR"),
    ("qwen-clone-1.7b", "MOSAEL_QWEN_CLONE_17B_MODEL_DIR"),
])
def test_base_uses_the_selected_recording_and_transcript_for_each_request(tmp_path, monkeypatch, engine, variable):
    monkeypatch.setattr(tts, "_LOADED", {})
    base = tmp_path / "base"
    (base / "speech_tokenizer").mkdir(parents=True)
    (base / "model.safetensors").touch()
    (base / "speech_tokenizer/model.safetensors").touch()
    monkeypatch.setenv(variable, str(base))
    monkeypatch.setenv("MOSAEL_QWEN_MODEL_DIR", str(tmp_path / "other"))
    loads = []
    calls = []

    class Model:
        @classmethod
        def from_pretrained(cls, path, **kwargs):
            loads.append(path)
            return cls()

        def generate_voice_clone(self, *, text, language, ref_audio, ref_text):
            samples, rate = ref_audio
            calls.append((text, language, samples[0], rate, ref_text))
            return [np.array([0.25, -0.25], dtype=np.float32)], 24000

    def decode(path, *, dtype):
        return np.fromfile(path, dtype=dtype), 24000

    monkeypatch.setitem(sys.modules, "qwen_tts", SimpleNamespace(Qwen3TTSModel=Model))
    monkeypatch.setitem(sys.modules, "soundfile", SimpleNamespace(read=decode))
    for n, prompt in enumerate(("第一段录音", "另一段录音"), start=1):
        source = tmp_path / f"in{n}.wav"
        np.array([n / 4], dtype=np.float32).tofile(source)
        out = tmp_path / f"out{n}.wav"
        assert tts.execute_request({
            "engine": engine, "text": "こんにちは", "language": "Japanese",
            "reference_wav": str(source), "reference_text": f"  {prompt}  ", "output_path": str(out),
        }) == (engine, str(out))
        with wave.open(str(out), "rb") as wav:
            assert (wav.getframerate(), wav.getnchannels(), wav.getnframes()) == (24000, 1, 2)
            assert wav.readframes(2) != bytes(4)

    assert loads == [str(base)]
    assert calls == [
        ("こんにちは", "Japanese", 0.25, 24000, "第一段录音"),
        ("こんにちは", "Japanese", 0.5, 24000, "另一段录音"),
    ]


@pytest.mark.parametrize("has_reference, error_key", [
    (False, "voiceErr_referenceMissing"),
    (True, "voiceErr_referenceTextRequired"),
])
def test_bad_reference_fails_before_loading_any_model(tmp_path, has_reference, error_key):
    wav = tmp_path / "sample.wav"
    if has_reference:
        wav.touch()
    output = tmp_path / "result.wav"
    with pytest.raises(KeyedWorkerError) as error:
        tts.execute_request({
            "engine": " QWEN-CLONE ", "text": "再试一次。", "reference_text": " ",
            "reference_wav": str(wav), "output_path": str(output),
        })
    assert error.value.key == error_key
    assert not output.exists()
