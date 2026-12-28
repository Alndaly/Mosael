from __future__ import annotations

import logging
import re

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.providers import (
    DRIVING_AUDIO,
    FIRST_FRAME,
    REFERENCE_AUDIO,
    REFERENCE_IMAGE,
    SOURCE_ROLES,
    SOURCE_VIDEO,
    allowed_source_url_parameters,
    direct_media_url,
    get_generation_adapter,
    roles_supplied_via_url,
)
from app.domain.generation_catalog import known_capabilities_for, outputs_per_run, prompt_mode
from app.domain.generation_catalog.descriptors.shared import SOURCE_GROUP_DROPS, SOURCE_GROUPS, SOURCE_ROLE_LABELS
from app.domain.generation.aspect import parameters_for_aspect
from app.domain.generation.frame_fit import fit_frames
from app.domain.generation.missing import explain_missing
from app.domain.generation.resolution import GenerationResolutionError, resolve_generation_model, resolve_row
from app.core.i18n import LocalizedError, fragment, tr
from mosael_formats.i18n import pick_text
from app.db.models import (
    Asset,
    GenerationJob,
    GenerationSession,
    ProviderProfile,
    now,
    Entity,
    EntityReference,
    ProviderModel,
    Voice,
)
from app.domain.generation.origins import STUDIO, Origin
from app.domain.generation.sessions import SESSION_FAMILIES, ensure_writable, has_records, new_session, same_family, session_at
from app.domain.jobs import create_job
from app.core.unit_of_work import unit_of_work
from app.domain.assets.deletion import delete_asset
from app.domain.consent import voice_usable_for_digital_human as voice_usable
from app.domain.entities.catalog import usable_for_digital_human as entity_usable
from app.domain.entities.library import EntityDomainError
from app.domain.entities.mentions import NO_POSE, EntityFocus, PoseUse, attach_entities
from app.domain.generation.public_links import NoUploader, public_url_for
from app.domain.providers import models as provider_models
from app.domain.scenes.operations import SceneDomainError, scene_reference as render_scene_reference

logger = logging.getLogger(__name__)

#: 工作台跑画布上那张图时,图放在任务载荷的这一格(见 `_create_generation_job` 的 `workbench_graph`)。任务出口不带它
#: (api/schemas/jobs.JobOut 摘掉同名的一格):几百 KB,执行器要,界面不要。
WORKBENCH_GRAPH = "workbench_graph"


class GenerationDomainError(LocalizedError, ValueError):
    """生成提交被拒。带文案 key(`genErr_*`,见 core/i18n),按请求方的语言翻。"""


def requested_negative_prompt(negative_prompt: str, parameters: dict[str, Any]) -> str:
    """兼容统一参数入口，同时保持领域请求只有一个负向提示字段。

    UI 有独立输入框，智能体/工作流则会按能力描述符把它放进 parameters。装配时提升一次，
    Adapter 永远只读 ``GenerationRequest.negative_prompt``，避免每家实现两套优先级。
    """
    explicit = str(negative_prompt or "").strip()
    return explicit or str(parameters.get("negative_prompt") or "").strip()


def prompt_for_provider(request: dict[str, Any]) -> str:
    """交给供应商的那段提示词:用户写的(`prompt`),后面一段一段接上漏斗替他补的说明(`prompt_notes`)。

    提交前的文字校验和执行时交给适配器的是同一段 —— 都经这里拼。没有补充就是他写的原样。
    """
    prompt = str(request.get("prompt") or "")
    notes = [str(note) for note in request.get("prompt_notes") or [] if str(note).strip()]
    if not notes:
        return prompt
    return "\n\n".join(part for part in (prompt.strip(), *notes) if part)


def source_legend(db: Session, workspace_id: str, source_assets: list[dict[str, str]]) -> str:
    """「谁是第几份」:`首帧 1 = 开场.png` / `参考图 1 = 创作者.png; 参考图 2 = 街景.jpg`,一种素材一行。

    **模型收到的是一串没有名字的素材。** 用户在画板上写「把 创作者.png 里的人放到 街景.jpg」—— 那两个名字对他
    有意义,对模型只是两个词:它拿到的是 `image: [url, url]`。所以把对应关系明写出来:

    - **按种类各数各的。** 适配器按角色过滤成一串(seedream 的 `image` 就是参考图那几份),「第几份」只在同一种
      里有意义 —— 跨种类连着数会把首帧算成参考图的第一张。
    - **重名要分得开**:同名的两份在说明里靠序号分开。
    - **认不出名字的不写**:「参考图 2 = 」比不写更糟。

    种类的叫法按这次请求的语言(`genRole_*`),和提交校验的报错同一份。
    """
    by_role: dict[str, list[str]] = {}
    for entry in source_assets:
        asset = db.get(Asset, str(entry.get("asset_id") or ""))
        if asset is None or asset.workspace_id != workspace_id:
            continue
        name = (asset.name or asset.original_filename or "").strip()
        if name:
            by_role.setdefault(str(entry.get("role") or FIRST_FRAME), []).append(name)
    return "\n".join(
        "; ".join(f"{_label(role)} {index} = {name}" for index, name in enumerate(names, start=1))
        for role, names in by_role.items()
    )


@dataclass(frozen=True)
class ReferenceDocument:
    """交给模型当素材的一篇文档:标题和正文(笔记钉住的那一版,或文档素材解析出的全文)。"""

    title: str
    markdown: str


def documents_note(documents: Sequence[ReferenceDocument]) -> str:
    """「参考文档」那一段:抬头一行,接着每篇的标题一行、正文,篇与篇之间空一行。

    **整篇给,不截断**:文档是用户连进来的素材,悄悄删掉后半篇,生成出来缺了哪一块他无从知道。
    **标题不带链接**:笔记的引用地址(`#/notes?…`)只在应用里打得开,模型拿着它什么也做不了。
    抬头按这次请求的语言(`genPromptReferenceDocuments`)。
    """
    return "\n\n".join([tr("genPromptReferenceDocuments"), *(f"{one.title}\n{one.markdown}" for one in documents)])


def is_digital_human_request(source_assets: Sequence[dict[str, Any]], parameters: dict[str, Any]) -> bool:
    """这一次是不是数字人生成:带一段驱动音频(说话照片、对口型;ADR 0028 §1)。按素材角色认,不按模型名认;
    驱动音频也可能是用户直接给的链接(`driving_audio_url`)。"""
    if any(str((one or {}).get("role") or "") == DRIVING_AUDIO for one in source_assets):
        return True
    return bool(str(parameters.get(f"{DRIVING_AUDIO}_url") or "").strip())


#: 数字人里「脸」来自这几种素材:说话照片的人像(首帧)、改口型的原片。
_FACE_ROLES = (FIRST_FRAME, SOURCE_VIDEO)


def check_digital_human_rights(db: Session, workspace_id: str, source_assets: Sequence[dict[str, Any]]) -> None:
    """数字人的两道声明(ADR 0028 §4、§5),**在漏斗里查**:AI 工作台、画板生成格、智能体、工作流、定时任务都过这里。

    此前只有数字人工作流节点查(`executors/talking`),别的入口勾一个「已取得授权」就放行 —— 一段用未声明的克隆音色
    配的音、一张真人人物资产的参考图,换个入口就能拿去做数字人。

    - **驱动音频**里有克隆音色(素材的 `voices`:配音登记时记下,截取、拼接等派生素材从出处继承,ADR 0093):
      每一把嗓子都要声明过是谁的;
    - **脸**(人像、原片)是某个人物资产的参考图:真人要有「本人」或「已获同意」的声明,变体连同它的母体一起看。

    查不到出处的素材(自己上传的音频、不在资产库里的图)不拦:那一格「已取得授权」的确认就是为它们设的。
    """

    for entry in source_assets:
        role = str((entry or {}).get("role") or "")
        asset = db.get(Asset, str((entry or {}).get("asset_id") or ""))
        if asset is None or asset.workspace_id != workspace_id:
            continue
        if role == DRIVING_AUDIO:
            for voice_id in asset.voices or []:
                voice = db.get(Voice, str(voice_id))
                if voice is not None and not voice_usable(voice):
                    raise GenerationDomainError("genErr_voiceConsentMissing", name=voice.name)
        elif role in _FACE_ROLES:
            owners = db.scalars(
                select(Entity).join(EntityReference, EntityReference.entity_id == Entity.id)
                .where(EntityReference.asset_id == asset.id, Entity.kind == "character")
            ).all()
            for entity in owners:
                chain = [entity, *([db.get(Entity, entity.parent_id)] if entity.parent_id else [])]
                if any(one is not None and not entity_usable(dict(one.attributes or {})) for one in chain):
                    raise GenerationDomainError("genErr_entityConsentMissing", name=entity.name)


