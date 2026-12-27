"""Qwen3-TTS 的**模型**目录 —— 版本、文件、许可证、音色与语言,都钉在这一个地方。

为什么单成一个模块,而不是把几个常量塞进 `tts_models.CATALOG`:`TtsEngine` 回答的是「这个引擎
怎么装、怎么跑」,而这里回答的是「装的是**哪一版**权重、里面有哪几个文件、每个文件的 sha256 是
多少」。后者要能被测试逐项断言(不写会漂的 “latest”),也要能被下载那一路拿去当 revision ——
两件事放一张表里,改版本时总有一半会被忘掉。

每种模型分别固定版本，下载后校验各自主模型和声码器的 SHA-256。

  ・release:Qwen3-TTS 于 2026-01-22 开源(0.6B/1.7B,12Hz tokenizer);
  ・预置音色 1.7B CustomVoice，HF `0c0e3051…`，ModelScope `ae999bce…`。
  ・音色复刻 0.6B Base，HF `5d839924…`，ModelScope `fda1995a…`。
  ・音色复刻 1.7B Base，HF `fd4b2543…`，ModelScope `dfb4a462…`。
  ・权重 Apache-2.0;中文是官方首批 10 种语言之一;
  ・两个真正的大文件(model.safetensors / speech_tokenizer/model.safetensors)带 sha256,
    小 JSON/文本文件只有体积:它们由 commit 钉住,而给每个几 KB 的文件再抄一份哈希的收益
    抵不上抄错的风险。

体积按 HF 仓库的文件清单逐个加出来的(见 `files`),不是拍的。`expected_bytes` 只当问不到源时
的兜底 —— 卡片上的数字仍然优先问下载源(见 ai/runtime/remote_size)。
"""
from __future__ import annotations

import hashlib
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app.ai.runtime.errors import RuntimeSetupError
from app.ai.runtime.workers.tts_protocol import QWEN_BASE_06B, QWEN_BASE_17B, QWEN_CUSTOM, QwenRuntime
from app.core.config import settings

#: 运行时目录里这个引擎的名字(worker / daemon / 下载都认它)。能力表里的 `builtin:qwentts`
#: 由 domain 层映射到这里(见 domain/voices/speech.LOCAL_SPEECH_ENGINES),两边不各写一份。
ENGINE_ID = QWEN_CUSTOM.engine_id
CLONE_ENGINE_ID = QWEN_BASE_06B.engine_id

#: 权重落在哪(App 托管的用户数据目录)。**在这里定义、由 config 引用** —— 反过来的话
#: `config → tts_models → qwen_models → config` 就成环了(分层测试抓过)。
MANAGED_QWEN_MODEL = settings.data_dir / "tts" / "qwen3-tts-12hz-1.7b-customvoice"

#: 装进**这个引擎自己的**托管 venv 的依赖。qwen-tts 0.1.1 是 2026-02-06 的版本;它自己钉了
#: transformers==4.57.3 / accelerate==1.12.0。**不进后端 pyproject**:它带 torch/torchaudio 与
#: gradio,几 GB —— 和 F5 一样按需装进用户数据目录,而不是把安装包撑大。
#:
#: qwen-tts 上游未固定 PyTorch。两个 Base 与 CustomVoice 共用这组经过 MPS 验证的依赖。
#: torchaudio 自 2.11 起独立发版，不沿用 torch 的版本号。详见 docs/validation/2026-12-28-dependencies.md。
PIP_REQUIREMENTS = ("qwen-tts==0.1.1", "torch==2.16.0", "torchaudio==2.11.1", "modelscope")


@dataclass(frozen=True)
class QwenFile:
    """仓库里的一个文件。小配置文件由仓库版本固定，不单独校验散列。"""

    path: str
    size: int
    sha256: str = ""


@dataclass(frozen=True)
class QwenSpeaker:
    """模型自带的预置音色。`id` 是上游 `spk_id` 的小写形式,`label` 只给人看。"""

    id: str
    label: str
    #: 官方建议每种音色用它自己的母语,质量最好(当然它可以念全部 10 种语言)。
    native_language: str = ""


@dataclass(frozen=True)
class QwenTtsModel:
    runtime: QwenRuntime
    id: str
    repo: str
    modelscope_repo: str
    #: 两个源各自的 revision(HF commit / ModelScope revision)。**不写 “latest”**。
    hf_revision: str
    modelscope_revision: str
    release_date: str
    release_url: str
    license: str
    languages: tuple[str, ...]
    files: dict[str, QwenFile]
    speakers: tuple[QwenSpeaker, ...]

    @property
    def total_bytes(self) -> int:
        return sum(item.size for item in self.files.values())

    @property
    def required_files(self) -> tuple[str, ...]:
        """少了任何一样都加载不起来:主模型、声码器、config。"""
        if self.runtime.clones_voices:
            return tuple(name for name in self.files if name not in {"README.md", ".gitattributes"})
        return ("model.safetensors", "speech_tokenizer/model.safetensors", "config.json")

    @property
    def release(self) -> str:
        """报告和卡片上说「哪一版」时用的那一句。"""
        return f"{self.repo.split('/')[-1]} ({self.release_date}, {self.hf_revision[:8]})"


