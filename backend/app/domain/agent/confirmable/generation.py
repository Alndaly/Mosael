"""出图、出片、出音乐/音效、念字、做播客 —— 花的是供应商的钱,所以都要先开卡。

它们**不自己实现生成**:都汇进 create_generation_job / voices 那两条漏斗。"""

from __future__ import annotations

from typing import Any, Literal

from mosael_formats.plugin_manifest import SPEECH
from pydantic import Field, ValidationError
from sqlalchemy.orm import Session

from app.domain.agent.confirmable.registry import CardRequest, ConfirmableTool, Summary, confirmable_tool
from app.domain.agent.errors import ConfirmationError
from app.ai.providers import podcast_engine, split_to_rounds
from app.core.unit_of_work import after_commit
from app.db.models import ProviderProfile
from app.domain.entities.catalog import parse_entity_ids
from app.domain.entities.mentions import PoseUse
from app.domain.generation import operations as generation_operations, runner as generation_runner, voiced
from app.domain.generation.operations import (
    GenerationDomainError,
    check_digital_human_rights,
    check_text_inputs,
    is_digital_human_request,
    parse_source_assets,
)
from app.domain.generation.origins import AGENT, Origin, STUDIO_ORIGIN
from app.domain.providers import models as provider_models
from app.domain.voices.agent_choice import podcast_targets, select_agent_voice
from app.domain.voices.voices import podcast_speakers
from app.domain.voices.engine_catalog import pick_speech
from app.domain.voices.voice_ref import VoiceRef
from app.domain.voices.errors import VoiceError
from app.domain.voices.remote import RemoteConsentRequired
from app.domain.voices.speech import SpeechProviderUnavailable


def _asked_for(payload: dict[str, Any]) -> str:
    """卡上写出**要生成什么**。提示词/正文/选题三个键里哪个有就用哪个(四个工具各用一个);
    不收提示词的模型(放大这类)什么字都没有,卡上就写用哪个模型。

    **不在这里截断。** 确认卡是批准前唯一能读到的原文;80 字切一半会让人以为那就是全部。
    完整值进 `summary_params`,数据库里的 `summary` 只是默认语言快照,按列宽单独收口。
    """
    return str(payload.get("prompt") or payload.get("text") or payload.get("topic") or payload.get("model") or "")


def _origin(confirmation: Any) -> Any:
    """智能体的生成按对话归(ADR 0052 §2,D43):一段对话里批准的几次生成都进那段对话的那条会话。卡没挂在哪段对话上
    (老卡)的,出处说不出 —— 和迁移同一个判据,记 `studio`。"""

    return Origin(AGENT, confirmation.session_id) if confirmation.session_id else STUDIO_ORIGIN


#: 走生成漏斗(create_generation_job)的那三个工具各自生成哪一种。此前 image / video 两个执行体
#: 各抄一份、靠 `"image" if tool == "generate_image" else "video"` 判 —— 多一种就会被判成视频。
_GENERATION_KIND_BY_TOOL = {"generate_image": "image", "generate_video": "video", "generate_sound": "audio"}