def create_generation_job(db: Session, **request: Any) -> tuple[GenerationJob, Any]:
    """建一次生成(参数见 `_create_generation_job`)。

    「3D 参考」是在漏斗里现渲的(见下),渲出来就登记成素材;渲完之后这次生成被拒(模型不收、素材不合规……),
    新渲的那几份没人用,留在素材库里只是一堆看不懂来历的白模 —— 在这里删掉。复用的(之前渲过、还在用)不动。
    """
    rendered_ids: list[str] = []
    try:
        return _create_generation_job(db, rendered_ids=rendered_ids, **request)
    except Exception:
        if rendered_ids:
            _discard_rendered(db, request.get("workspace_id") or "", rendered_ids)
        raise


def _discard_rendered(db: Session, workspace_id: str, asset_ids: list[str]) -> None:



    db.rollback()
    # 每张各自一个事务:清理不成的那张不该拖着别的一起留下。
    for asset_id in asset_ids:
        try:
            with unit_of_work() as cleanup:
                asset = cleanup.get(Asset, asset_id)
                if asset is not None and asset.workspace_id == workspace_id:
                    delete_asset(cleanup, asset)
        except Exception:  # noqa: BLE001 — 清理不成不该盖住真正的拒绝原因
            logger.warning("没能删掉渲出来的 3D 参考素材 %s", asset_id, exc_info=True)