#: 官方 10 种语言(中文在前 —— 这是这次接入必须支持的那一门)。
LANGUAGES = ("zh", "en", "ja", "ko", "de", "fr", "ru", "pt", "es", "it")

#: 9 个预置音色,顺序照官方模型卡的表格。
SPEAKERS: tuple[QwenSpeaker, ...] = (
    QwenSpeaker("vivian", "Vivian(女·明亮)", "zh"),
    QwenSpeaker("serena", "Serena(女·温柔)", "zh"),
    QwenSpeaker("uncle_fu", "傅叔叔(男·低沉)", "zh"),
    QwenSpeaker("dylan", "Dylan(男·京腔)", "zh"),
    QwenSpeaker("eric", "Eric(男·川渝)", "zh"),
    QwenSpeaker("ryan", "Ryan(男·英文)", "en"),
    QwenSpeaker("aiden", "Aiden(男·美音)", "en"),
    QwenSpeaker("ono_anna", "音乃安娜(女·日语)", "ja"),
    QwenSpeaker("sohee", "Sohee(女·韩语)", "ko"),
)

#: 没选音色时用第一个(和界面下拉显示的第一个一致)。
DEFAULT_SPEAKER = SPEAKERS[0].id

_BY_ID = {speaker.id: speaker for speaker in SPEAKERS}

#: 公开依据(报告里给的就是这几条):
#:  ・发布公告 https://qwen.ai/blog?id=qwen3tts-0115
#:  ・模型卡   https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice
#:  ・技术报告 https://arxiv.org/abs/2601.15621
MODEL = QwenTtsModel(
    runtime=QWEN_CUSTOM,
    id="qwen3-tts-12hz-1.7b-customvoice",
    repo="Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
    modelscope_repo="Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
    hf_revision="0c0e3051f131929182e2c023b9537f8b1c68adfe",
    modelscope_revision="ae999bce1d1356e93686274865bc72744daab1a5",
    release_date="2026-01-22",
    release_url="https://qwen.ai/blog?id=qwen3tts-0115",
    license="Apache-2.0",
    languages=LANGUAGES,
    files={
        # 两个大文件是 LFS,pointer 里带着 sha256(和 ModelScope 的 Sha256 一致)。
        "model.safetensors": QwenFile(
            "model.safetensors", 3_833_402_552,
            "38b1d5971bdbd982b561cccec982669a53b0537c3cf5e9bd4778ed07bb2f5137",
        ),
        "speech_tokenizer/model.safetensors": QwenFile(
            "speech_tokenizer/model.safetensors", 682_293_092,
            "836b7b357f5ea43e889936a3709af68dfe3751881acefe4ecf0dbd30ba571258",
        ),
        # 下面是加载要读的小文件。体积逐个照 HF 文件清单;内容由上面的 commit 钉住。
        "config.json": QwenFile("config.json", 4_908),
        "generation_config.json": QwenFile("generation_config.json", 245),
        "preprocessor_config.json": QwenFile("preprocessor_config.json", 127),
        "tokenizer_config.json": QwenFile("tokenizer_config.json", 7_344),
        "vocab.json": QwenFile("vocab.json", 2_776_833),
        "merges.txt": QwenFile("merges.txt", 1_671_839),
        "speech_tokenizer/config.json": QwenFile("speech_tokenizer/config.json", 2_336),
        "speech_tokenizer/configuration.json": QwenFile("speech_tokenizer/configuration.json", 76),
        "speech_tokenizer/preprocessor_config.json": QwenFile("speech_tokenizer/preprocessor_config.json", 234),
        "README.md": QwenFile("README.md", 57_846),
        ".gitattributes": QwenFile(".gitattributes", 1_519),
    },
    speakers=SPEAKERS,
)


def _base_model(
    runtime: QwenRuntime, *, size: str, hf_revision: str, modelscope_revision: str,
    checkpoint_bytes: int, checkpoint_sha256: str, readme_bytes: int,
) -> QwenTtsModel:
    """两款 Base 与 CustomVoice 的分词器和声码器相同，实际文件始终放在独立目录。"""
    name = f"Qwen3-TTS-12Hz-{size}-Base"
    return QwenTtsModel(
        runtime=runtime,
        id=name.lower(),
        repo=f"Qwen/{name}",
        modelscope_repo=f"Qwen/{name}",
        hf_revision=hf_revision,
        modelscope_revision=modelscope_revision,
        release_date=MODEL.release_date,
        release_url=MODEL.release_url,
        license=MODEL.license,
        languages=LANGUAGES,
        files={
            **MODEL.files,
            "model.safetensors": QwenFile("model.safetensors", checkpoint_bytes, checkpoint_sha256),
            "config.json": QwenFile("config.json", 4_494),
            "README.md": QwenFile("README.md", readme_bytes),
        },
        speakers=(),
    )