def _execute_generation(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload
    kind = _GENERATION_KIND_BY_TOOL[confirmation.tool]
    generation, job = generation_operations.create_generation_job(
        db,
        workspace_id=confirmation.workspace_id,
        session_id=None,
        project_id=payload.get("project_id"),
        created_by=actor,
        provider=str(payload.get("provider", "")),
        provider_profile_id=str(payload.get("provider_profile_id", "")).strip() or None,
        model=str(payload.get("model", "")),
        kind=kind,
        prompt=str(payload.get("prompt") or ""),
        negative_prompt=str(payload.get("negative_prompt", "")),
        parameters=dict(payload.get("parameters") or {}),
        source_assets=parse_source_assets(payload.get("source_assets"), kind=kind),
        entity_ids=parse_entity_ids(payload.get("entity_ids")),
        pose=_pose_of(payload),
        #: 智能体声明的授权(generate_video 的 digital_human_consent);卡片由人批准时一并过目。
        digital_human_consent=payload.get("digital_human_consent") is True,
        origin=_origin(confirmation),
    )
    # 生成线程重开会话去读刚建的行 —— 等入口提交之后再起;执行体后面炸了、整个回滚,它就不起。
    generation_id = generation.id
    after_commit(db, lambda: generation_runner.start_generation_thread(generation_id))
    #: `session_id`:这一张落在哪条创作会话里(ADR 0055 §9)—— 模型据此告诉用户去 AI Studio 的创作里看哪一条。
    result: dict[str, Any] = {"job_id": job.id, "generation_id": generation.id, "session_id": generation.session_id}
    #: `@` 到的资产挂了哪几张参考图、哪几张没挂上(ADR 0027)—— 模型据此如实告诉用户,而不是以为全挂上了。
    if generation.request.get("entities"):
        result["entities"] = generation.request["entities"]
    return result


def _check_generation_text(db: Session, payload: dict[str, Any], actor: str | None, kind: str) -> None:
    """提示词 / 歌词按**选中模型的描述符**判(见 generation.operations.check_text_inputs),和执行时的漏斗
    同一套规矩:放大这类不收提示词的模型不写提示词是对的,写了反而当场说;文生图什么都不写照样拦。
    此前这里写死「必须有提示词」,于是智能体想替人跑一张放大工作流,卡都开不出来。"""

    # 点名了资产、自己没写提示词:资产的提示词描述在执行时才拼进来(domain/entities/mentions),空着不算缺。
    if payload.get("entity_ids") and not str(payload.get("prompt") or "").strip():
        return
    try:
        check_text_inputs(
            db,
            user_id=actor,
            kind=kind,
            provider=str(payload.get("provider") or ""),
            model=str(payload.get("model") or ""),
            provider_profile_id=str(payload.get("provider_profile_id") or "").strip() or None,
            prompt=str(payload.get("prompt") or ""),
            parameters=dict(payload.get("parameters") or {}),
        )
    except GenerationDomainError as exc:
        raise ConfirmationError.relay(exc) from exc


def _pose_of(payload: dict[str, Any]) -> PoseUse:
    """卡上的 `pose`(姿势怎么发,见 PoseUse)。开卡时已经验过,这里只是取。"""
    return PoseUse.model_validate(payload.get("pose") or {})


def _check_pose(payload: dict[str, Any]) -> None:
    try:
        _pose_of(payload)
    except ValidationError as exc:
        raise ConfirmationError("confirmErr_poseInvalid") from exc


def _validate_generate_image(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    _check_pose(payload)
    _check_generation_text(db, payload, actor, "image")
    try:
        sources = parse_source_assets(payload.get("source_assets"), kind="image")
        if any(item["role"] == "mask" for item in sources):
            generation_operations.check_parameters(
                db, user_id=actor, kind="image", provider=payload.get("provider") or "",
                model=payload.get("model") or "", provider_profile_id=payload.get("provider_profile_id") or None,
                parameters=payload.get("parameters") or {}, source_assets=sources,
            )
    except GenerationDomainError as exc:
        raise ConfirmationError.relay(exc) from exc

def _summarize_generate_image(db: Session, payload: dict[str, Any]) -> Summary:
    return "confirm_generateImage", {"asked": _asked_for(payload)}

def _validate_generate_video(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:

    #: 数字人没声明授权、音色或人物缺声明:开卡时就说,不等人批准之后才在漏斗里被拒。
    sources = [one for one in payload.get("source_assets") or [] if isinstance(one, dict)]
    if is_digital_human_request(sources, dict(payload.get("parameters") or {})):
        if payload.get("digital_human_consent") is not True:
            raise ConfirmationError("genErr_digitalHumanNeedsConsent")
        try:
            check_digital_human_rights(db, workspace_id, sources)
        except GenerationDomainError as exc:
            raise ConfirmationError.relay(exc) from exc
    _check_pose(payload)
    _check_generation_text(db, payload, actor, "video")

def _summarize_generate_video(db: Session, payload: dict[str, Any]) -> Summary:
    return "confirm_generateVideo", {"asked": _asked_for(payload)}

def _validate_generate_sound(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    _check_generation_text(db, payload, actor, "audio")

def _summarize_generate_sound(db: Session, payload: dict[str, Any]) -> Summary:
    asked = _asked_for(payload) or str((payload.get("parameters") or {}).get("lyrics") or "")
    return "confirm_generateSound", {"asked": asked}

def _validate_generate_audio(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    """引擎和音色在**开卡时**就定成确定的一对,写回卡上 —— 用户批的就是卡上那一对,执行时不再猜。

    配音没有默认:此前这里留空引擎就去查「语音合成的默认模型」,而那一格按设计不存在(`defaultable=False`),
    于是只给音色的调用总是在批准之后才失败,报「没有配置真实供应商」—— 智能体据此让用户去设置里给 Edge 配一个
    引擎,而 Edge 是内置的、免费的、什么都不用配。怎么认见 engine_catalog.pick_speech。
    """

    if not str(payload.get("text") or "").strip():
        raise ConfirmationError("confirmErr_speechNeedsText")
    try:
        payload["engine"], payload["voice"] = pick_speech(
            db,
            engine=str(payload.get("engine") or ""),
            voice=str(payload.get("voice") or ""),
            user_id=actor,
            workspace_id=workspace_id,
        )
        selected = _speech_choice(db, payload, workspace_id=workspace_id, actor=actor)
        payload.update(connection=selected.connection, model=selected.model)
    except (SpeechProviderUnavailable, VoiceError, RemoteConsentRequired) as exc:
        raise ConfirmationError.relay(exc) from exc


def _speech_choice(db: Session, payload: dict[str, Any], *, workspace_id: str, actor: str | None) -> VoiceRef:
    return select_agent_voice(
        db, engine=str(payload.get("engine") or ""), voice=str(payload.get("voice") or ""),
        model=str(payload.get("model") or ""), connection=str(payload.get("connection") or ""),
        user_id=actor, workspace_id=workspace_id,
    )


def _voiced_summary(db: Session, payload: dict[str, Any], text: str) -> str:
    """账号名、型号和语速与用户批准的文本放在一起。只展示已校验的连接名称。"""
    profile_id = payload.get("connection") or payload.get("provider_profile_id")
    profile = db.get(ProviderProfile, profile_id) if profile_id else None
    parts = [profile.name if profile else payload.get("engine"), payload.get("model"), payload.get("voice"),
             f"{float(payload.get('speed') or 1):g}×"]
    return f"[{' · '.join(str(part) for part in parts if part)}] {text}"


def _summarize_generate_audio(db: Session, payload: dict[str, Any]) -> Summary:
    return "confirm_generateAudio", {"asked": _voiced_summary(db, payload, _asked_for(payload))}

def _execute_generate_audio(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    """念卡上定好的那一对,记进这段对话的那条创作会话(ADR 0055 §4、ADR 0052,和它出图一样)。卡上的「引擎 + 一格音色」经
    `engine_catalog.voice_choice` 变成一把嗓子,之后和工作流、画板、字幕配音同一条路。"""
    payload = confirmation.payload

    record, job = voiced.create_speech(
        db,
        workspace_id=confirmation.workspace_id,
        session_id=None,
        project_id=payload.get("project_id"),
        created_by=actor,
        text=str(payload.get("text") or ""),
        voice=_speech_choice(db, payload, workspace_id=confirmation.workspace_id, actor=actor),
        speed=float(payload.get("speed") or 1.0),
        origin=_origin(confirmation),
    )
    return {"job_id": job.id, "generation_id": record.id, "session_id": record.session_id}

def _validate_generate_podcast(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    mode = payload.get("mode") or "summarize"
    text = str(payload.get("text") or "").strip()
    topic = str(payload.get("topic") or "").strip()
    speakers = podcast_speakers([speaker.strip() for speaker in payload.get("speakers") or []])
    turns = payload.get("turns") or []
    engine = podcast_engine()
    if turns and (mode != "read" or text or topic):
        raise ConfirmationError("Supply turns alone in read mode")
    if mode == "read":
        if not turns and not text:
            raise ConfirmationError("providerErr_podcastReadNeedsText")
        if not turns:
            dual = len(speakers) != 1
            lines = split_to_rounds(text, dual=dual, max_rounds=engine.max_rounds, max_round_chars=engine.max_round_chars)
            turns = [{"speaker": index % 2 if dual else 0, "text": line} for index, line in enumerate(lines)]
        if len(turns) > engine.max_rounds:
            raise ConfirmationError("providerErr_podcastTooManyTurns", limit=engine.max_rounds)
        for turn in turns:
            if turn["speaker"] >= len(speakers):
                raise ConfirmationError("voiceErr_podcastTurnSpeaker")
            if not turn["text"].strip():
                raise ConfirmationError("providerErr_podcastReadNeedsText")
            if len(turn["text"]) > engine.max_round_chars:
                raise ConfirmationError("providerErr_podcastTurnTooLong", limit=engine.max_round_chars)
        payload["turns"] = turns
        payload["text"] = ""
    elif mode == "research" and not topic:
        raise ConfirmationError("providerErr_podcastNeedsTopic")
    elif mode == "summarize" and not text:
        raise ConfirmationError("providerErr_podcastNeedsInputText")
    elif len(set(speakers)) != 2:
        raise ConfirmationError("providerErr_podcastNeedsTwoSpeakers")
    payload["speakers"] = speakers
    profile_id = str(payload.get("provider_profile_id") or "").strip()
    if not profile_id:
        default = provider_models.resolve_default(db, "podcast", actor)
        profile_id = default.provider_profile_id if default else ""
    _require_podcast_target(db, profile_id, actor)
    payload["provider_profile_id"] = profile_id


def _require_podcast_target(db: Session, profile_id: str, actor: str | None) -> None:
    if not any(row["profile_id"] == profile_id for row in podcast_targets(db, actor)):
        raise ConfirmationError("providerErr_podcastCredentialsMissing")


def _summarize_generate_podcast(db: Session, payload: dict[str, Any]) -> Summary:
    speakers = payload.get("speakers") or []
    turns = payload.get("turns") or []
    if turns:
        text = "\n".join(f"{speakers[turn['speaker']]} · {turn['text']}" for turn in turns)
    else:
        text = payload["topic"] if payload.get("mode") == "research" else payload["text"]
        text = f"[{' / '.join(speakers)}] {text}"
    return "confirm_generatePodcast", {"asked": _voiced_summary(db, payload, text)}


def _execute_generate_podcast(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    """按开卡时确定的逐句脚本、发音人和目标连接生成。"""
    payload = confirmation.payload
    mode = str(payload.get("mode") or "summarize")
    text = str(payload.get("text") or "")
    speakers = payload.get("speakers") or []
    turns = payload.get("turns") or []
    if payload.get("provider_profile_id"):
        _require_podcast_target(db, payload["provider_profile_id"], actor)
    record, job = voiced.create_podcast(
        db,
        workspace_id=confirmation.workspace_id,
        session_id=None,
        project_id=payload.get("project_id"),
        created_by=actor,
        mode=mode,
        text=str(payload.get("topic") or "") if mode == "research" else text,
        turns=turns,
        speakers=[{"value": one} for one in speakers],
        speed=float(payload.get("speed") or 1.0),
        provider_profile_id=str(payload.get("provider_profile_id") or "").strip() or None,
        origin=_origin(confirmation),
    )
    return {"job_id": job.id, "generation_id": record.id, "session_id": record.session_id}

class ImageSource(CardRequest):
    asset_id: str = Field(min_length=1, pattern=r"\S")
    role: Literal["reference_image", "mask"] = "reference_image"


class GenerateImageRequest(CardRequest):
    """`generate_image` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    prompt: str | None = None
    provider: str | None = None
    provider_profile_id: str | None = None
    model: str | None = None
    parameters: Any = None
    source_assets: list[ImageSource] | None = None
    entity_ids: Any = None
    pose: dict[str, Any] | None = None


confirmable_tool(ConfirmableTool(
    name="generate_image",
    request=GenerateImageRequest,
    permission="ai-cost",
    cost="ai",
    #: 生成记录当场多一条;画成的素材由任务做完时刷新
    writes=("generations",),
    summarize=_summarize_generate_image,
    execute=_execute_generation,
    validate=_validate_generate_image,
))


class GenerateVideoRequest(CardRequest):
    """`generate_video` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    prompt: str | None = None
    provider: str | None = None
    provider_profile_id: str | None = None
    model: str | None = None
    parameters: Any = None
    source_assets: Any = None
    entity_ids: Any = None
    digital_human_consent: Any = None
    pose: dict[str, Any] | None = None


confirmable_tool(ConfirmableTool(
    name="generate_video",
    request=GenerateVideoRequest,
    permission="ai-cost",
    cost="ai",
    writes=("generations",),
    summarize=_summarize_generate_video,
    execute=_execute_generation,
    validate=_validate_generate_video,
))


class GenerateSoundRequest(CardRequest):
    """`generate_sound` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    prompt: str | None = None
    provider: str | None = None
    provider_profile_id: str | None = None
    model: str | None = None
    parameters: Any = None
    source_assets: Any = None


confirmable_tool(ConfirmableTool(
    name="generate_sound",
    request=GenerateSoundRequest,
    permission="ai-cost",
    cost="ai",
    writes=("generations",),
    summarize=_summarize_generate_sound,
    execute=_execute_generation,
    validate=_validate_generate_sound,
))


class GenerateAudioRequest(CardRequest):
    """`generate_audio` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    text: str
    engine: str | None = None
    voice: str | None = None
    model: str | None = None
    connection: str = ""
    speed: float = Field(default=1.0, ge=0.25, le=3.0, strict=True)


confirmable_tool(ConfirmableTool(
    name="generate_audio",
    capability=SPEECH,
    request=GenerateAudioRequest,
    permission="ai-cost",
    cost="ai",
    writes=("generations",),
    summarize=_summarize_generate_audio,
    execute=_execute_generate_audio,
    validate=_validate_generate_audio,
))


class PodcastTurn(CardRequest):
    speaker: int = Field(ge=0, le=1, strict=True)
    text: str = Field(min_length=1, max_length=280)


class GeneratePodcastRequest(CardRequest):
    """`generate_podcast` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    text: str = Field(default="", max_length=20000)
    topic: str = Field(default="", max_length=20000)
    mode: Literal["read", "summarize", "research"] = "summarize"
    speakers: list[str] = Field(default_factory=list, max_length=2)
    turns: list[PodcastTurn] = Field(default_factory=list, max_length=60)
    speed: float = Field(default=1.0, ge=0.25, le=3.0, strict=True)
    provider_profile_id: str = ""


confirmable_tool(ConfirmableTool(
    name="generate_podcast",
    request=GeneratePodcastRequest,
    permission="ai-cost",
    cost="ai",
    writes=("generations",),
    summarize=_summarize_generate_podcast,
    execute=_execute_generate_podcast,
    validate=_validate_generate_podcast,
))