def _create_generation_job(
    db: Session,
    *,
    #: 这次现渲出来的 3D 参考素材 id 往这里记(调用方失败时删掉,见 `create_generation_job`)。
    rendered_ids: list[str],
    workspace_id: str,
    session_id: str | None,
    project_id: str | None,
    created_by: str | None,
    provider: str,
    model: str,
    kind: str,
    prompt: str,
    negative_prompt: str,
    parameters: dict[str, Any],
    source_assets: list[dict[str, str]],
    provider_profile_id: str | None = None,
    entity_ids: list[str] | None = None,
    entity_focus: EntityFocus | None = None,
    pose: PoseUse = NO_POSE,
    scene_reference: dict[str, str] | None = None,
    name_sources: bool = False,
    documents: Sequence[ReferenceDocument] = (),
    digital_human_consent: bool = False,
    workbench_graph: dict[str, Any] | None = None,
    carried_notes: Sequence[str] = (),
    lock_family: bool = False,
    frame_aspect: str = "",
    origin: Origin,
) -> tuple[GenerationJob, Any]:
    """建一次生成。`entity_ids` 是这次 `@` 到的资产(ADR 0027):展开成提示词描述和参考图,
    挂了哪几张、哪几张没挂上记进请求的 `entities`(见 domain/entities/mentions)。`entity_focus` 是
    `{资产 id: {用途: 名字}}`:这次用它的哪套服装 / 表情 / 氛围(ADR 0058 §4),点名的那一套先挂、写进描述。

    `scene_reference`(`scene_id` / `shot_id` / `use`)是这次的「3D 参考」(ADR 0029):在这里**现渲**成素材挂上,
    提示词里并进白模说明;镜头里看得见的人偶演的人物并进 `entity_ids`,和 `@` 同一条路。用了哪个修订、渲出了哪几份
    记进请求的 `scene_reference`。

    `pose`:`@` 到的姿势资产这一次怎么发(机位、是否当普通参考图,见 entities.mentions.PoseUse)。**每个入口都要交它** ——
    AI 工作台、画板、工作流的「AI 生成素材」节点、智能体;用了 3D 参考而没指定机位时,用那一镜标的机位。

    `name_sources`:在提示词后面告诉模型每份素材叫什么、是那一种里的第几份(见 `source_legend`)。

    `documents`:连进来当素材的文档,整篇接在提示词后面(见 `documents_note`)。不收提示词的模型不给。

    `digital_human_consent`:带驱动音频的生成(说话照片、对口型,即数字人)必须由调用方声明「已取得画面中人物的
    授权」(ADR 0028 §5),否则当场拒 —— AI 工作台、智能体、画板、工作流、定时任务都从这里过,一处都漏不掉。
    工作流里人物说话 / 图片说话 / 对口型的节点在自己那一层已经查过(资产声明或面板上的确认),传 True 进来。

    `lock_family`:点了名的会话锁「族」(ADR 0055 §2)—— 创作页的规矩,只有创作页的入口传 True。别处(画板、工作流、智能体、
    按出处归的会话,ADR 0052)往自己那条会话里放什么种类都行:一块画板的会话本来就有图有歌。

    `frame_aspect`:这次要几比几(「9:16」,ADR 0094)。按所选模型的描述符翻成它认的那一格(见 aspect.parameters_for_aspect),
    写明了尺寸 / 画幅的以写明的为准;视频的首帧、尾帧也按它摆正。工作流节点上记的是这一格而不是某个模型的尺寸 —— 换模型不丢。

    `origin`:这一次是在哪一处发起的(ADR 0052,见 generation.origins)。**必传**:每个入口说自己是哪儿 —— 漏斗不猜。没点名会话时
    按它找那一处的会话(别处一处一条,创作页每次新开);点了名的会话照旧,出处是那条会话开的时候定的。

    `workbench_graph`:ComfyUI 工作台跑**画布上现在这张**(ADR 0038 §6):前端 `graphToPrompt` 出来的 API 图、界面格式、前端的
    `clientId`(工作流库那一侧规整过,见 server_workflows.run_canvas)。图就是用户要跑的样子 —— 不补声明的默认值、不按模型的
    提示词 / 参数 / 素材规矩判(那些说的是存着的那张),调用方也不给提示词、参数和素材。它放在**任务的载荷**里交给执行器
    (几百 KB,不进生成参数、不进生成记录的请求,任务出口也不带它),生成记录上只记一句 `workbench: true`。

    **请求里的 `prompt` 只是用户写的那段。** 连进来的文档、白模说明、资产描述、素材对照是漏斗替他补给模型的,各成一段记在
    `prompt_notes` 里,交给供应商时由 `prompt_for_provider` 接在后面 —— 生成记录上画的是他说的话,不是
    我们替他补的那几段。"""
    #: 点了名的会话**先**过写闸:共享给他的会话只能看。放在渲 3D 参考、把本地素材传上公网这些
    #: 花时间(可能花钱)的事之前 —— 一个注定被拒的请求不该先把那些做完。
    named = (
        _named_session(db, workspace_id=workspace_id, session_id=session_id, actor=created_by,
                       family_of=kind if lock_family else None)
        if session_id else None
    )
    #: 数字人的授权同样在花钱(上传、渲参考)之前问。
    talking = is_digital_human_request(source_assets, parameters)
    if talking and not digital_human_consent:
        raise GenerationDomainError("genErr_digitalHumanNeedsConsent")
    if talking:
        check_digital_human_rights(db, workspace_id, source_assets)
    provider = provider.strip()
    model = model.strip()
    if not provider or not model:
        provider, model, provider_profile_id = _default_model(db, kind, created_by)
    try:
        resolved = resolve_generation_model(
            db,
            user_id=created_by,
            provider=provider,
            model=model,
            kind=kind,
            provider_profile_id=provider_profile_id,
        )
    except GenerationResolutionError as exc:
        # 点名的那一对解析不出来(记着的模型后来用不了了):说清楚是哪个、为什么 —— 不说一句笼统的「未启用或不存在」
        if exc.key == "genErr_modelNotEnabled" and provider_profile_id:
            missing = explain_missing(db, user_id=created_by, provider_profile_id=provider_profile_id, model=model, kind=kind)
            raise GenerationDomainError("genErr_modelUnavailable", model=missing.label, reason=missing.reason) from exc
        raise GenerationDomainError(exc.key, **exc.params) from exc
    provider_profile = resolved.row.profile
    provider = resolved.provider
    if get_generation_adapter(provider, kind) is None:
        raise GenerationDomainError("genErr_adapterUnavailable", provider=provider, kind=kind)

    capabilities = resolved.capabilities if resolved.capabilities_known else None
    if workbench_graph is not None and (prompt.strip() or parameters or source_assets or entity_ids or scene_reference
                                        or documents):
        raise GenerationDomainError("genErr_workbenchGraphAlone")
    #: 从这里往下(校验、请求记录、交给适配器、按参数估价)看的都是**真要发出去的**那一份参数。
    #: 要几比几先翻成这个模型认的那一格,再补声明的默认值 —— 反过来的话,模型自带的默认尺寸先占了位,就成了「写明了的」。
    aspect_receipt: dict[str, Any] | None = None
    if workbench_graph is None and frame_aspect.strip():
        applied = parameters_for_aspect(capabilities, frame_aspect, parameters)
        parameters = {**parameters, **applied}
        aspect_receipt = {"wanted": frame_aspect.strip(), "applied": applied}
    if workbench_graph is None:
        parameters = with_declared_defaults(parameters, capabilities, kind)
    #: 素材对照只说**调用方给的**那几份:后面 3D 参考渲出来的、`@` 资产挂上的,各自在自己那段说明里交代。
    legend = source_legend(db, workspace_id, source_assets) if name_sources and prompt.strip() else ""
    #: 文档排在补充的最前面,紧跟用户写的那句 —— 画板此前在前端把它直接拼在正文后面,模型收到的顺序不变。
    #: 「再来一次」带着第一次漏斗替他补的那几段(文档、白模说明、资产描述、素材对照,见 use_cases.again):照第一次交给供应商的
    #: 那一份原样再交一次,不按今天的资产描述、场景重新拼。
    notes: list[str] = [str(note) for note in carried_notes if str(note).strip()] + (
        [documents_note(documents)] if documents and (capabilities is None or prompt_mode(capabilities) != "none") else []
    )
    scene_receipt: dict[str, Any] | None = None
    if scene_reference:

        declared = allowed_parameter_keys(capabilities, kind) if capabilities and capabilities.get("parameter_keys") else None
        try:
            rendered = render_scene_reference(
                db, workspace_id, scene_id=str(scene_reference.get("scene_id") or ""),
                shot_id=str(scene_reference.get("shot_id") or ""), use=str(scene_reference.get("use") or "composition"),
                kind=kind, accepts=lambda role: declared is None or role in declared,
            )
        except SceneDomainError as exc:
            raise GenerationDomainError(exc.key, **exc.params) from exc
        rendered_ids.extend(rendered.rendered_asset_ids)
        source_assets = [*source_assets, *rendered.source_assets]
        if rendered.prompt and (capabilities is None or prompt_mode(capabilities) != "none"):
            notes.append(rendered.prompt)
        entity_ids = [*(entity_ids or []), *(one for one in rendered.entity_ids if one not in (entity_ids or []))]
        scene_receipt = rendered.receipt

    #: 明说的机位优先;否则用这一镜(3D 参考)标的机位。两者都没有就不挂姿势参考 —— 不猜。
    if not pose.shot_angle and (scene_receipt or {}).get("shot_angle"):
        pose = pose.model_copy(update={"shot_angle": scene_receipt["shot_angle"]})
    # `@资产` 在校验之前展开:拼进来的提示词描述和挂上的参考图,和手写、手挂的走同一套校验。

    try:
        expansion = attach_entities(
            db,
            workspace_id,
            list(entity_ids or []),
            source_assets=source_assets,
            parameters=parameters,
            kind=kind,
            capabilities=resolved.capabilities if resolved.capabilities_known else None,
            pose=pose,
            focus=entity_focus,
        )
    except EntityDomainError as exc:
        raise GenerationDomainError(exc.key, **exc.params) from exc
    source_assets = expansion.source_assets
    #: 首帧、尾帧按视频的画幅摆正(ADR 0094):方图当竖屏视频的首帧,模型会把它压扁。裁出来的那份和 3D 参考渲出来的
    #: 一样,这次生成被拒时删掉。工作台跑画布那条路不碰 —— 图就是用户要跑的样子。
    fitted = None
    if kind == "video" and workbench_graph is None:
        fitted = fit_frames(db, workspace_id=workspace_id, project_id=project_id,
                            source_assets=source_assets, parameters=parameters, wanted=frame_aspect)
        source_assets = fitted.source_assets
        rendered_ids.extend(fitted.made_ids)
    notes.extend(note for note in (expansion.note, tr("genPromptSourceLegend", legend=legend) if legend else "") if note)
    request_text = {"prompt": prompt, **({"prompt_notes": notes} if notes else {})}

    if workbench_graph is None:
        validate_against_capabilities(
            provider,
            model,
            kind,
            parameters,
            source_assets,
            capabilities=resolved.capabilities if resolved.capabilities_known else None,
        )
        #: 规矩按**模型收到的**那段判:只 `@` 了资产、自己一个字没写,描述也算提示词(此前两者本来就拼在一起判)。
        validate_text_inputs(
            provider, model, kind, prompt_for_provider(request_text), parameters,
            capabilities=resolved.capabilities if resolved.capabilities_known else None,
        )
    uploaded = _validate_source_assets(
        db, workspace_id, source_assets,
        capabilities=resolved.capabilities if resolved.capabilities_known else None,
        owner_user_id=created_by,
    )
    if uploaded:
        # 换到的直链回填进 `<role>_url` —— 从这里往下,它和"用户自己粘了一条链接"走同一条路。
        # 那条路适配器早就认得(见 contracts.generation.source_url_values),所以下游一行都不用改。
        parameters = {**parameters, **{f"{role}_url": url for role, url in uploaded.items()}}
        source_assets = [entry for entry in source_assets
                         if str(entry.get("role") or "") not in uploaded]
    negative_prompt = requested_negative_prompt(negative_prompt, parameters)

    session = _resolve_session(
        db,
        workspace_id=workspace_id,
        named=named,
        prompt=prompt,
        created_by=created_by,
        engine=(provider_profile.id if provider_profile else None, model, kind),
        origin=origin,
    )
    request = {
        "project_id": project_id,
        **request_text,
        "negative_prompt": negative_prompt,
        "parameters": parameters,
        "source_assets": source_assets,
    }
    if expansion.receipt:
        request["entities"] = expansion.receipt
    if pose.record():
        #: 姿势怎么发的(机位、是否当参考图发);都是缺省就不占字段。
        request["pose"] = pose.record()
    if scene_receipt:
        request["scene_reference"] = scene_receipt
    if aspect_receipt is not None:
        #: 要的画幅翻成了哪一格(翻不了是空的 —— 这个模型没有说画幅的地方)。
        request["frame_aspect"] = aspect_receipt
    if fitted is not None and fitted.receipt:
        #: 哪几张按画幅裁过、裁成多大:模型收到的不是原图,生成记录要说得清。
        request["fitted_frames"] = fitted.receipt
    if talking:
        #: 谁、在这一次声明了授权:生成记录上留底(提交的人就是 created_by)。
        request["digital_human_consent"] = True
    if workbench_graph is not None:
        request["workbench"] = True
    frame_fields = resolved.capabilities.get("frame_fields") if resolved.capabilities_known else None
    if frame_fields:
        #: 首尾帧放在请求体的哪(见 contracts.generation.FRAME_FIELDS_*):照提交时描述符说的记下，接着取也用这一份。
        request["frame_fields"] = frame_fields
    job = create_job(
        db,
        workspace_id=workspace_id,
        kind="ai_generation",
        created_by=created_by,
        payload={
            #: **只放用户自己写的那一句**(提示词原文);没写就是空串。
            #: 此前没写提示词时落的是 `prompt_for_provider(request_text)` —— 那是**喂给模型的那整段**
            #: (连进来的文档正文、3D 参考说明、素材描述全接在后面),不是「用户要什么」;再没有补充时
            #: 还退化成模型名。那两样都不该占着 `subject`。
            #: 空的时候由出口自己说清:回执卡 / 「本对话的后台任务」 / 任务中心按**当前语言** +
            #: 任务种类 + 素材份数拼一句;给模型读的那句(`receipts`)同理。落库的字符串不带语言。
            #: **存完整原文,不在这里切**(此前是 [:80],界面再 Truncate 也回不到全文)。要收窄的是
            #: 「存哪种内容」,不是长度;真要长度上限的出口(系统通知 / 模型上下文)才截,且带省略号。
            "subject": prompt if prompt.strip() else "",
            #: 任务中心「前往」打开的是这条创作会话(job_catalog 的 record_field,ADR 0055 §9)。
            "session_id": session.id,
            "provider_profile_id": provider_profile.id if provider_profile else None,
            "provider": provider,
            "model": model,
            "kind": kind,
            "request": request,
            **({WORKBENCH_GRAPH: workbench_graph} if workbench_graph is not None else {}),
        },
        message="jobMsg_generationQueued",
    )
    generation = GenerationJob(
        workspace_id=workspace_id,
        session_id=session.id,
        job_id=job.id,
        provider_profile_id=provider_profile.id if provider_profile else None,
        provider=provider,
        model=model,
        kind=kind,
        request=request,
    )
    session.updated_at = now()
    db.add(generation)
    #: 不提交:提交归入口(core/unit_of_work)。此前这里自己提交,于是确认卡的执行体在这之后炸了也撤不回这次
    #: 生成 —— 它已经落库、紧接着就派发了。派发由调用方在**提交之后**做(after_commit → start_generation_thread)。
    db.flush()
    db.refresh(generation)
    db.refresh(job)
    return generation, job