CLONE_MODEL = _base_model(
    QWEN_BASE_06B, size="0.6B",
    hf_revision="5d83992436eae1d760afd27aff78a71d676296fc",
    modelscope_revision="fda1995a3162ad0488393cc366b82ca59c91c08e",
    checkpoint_bytes=1_829_344_272,
    checkpoint_sha256="180b3b10eb1c9f1b4db7806d5475bae3071c0243c299d49926bab1da3b6946f6",
    readme_bytes=3_640,
)
CLONE_MODEL_17B = _base_model(
    QWEN_BASE_17B, size="1.7B",
    hf_revision="fd4b254389122332181a7c3db7f27e918eec64e3",
    modelscope_revision="dfb4a462f62f8f831ff0ffabf31189fc9d4344fd",
    checkpoint_bytes=3_857_413_744,
    checkpoint_sha256="38fc7fc51c5e776e840414b6fd443962e9411b9654888fd7913e4da643cb857c",
    readme_bytes=57_817,
)

MODELS = {model.runtime.engine_id: model for model in (CLONE_MODEL, CLONE_MODEL_17B, MODEL)}


def is_clone(engine_id: str) -> bool:
    model = MODELS.get(engine_id)
    return model is not None and model.runtime.clones_voices


def model_dir(engine_id: str) -> Path:
    if engine_id == ENGINE_ID:
        return root()
    return settings.data_dir / "tts" / MODELS[engine_id].id


def missing_files(engine_id: str) -> list[str]:
    """设置页与下载诊断使用相同判据，避免把半截权重报告为就绪。"""
    spec = MODELS[engine_id]
    base = model_dir(engine_id)
    missing = []
    for name in spec.required_files:
        path = base / name
        try:
            if path.is_file() and (not spec.runtime.clones_voices or path.stat().st_size == spec.files[name].size):
                continue
        except OSError:
            pass
        missing.append(name)
    return missing


def verify_download(engine_id: str) -> None:
    """下载结束后再读一次大文件。设置页轮询和每次合成都不重复散列。"""
    base = model_dir(engine_id)
    for item in MODELS[engine_id].files.values():
        if not item.sha256:
            continue
        path = base / item.path
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != item.sha256:
            # 隔离在安装目录旁边，保留出错文件，也避免重试时把它算入已下载字节。
            quarantine = Path(tempfile.mkdtemp(dir=base.parent, prefix=f".{base.name}-invalid-"))
            path.rename(quarantine / path.name)
            raise RuntimeSetupError(
                "asrErr_weightChecksum", name=item.path, expected=item.sha256[:12], actual=digest[:12],
            )


def root() -> Path:
    """权重落在哪(App 托管的用户数据目录)。和模型目录分开:权重是几 GB,不是代码。"""
    return MANAGED_QWEN_MODEL


def installed(engine_id: str = ENGINE_ID) -> bool:
    """该有的文件都在盘上吗。**只看那几个必需的** —— README 之类缺了不影响加载,
    把它们算进来只会让一次网络抖动看起来像"整个模型没下"。"""
    return not missing_files(engine_id)


def speaker(name: str) -> QwenSpeaker | None:
    """按名字认音色。大小写、空格、连字符都容得下(`Uncle_Fu` / `uncle fu` → `uncle_fu`)。"""
    key = (name or "").strip().lower().replace(" ", "_").replace("-", "_")
    return _BY_ID.get(key)


def speaker_id(name: str) -> str:
    """名字 → 上游认的 id;认不出就是空串(调用方决定是报错还是用默认)。"""
    found = speaker(name)
    return found.id if found is not None else ""


def voice_labels() -> dict[str, str]:
    """音色 id → 界面上的名字。音色下拉和素材名共用这一份。"""
    return {item.id: item.label for item in SPEAKERS}


#: `tts_language.detect_script` 报出来的硬证据 → 上游 `generate_custom_voice` 认的语言名。
#: 中文/英文以及法语、德语、西语等拉丁字母语言没有硬证据,交给 `Auto`(模型自己判)。
_LANGUAGE_NAMES = {"ja": "Japanese", "ko": "Korean", "ru": "Russian"}


def language_for(script: str) -> str:
    """这次合成该把 `language` 报成什么。**只报能确证的** —— 猜错了不如让模型自己判。"""
    return _LANGUAGE_NAMES.get(script, "Auto")
