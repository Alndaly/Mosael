"""引擎就绪探测应覆盖合成时真正需要的推理模块和接口。"""

from __future__ import annotations

from app.ai.runtime import qwen_models, tts_models


def test_the_probe_imports_what_synthesis_imports() -> None:
    """Base 的 Qwen3TTSModel 依赖推理子模块，仅导入顶层包无法验证其依赖。"""
    code = tts_models._probe_code(qwen_models.CLONE_ENGINE_ID)

    assert code is not None
    assert "import qwen_tts.inference.qwen3_tts_model" in code, code


def test_f5_probes_the_class_it_actually_constructs() -> None:
    """F5 合成走 `from f5_tts.api import F5TTS` —— 探测就该走同一行。

    `import f5_tts` 只证明包在,证明不了 api 子模块的依赖齐了。
    """
    code = tts_models._probe_code("f5-tts")

    assert "f5_tts.api" in code, code


def test_f5_ready_also_means_the_internals_we_drive_are_there() -> None:
    """长文本绕开了 `F5TTS.infer`、直接用它的内部函数(workers/f5_driver)。

    版本漂了的话只 import 照样成功,念的时候才 TypeError —— 所以探测要把接口核对一起跑,
    对不上就判不就绪,装运行环境会按依赖表把它装回兼容的版本。
    """
    from app.ai.runtime import workers

    code = tts_models._probe_code("f5-tts")

    assert "f5_driver.check_contract()" in code, code
    assert repr(str(workers.script_dir())) in code, code
    assert (workers.script_dir() / "f5_driver.py").is_file()


def test_every_engine_declares_what_synthesis_imports() -> None:
    """新加引擎时,这张表必须跟着写 —— 否则它的探测又会退化成"包在不在"。"""
    for engine in tts_models.CATALOG:
        assert engine.imports, f"{engine.id} 没声明合成要 import 什么"
        assert all("." in module for module in engine.imports), (
            f"{engine.id} 只写了顶层包名({engine.imports}) —— 那正是这条测试要挡的东西"
        )


def test_the_requirements_cover_what_the_probe_needs() -> None:
    """Base 安装时必须拿到已验证的推理库、Torch 版本和模型下载客户端。"""
    clone = tts_models.MODELS_BY_ID[qwen_models.CLONE_ENGINE_ID]

    assert clone.pip_requirements == qwen_models.PIP_REQUIREMENTS
    for requirement in ("qwen-tts==0.1.1", "torch==2.14.1", "modelscope"):
        assert requirement in clone.pip_requirements


def test_reading_reference_wavs_does_not_require_torchcodec_decoders() -> None:
    """两款克隆引擎都用 soundfile 读参考音频，无需探测 torchcodec 的共享 FFmpeg。"""
    clone = tts_models.MODELS_BY_ID[qwen_models.CLONE_ENGINE_ID]
    assert "torchcodec" not in clone.pip_requirements
    assert "torchcodec.decoders" not in clone.imports

    f5 = tts_models.MODELS_BY_ID["f5-tts"]
    assert "torchcodec" in f5.pip_requirements
    assert "torchcodec.decoders" not in f5.imports