def planned_outputs(db: Session, *, user_id: str | None, provider: str, model: str, kind: str,
                    provider_profile_id: str | None, parameters: dict[str, Any]) -> int:
    """用这些参数跑这个模型一次会交回几份(见 catalog.outputs_per_run)。模型解析不出来(刚建好生成的那一个不会)
    当一份 —— 少摆的占位照旧由回执往右排。"""
    try:
        resolved = resolve_generation_model(
            db, user_id=user_id, provider=provider, model=model, kind=kind, provider_profile_id=provider_profile_id,
        )
    except GenerationResolutionError:
        return 1
    return outputs_per_run(resolved.capabilities if resolved.capabilities_known else None, parameters)


def check_text_inputs(
    db: Session,
    *,
    user_id: str | None,
    kind: str,
    provider: str,
    model: str,
    prompt: str,
    parameters: dict[str, Any],
    provider_profile_id: str | None = None,
) -> None:
    """按**选中的那个模型**判一遍文字规矩(validate_text_inputs),不建任务。

    给「提交之前还有一道关」的入口用 —— 智能体的确认卡:开卡时就该知道这张卡批了也跑不起来
    (放大模型却写了一句提示词、文生图却什么都没写),而不是等人点了批准才报。和
    create_generation_job 同一个判据、同一种解析;模型本身解析不出来(没设默认、连接没了)不在这里说,
    那由执行时的漏斗说清楚 —— 这里只管文字。
    """
    provider = provider.strip()
    model = model.strip()
    try:
        if not provider or not model:
            provider, model, provider_profile_id = _default_model(db, kind, user_id)
        resolved = resolve_generation_model(
            db, user_id=user_id, provider=provider, model=model, kind=kind, provider_profile_id=provider_profile_id,
        )
    except (GenerationDomainError, GenerationResolutionError):
        return
    validate_text_inputs(
        resolved.provider, model, kind, prompt, parameters,
        capabilities=resolved.capabilities if resolved.capabilities_known else None,
    )


def check_parameters(
    db: Session,
    *,
    user_id: str | None,
    kind: str,
    provider: str,
    model: str,
    parameters: dict[str, Any],
    provider_profile_id: str | None = None,
    source_assets: list[dict[str, str]] | None = None,
) -> None:
    """按选中模型校验参数。传入素材时同时校验角色，未声明支持的蒙版不能静默忽略。"""
    provider = provider.strip()
    model = model.strip()
    try:
        if not provider or not model:
            provider, model, provider_profile_id = _default_model(db, kind, user_id)
        resolved = resolve_generation_model(
            db, user_id=user_id, provider=provider, model=model, kind=kind, provider_profile_id=provider_profile_id,
        )
    except (GenerationDomainError, GenerationResolutionError) as exc:
        if source_assets:
            raise GenerationDomainError.relay(exc) from exc
        return
    capabilities = resolved.capabilities if resolved.capabilities_known else None
    #: 和漏斗判同一份:补上声明的默认值之后的参数(见 with_declared_defaults)。
    values = with_declared_defaults(parameters, capabilities, kind)
    if source_assets:
        if not capabilities or not capabilities.get("parameter_keys"):
            raise GenerationDomainError(
                "genErr_roleUnsupported", provider=provider, model=model, role=_join(sorted({asset["role"] for asset in source_assets})),
                supported=tr("genErr_none"),
            )
        validate_against_capabilities(resolved.provider, model, kind, values, source_assets, capabilities=capabilities)
    else:
        validate_parameters(resolved.provider, model, kind, values, capabilities=capabilities)


def _default_model(db: Session, kind: str, user_id: str | None) -> tuple[str, str, str | None]:
    """没点名模型时用**这个人**在这种能力上的默认 —— 画板、定时任务、智能体都可能不点名。

    此前这段在三个入口里各抄一份,工作流节点则干脆不认;放在漏斗里,四个入口就是同一个答案。
    没有默认就直说,不替他挑一个(见 provider_models.resolve_default 的说明)。
    """

    default = provider_models.resolve_default(db, kind, user_id)
    if default is None or default.profile is None:
        raise GenerationDomainError("genErr_noDefaultModel")
    return default.profile.vendor, default.model_id, default.provider_profile_id


def _validate_source_assets(
    db: Session,
    workspace_id: str,
    source_assets: list[dict[str, str]],
    capabilities: dict[str, Any] | None = None,
    *,
    owner_user_id: str | None,
) -> dict[str, str]:
    """在创建任务前确认引用仍有效,**并且它能按这家要的形式交付**。

    以前到 worker 真正下载/读取素材时才发现引用已删除或来自别的工作区。此时界面已经进入
    loading，用户只得到一句没有素材名称的异步失败。同步拦截既不制造一个注定失败的任务，
    也能明确告诉他该重新连接哪一个槽位。runner 仍会复查，以覆盖提交后被删除的竞态。

    **交付形式**:一份素材有两种发法 —— 内联字节(base64 data URL)或者一条链接。哪一种
    可用是供应商按角色定的:方舟的参考图两种都收,参考视频**只收链接**(官方文档明写不收
    Base64)。素材是从一条公网直链导入的就有链接可用,照常放行;是本地文件就只有内联那一种,
    这家用不了 —— 而那个 400 是**花钱之后**才来的(一段最大 200MB 的视频得先整个传上去),
    回话还是一长串英文,中间夹着一个 Request id。
    """
    url_only = set((capabilities or {}).get("url_only_roles") or [])
    #: 按素材**自身的时长**给的上下限(ADR 0028):数字人那几家收的驱动音频、源视频各有长短。拦在提交这一刻 ——
    #: 不拦的话建出一个注定失败的任务,几秒后回一句英文「audio duration exceeds」。
    duration_ranges = (capabilities or {}).get("source_duration_seconds") or {}
    #: 传上去之后拿到的直链,按角色收着 —— 调用方把它回填进 `<role>_url`,于是适配器那一侧
    #: 走的就是"用户粘了一条链接"那条现成的路,不必认识"这份素材其实是本地的"。
    uploaded: dict[str, str] = {}
    for entry in source_assets:
        asset_id = str(entry.get("asset_id") or "").strip()
        role = str(entry.get("role") or FIRST_FRAME)
        asset = db.get(Asset, asset_id)
        label = _label(role)
        if asset is None or asset.workspace_id != workspace_id:
            if asset_id:
                raise GenerationDomainError("genErr_sourceGone", label=label, id=asset_id[:12])
            raise GenerationDomainError("genErr_sourceGoneNoId", label=label)

        _check_source_duration(asset, role, duration_ranges.get(role))

        if role in url_only and not direct_media_url((asset.media_info or {}).get("source_url")):
            # **多走一步,而不是把问题退回给用户。** 这一项只收链接,而素材是本地的 ——
            # 那就找一个声明了 `public_url` 能力的插件(对象存储三家)传上去,拿一条限时直链。
            #
            # 传不了的三种情形(没装 / 没配好 / 传失败)各说各的下一步,见 public_links。
            # 在这里做而不是在 runner 里,是因为**这一步要在提交之前完成**:一条传不上去的
            # 素材应当当场说清楚,而不是排进队列、几秒后变成一条任务失败。

            try:
                # 传到**发起人自己的**存储里 —— 桶和密钥是他的(见 public_links 的「用哪一家」)。
                url, via = public_url_for(
                    db, owner_user_id=owner_user_id, workspace_id=workspace_id,
                    asset_id=asset.id, asset_name=asset.name,
                )
            except NoUploader as exc:
                raise GenerationDomainError(exc.key, **exc.params) from exc
            uploaded[role] = url
            logger.info("%s:「%s」经「%s」换到公网直链", label, asset.name, via)
    return uploaded


def _check_source_duration(asset: Asset, role: str, bounds: Any) -> None:
    """素材自身的时长得落在 `bounds`(`[最短, 最长]` 秒)里。时长读 `media_info.duration`(顶层没有这个字段);
    读不出来的放行 —— 不猜,交给供应商判。"""
    if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
        return
    try:
        seconds = float((asset.media_info or {}).get("duration") or 0)
    except (TypeError, ValueError):
        return
    if seconds <= 0:
        return
    low, high = float(bounds[0]), float(bounds[1])
    if seconds < low or seconds > high:
        raise GenerationDomainError(
            "genErr_sourceDurationRange", label=_label(role), name=asset.name, seconds=f"{seconds:.1f}".rstrip("0").rstrip("."),
            min=f"{low:g}", max=f"{high:g}",
        )


