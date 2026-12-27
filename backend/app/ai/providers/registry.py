"""内置供应商 Adapter 的唯一装配入口。

能力契约在 ``contracts``，协议 Implementation 在 ``adapters``；这个 Module 只回答两件事：
某个 ``(vendor, kind)`` 应使用哪个生成 Adapter，以及某个语音引擎 id 应构造哪个 Speech Adapter
(和能在这个引擎上复刻嗓子的那个 Voice Enrollment Adapter)。
重复键在启动时直接失败，不能由后一次导入静默覆盖前一次注册。

生成 Adapter 另有**动态来源**:插件可以是生成供应商(ADR 0020),而装了哪些插件是用户机器上的
事实,不是这份代码的常量。来源由上层在组装根登记(`register_generation_adapter_source`),
这里不认识插件 —— 内置的精确登记永远先查,动态来源只回答内置表里没有的 vendor。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from app.ai.providers.adapters.alibaba.dashscope.audio import DashScopeAudioAdapter
from app.ai.providers.adapters.alibaba.dashscope.image import QwenImageAdapter
from app.ai.providers.adapters.alibaba.dashscope.speech import BailianSpeechAdapter, CosyVoiceSpeechAdapter
from app.ai.providers.adapters.alibaba.dashscope.voice_enrollment import CosyVoiceEnrollmentAdapter
from app.ai.providers.adapters.alibaba.dashscope.video import WanVideoAdapter
from app.ai.providers.adapters.bytedance.ark.image import SeedreamAdapter
from app.ai.providers.adapters.bytedance.ark.video import SeedanceAdapter
from app.ai.providers.adapters.bytedance.volcano.music import VolcanoMusicAdapter
from app.ai.providers.adapters.bytedance.volcano.omnihuman import VolcanoOmniHumanAdapter
from app.ai.providers.adapters.bytedance.volcano.podcast import VolcanoPodcastEngine
from app.ai.providers.adapters.bytedance.volcano.speech import VolcanoSpeechAdapter
from app.ai.providers.adapters.elevenlabs.speech import ElevenLabsSpeechAdapter
from app.ai.providers.adapters.evolink.generation import EvolinkGenerationAdapter
from app.ai.providers.adapters.bfl.generation import BflImageAdapter
from app.ai.providers.adapters.fal.generation import FalGenerationAdapter
from app.ai.providers.adapters.google.image import GeminiImageAdapter
from app.ai.providers.adapters.google.lyria import LyriaAdapter
from app.ai.providers.adapters.hedra.video import HedraVideoAdapter
from app.ai.providers.adapters.heygen.video import HeyGenVideoAdapter
from app.ai.providers.adapters.google.omni import OmniVideoAdapter
from app.ai.providers.adapters.kuaishou.kling.audio import KlingAudioAdapter
from app.ai.providers.adapters.kuaishou.kling.video import KlingVideoAdapter
from app.ai.providers.adapters.local.demucs_separation import DemucsSeparationAdapter
from app.ai.providers.adapters.local.roformer_separation import RoformerSeparationAdapter
from app.ai.providers.adapters.local.deepfilter_denoise import DeepFilterDenoiseAdapter
from app.ai.providers.adapters.local.ffmpeg_denoise import FfmpegDenoiseAdapter
from app.ai.providers.adapters.local.rnnoise_denoise import RnnoiseDenoiseAdapter
from app.ai.providers.adapters.microsoft.edge_speech import EdgeSpeechAdapter
from app.ai.providers.adapters.minimax.speech import MiniMaxSpeechAdapter
from app.ai.providers.adapters.minimax.video import MiniMaxVideoAdapter
from app.ai.providers.adapters.mosael_cloud.jobs import MosaelCloudJobAdapter
from app.ai.providers.adapters.openai.image import OpenAIImageAdapter
from app.ai.providers.adapters.openai.speech import OpenAISpeechAdapter
from app.ai.providers.adapters.replicate.generation import ReplicateGenerationAdapter
from app.ai.providers.adapters.siliconflow.speech import SiliconFlowSpeechAdapter
from app.ai.providers.adapters.stability.audio import StableAudioAdapter
from app.ai.providers.contracts.denoise import DenoiseAdapter
from app.ai.providers.contracts.generation import GenerationAdapter
from app.ai.providers.contracts.separation import SeparationAdapter
from app.ai.providers.contracts.podcast import PodcastEngine
from app.ai.providers.contracts.speech import (
    SpeechAdapter,
    SpeechModelCatalog,
    SpeechSynthesisError,
    VoiceCatalogContext,
    VoiceOption,
)
from app.ai.providers.contracts.voice_enrollment import VoiceEnrollmentAdapter, VoiceEnrollmentError


def _generation_adapters() -> tuple[GenerationAdapter, ...]:
    return (
        QwenImageAdapter(),
        BflImageAdapter(),
        WanVideoAdapter(),
        SeedanceAdapter(),
        SeedreamAdapter(),
        MiniMaxVideoAdapter(),
        MosaelCloudJobAdapter("image"),
        MosaelCloudJobAdapter("video"),
        GeminiImageAdapter(),
        OmniVideoAdapter(),
        KlingVideoAdapter(),
        OpenAIImageAdapter("openai"),
        OpenAIImageAdapter("openai-compatible"),
        EvolinkGenerationAdapter("image"),
        EvolinkGenerationAdapter("video"),
        EvolinkGenerationAdapter("audio"),
        FalGenerationAdapter("image"),
        FalGenerationAdapter("video"),
        FalGenerationAdapter("audio"),
        ReplicateGenerationAdapter("image"),
        ReplicateGenerationAdapter("video"),
        ReplicateGenerationAdapter("audio"),
        # 音频生成(ADR 0022)。
        LyriaAdapter(),
        StableAudioAdapter(),
        KlingAudioAdapter(),
        VolcanoMusicAdapter(),
        DashScopeAudioAdapter(),
        # 数字人(ADR 0028 阶段 4)。
        VolcanoOmniHumanAdapter(),
        HeyGenVideoAdapter(),
        HedraVideoAdapter(),
    )


def _index_generation_adapters(
    adapters: Iterable[GenerationAdapter],
) -> dict[tuple[str, str], GenerationAdapter]:
    indexed: dict[tuple[str, str], GenerationAdapter] = {}
    for adapter in adapters:
        key = (adapter.vendor_id, adapter.media_kind)
        if key in indexed:
            raise RuntimeError(f"duplicate generation adapter: {key[0]}/{key[1]}")
        indexed[key] = adapter
    return indexed


_GENERATION_ADAPTERS = _index_generation_adapters(_generation_adapters())


#: 一个动态来源:给 (vendor, kind),认得就回一个 Adapter,不认得回 None。
GenerationAdapterSource = Callable[[str, str], GenerationAdapter | None]

_GENERATION_SOURCES: list[GenerationAdapterSource] = []


def register_generation_adapter_source(source: GenerationAdapterSource) -> None:
    """登记一个动态来源(插件生成供应商由 domain/generation/plugin_connections 登记)。重复登记同一个是空操作。"""
    if source not in _GENERATION_SOURCES:
        _GENERATION_SOURCES.append(source)


def get_generation_adapter(vendor_id: str, media_kind: str) -> GenerationAdapter | None:
    """按精确的供应商和能力类型返回生成 Adapter。内置表先查,再问动态来源。"""
    adapter = _GENERATION_ADAPTERS.get((vendor_id, media_kind))
    if adapter is not None:
        return adapter
    for source in _GENERATION_SOURCES:
        found = source(vendor_id, media_kind)
        if found is not None:
            return found
    return None


# Podcast synthesis has a distinct request/result contract and therefore is not
# disguised as a SpeechAdapter.  It is nevertheless registered here so capability
# availability has one composition-time answer instead of source-code inspection.
_PODCAST_ADAPTER_VENDORS = frozenset({"volcano-podcast"})


def _index_speech_adapters(adapters: Iterable[type[SpeechAdapter]]) -> dict[str, type[SpeechAdapter]]:
    indexed: dict[str, type[SpeechAdapter]] = {}
    for adapter in adapters:
        if adapter.engine_id in indexed:
            raise RuntimeError(f"duplicate speech adapter: {adapter.engine_id}")
        indexed[adapter.engine_id] = adapter
    return indexed


REMOTE_SPEECH_ADAPTERS = _index_speech_adapters(
    (
        OpenAISpeechAdapter,
        BailianSpeechAdapter,
        CosyVoiceSpeechAdapter,
        VolcanoSpeechAdapter,
        ElevenLabsSpeechAdapter,
        MiniMaxSpeechAdapter,
        SiliconFlowSpeechAdapter,
        EdgeSpeechAdapter,
    )
)
_SPEECH_ENGINE_CONNECTION_VENDOR = {
    CosyVoiceSpeechAdapter.engine_id: BailianSpeechAdapter.engine_id,
}


def connection_vendor_for_speech_engine(engine: str) -> str:
    """返回语音引擎凭据所属的连接 vendor。"""
    return _SPEECH_ENGINE_CONNECTION_VENDOR.get(engine, engine)


#: 能把一把嗓子复刻上去的语音引擎(ADR 0037)→ 它的复刻 Adapter。复刻出来的音色由同名的 Speech Adapter 念。
VOICE_ENROLLMENT_ADAPTERS: dict[str, type[VoiceEnrollmentAdapter]] = {
    adapter.engine_id: adapter for adapter in (CosyVoiceEnrollmentAdapter,)
}
for _engine in VOICE_ENROLLMENT_ADAPTERS:
    if _engine not in REMOTE_SPEECH_ADAPTERS:
        raise RuntimeError(f"voice enrollment for an engine nobody speaks with: {_engine}")


def build_voice_enrollment_adapter(engine: str, *, api_key: str, base_url: str = "") -> VoiceEnrollmentAdapter:
    """构造能在这个语音引擎上复刻嗓子的 Adapter;这个引擎不收复刻就说出来。"""
    adapter = VOICE_ENROLLMENT_ADAPTERS.get(engine)
    if adapter is None:
        raise VoiceEnrollmentError("providerErr_voiceEnrollUnsupported", engine=engine)
    return adapter(api_key=api_key, base_url=base_url)


def _index_separation_adapters(adapters: Iterable[SeparationAdapter]) -> dict[str, SeparationAdapter]:
    indexed: dict[str, SeparationAdapter] = {}
    for adapter in adapters:
        if adapter.engine_id in indexed:
            raise RuntimeError(f"duplicate separation adapter: {adapter.engine_id}")
        indexed[adapter.engine_id] = adapter
    return indexed


#: 人声/背景音分离的本机引擎(ADR-0016)。挑哪一家不在这里:它们是能力表 `audio_separation` 的内置提供方,
#: 和插件连接一起由 domain/audio_capabilities 挑(ADR 0032)。加一个本机引擎就是加一个 Adapter 加一行注册。
#: **顺序就是默认**:没定过的人自动用第一个(BS-RoFormer,ADR 0122);demucs 留作备选。
SEPARATION_ADAPTERS = _index_separation_adapters((RoformerSeparationAdapter(), DemucsSeparationAdapter()))


def _index_denoise_adapters(adapters: Iterable[DenoiseAdapter]) -> dict[str, DenoiseAdapter]:
    indexed: dict[str, DenoiseAdapter] = {}
    for adapter in adapters:
        if adapter.engine_id in indexed:
            raise RuntimeError(f"duplicate denoise adapter: {adapter.engine_id}")
        indexed[adapter.engine_id] = adapter
    return indexed


#: 降噪的本机引擎(ADR-0017)。顺序是界面上的排列,也是没定默认时的挑选先后:不动音乐的在前,语音模型按效果
#: 从好到轻。它们是能力表 `audio_denoise` 的内置提供方(ADR 0032,见 domain/audio_capabilities),
#: 会去掉音乐的不自动用。
#: 「只留人声」**不在这里** —— 那是分离的人声那一份,不是一种降噪(ADR-0017 修订二)。
DENOISE_ADAPTERS = _index_denoise_adapters(
    (
        FfmpegDenoiseAdapter(),
        DeepFilterDenoiseAdapter(),
        RnnoiseDenoiseAdapter(),
    )
)


def has_capability_implementation(vendor_id: str, capability: str) -> bool:
    """Whether the composed runtime can execute one declared Provider capability."""
    if capability == "chat":
        return True  # Chat uses the generic OpenAI-compatible/sidecar transport.
    if capability in {"image", "video", "audio"}:
        return get_generation_adapter(vendor_id, capability) is not None
    if capability == "tts":
        return vendor_id in REMOTE_SPEECH_ADAPTERS
    if capability == "podcast":
        return vendor_id in _PODCAST_ADAPTER_VENDORS
    return False


def build_speech_adapter(
    engine: str,
    api_key: str,
    voice: str = "",
    model: str = "",
    base_url: str = "",
) -> SpeechAdapter:
    """构造远程语音 Adapter；未知引擎返回用户可处理的错误。"""
    adapter = REMOTE_SPEECH_ADAPTERS.get(engine)
    if adapter is None:
        raise SpeechSynthesisError("providerErr_unknownSpeechEngine", engine=engine)
    if adapter is EdgeSpeechAdapter:
        return adapter(voice=voice)
    if adapter is OpenAISpeechAdapter:
        return adapter(api_key=api_key, model=model, base_url=base_url)
    return adapter(api_key=api_key, voice=voice, model=model, base_url=base_url)


#: 引擎目录里的念字引擎,**按界面上列出来的先后**(ADR 0086)。领域层照这份列,不再逐家手写一段。
_SPEECH_ENGINES: tuple[type[SpeechAdapter], ...] = (
    EdgeSpeechAdapter,
    OpenAISpeechAdapter,
    BailianSpeechAdapter,
    CosyVoiceSpeechAdapter,
    VolcanoSpeechAdapter,
    ElevenLabsSpeechAdapter,
    MiniMaxSpeechAdapter,
    SiliconFlowSpeechAdapter,
)
_PODCAST_ENGINE = VolcanoPodcastEngine()


def speech_engines() -> tuple[type[SpeechAdapter], ...]:
    """内置的念字引擎(远端与 Edge),界面上的先后。每一家的目录信息(要不要钥匙、语速、音色)见 contracts/speech。"""
    return _SPEECH_ENGINES


def speech_models(engine: str) -> tuple[str, ...]:
    """引擎声明的确切模型名。未提供固定清单的引擎仍走各自的模型识别规则。"""
    adapter = REMOTE_SPEECH_ADAPTERS.get(engine)
    return adapter.MODELS if isinstance(adapter, SpeechModelCatalog) else ()


def podcast_engine() -> PodcastEngine:
    """播客合成的那一家(contracts/podcast)。"""
    return _PODCAST_ENGINE


def builtin_voice_labels() -> dict[str, str]:
    """所有内置音色(念字引擎与播客发音人)的 id → 给人看的名字。

    只问不带连接、不带模型的目录:按账号现拉的不算内置,音色随模型变的那几家只取对所有模型都有效的那一份。"""
    labels: dict[str, str] = {}
    for engine in _SPEECH_ENGINES:
        labels.update({voice.id: voice.label for voice in engine.voices(VoiceCatalogContext())})
    labels.update({speaker.id: speaker.label for speaker in _PODCAST_ENGINE.speakers})
    return labels


def builtin_voice(engine_id: str, voice_id: str) -> VoiceOption | None:
    """一个内置念字引擎(或播客)目录里的某个音色,不带连接、不带模型地问;不在内置目录里(账号现拉的、手填的)回 None。

    不发任何请求 —— 合成前的检查(念得了这段文字吗)每次合成都要走,不能为它去签名现拉一份账号清单。"""
    catalog = (
        _PODCAST_ENGINE.speakers if engine_id == _PODCAST_ENGINE.engine_id
        else engine_voices(engine_id, VoiceCatalogContext())
    )
    return next((voice for voice in catalog if voice.id == voice_id), None)


def engine_voices(engine_id: str, context: VoiceCatalogContext) -> list[VoiceOption]:
    """一个内置念字引擎的音色目录(ADR 0087);不认识的引擎回空。

    按账号现拉失败时抛 contracts/speech.SpeechCatalogError —— 调用方用不带连接的上下文再问一次,退回内置清单。"""
    engine = REMOTE_SPEECH_ADAPTERS.get(engine_id)
    return engine.voices(context) if engine is not None else []


__all__ = [
    "REMOTE_SPEECH_ADAPTERS",
    "builtin_voice",
    "builtin_voice_labels",
    "engine_voices",
    "podcast_engine",
    "speech_engines",
    "speech_models",
    "VOICE_ENROLLMENT_ADAPTERS",
    "build_voice_enrollment_adapter",
    "DENOISE_ADAPTERS",
    "SEPARATION_ADAPTERS",
    "build_speech_adapter",
    "connection_vendor_for_speech_engine",
    "get_generation_adapter",
    "has_capability_implementation",
    "register_generation_adapter_source",
]
