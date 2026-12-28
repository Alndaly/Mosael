"""配音这项宿主能力的 id 与契约(ADR 0032 第四步)。

叶子模块:`engine_catalog`(界面挑引擎看的那份目录)和 `voices`(合成)都依赖它,它不依赖它们 —— 此前常量住在
engine_catalog 里,voices 要用就得回头 import 它,而 engine_catalog 又要 import voices,成了环。

内置引擎的 id 是 `builtin:<适配器名>`(`builtin:edge`);`ai` 层的适配器认裸名,`adapter_id` 摘前缀。插件连接的 id
没有前缀(`is_plugin`)。

配音是一项**宿主能力**(ADR 0032 第四步):本机克隆、Edge、OpenAI、火山、百炼这几家是内置提供方
(`builtin:clone`、`builtin:edge`……),认领 `speech` 的插件连接和它们并列。它的默认是**一对**(引擎 + 音色,
`default_shape="engine_voice"`):引擎和音色是成对选的(克隆音色的 id 换到 Edge 上就是错的),所以默认也
必须成对存在、成对校验 —— 见 `domain/voices/defaults`。

**契约**(认领 `speech` 的工具是一个普通工具,ADR 0033;按 `op` 分两件事):

- `{"op": "voices"}` → `{"voices": [{"id": "…", "name": "…"}]}`:这个连接能念的音色,界面的音色下拉照它列;
- `{"op": "speak", "text": "…", "voice": <音色 id>, "speed": 1.0}` → `{"artifact": {"path": <暂存目录里一份音频>}}`
  —— 和别的工具交文件同一个写法。

宿主的入口(配音、字幕逐句配音)调它时,音频在暂存目录删之前由入口取走,登记成素材、记出处、贴到时间线是入口的事;
智能体、工作流直接调它时,音频按通用规矩进素材库。
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.ai.providers import REMOTE_SPEECH_ADAPTERS, connection_vendor_for_speech_engine, podcast_engine, speech_engines
from app.ai.runtime import qwen_models, config as tts_config, tts_models
from app.core.i18n import tr, fragment
from app.domain.capabilities import Builtin, Capability, CapabilityUnavailable, Use, register_use
from mosael_formats.plugin_manifest import SPEECH
from app.db.models import PluginInstance
from app.domain.plugins import instances as inst
from app.domain.providers.speech_targets import speech_connections, speech_models_for

BUILTIN_PREFIX = "builtin:"
#: 「克隆音色」这一项。没选引擎时按它算。
CLONE_ENGINE = f"{BUILTIN_PREFIX}clone"
#: 不要钥匙、不联网之外什么都不用配的那一家(今天是 Edge):没配置任何东西时也念得出来。
EDGE_ENGINE = next(f"{BUILTIN_PREFIX}{engine.engine_id}" for engine in speech_engines() if not engine.needs_key)
#: 播客引擎:一次产出一整段双人对话,不是"念一句话"那种 —— 念字的地方都不该列它,也不进配音能力。
PODCAST_ENGINE = f"{BUILTIN_PREFIX}{podcast_engine().engine_id}"
#: 本机 Qwen3-TTS(预置音色,文本进、音频出)。
QWEN_ENGINE = f"{BUILTIN_PREFIX}qwentts"
#: **本机念字引擎**:能力表里的 id → ai/runtime 那边的引擎名。本机克隆(`builtin:clone`)不在这里 ——
#: 它念的是配音库里的一把嗓子(要一行 Voice),和"选一个预置音色"不是同一种东西。
LOCAL_SPEECH_ENGINES: dict[str, str] = {QWEN_ENGINE: qwen_models.ENGINE_ID}


class SpeechProviderUnavailable(CapabilityUnavailable):
    """点名的配音引擎用不了(没这一家、没配好)。"""


def local_engine_ready(engine_id: str) -> bool | None:
    """只读后台探测缓存。解释器和权重齐全才算就绪，未完成探测时保留未知状态。"""
    ready, checked = tts_models.runtime_status(engine_id)
    if not checked:
        return None
    return ready and tts_models.is_installed(engine_id)


def clone_engine_ready() -> bool | None:
    """工作流和智能体只指定音色，实际用的是部署默认模型。"""
    engine_id = tts_config.get().engine
    return local_engine_ready(engine_id) if engine_id else False


def _clone_ready(_db: Session, _owner: str | None) -> tuple[str, ...]:
    return () if clone_engine_ready() else (tr("ttsProviderNote_cloneMissing"),)


def _local_ready(engine: str):
    """本机念字引擎的判据:**解释器跑得起来 + 权重在盘上**,两样都要。

    这和克隆那条是同一条判据(见 local_engine_ready),只是这边只回答"缺什么"。
    没测过时说得保守一点(当作没装),因为缺的那句提示正好就是"去哪点下载"。
    """

    def missing(_db: Session, _owner: str | None) -> tuple[str, ...]:

        runtime = LOCAL_SPEECH_ENGINES[engine]
        if local_engine_ready(runtime):
            return ()
        return (tr("ttsProviderNote_qwenMissing"),)

    return missing


def _connection_ready(engine: str):
    """要钥匙的远端引擎:**这个人**配好了那条连接才算(钥匙归人)。"""

    def missing(db: Session, owner: str | None) -> tuple[str, ...]:
        return () if engine_ready(db, engine, True, owner) else (tr("speechHint_noConnection"),)

    return missing


CAPABILITY = Capability(
    name=SPEECH,
    label_key="capability_speech",
    description_key="capability_speech_desc",
    error=SpeechProviderUnavailable,
    unknown_key="speechErr_unknownEngine",
    incomplete_key="speechErr_engineNotReady",
    builtins=(
        Builtin(id=CLONE_ENGINE, name_key="ttsProvider_clone", ready=_clone_ready),
        # 本机念字引擎:不要钥匙、不联网、不克隆 —— 只要一份权重和一个解释器。
        Builtin(id=QWEN_ENGINE, name_key="ttsProvider_qwen", ready=_local_ready(QWEN_ENGINE)),
        #: 内置的念字引擎照 Registry 列(ADR 0086):要钥匙的按「这个人配好了那条连接」判就绪,不要钥匙的随时可用。
        *(Builtin(id=f"{BUILTIN_PREFIX}{engine.engine_id}", name_key=engine.label_key,
                  **({"ready": _connection_ready(engine.engine_id)} if engine.needs_key else {}))
          for engine in speech_engines()),
    ),
    auto_single=False,
    #: 默认 = 引擎 + 音色一对(见 domain/voices/defaults);设置页那一行因此是两个控件,不是一个下拉。
    defaultable=True,
    default_shape="engine_voice",
)


def register_uses() -> None:
    """宿主界面上用到配音的入口(ADR 0032 §4)。工作流节点由注册表现扫。"""

    register_use(Use(SPEECH, "app", fragment("capUse_studioSpeech")))
    register_use(Use(SPEECH, "app", fragment("capUse_subtitleDub")))
    register_use(Use(SPEECH, "app", fragment("capUse_boardSpeak")))


def require_engine(db: Session, engine: str, *, user_id: str | None) -> None:
    """点名的引擎在不在这个人的候选里:内置的总在;插件连接得是他自己的、声明了 `speech` 的。
    配没配好由合成那一步说(那是任务的结果)。"""
    from app.domain import capabilities

    if engine.startswith(BUILTIN_PREFIX) and engine != PODCAST_ENGINE:
        if any(one.id == engine for one in CAPABILITY.builtins):
            return
    elif any(one.id == engine for one in capabilities.plugin_providers(db, user_id, CAPABILITY)):
        return
    # 认不出就把能用的 id 摆出来(和开卡时 pick_speech 同一句):只说「没有这个配音引擎」,下一次照样写错。
    raise SpeechProviderUnavailable("speechErr_unknownEngineChoose", name=engine, **engine_choices(db, user_id))


#: 不用钥匙、不花钱的内置引擎:Edge、本机克隆、本机 Qwen3-TTS(和引擎目录里 needs_key=False 的那几条同一组)。
_NO_SETUP = (EDGE_ENGINE, CLONE_ENGINE, QWEN_ENGINE)


def engine_choices(db: Session, user_id: str | None) -> dict[str, str]:
    """「点错了引擎」那句话里摆出来的两串:**现在**能用的引擎 id,和其中不用配置、不花钱的那几个。

    这里不说「默认是哪个」,说「哪个不用配」—— 默认那一对由设置页管(`domain/voices/defaults`),
    而这句话要回答的是"我现在能写哪一个";智能体此前点错了名字只拿到一句「没有这个配音引擎」,
    转头请用户去设置里给 Edge 配一个根本不用配的东西。
    """
    from app.domain import capabilities

    usable = [one for one in capabilities.providers(db, user_id, CAPABILITY) if not one.missing]

    def listed(engines: list) -> str:
        return tr("punct_listSep").join(f"{one.id} ({one.name})" for one in engines) or "—"

    return {"choices": listed(usable), "free": listed([one for one in usable if one.id in _NO_SETUP])}


def known_engine(db: Session, engine: str) -> bool:
    """这个引擎认不认得:内置的念字引擎,或一个声明了 `speech` 的插件连接(谁的都行 —— 实体是工作区里的,
    连接归人;挑的那一刻再按人判能不能用)。播客不算:它不念一句话。"""
    if any(one.id == engine for one in CAPABILITY.builtins):
        return True
    if engine.startswith(BUILTIN_PREFIX):
        return False

    instance = db.get(PluginInstance, engine)
    return instance is not None and SPEECH in inst.manifest_for(db, instance).provides


def adapter_id(engine: str) -> str:
    """能力表里的内置引擎 id → `ai` 层适配器认的裸引擎名(`builtin:edge` → `edge`)。"""
    return engine.removeprefix(BUILTIN_PREFIX)


def is_plugin(engine: str) -> bool:
    """点名的是一个插件连接(不是内置引擎)。"""
    return bool(engine) and not engine.startswith(BUILTIN_PREFIX)


def engine_ready(db: Session | None, engine_id: str, needs_key: bool, user_id: str | None) -> bool:
    """这个引擎**现在**能不能用 —— 不出网就能回答。

    三种情况:本机克隆看装没装(上面已经探过);不要钥匙的(Edge)随时能用;要钥匙的要看
    **这个人**有没有配好那条连接 —— 钥匙归人(见 domain/providers/credentials),别人配过不算。
    """
    if not needs_key:
        return True
    if db is None:
        return False

    vendor = connection_vendor_for_speech_engine(engine_id)
    engine = REMOTE_SPEECH_ADAPTERS.get(engine_id)
    # 播客的讲话人由协议固定，普通配音还要有可用的合成型号。
    return any(engine is None or speech_models_for(db, profile, engine)
               for profile in speech_connections(db, user_id, {vendor}))


__all__ = [
    "BUILTIN_PREFIX",
    "CAPABILITY",
    "CLONE_ENGINE",
    "EDGE_ENGINE",
    "LOCAL_SPEECH_ENGINES",
    "PODCAST_ENGINE",
    "QWEN_ENGINE",
    "SpeechProviderUnavailable",
    "adapter_id",
    "clone_engine_ready",
    "engine_choices",
    "engine_ready",
    "is_plugin",
    "known_engine",
    "local_engine_ready",
    "register_uses",
    "require_engine",
]