def _resolve_provider_profile(
    db: Session,
    provider_profile_id: str | None,
    *,
    owner_user_id: str | None,
) -> ProviderProfile | None:
    if not provider_profile_id:
        return None
    profile = db.get(ProviderProfile, provider_profile_id)
    # 删掉的连接不能拿来生成:碑还在(历史认得出处,见 providers.connections.delete_connection),
    # 而它的模型行、钥匙已经跟着清了 —— 这里放行的话,报出来的是「模型不对」而不是「连接没了」。
    if (profile is None or profile.deleted_at is not None or not profile.enabled
            or (owner_user_id is not None and profile.owner_user_id != owner_user_id)):
        raise GenerationDomainError("genErr_connectionUnavailable")
    return profile


def _named_session(
    db: Session, *, workspace_id: str, session_id: str, actor: str | None, family_of: str | None = None
) -> GenerationSession:
    """调用方点了名的那条会话:得在这个工作区里,而且得是**他自己的** —— 共享给他的会话只能看
    (见 generation/sessions)。`family_of`:创作页的入口要求这一次的种类和会话同一族(`ensure_same_family`);
    别的入口不传。语音、播客的入口(generation.voiced)也过这里。"""
    session = db.get(GenerationSession, session_id)
    if session is None or session.workspace_id != workspace_id:
        raise GenerationDomainError("Generation session not found in this workspace")
    ensure_writable(db, session, actor)
    if family_of is not None:
        ensure_same_family(db, session, family_of)
    return session


def ensure_same_family(db: Session, session: GenerationSession, kind: str) -> None:
    """会话锁「族」(ADR 0055 §2):创作页里有了记录的会话,换种类只能在同一族里换 —— 在创作页往里生成、改它记着的种类都过这里。
    没有记录的(刚开、还空着)随便换:那时它还不是任何东西的会话。这是创作页的规矩,不是会话本身的:按出处归的会话(一块画板一条,
    ADR 0052)有图有歌,画板往里放什么不受它管。"""
    if same_family(session.kind, kind) or not has_records(db, session):
        return
    raise GenerationDomainError(
        "genErr_sessionFamilyLocked",
        session=fragment(f"genFamily_{SESSION_FAMILIES[session.kind or '']}"),
        kind=fragment(f"genFamily_{SESSION_FAMILIES[kind]}"),
    )


def _resolve_session(
    db: Session,
    *,
    workspace_id: str,
    named: GenerationSession | None,
    prompt: str,
    created_by: str | None,
    engine: tuple[str | None, str, str],
    origin: Origin,
) -> GenerationSession:
    """这一次生成收在哪条会话线程里:点了名的(已经过了 `_named_session`)就是那条;没点名的,**别处**(画板、工作流、资产、
    定时任务、智能体、工作台)接着用这个人在那一处的那条(ADR 0052 §2:一处一条,不是一次一条),没有才开;创作页没点名就现开。

    记下这次的连接、模型和种类(`engine`):创作页按种类筛会话(ADR 0055),会话记着的是**最后一次**的种类 —— 先出图、
    后生视频的会话归到「视频」;记下模型,打开这条会话时选择器停在它用过的那个上。

    **现开的那条必须有主。** 生成会话和对话一样是某人的私人线程,列表按
    `owner_user_id == 我 或 被共享` 过滤 —— 不设主人的话它是 NULL,谁都匹配不上,
    于是这条记录**连创建它的人自己都看不见**:图进了素材库,而带着提示词、参数和花费的
    那条记录成了孤儿,既回不到历史里,也不进成本核算。
    """
    provider_profile_id, model, kind = engine
    if named is None and origin.kind != STUDIO:
        named = session_at(db, workspace_id=workspace_id, owner_user_id=created_by, origin=origin)
        if named is not None:
            named.provider_profile_id, named.model = provider_profile_id, model
    if named is not None:
        if named.title == "新生成":
            named.title = _title_from_prompt(prompt)
        named.kind = kind
        return named
    return new_session(
        db,
        workspace_id=workspace_id,
        owner_user_id=created_by,
        #: 别处开的不起标题:界面写那一处现在叫什么(见 sessions.new_session)
        title=_title_from_prompt(prompt) if origin.kind == STUDIO else "",
        provider_profile_id=provider_profile_id,
        model=model,
        kind=kind,
        origin=origin,
    )


def _title_from_prompt(prompt: str) -> str:
    title = " ".join(prompt.strip().split())
    return title[:40] or "新生成"


#: 没写角色时按生成类型兜底:图生视频的那张图是首帧,图生图的那张图是参考,生成音乐时挂的
#: 那段音频是参考(「照这首的风格来」)。这是**每种介质里最常见的那个意思**,不是随便挑的默认值。
DEFAULT_ROLE_BY_KIND = {"video": FIRST_FRAME, "image": REFERENCE_IMAGE, "audio": REFERENCE_AUDIO}


def keep_source_group(sources: list[dict[str, str]], group: str) -> list[dict[str, str]]:
    """只留这一组(以及两组之外的角色,例如待编辑的视频);`all` 原样返回。分组见 catalog.SOURCE_GROUPS。"""
    if group not in SOURCE_GROUPS:
        raise GenerationDomainError("genErr_sourceGroup", groups=" / ".join(SOURCE_GROUPS))
    dropped = set(SOURCE_GROUP_DROPS.get(group, ()))
    return [source for source in sources if source["role"] not in dropped]


#: 模板串的样子。只有它里面的冒号可以不是角色分隔符 —— 别处的冒号一律当成在写角色。
_TEMPLATE = re.compile(r"\{\{.*\}\}")


def parse_source_assets(value: Any, *, kind: str) -> list[dict[str, str]]:
    """把各种形态的「输入素材」归一成 [{asset_id, role}]。

    接受三种写法,因为它们来自三个地方:
      · `[{"asset_id": …, "role": …}]` —— 接口和界面发的;
      · `["id", "id:last_frame"]` 或换行/逗号分隔的字符串 —— 工作流的模板字段。模板是把
        上游节点输出({{gen-1.asset_id}})接进来的唯一方式,只认结构化列表的话这个字段在
        编辑器里就没法用;
      · 裸 id —— 不写角色,按 kind 兜底。
    """
    default_role = DEFAULT_ROLE_BY_KIND.get(kind, FIRST_FRAME)
    items: list[Any]
    if isinstance(value, str):
        items = [part.strip() for part in value.replace(",", "\n").replace("，", "\n").split("\n")]
    elif isinstance(value, (list, tuple)):
        #: **某一项本身就是一组** —— 工作流里写 `{{角色三视图.results}}` 这种整串引用时,插值保留
        #: 列表原样(见 workflows.interpolate)。摊平成同一层,和一条一条写出来是一回事。
        items = []
        for item in value:
            items.extend(item if isinstance(item, (list, tuple)) else [item])
    else:
        return []
    out: list[dict[str, str]] = []
    for item in items:
        if isinstance(item, dict):
            asset_id = str(item.get("asset_id") or "").strip()
            role = str(item.get("role") or default_role).strip()
        else:
            text = str(item).strip()
            if not text:
                continue
            # 从**右边**切,因为模板串自己也可能带冒号(`{{node.a:b}}`)。从左边切的话那种
            # 写法会被腰斩成 `{{node.a` + 角色 `b}}`,报一句「未知的素材角色」,而用户看着
            # 自己那行写得好好的。前端序列化用的就是右起规则,两边得是同一条。
            head, sep, tail = text.rpartition(":")
            if not sep:
                asset_id, role = text, default_role
            elif _TEMPLATE.search(text) and tail.strip() not in SOURCE_ROLES:
                # 模板串里那个冒号是它自己的一部分 —— 整条都是值。**只对模板串放行**:
                # 不是模板的话,写了冒号就是在写角色,拼错了要当场说,不能默默走默认
                # (那样任务照样成功,只是那张图当成了别的用途,界面上什么都没说)。
                asset_id, role = text, default_role
            else:
                asset_id, role = head.strip(), (tail.strip() or default_role)
        if not asset_id:
            continue
        if role not in SOURCE_ROLES:
            raise GenerationDomainError("genErr_unknownRole", role=role)
        out.append({"asset_id": asset_id, "role": role})
    return out


def with_declared_defaults(parameters: dict[str, Any], capabilities: dict[str, Any] | None, kind: str) -> dict[str, Any]:
    """调用方没给的参数，模型声明了默认值(`default_<参数>`,内置目录、用户写的参数组、插件报的都一样)的，照默认值
    写进请求。空串、None 算没给(模板里没接上的 `{{input.resolution}}` 插值出来就是空串)。

    **默认值是请求的一部分，不是界面的一部分。** 此前只有 AI 工作台的表单把它预填上;工作流、画板、智能体、定时任务
    从同一个漏斗进来时什么都不补,适配器也只在「给了才发」—— Evolink 的 gpt-image-2 于是落在服务商的 medium
    (目录声明的是最便宜的 low),Seedance 落在服务商默认的有声，而记账按请求里的参数估价。补在漏斗里，每条路、
    每个模型都一样。目录认不出的模型(capabilities 为 None)不猜。
    """
    if not capabilities:
        return dict(parameters)
    allowed = allowed_parameter_keys(capabilities, kind)
    filled = dict(parameters)
    for key, default in capabilities.items():
        name = key.removeprefix("default_")
        if name == key or name not in allowed or default in (None, ""):
            continue
        if filled.get(name) in (None, ""):
            filled[name] = default
    return filled


