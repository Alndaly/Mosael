"""数字人(ADR 0028 §4):让一张脸说一段话、给一段片子对口型。

三个节点共用一条路 —— **配音 → 说话照片 / 改口型**,两步都不自己实现:配音走 `synthesize_speech`(引擎 + 音色,
和配音库同一份解析),生成走 `create_generation_job`(模型、素材角色、时长跟着音频的校验都在生成漏斗里)。

- `entity_speak`:人物资产「让它说话」。脸是它的正面图,嗓子是它自己的音色;**真人要有本人或已获同意的声明**
  (`voice_usable_for_digital_human`),起任务之前就拒。
- `image_speak`:图片格「让它说话」。脸由那一格给,嗓子在面板上挑。
- `video_lipsync`:视频格「对口型」。片子由那一格给;音频接上游的音频格,没接就用稿子当场配。

后两个没有资产上的授权声明可查,所以面板上有一格**必须选「已取得授权」**的确认(《互联网信息服务深度合成管理规定》
第十四条要求的单独同意),不选就不跑。

产出:说话的视频(`asset_id`),以及当场配出来的那段音频(`audio_asset_id`,画板上一起落在右边 —— 不满意时可以只换
一版配音);用的是上游现成的音频时不交回它,免得画板上多出一格重复的。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.ai.providers.contracts.generation import DRIVING_AUDIO, FIRST_FRAME, REFERENCE_IMAGE, SOURCE_VIDEO
from app.domain.jobs import current_actor
from app.domain.workflows.errors import WorkflowDomainError
from app.domain.workflows.executors.registry import PreflightNode, RunScope, register, register_preflight
from app.domain.workflows import run_steps
from app.domain.workflows.executors.common import stop_if_stopping, wait_for_job
from app.core.child_process import run_logged
from app.db.models import Asset, Voice
from app.domain.assets.importer import register_file_asset
from app.domain.assets.trim import TrimError, start_trim
from app.domain.assets.intermediates import DUB_LINE
from app.domain.assets.lineage import CONCAT, PAD, derived
from app.domain.consent import voice_usable_for_digital_human
from app.domain.entities.catalog import usable_for_digital_human
from app.domain.entities.library import EntityDomainError, effective_attributes, effective_references, get_entity
from app.domain.entities.mentions import generation_profile
from app.domain.generation import (
    operations as generation_operations,
    resolution as generation_resolution,
    runner as generation_runner,
)
from app.domain.generation.operations import GenerationDomainError, check_digital_human_rights
from app.domain.generation.origins import of_run_scope
from app.domain.voices.speech import CLONE_ENGINE
from app.domain.voices.voice_ref import VoiceRef
from app.domain.workflows.executors import inputs as executors_inputs, subjobs
from app.domain.workflows.executors.subjobs import clone_engine_must_run
from app.media.paths import resolve_key
from app.media.probe import probe_media

SPEECH_TO_VIDEO = "speech-to-video"
VIDEO_LIPSYNC = "video-lipsync"
#: 授权确认那一格要选的值(选项只有这一个,必填)。
CONSENT_GIVEN = "yes"


def _text(value: Any) -> str:
    return str(value or "").strip()


def talking_models(db: Session, mode: str, actor_id: str | None) -> list[dict[str, Any]]:
    """这个人能用的、声明了这种模式(说话照片 / 改口型)的视频模型。模式是描述符说了算(ADR 0013 的正面证据)。"""

    return [
        one for one in generation_resolution.generation_options(db, "video", user_id=actor_id)
        if one.get("adapter_available") and mode in ((one.get("capabilities") or {}).get("modes") or ())
    ]


def _pick_model(db: Session, choice: str, mode: str) -> dict[str, Any]:
    return _choose_model(talking_models(db, mode, current_actor(db)), choice, mode)


def _choose_model(options: list[dict[str, Any]], choice: str, mode: str) -> dict[str, Any]:
    """从这个人能用的那几个里挑:点了名就要那一个,没点名见下。运行前检查和执行同一个挑法。"""
    if choice:
        picked = next((one for one in options if one["id"] == choice), None)
        if picked is None:
            raise WorkflowDomainError("wfErr_talkingModelMissing")
        return picked
    #: 没点名:他设的默认视频模型正好会这一种就用它,否则用第一个会的。一个都没有就说该去接哪一种。
    picked = next((one for one in options if one.get("is_default")), None) or (options[0] if options else None)
    if picked is None:
        raise WorkflowDomainError("wfErr_talkingNoModel" if mode == SPEECH_TO_VIDEO else "wfErr_lipsyncNoModel")
    return picked


def face_role(model: dict[str, Any]) -> str:
    """说话照片的人像交在这个模型声明的哪一格:收首帧的交首帧(百炼 s2v、OmniHuman、HeyGen),只收参考图的交参考图
    (ComfyUI 上的 H3 数字人工作流把脸接在参考那一路)。描述符说了算,不按厂商分。"""
    limits = (model.get("capabilities") or {}).get("source_limits") or {}
    return REFERENCE_IMAGE if REFERENCE_IMAGE in limits and FIRST_FRAME not in limits else FIRST_FRAME


#: 收提示词的说话照片模型(ComfyUI 上的 H3 数字人)拿到的那句。不给它就用工作流里存着的示例提示词 —— 实测画成了
#: 一张只拍到嘴的真人特写,和参考图里的国风人物不是一个人(维护者那次「让它说话」)。
_SPEAKING_PROMPT = (
    "The reference image shows this person — it may be a character sheet with several views of the same ONE person; "
    "draw them once. Keep the face, hair, clothes and art style of the reference exactly. Medium close-up, the person "
    "faces the camera and speaks; the lips, jaw and cheeks follow the audio syllable by syllable, with natural blinks "
    "and small head movements. One continuous shot, the camera stays still, no cut."
)


def speaking_prompt(model: dict[str, Any], look: str = "") -> str:
    """说话照片交给模型的提示词:描述符说不收(`prompt: none`,百炼 s2v 这类)就空着;收的,交这一句 —— 前面接上
    `look`:人物资产的长相描述(「让它说话」),或这一句的表演(漫剧对白镜头的表情、动作,见 image_speak 的 prompt)。"""
    if ((model.get("capabilities") or {}).get("prompt") or "none") == "none":
        return ""
    return f"{look.strip()} {_SPEAKING_PROMPT}".strip()


#: 视频比配音长出这么多以上才剪(秒):编码对齐差的零点几帧不算。
_FIT_TOLERANCE = 0.25


def _fit_to_audio(db: Session, video_id: str, audio_id: str) -> str:
    """说话照片的长度就是配音的长度:模型出得比配音长(ComfyUI 工作流的帧数是写死的,H3 数字人一段 10 秒、配音 4.7 秒,
    后半截人闭着嘴),剪到配音那么长;不比它长就原样交回。剪出来的那份交下去,原片是中间产物。"""
    video, audio = db.get(Asset, video_id), db.get(Asset, audio_id)
    length = lambda asset: (asset.media_info or {}).get("duration") if asset is not None else None  # noqa: E731
    have, want = length(video), length(audio)
    if not isinstance(have, (int, float)) or not isinstance(want, (int, float)) or have <= want + _FIT_TOLERANCE:
        return video_id
    try:
        child_id = run_steps.ordered(db, ["fit_to_audio", video_id, audio_id],
                                     lambda: start_trim(db, asset=video, start=0.0, end=float(want), created_by=current_actor(db)).id)
    except TrimError as exc:
        raise WorkflowDomainError.from_error(exc) from exc
    final = wait_for_job(child_id, release=db)
    return str((final.result or {}).get("asset_id") or video_id)


def _require_voice_consent(db: Session, engine: str, voice: str) -> None:
    """克隆音色要有授权声明才能用于数字人(ADR 0028 §5)。引擎自带的嗓子(Edge、各家云端)不是谁的克隆,不问。
    在花钱之前问 —— 配完音才拒,那段配音就白付了。"""

    if (engine or CLONE_ENGINE) != CLONE_ENGINE or not voice:
        return
    row = db.get(Voice, voice)
    if row is not None and not voice_usable_for_digital_human(row):
        raise WorkflowDomainError("wfErr_voiceConsentMissing", params={"name": row.name})


def _speak(db: Session, scope: RunScope, text: str, engine: str, voice: str) -> str:
    """稿子配成一段音频(和「配音」节点同一个执行器)。"""

    if not text:
        raise WorkflowDomainError("wfErr_talkingNeedsText")
    if not voice:
        raise WorkflowDomainError("wfErr_talkingNeedsVoice")
    _require_voice_consent(db, engine, voice)
    return subjobs.synthesize_speech(db, scope, {"text": text, "engine": engine, "voice": voice})["asset_id"]


def _resolution(model: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    """节点上挑的分辨率 → 这次生成的参数。只收这个模型描述符里列的档(`resolutions`);空着用模型的默认档。
    此前节点不给这一项、一律 `parameters={}`:百炼说话照片永远是 480P,想要 720P 只能去 AI 工作台。"""
    chosen = _text(config.get("resolution"))
    if not chosen:
        return {}
    offered = [str(one) for one in ((model.get("capabilities") or {}).get("resolutions") or [])]
    if chosen not in offered:
        raise WorkflowDomainError("wfErr_talkingResolution", params={
            "value": chosen, "model": str(model.get("label") or model.get("model") or ""),
            "options": " / ".join(offered) or "—",
        })
    return {"resolution": chosen}


def _generate(db: Session, scope: RunScope, model: dict[str, Any], sources: list[dict[str, str]],
              parameters: dict[str, Any] | None = None, *, project_id: str | None = None,
              order: Any = None, prompt: str = "") -> list[str]:
    """一次视频生成,交回出的视频。`prompt`:收提示词的说话照片模型那一句(见 speaking_prompt),其余空着。

    **等生成的时候 `db` 会被交还**(wait_for_job 的 release:commit + close):调用方在这之前取到的 ORM 对象,
    之后都是脱离会话的,要用就按 id 重新取。`project_id`:产出挂在哪个项目下(译配对口型挂在译配项目里)。
    `order`:这张单是什么(见 run_steps),素材每次现切、id 不稳定的调用方自己给;其余按模型、素材和参数认。"""

    what = order or [model["provider"], model["model"], sources, parameters, prompt]
    #: 从失败处继续:这一张上回交出去了就接着等,不再付一次钱。
    held = run_steps.held_generation(db, what)
    if held is not None:
        final = wait_for_job(held[1], release=db)
        return [str(one) for one in ((final.result or {}).get("asset_ids") or []) if one]
    try:
        generation, child = generation_operations.create_generation_job(
            db,
            workspace_id=scope.workspace_id,
            session_id=None,
            project_id=project_id,
            created_by=current_actor(db),
            provider=model["provider"],
            provider_profile_id=model["provider_profile_id"],
            model=model["model"],
            kind="video",
            prompt=prompt,
            negative_prompt="",
            parameters=dict(parameters or {}),
            source_assets=sources,
            #: 授权在这一层查过了:人物资产的声明(check_entity_speak)或面板上的确认(_require_consent)。
            digital_human_consent=True,
            origin=of_run_scope(scope.id),
        )
    except GenerationDomainError as exc:
        raise WorkflowDomainError.from_error(exc) from exc
    run_steps.hold(db, what, child.id)
    db.commit()
    generation_id, child_id = generation.id, child.id
    generation_runner.start_generation_thread(generation_id)
    final = wait_for_job(child_id, release=db)
    return [str(one) for one in ((final.result or {}).get("asset_ids") or []) if one]


def _require_consent(config: dict[str, Any]) -> None:
    if _text(config.get("consent")) != CONSENT_GIVEN:
        raise WorkflowDomainError("wfErr_talkingNeedsConsent")


def _portrait(db: Session, entity: Any) -> str:
    """人物说话用哪张脸:正面 > 全身 > 挑图先后的第一张(变体没有自己的图时用母体的)。"""

    _name, _descriptor, images = generation_profile(db, entity)
    if not images:
        raise WorkflowDomainError("wfErr_entityNeedsImage", params={"name": entity.name})
    roles = {ref.asset_id: ref.role for ref, _asset in effective_references(db, entity)}
    for wanted in ("front", "full_body"):
        hit = next((one for one in images if roles.get(one) == wanted), None)
        if hit:
            return hit
    return images[0]


def _speaking_entity(db: Session, workspace_id: str, entity_id: str) -> tuple[Any, str, str]:
    """要说话的人物资产,和它的(引擎, 音色):是人物、真人有授权声明、有音色、克隆音色有授权声明。不花钱、不写东西。"""

    if not entity_id:
        raise WorkflowDomainError("wfErr_entityNeedsTarget")
    try:
        entity = get_entity(db, workspace_id, entity_id)
    except EntityDomainError as exc:
        raise WorkflowDomainError.from_error(exc) from exc
    if entity.kind != "character":
        raise WorkflowDomainError("wfErr_entitySpeakCharacterOnly", params={"name": entity.name})
    attributes = dict(effective_attributes(db, entity))
    if not usable_for_digital_human(attributes):
        raise WorkflowDomainError("wfErr_entitySpeakNoConsent", params={"name": entity.name})
    chosen = VoiceRef.stored(attributes.get("voice"))
    if chosen is None:
        raise WorkflowDomainError("wfErr_entitySpeakNoVoice", params={"name": entity.name})
    #: 节点里的念稿还是「引擎 + 一格音色」两格(ADR 0087 第 3 步改收 VoiceRef),这里交出那两格。
    _require_voice_consent(db, chosen.engine, chosen.spoken)
    return entity, chosen.engine, chosen.spoken


def check_entity_speak(db: Session, workspace_id: str, config: dict[str, Any], actor_id: str | None) -> dict[str, Any]:
    """人物说话之前的全部检查,**不花钱、不写东西**:是人物、真人有授权声明、有音色、有图、有会说话照片的模型、有稿子。
    节点跑的时候先过它;资产详情页点「让它说话」时也先过它(domain/workflows/entity_drawing),说不通的当场说。"""
    entity, engine, voice = _speaking_entity(db, workspace_id, _text(config.get("entity_id")))
    if not _text(config.get("text")):
        raise WorkflowDomainError("wfErr_talkingNeedsText")
    model = _choose_model(talking_models(db, SPEECH_TO_VIDEO, actor_id), _text(config.get("model")), SPEECH_TO_VIDEO)
    _name, look, _images = generation_profile(db, entity)
    return {"face": _portrait(db, entity), "engine": engine, "voice": voice, "model": model,
            "prompt": speaking_prompt(model, look),
            "parameters": _resolution(model, config)}


def _require_face_rights(db: Session, workspace_id: str, asset_id: str, role: str) -> None:
    """这张脸(人像、原片)是某个真人人物资产的参考图时,要有本人或已获同意的声明 —— 和生成漏斗同一个判据
    (check_digital_human_rights)。在配音**之前**问:漏斗要到提交生成时才查,那时配音的钱已经花了。"""

    try:
        check_digital_human_rights(db, workspace_id, [{"asset_id": asset_id, "role": role}])
    except GenerationDomainError as exc:
        raise WorkflowDomainError.from_error(exc) from exc


# ---- 运行前检查(见 executors.register_preflight):做不了的事在任何节点花钱之前说,判据和执行时是同一套。----


def preflight_model(db: Session, config: dict[str, Any], place: PreflightNode, mode: str, actor: str | None) -> None:
    """点了名的模型他用得上,或者没点名时挑得到一个。模型是引用时运行时再判。"""
    if not place.deferred("model"):
        _choose_model(talking_models(db, mode, actor), _text(config.get("model")), mode)


def preflight_consent(config: dict[str, Any], place: PreflightNode) -> None:
    """面板上那一格「已取得授权」勾了。是引用时运行时再判 —— 而没填和引用在字面量配置里看起来一样,所以问 place。"""
    if not place.deferred("consent"):
        _require_consent(config)


def _preflight_spoken_voice(db: Session, config: dict[str, Any], place: PreflightNode) -> None:
    """要当场配音时(没接现成的音频):字面量的克隆音色要有授权声明。"""
    if place.deferred("audio_asset_id") or _text(config.get("audio_asset_id")):
        return
    if place.deferred("engine") or place.deferred("voice"):
        return
    _require_voice_consent(db, _text(config.get("engine")), _text(config.get("voice")))


def _preflight_face(db: Session, config: dict[str, Any], place: PreflightNode, role: str) -> None:
    face = _text(config.get("asset_id"))
    if face and not place.deferred("asset_id"):
        _require_face_rights(db, place.workspace_id, face, role)


@register_preflight("image_speak")
def image_speak_preflight(db: Session, config: dict[str, Any], actor: str | None, place: PreflightNode) -> None:
    preflight_consent(config, place)
    _preflight_face(db, config, place, FIRST_FRAME)
    _preflight_spoken_voice(db, config, place)
    preflight_model(db, config, place, SPEECH_TO_VIDEO, actor)


@register_preflight("video_lipsync")
def video_lipsync_preflight(db: Session, config: dict[str, Any], actor: str | None, place: PreflightNode) -> None:
    preflight_consent(config, place)
    _preflight_face(db, config, place, SOURCE_VIDEO)
    _preflight_spoken_voice(db, config, place)
    preflight_model(db, config, place, VIDEO_LIPSYNC, actor)


@register_preflight("entity_speak")
def entity_speak_preflight(db: Session, config: dict[str, Any], actor: str | None, place: PreflightNode) -> None:
    """人物是字面量时:是人物、真人有声明、有音色、克隆音色有声明(稿子常是引用,留给执行时)。"""
    if not place.deferred("entity_id"):
        _speaking_entity(db, place.workspace_id, _text(config.get("entity_id")))
    preflight_model(db, config, place, SPEECH_TO_VIDEO, actor)


@register_preflight("talking_segments")
def talking_segments_preflight(db: Session, config: dict[str, Any], actor: str | None, place: PreflightNode) -> None:
    """这些段都要交给数字人:字面量的克隆音色要有授权声明,会说话照片的模型挑得到;用配音库的音色时克隆引擎得跑得起来
    (和 synthesize_speech 同一个判据,见 subjobs.clone_engine_must_run)。"""

    clone_engine_must_run(config)
    if not place.deferred("engine") and not place.deferred("voice"):
        _require_voice_consent(db, _text(config.get("engine")), _text(config.get("voice")))
    preflight_model(db, config, place, SPEECH_TO_VIDEO, actor)


def _spoken_cues(db: Session, text: str, video_id: str) -> list[dict[str, Any]]:
    """这段说话视频的字幕:整句一条,从视频开头到结尾(说话照片的长度就是配音的长度)。

    时间是**这段视频里**的:铺上时间线时由「生成字幕」按片段映射(它的 clip_id),片段截短了、挪了位置都跟着走。
    此前出镜的人说的话没有字幕 —— 带货口播的出镜版只给中间各拍铺了屏幕短句,开场钩子、收尾号召那两句是主播对着镜头
    说的,反而一个字都没上屏(付费实测)。"""

    asset = db.get(Asset, video_id) if video_id else None
    duration = (asset.media_info or {}).get("duration") if asset is not None else None
    if not text.strip() or not isinstance(duration, (int, float)) or isinstance(duration, bool) or duration <= 0:
        return []
    return [{"start": 0.0, "end": round(float(duration), 3), "text": text.strip()}]


@register("entity_speak")
def entity_speak(db: Session, scope: RunScope, config: dict[str, Any]) -> dict[str, Any]:
    """人物资产说一段话:它自己的音色配音 → 它的正面图 + 这段配音做说话照片。"""
    plan = check_entity_speak(db, scope.workspace_id, config, current_actor(db))
    text = _text(config.get("text"))
    audio = _speak(db, scope, text, plan["engine"], plan["voice"])
    videos = _generate(db, scope, plan["model"], [{"asset_id": plan["face"], "role": face_role(plan["model"])},
                                                   {"asset_id": audio, "role": DRIVING_AUDIO}], plan["parameters"],
                       prompt=plan["prompt"])
    videos = [_fit_to_audio(db, one, audio) for one in videos]
    video = videos[0] if videos else ""
    return {"asset_id": video, "asset_ids": videos, "audio_asset_id": audio, "cues": _spoken_cues(db, text, video)}


@register("image_speak")
def image_speak(db: Session, scope: RunScope, config: dict[str, Any]) -> dict[str, Any]:
    """一张人像说一段话:音频接上游的(比如长稿分段配好的一段),没接就用稿子和挑的嗓子当场配 → 这张图 + 这段音频做说话照片。"""

    _require_consent(config)
    face = _text(config.get("asset_id"))
    if not face:
        raise WorkflowDomainError("wfErr_talkingNeedsFace")
    #: 收进本工作区:别处的 id 不能借这一步被拿去生成。
    face = executors_inputs._asset_in(db, scope, face).id
    #: 脸是没声明的真人人物资产:在配音之前拒(漏斗要到提交生成时才查,那时配音的钱已经花了)。
    _require_face_rights(db, scope.workspace_id, face, FIRST_FRAME)
    model = _pick_model(db, _text(config.get("model")), SPEECH_TO_VIDEO)
    parameters = _resolution(model, config)
    given = _text(config.get("audio_asset_id"))
    if given:
        given = executors_inputs._asset_in(db, scope, given).id
    audio = given or _speak(db, scope, _text(config.get("text")), _text(config.get("engine")), _text(config.get("voice")))
    #: 表演提示(可选):这一句怎么说 —— 表情、动作、情绪(漫剧的对白镜头交分镜里写的表演)。只给收提示词的模型。
    videos = _generate(db, scope, model, [{"asset_id": face, "role": face_role(model)},
                                          {"asset_id": audio, "role": DRIVING_AUDIO}], parameters,
                       prompt=speaking_prompt(model, _text(config.get("prompt"))))
    videos = [_fit_to_audio(db, one, audio) for one in videos]
    #: 用的是上游现成的音频时不交回它(和对口型同一条)。
    return {"asset_id": videos[0] if videos else "", "asset_ids": videos, "audio_asset_id": "" if given else audio}


@register("video_lipsync")
def video_lipsync(db: Session, scope: RunScope, config: dict[str, Any]) -> dict[str, Any]:
    """一段片子对上新的话:音频接上游的,没接就用稿子当场配 → 改口型。"""

    _require_consent(config)
    video = _text(config.get("asset_id"))
    if not video:
        raise WorkflowDomainError("wfErr_talkingNeedsVideo")
    video = executors_inputs._asset_in(db, scope, video).id
    #: 同上:原片里的人是没声明的真人人物资产,在配音之前拒。
    _require_face_rights(db, scope.workspace_id, video, SOURCE_VIDEO)
    model = _pick_model(db, _text(config.get("model")), VIDEO_LIPSYNC)
    given = _text(config.get("audio_asset_id"))
    if given:
        given = executors_inputs._asset_in(db, scope, given).id
    audio = given or _speak(db, scope, _text(config.get("text")), _text(config.get("engine")), _text(config.get("voice")))
    videos = _generate(db, scope, model, [{"asset_id": video, "role": SOURCE_VIDEO}, {"asset_id": audio, "role": DRIVING_AUDIO}])
    #: 用的是上游现成的音频时不交回它 —— 画板上不多出一格重复的音频。
    return {"asset_id": videos[0] if videos else "", "asset_ids": videos, "audio_asset_id": "" if given else audio}


#: 一句话在哪儿断:句末标点(中英文)和换行。标点留在句子里,字幕照原样显示。
_SENTENCE_END = re.compile(r"(?<=[。！？!?；;…])|(?<=\.)\s+|\n+")
#: 一句太长(念出来超过一段的上限)时再按逗号、顿号断一次。
_CLAUSE_END = re.compile(r"(?<=[，,、：:])")
#: 估一句念多久:中文每秒约 4 个字。只用来决定要不要预先按逗号断开 —— 分组看的是配出来的实际时长。
_CHARS_PER_SECOND = 4.0


def split_script(text: str, max_seconds: float) -> list[str]:
    """把稿子切成一句一句(长稿分段的第一步,ADR 0028 阶段 3)。估着念出来超过一段上限的长句,再按逗号断开。"""
    sentences: list[str] = []
    for piece in _SENTENCE_END.split(text or ""):
        piece = (piece or "").strip()
        if not piece:
            continue
        if len(piece) / _CHARS_PER_SECOND <= max_seconds:
            sentences.append(piece)
            continue
        clause = ""
        for part in _CLAUSE_END.split(piece):
            if clause and len(clause + part) / _CHARS_PER_SECOND > max_seconds:
                sentences.append(clause.strip())
                clause = ""
            clause += part
        if clause.strip():
            sentences.append(clause.strip())
    return sentences


def _duration(asset: Any) -> float:
    """这段音频多长(秒):素材库登记时量过;没量到就现量一次。"""

    seconds = (asset.media_info or {}).get("duration")
    if seconds is None and asset.file_key:
        seconds = probe_media(resolve_key(asset.file_key)).get("duration")
    return float(seconds or 0.0)


def _concat_audio(db: Session, scope: RunScope, assets: list[Any], name: str) -> str:
    """几段配音首尾相接成一段(一组句子交给说话照片的那一段),登记进素材库。"""
    import tempfile


    sources = [resolve_key(str(asset.file_key)) for asset in assets]
    with tempfile.TemporaryDirectory(prefix="mosael-talking-") as folder:
        target = Path(folder) / "segment.wav"
        inputs = [part for path in sources for part in ("-i", str(path))]
        chain = "".join(f"[{index}:a]" for index in range(len(sources))) + f"concat=n={len(sources)}:v=0:a=1[out]"
        result = run_logged([settings.ffmpeg, "-y", "-v", "error", *inputs, "-filter_complex", chain, "-map", "[out]",
                             "-ac", "1", "-ar", "24000", str(target)],
                            capture_output=True, text=True, timeout=300, what="口播分段拼接")
        if result.returncode != 0 or not target.exists():
            raise WorkflowDomainError("wfErr_talkingConcatFailed")
        #: 合成的配音拼起来还是合成的:含 AI 跟着出处走(见 assets/lineage)。
        joined = register_file_asset(db, workspace_id=scope.workspace_id, project_id=None, source_path=target,
                                     name=name, source="tts", derived_from=derived(CONCAT, *(one.id for one in assets)))
    #: 用到的克隆嗓子登记时从出处继承(全部,不止同一把的情形),授权检查照它查(ADR 0093)。
    return joined.id


def _pad_audio(db: Session, scope: RunScope, asset: Any, seconds: float, name: str) -> str:
    """一段配音末尾补静音到 `seconds`,登记成新的一段(原来那段不动)。克隆嗓子登记时从出处继承(ADR 0093)。"""
    import tempfile


    with tempfile.TemporaryDirectory(prefix="mosael-talking-") as folder:
        target = Path(folder) / "segment.wav"
        result = run_logged([settings.ffmpeg, "-y", "-v", "error", "-i", str(resolve_key(str(asset.file_key))),
                             "-af", f"apad=whole_dur={seconds:g}", "-ac", "1", "-ar", "24000", str(target)],
                            capture_output=True, text=True, timeout=300, what="口播分段补静音")
        if result.returncode != 0 or not target.exists():
            raise WorkflowDomainError("wfErr_talkingConcatFailed")
        padded = register_file_asset(db, workspace_id=scope.workspace_id, project_id=None, source_path=target,
                                     name=name, source="tts", derived_from=derived(PAD, asset.id))
    return padded.id


def _mark_parts(db: Session, asset_ids: list[str]) -> None:
    """拼进一段(或补过静音)之后,前面那几份就只是零件了:标成逐句配音的一句(中间产物),素材库不列 ——
    交给说话照片、铺上时间线的是那一段。"""

    for asset_id in asset_ids:
        asset = db.get(Asset, asset_id)
        if asset is not None:
            asset.intermediate = DUB_LINE


@register("talking_segments")
def talking_segments(db: Session, scope: RunScope, config: dict[str, Any]) -> dict[str, Any]:
    """长稿分段配音(ADR 0028 阶段 3「稿子 → 数字人口播」):一段稿子 → 一组组**说话照片接得住**的音频 + 字幕时间。

    说话照片的驱动音频有上限(wan2.2-s2v 20 秒,描述符的 `source_duration_seconds.driving_audio`),长稿要切。
    **按句切、按实测时长分组**:逐句配音(配音本来就逐句合成),把相邻的句子凑成一组、每组配出来的总长不超过上限,
    一组的几句拼成一段音频交给一次说话照片。句子不从中间断开,接缝落在句子之间。字幕直接用稿子加这些实测时长,
    不再转写一遍。上限来自所选模型的描述符,不写死;`max_seconds` 只能往小里调。
    """

    text = _text(config.get("text"))
    if not text:
        raise WorkflowDomainError("wfErr_talkingNeedsText")
    engine, voice = _text(config.get("engine")), _text(config.get("voice"))
    if not voice:
        raise WorkflowDomainError("wfErr_talkingNeedsVoice")
    #: 这些段都是要交给数字人的:克隆音色要有授权声明,在配第一句之前就问。
    _require_voice_consent(db, engine, voice)
    model = _pick_model(db, _text(config.get("model")), SPEECH_TO_VIDEO)
    limits = ((model.get("capabilities") or {}).get("source_duration_seconds") or {}).get(DRIVING_AUDIO) or [1, 20]
    floor, ceiling = float(limits[0]), float(limits[1])
    try:
        wanted = float(config.get("max_seconds") or 0)
    except (TypeError, ValueError):
        wanted = 0.0
    if 0 < wanted < ceiling:
        ceiling = wanted

    voiced: list[tuple[str, Any, float]] = []
    for sentence in split_script(text, ceiling):
        #: 每一句都是一次付费配音:这一轮在停就不再提交下一句。
        stop_if_stopping(db)
        asset = executors_inputs._asset_in(db, scope, subjobs.synthesize_speech(db, scope, {"text": sentence, "engine": engine, "voice": voice})["asset_id"])
        seconds = _duration(asset)
        if seconds > ceiling:
            raise WorkflowDomainError("wfErr_talkingSentenceTooLong",
                                      params={"sentence": sentence[:40], "seconds": f"{seconds:.1f}", "limit": f"{ceiling:g}"})
        voiced.append((sentence, asset, seconds))
    if not voiced:
        raise WorkflowDomainError("wfErr_talkingNeedsText")

    groups: list[list[tuple[str, Any, float]]] = [[]]
    for one in voiced:
        if groups[-1] and sum(item[2] for item in groups[-1]) + one[2] > ceiling:
            groups.append([])
        groups[-1].append(one)

    segments: list[dict[str, Any]] = []
    cues: list[dict[str, Any]] = []
    cursor = 0.0
    for index, group in enumerate(groups, start=1):
        name = f"{scope.name} · 口播第 {index} 段"
        #: 这一段是从哪几份做出来的:一句一段的就是那一句;拼起来、补过静音的,拼进去的那几句和补之前的那段是零件。
        made = [str(item[1].id) for item in group]
        audio = made[0] if len(group) == 1 else _concat_audio(db, scope, [item[1] for item in group], name)
        made.append(audio)
        start = cursor
        for sentence, _asset, seconds in group:
            cues.append({"start": round(cursor, 3), "end": round(cursor + seconds, 3), "text": sentence})
            cursor += seconds
        spoken = cursor - start
        if spoken < floor:
            #: 不够模型的下限(可灵数字人 2 秒起):末尾补静音补到下限。此前分组只看上限,一句「好的。」单独成段,
            #: 到提交时才被拒。并进邻居是做不到的 —— 分组是贪心的,一组收尾正是因为下一句放不进去。说话照片在
            #: 静音处闭着嘴,比被拒强;时间线上这一段按补过的长度排,后面几段接着往后。
            audio = _pad_audio(db, scope, executors_inputs._asset_in(db, scope, audio), floor, name)
            cursor = start + floor
        _mark_parts(db, [one for one in made if one != audio])
        #: 每段带上 end(字幕、时间线节点按 start/end 读段落)和挑定的模型:下游逐段「让它说话」留空模型时
        #: 各挑各的,可能挑到上限不同的另一个 —— 分段是按这个模型的上限切的,就该用这个模型说。
        segments.append({"index": index, "audio_asset_id": audio, "start": round(start, 3), "end": round(cursor, 3),
                         "duration": round(cursor - start, 3), "text": "".join(item[0] for item in group),
                         "model": model["id"]})
    return {"segments": segments, "cues": cues, "count": len(segments), "duration": round(cursor, 3),
            "model": model["id"]}
