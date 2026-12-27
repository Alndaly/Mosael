"""这次合成走哪条连接、用哪个模型。

单独一个模块:合成(`voices.speak_to_file`)和远端副本(`voices.remote`:确认框里说复刻到哪个模型、复刻任务建在哪个模型上)
问的是同一个问题,答案只能有一处;而它要查供应商连接和模型行 —— 放进被处处引用的 `voices.speech` 叶子里,
会把那一圈(供应商模型 → 生成 → 资产库 → 配音引擎)拖成环。
"""

from __future__ import annotations

from app.domain.voices.errors import VoiceError
from app.domain.voices.speech import adapter_id
from app.domain.voices.voice_ref import VoiceRef
from app.ai.providers import REMOTE_SPEECH_ADAPTERS, connection_vendor_for_speech_engine
from app.domain.providers import models as provider_models, selection as providers_selection


def speech_models_for(db, profile, engine_cls) -> tuple[str, ...]:
    """同一连接上的可用型号。未配置该模型族时允许引擎默认值，明确停用时不能改用默认值。"""
    prefixes = getattr(engine_cls, "MODEL_PREFIXES", ())
    rows = [
        row for row in (provider_models.list_models(db, profile.id) if profile is not None else [])
        if (not prefixes or row.model_id.lower().startswith(prefixes))
        and "tts" in provider_models.effective_capabilities(row)
    ]
    if rows:
        return tuple(row.model_id for row in rows if row.enabled)
    # 有些协议由音色决定模型，此时空串也是合法的目标。
    return (getattr(engine_cls, "DEFAULT_MODEL", ""),)


def speech_model_for(db, profile, engine_cls) -> str:
    models = speech_models_for(db, profile, engine_cls)
    if not models:
        raise VoiceError("voiceErr_speechModelUnavailable")
    return models[0]


def speech_target(db, voice: VoiceRef, *, user_id: str | None):
    """这次合成用哪条连接(带着这个人的钥匙)、哪个模型。合成(`voices.speak_to_file`)和合成之前的检查(远端副本的
    同意、复刻任务,见 `voices.remote`)问的是同一个问题,答案只有这一处 —— 两处各算一遍的话,确认框里说的模型和真复刻
    上去的会不一样。

    连接和模型先看选择上写的(`voice.connection` / `voice.model`,ADR 0087):模型绑定的音色选的时候就记下了模型。
    没写的按这条连接下这个引擎那一族的第一个 tts 模型解析。返回 `(连接或 None, 模型)`。
    """

    engine = adapter_id(voice.engine)
    # The profile carries base_url too. Reading only the key would send a proxy user's request
    # to api.openai.com with a key that is not valid there — a 401 with no hint as to why.
    # 引擎 id 通常就是 vendor id,百炼是唯一的例外:qwen-tts 与 CosyVoice 是两个引擎、
    # 一条连接、一把 Key(见 providers.registry.connection_vendor_for_speech_engine)。
    profile = providers_selection.resolve_connection(
        db, connection_vendor_for_speech_engine(engine), voice.connection or None, user_id=user_id
    )
    if voice.connection and profile is None:
        raise VoiceError("voiceErr_speechModelUnavailable")
    engine_cls = REMOTE_SPEECH_ADAPTERS.get(engine)
    if voice.model:
        prefixes = getattr(engine_cls, "MODEL_PREFIXES", ())
        if prefixes and not voice.model.lower().startswith(prefixes):
            raise VoiceError("voiceErr_speechModelUnavailable")
        # 历史音色可绑定未建模型行的部署名，但显式停用或改成其他用途的行不能继续扣费。
        row = provider_models.get_model(db, profile.id, voice.model) if profile else None
        if row is not None and (not row.enabled or "tts" not in provider_models.effective_capabilities(row)):
            raise VoiceError("voiceErr_speechModelUnavailable")
        return profile, voice.model
    return profile, speech_model_for(db, profile, engine_cls)


__all__ = ["speech_model_for", "speech_models_for", "speech_target"]