def allowed_parameter_keys(capabilities: dict[str, Any], kind: str | None = None) -> set[str]:
    """这个模型**认哪些参数键**。

    抽出来是因为有两个人要问同一个问题:校验器(拦下不认的)和棘轮
    (tests/test_adapters_read_only_declared_parameters,检查适配器读的键够不够得着)。
    各算一遍的话两边会分头演进 —— 而那正是这条规则要防的事:棘轮以为某个键不被允许、
    校验器其实放行,于是它报一个不存在的问题;反过来则是漏报。
    """
    declared = set(capabilities.get("parameter_keys") or ())
    roles = declared & set(SOURCE_ROLES)
    # kind 只影响无类型别名 image_url。棘轮只关心 Adapter 是否读到“某个允许键”，没有 kind
    # 时取两个领域含义的并集；真正的提交校验总会传 kind，因此不会多放行。
    url_keys = (
        allowed_source_url_parameters(roles, kind)
        if kind is not None
        else allowed_source_url_parameters(roles, "image") | allowed_source_url_parameters(roles, "video")
    )
    # seed / negative_prompt 不是跨引擎通用能力。只有描述符显式声明、Adapter 确实会发送时
    # 才能放行；否则任务可能成功，但用户要求被静默丢弃。
    allowed = declared | url_keys
    # “输出可能带声音”与“API 有 generate_audio 开关”不是一回事。万相能携带驱动音频，
    # 但没有这个布尔参数；把 supports_audio 当开关会让 UI 发一个 Adapter 完全不读的键。
    if capabilities.get("supports_generate_audio"):
        allowed.add("generate_audio")
    return allowed


_UNSET_CAPABILITIES = object()


def _integer_parameter(provider: str, model: str, name: str, value: Any) -> int:
    """Canonical integer parameters fail at submission instead of crashing in an Adapter.

    Workflow fields may legitimately arrive as numeric strings, but booleans and fractional
    numbers must not be truncated by ``int()`` (``5.9`` silently becoming five seconds).
    """
    if isinstance(value, bool):
        raise GenerationDomainError("genErr_notInteger", provider=provider, model=model, name=name)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value.is_integer():
            return int(value)
        raise GenerationDomainError("genErr_notInteger", provider=provider, model=model, name=name)
    text = str(value).strip()
    if not re.fullmatch(r"-?\d+", text):
        raise GenerationDomainError("genErr_notInteger", provider=provider, model=model, name=name)
    return int(text)


def validate_against_capabilities(
    provider: str,
    model: str,
    kind: str,
    parameters: dict[str, Any],
    source_assets: list[dict[str, str]],
    *,
    capabilities: dict[str, Any] | None | object = _UNSET_CAPABILITIES,
) -> None:
    """按描述符拦下这个模型不认的参数和素材角色。

    **拦在这里而不是各个入口**:界面、智能体、工作流、定时任务四条路都汇到这个函数,
    在别处拦就得拦四遍,而漏掉的那一遍不会报错 —— 它会把参数原样发给供应商,拿回一个
    「invalid parameter」,或者更糟:那家默默忽略了它,于是用户要的 10 秒变成了默认的 5 秒,
    而界面上一切正常。

    描述符查不到的模型(用户自己加的、中转上的别名)放行:我们不知道它认什么,
    猜着拦只会挡住本来能用的东西。
    """
    if capabilities is _UNSET_CAPABILITIES:
        capabilities = known_capabilities_for(provider, model, kind)
    if capabilities is None or not capabilities.get("parameter_keys"):
        return
    validate_parameters(provider, model, kind, parameters, capabilities=capabilities)
    keys = capabilities["parameter_keys"]
    allowed = allowed_parameter_keys(capabilities, kind)
    counts: Counter[str] = Counter()
    for entry in source_assets:
        role = entry.get("role") or ""
        if role not in allowed:
            supported = [one for one in keys if one in SOURCE_ROLES]
            raise GenerationDomainError(
                "genErr_roleUnsupported", provider=provider, model=model, role=role,
                supported=_join(supported) if supported else tr("genErr_none"),
            )
        counts[role] += 1
    # 外链与素材库同权:`<role>_url` 供的角色也计入 —— 只数 source_assets 的话,
    # 粘链接(不选素材)的用户会被 requires_source 误拦在「必须给一份首帧」上。
    counts.update(roles_supplied_via_url(parameters, kind))
    _check_source_counts(provider, model, capabilities, counts, source_assets)
    _check_conditional_duration(provider, model, capabilities, counts, parameters)


def capabilities_of_choice(
    db: Session, *, provider: str, model: str, kind: str, provider_profile_id: str | None
) -> dict[str, Any] | None:
    """工作流节点那三格(连接身份 + provider + model)指向的模型,描述符长什么样;**认不出来回 None**。

    和界面拿到的那一份同一处解析:有连接身份时走逐模型解析(用户在自己那行模型上声明的能力档案
    从这里生效 —— 见 generation/resolution);没有(老的图、模板里手写的 provider/model)退回内置目录。
    **认不出来就是 None,不给兜底那份** —— 兜底那份是给界面渲染用的,拿它当"这个模型不收"的证据
    会把本来能用的东西挡在外面(见 catalog.capabilities_for)。
    """

    if provider_profile_id:
        row = db.scalar(
            select(ProviderModel).where(
                ProviderModel.provider_profile_id == provider_profile_id,
                ProviderModel.model_id == model,
            )
        )
        if row is not None and row.profile is not None:
            try:
                resolved = resolve_row(db, row, kind)
            except GenerationResolutionError:
                return None
            return resolved.capabilities if resolved.capabilities_known else None
    return known_capabilities_for(provider, model, kind)


def keep_sources_that_fit(
    sources: list[dict[str, str]], capabilities: dict[str, Any] | None, kind: str
) -> list[dict[str, str]]:
    """**按先后取,收得下的才留**:同一份素材同一个角色只留第一次;每个角色超过模型上限(`source_limits`)的、
    模型根本不收的角色,丢掉。认不出这个模型时原样交回(由生成漏斗照常判)。

    给「参考图有先后」的调用方用(工作流节点的 `source_overflow = keep_first`):整片的首帧按「主角三视图 → 地点
    设定图 → 白模 → 其余」排,收两张的模型(krea2 编辑)拿前两张、收十六张的拿全部 —— 一张图一个模型地写死张数,
    换个模型就错。默认仍是超了就拒(`_check_source_counts`):不说清先后的调用方,丢哪张都是替用户做主。
    """
    if capabilities is None:
        return sources
    limits = capabilities.get("source_limits") or {}
    allowed = allowed_parameter_keys(capabilities, kind) if capabilities.get("parameter_keys") else set()
    kept: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    used: Counter[str] = Counter()
    for source in sources:
        role = source.get("role") or ""
        key = (source.get("asset_id") or "", role)
        if key in seen or (allowed and role not in allowed):
            continue
        cap = limits.get(role)
        if cap is not None and used[role] >= int(cap):
            continue
        seen.add(key)
        used[role] += 1
        kept.append(source)
    return kept


def takes_source_role(
    db: Session, *, provider: str, model: str, kind: str, provider_profile_id: str | None, role: str
) -> bool:
    """这个模型在这种生成上**收不收**这个素材角色。

    「引用即发送」拿它当能力闸(见 workflows/binding.with_referenced_assets):提示词里引用到的素材
    并进「输入素材」之前先问一句模型认不认那个角色 —— 猜错就是一次提交期报错,或者一次白花钱的生成。

    判据和生成漏斗、模型选择器**同一处**:描述符参数面里的角色(`allowed_parameter_keys`,它同时
    算上 `<角色>_url` 那些别名)。

    **认不出这个模型 = 不收。** 和 validate_against_capabilities 那边「认不出就放行」刚好相反,因为
    代价不同:那边放行是让服务商自己判;这边是**替用户往请求里加东西** —— 说不清它收,就不加。
    界面上用的是同一份描述符,所以两边说的是同一句话。
    """
    capabilities = capabilities_of_choice(
        db, provider=provider, model=model, kind=kind, provider_profile_id=provider_profile_id
    )
    if capabilities is None:
        return False
    return role in allowed_parameter_keys(capabilities, kind)


#: 手填的尺寸:`768x1024`、`768 × 1024`、`768*1024` 都认。
_SIZE_TEXT = re.compile(r"^\s*(\d+)\s*[x×*]\s*(\d+)\s*$", re.IGNORECASE)


def _check_custom_size(provider: str, model: str, rule: dict[str, Any], value: Any, sizes: list[Any]) -> None:
    """尺寸只是推荐值的模型(描述符的 `custom_size`):任意「宽x高」都收,每边不小于 `minimum`。
    取整到 `multiple_of` 的倍数是模型那一侧的事(ComfyUI 插件自己取整),这里不拒。"""
    found = _SIZE_TEXT.match(str(value))
    minimum = int(rule.get("minimum") or 1)
    if not found or min(int(found.group(1)), int(found.group(2))) < minimum:
        raise GenerationDomainError(
            "genErr_sizeFormat", provider=provider, model=model, value=str(value), minimum=minimum,
            example=str(sizes[0]) if sizes else "1024x1024",
        )


def validate_parameters(
    provider: str, model: str, kind: str, parameters: dict[str, Any], *, capabilities: dict[str, Any] | None,
) -> None:
    """validate_against_capabilities 里**只看参数**的那一半(这个模型认不认这些键、这些值),不看素材。

    给「素材要到运行时才有、参数跑之前就知道」的入口用:工作流的运行前检查拿开始参数插好的画幅、尺寸、时长
    先问一遍 —— 此前整片改成 1:1 交给 Veo,要等关键帧都付完钱、生成视频那一步才被拒。
    """
    if capabilities is None:
        return
    keys = capabilities.get("parameter_keys")
    if not keys:
        return
    allowed = allowed_parameter_keys(capabilities, kind)
    unknown = sorted(set(parameters) - allowed)
    if unknown:
        raise GenerationDomainError(
            "genErr_unknownParams", provider=provider, model=model,
            unknown=_join(unknown), allowed=_join(sorted(keys)),
        )
    # 张数有专门的控件与上限，不在插件自定义参数表里。工作流和智能体也必须遵守同一份上限。
    if kind == "image" and "num_images" in parameters:
        _check_declared_parameter(
            provider, model, "num_images",
            {"type": "integer", "minimum": 1, "maximum": capabilities.get("max_num_images")},
            parameters["num_images"],
        )
    for name in capabilities.get("boolean_parameters") or ():
        if name in parameters and not isinstance(parameters[name], bool):
            raise GenerationDomainError("genErr_notBoolean", provider=provider, model=model, name=name)
    for name, spec in (capabilities.get("parameter_schema") or {}).items():
        if name in parameters and isinstance(spec, dict):
            _check_declared_parameter(provider, model, name, spec, parameters[name])
    custom_size = capabilities.get("custom_size")
    if isinstance(custom_size, dict) and parameters.get("size"):
        _check_custom_size(provider, model, custom_size, parameters["size"], capabilities.get("sizes") or [])
    for name, choices_key in (("size", "sizes"), ("resolution", "resolutions"), ("aspect_ratio", "aspect_ratios")):
        if name == "size" and isinstance(custom_size, dict):
            continue  # 推荐的几档不是限制:上面按「宽x高」和每边下限查过了
        choices = capabilities.get(choices_key)
        value = parameters.get(name)
        if choices and value and str(value) not in [str(one) for one in choices]:
            raise GenerationDomainError(
                "genErr_choiceOnly", provider=provider, model=model, name=name, choices=_join(choices)
            )
    for name, choices in (capabilities.get("parameter_choices") or {}).items():
        value = parameters.get(name)
        if choices and value is not None and str(value) not in [str(one) for one in choices]:
            raise GenerationDomainError(
                "genErr_choiceOnly", provider=provider, model=model, name=name, choices=_join(choices)
            )
    # 时长有两种形状:**枚举**(只收这几个档)或**区间**(min..max 内的任意整数)。
    # 只校验枚举的话,区间型的模型这里全放行,越界的值要等供应商拒了才知道 —— 而那时
    # 任务已经建好、扣了一次配额,报的还是一句英文的 InvalidParameter。
    durations = capabilities.get("duration_seconds")
    special_durations = [int(one) for one in capabilities.get("duration_special_values") or ()]
    duration = parameters.get("duration_seconds")
    if duration is not None:
        numeric_duration = _integer_parameter(provider, model, "duration_seconds", duration)
        if numeric_duration in special_durations:
            pass
        elif durations:
            if numeric_duration not in [int(one) for one in durations]:
                raise GenerationDomainError(
                    "genErr_durationChoices", provider=provider, model=model, choices=_join(durations)
                )
        else:
            low = capabilities.get("min_duration_seconds")
            high = capabilities.get("max_duration_seconds")
            outside_range = low is None and high is None
            outside_range = outside_range or (low is not None and numeric_duration < int(low))
            outside_range = outside_range or (high is not None and numeric_duration > int(high))
            if outside_range:
                if special_durations:
                    raise GenerationDomainError(
                        "genErr_durationRangeOrAuto", provider=provider, model=model,
                        low=low or 1, high=high, special=_join(special_durations),
                    )
                raise GenerationDomainError(
                    "genErr_durationRange", provider=provider, model=model, low=low or 1, high=high
                )
        resolution = str(parameters.get("resolution") or "")
        duration_by_resolution = capabilities.get("duration_by_resolution") or {}
        resolution_durations = duration_by_resolution.get(resolution)
        if resolution_durations and numeric_duration not in [int(one) for one in resolution_durations]:
            raise GenerationDomainError(
                "genErr_durationForResolution", provider=provider, model=model,
                resolution=resolution, choices=_join(resolution_durations),
            )


def validate_text_inputs(
    provider: str,
    model: str,
    kind: str,
    prompt: str,
    parameters: dict[str, Any],
    *,
    capabilities: dict[str, Any] | None,
) -> None:
    """提示词和歌词这两段**文字**本身的规矩。和参数、素材一样拦在提交之前。

    **一套规矩,由描述符说,不按种类分支**(见 catalog.PROMPT_MODES)。提示词要不要写看 `prompt`:

    - `required`(没写就是它):要一段描述。**会唱歌词的模型只给歌词也行** —— 歌词本身就是「写一首
      什么样的歌」。描述符查不到的模型(用户自建的、中转上的别名)同样按它判,只是给了歌词就放行:
      我们不知道它收不收歌词,猜着拦只会挡住本来能用的东西(和 validate_against_capabilities 同一条);
    - `optional`:可以不写(给视频配声、按素材出结果的模型);
    - `none`:这个模型**不收**提示词(放大、抠图这类工作流)。带着提示词提交当场拒 —— 写了也不会生效,
      让人以为那句话起了作用比报错更糟。

    其余几条是歌词的:

    - **纯音乐就不该有歌词**:两个都给,各家要么报错、要么悄悄丢掉歌词,哪一种都不是用户要的。
      要描述的模型选了纯音乐,就只剩描述可依,所以它还要求描述;
    - 歌词有自己的上限(`max_lyrics_chars`,各家文档的数)。超了的话供应商回的是一句英文的
      invalid params,而那时请求已经发出去了;
    - 有的模型**歌词和描述只收一段**(`lyrics_excludes_prompt`,火山的人声歌曲:同时给时以歌词为准、
      描述被丢掉)。两段都给就当场说,而不是让描述悄悄不生效;
    - `requires_lyrics`:这个模型歌词必填(文档说的)。
    """
    lyrics = parameters.get("lyrics")
    if lyrics is not None and not isinstance(lyrics, str):
        raise GenerationDomainError("genErr_notText", provider=provider, model=model, name="lyrics")
    has_lyrics = bool(str(lyrics or "").strip())
    has_prompt = bool(prompt.strip())
    caps = capabilities or {}
    mode = prompt_mode(caps)
    if mode == "none" and has_prompt:
        raise GenerationDomainError("genErr_promptNotAccepted", provider=provider, model=model)
    # 纯音乐的两条先说:它们比「要一段描述」具体 —— 选了纯音乐却什么都没写,该听到的是「纯音乐要描述」。
    if parameters.get("instrumental") is True:
        if has_lyrics:
            raise GenerationDomainError("genErr_instrumentalWithLyrics", provider=provider, model=model)
        if not has_prompt and mode == "required":
            raise GenerationDomainError("genErr_instrumentalNeedsPrompt", provider=provider, model=model)
    if mode == "required" and not has_prompt:
        sings = capabilities is None or "lyrics" in allowed_parameter_keys(caps, kind)
        if not sings:
            raise GenerationDomainError("genErr_promptRequired", provider=provider, model=model)
        if not has_lyrics:
            raise GenerationDomainError(
                "genErr_promptOrLyricsRequired" if capabilities is not None else "genErr_promptRequired",
                provider=provider, model=model,
            )
    if capabilities is None:
        return
    cap = capabilities.get("max_lyrics_chars")
    if has_lyrics and cap and len(str(lyrics)) > int(cap):
        raise GenerationDomainError(
            "genErr_lyricsTooLong", provider=provider, model=model, cap=cap, count=len(str(lyrics))
        )
    if has_lyrics and has_prompt and capabilities.get("lyrics_excludes_prompt"):
        raise GenerationDomainError("genErr_lyricsExcludesPrompt", provider=provider, model=model)
    if not has_lyrics and capabilities.get("requires_lyrics"):
        raise GenerationDomainError("genErr_lyricsRequired", provider=provider, model=model)


def _check_declared_parameter(provider: str, model: str, key: str, spec: dict[str, Any], value: Any) -> None:
    """一个**模型自己声明的**参数(`parameter_schema`,见 ADR 0020)按它的声明查一遍。

    插件在目录里用 JSON Schema 说了类型、范围、可选值 —— 那就在提交这一刻按它查,而不是把一个
    越界的步数原样交给 ComfyUI,等它排完队再回一句英文的 `Value 500 bigger than max of 150`。
    报错说的是界面上那个名字(`title`),不是 `3.steps` 这种内部键。
    """
    name = pick_text(spec.get("title")) or key
    kind = spec.get("type")
    if kind == "boolean":
        if not isinstance(value, bool):
            raise GenerationDomainError("genErr_notBoolean", provider=provider, model=model, name=name)
    elif kind == "integer":
        number: float = _integer_parameter(provider, model, name, value)
    elif kind == "number":
        if isinstance(value, bool):
            raise GenerationDomainError("genErr_notNumber", provider=provider, model=model, name=name)
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise GenerationDomainError("genErr_notNumber", provider=provider, model=model, name=name) from None
        if number != number or number in (float("inf"), float("-inf")):
            raise GenerationDomainError("genErr_notNumber", provider=provider, model=model, name=name)
    elif kind == "string" and not isinstance(value, str):
        raise GenerationDomainError("genErr_notText", provider=provider, model=model, name=name)
    choices = spec.get("enum")
    if isinstance(choices, list) and choices and str(value) not in [str(one) for one in choices]:
        raise GenerationDomainError("genErr_choiceOnly", provider=provider, model=model, name=name, choices=_join(choices))
    if kind in ("integer", "number"):
        low, high = spec.get("minimum"), spec.get("maximum")
        if isinstance(low, (int, float)) and number < low:
            raise GenerationDomainError("genErr_paramBelow", provider=provider, model=model, name=name, low=low)
        if isinstance(high, (int, float)) and number > high:
            raise GenerationDomainError("genErr_paramAbove", provider=provider, model=model, name=name, high=high)


def _check_conditional_duration(
    provider: str,
    model: str,
    capabilities: dict[str, Any],
    counts: Counter[str],
    parameters: dict[str, Any],
) -> None:
    """有些上限**跟着素材变**:万相参考生视频不带参考视频能到 15 秒,带上就只剩 10 秒。

    不拦的话,用户挂了参考视频再选 12 秒 —— 提交过得去,要等任务失败才知道,而那时候
    报的是一句英文。写死 10 也不行:不带参考视频的那条路本来就能跑到 15 秒。
    """
    duration = parameters.get("duration_seconds")
    if duration is None:
        return
    for role, cap in (capabilities.get("conditional_max_duration_seconds") or {}).items():
        if counts.get(role) and int(duration) > int(cap):
            raise GenerationDomainError(
                "genErr_durationCapWithRole", provider=provider, model=model, label=_label(role),
                cap=cap, max=capabilities.get("max_duration_seconds"),
            )


#: 角色的中文名住在描述符那一层(catalog.SOURCE_ROLE_LABELS),这里只是读它 —— 报错要说人话:
#: 用户在界面上看到的是「参考图」,不是 reference_image。此前这张表在这里另存了一份,
#: 而三份表里漏掉哪一份都不会报错。
#:
#: 报错按请求方的语言说,所以名字取的是文案 `genRole_<role>`(zh 与 SOURCE_ROLE_LABELS 一致,
#: 有测试钉着)。**在抛出的那一刻按当前语言渲染**:这些校验都在提交那一次请求里同步发生,
#: 读的人就是发请求的人。认不出的角色原样返回,不猜。


def _label(role: str) -> str:
    return tr(f"genRole_{role}") if role in SOURCE_ROLE_LABELS else role


def _join(items: Any, sep_key: str = "punct_listSep") -> str:
    """把一串值按当前语言的连接号连起来(中文顿号、英文逗号;`genErr_orSep` 是「或」)。"""
    return tr(sep_key).join(str(one) for one in items)


def _check_source_counts(
    provider: str,
    model: str,
    capabilities: dict[str, Any],
    counts: Counter[str],
    source_assets: list[dict[str, str]] | None = None,
) -> None:
    """按描述符查三件事:**每种给了几份、两组有没有混着用、有没有该搭伴的落了单**。

    拦在提交之前,是因为供应商那边的回话帮不上忙:火山说的是
    `expected at most 9 reference images but got 10 instead` —— 英文、说的是数组下标,
    而用户看到的是自己挂了十张图。更要紧的是**混用那一条**:首帧配参考图必然 400,
    而界面此前完全允许这么挂,用户只会觉得「这模型怎么老是失败」。
    """
    limits = capabilities.get("source_limits") or {}
    for role, count in counts.items():
        cap = limits.get(role)
        if cap is not None and count > int(cap):
            raise GenerationDomainError(
                "genErr_tooManySources", provider=provider, model=model, cap=cap, label=_label(role), count=count
            )

    # 部分端点的素材共用总张数，蒙版也占一个名额。外链和本地素材一起算。
    total_cap = capabilities.get("max_total_sources")
    if total_cap and counts.total() > total_cap:
        raise GenerationDomainError(
            "genErr_tooManySources", provider=provider, model=model, cap=total_cap,
            label=_join(_label(role) for role in limits), count=counts.total(),
        )

    # 参考图还有个**下限**,而且只有可灵有:它的多图参考是先拿几张图建一个主体,
    # 而建主体要 1 张正面图 + 至少 1 张其他角度。只给一张的话,那一步会在提交之后才失败,
    # 报的还是可灵那边关于 refer_images 的话 —— 用户根本不知道自己少挂了一张。
    floor = capabilities.get("min_reference_images")
    given = counts.get("reference_image", 0)
    #: 先建主体再引用的模型(`reference_subjects`):参考图按 `subject` 分组,**每一组**是一个主体,
    #: 下限按组算,组数不超过描述符说的上限(见 domain/entities/mentions)。没分组的算作一组。
    subjects = capabilities.get("reference_subjects")
    if subjects and given:
        groups = Counter(
            str(entry.get("subject") or "")
            for entry in source_assets or []
            if entry.get("role") == "reference_image"
        )
        extra = given - sum(groups.values())
        if extra:
            groups[""] += extra
        most = int(subjects.get("max_subjects") or 1)
        if len(groups) > most:
            raise GenerationDomainError(
                "genErr_tooManySubjects", provider=provider, model=model, cap=most, count=len(groups)
            )
        for count in groups.values():
            if floor and count < int(floor):
                raise GenerationDomainError(
                    "genErr_tooFewReferences", provider=provider, model=model, floor=floor, given=count
                )
    elif floor and given and given < int(floor):
        raise GenerationDomainError(
            "genErr_tooFewReferences", provider=provider, model=model, floor=floor, given=given
        )

    used = {role for role, count in counts.items() if count}
    groups = [set(group) for group in capabilities.get("exclusive_source_groups") or []]
    touched = [group for group in groups if group & used]
    if len(touched) > 1:
        names = [_join(_label(r) for r in sorted(group & used)) for group in touched]
        raise GenerationDomainError(
            "genErr_exclusiveSources", provider=provider, model=model, names=_join(names, "genErr_andSep")
        )

    # 每一条是「这几种里至少给一份」。写成嵌套而不是平铺的一串,是因为两种要求都真实存在:
    # 视频编辑必须给那一段视频(只有一个选项),参考生视频则是参考图或参考视频给一个就行。
    for options in capabilities.get("requires_source") or []:
        if not (set(options) & used):
            raise GenerationDomainError(
                "genErr_sourceRequired", provider=provider, model=model,
                options=_join((_label(one) for one in options), "genErr_orSep"),
            )

    for role, companions in (capabilities.get("requires_companion") or {}).items():
        if role in used and not (set(companions) & used):
            raise GenerationDomainError(
                "genErr_companionRequired", provider=provider, model=model, label=_label(role),
                companions=_join((_label(one) for one in companions), "genErr_orSep"),
            )
