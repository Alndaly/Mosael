from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response
from app.core.i18n import get_current_locale, tr
from app.api.deps import CurrentUser, DbSession, Tx
from app.api.schemas import (
    CapabilityProfileSchemaOut,
    GenerationCreate,
    GenerationCreateResponse,
    GenerationJobOut,
    GenerationOptionOut,
    GenerationSessionCreate,
    GenerationMissingOut,
    GenerationSessionOut,
    GenerationSessionUpdate,
    PodcastCreate,
    PromptOptimizeRequest,
    PromptOptimizeResponse,
    SpeechCreate,
)
from app.domain.capabilities import CapabilityUnavailable
from app.domain.permissions import require_own_profile
from app.domain.voices.errors import VoiceError
from app.db.models import GenerationJob, GenerationSession
from app.domain import session_groups
from app.domain.generation.resolution import generation_options
from app.domain.generation import use_cases as generation
from app.domain.generation.operations import GenerationDomainError
from app.domain.generation.origins import STUDIO_ORIGIN
from app.domain.generation.custom_profiles import capability_ref_choices, profile_form_schema
from app.domain.generation.sessions import delete_session, writable_session
from app.domain.generation.missing import explain_missing
from app.domain.generation_catalog import GENERATION_KINDS

router = APIRouter(tags=["generation"])


@router.post("/generation/sessions", response_model=GenerationSessionOut)
def create_generation_session(
    body: GenerationSessionCreate, db: Tx, user: CurrentUser
) -> GenerationSession:
    fields = body.model_dump()
    return generation.start_session(db, user, fields.pop("workspace_id"), **fields)


@router.get("/generation/sessions", response_model=list[GenerationSessionOut])
def list_generation_sessions(
    workspace_id: str,
    db: DbSession,
    user: CurrentUser,
    kind: list[str] = Query(default_factory=list),
) -> list[GenerationSession]:
    """这个人在这个工作区里看得见的生成会话。`kind` 可以给几个:AI 工作台「生成」页要图像和视频,
    「音频」页要音频 —— 在这里筛而不是在界面上筛,因为列表有条数上限,界面筛的话一页的会话能把
    另一页的挤出去。"""
    return generation.list_sessions(db, user, workspace_id, kind)


@router.patch("/generation/sessions/{session_id}", response_model=GenerationSessionOut)
def update_generation_session(
    session_id: str, body: GenerationSessionUpdate, db: DbSession, user: CurrentUser
) -> GenerationSession:
    session = writable_session(db, user, session_id)
    fields = body.model_fields_set
    # 只改了分组就不算活动(见 session_groups.restore_updated_at)。
    organising_only = fields <= {"group_id"} and body.group_id is not None
    kept_updated_at = session.updated_at
    if "title" in fields and body.title is not None:
        session.title = body.title
    if "group_id" in fields:
        session_groups.move_into(db, session, body.group_id or "", kind="generation")
    if "provider_profile_id" in fields:
        session.provider_profile_id = body.provider_profile_id
    if "model" in fields:
        session.model = body.model
    if "kind" in fields and body.kind is not None:
        try:
            generation.change_session_kind(db, session, body.kind)
        except GenerationDomainError as exc:
            db.rollback()
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    if organising_only:
        session_groups.restore_updated_at(db, session, kept_updated_at)
        db.commit()
    db.refresh(session)
    return generation.described(db, user, session.workspace_id, [session])[0]


@router.delete("/generation/sessions/{session_id}", status_code=204)
def delete_generation_session(session_id: str, db: DbSession, user: CurrentUser) -> Response:
    delete_session(db, writable_session(db, user, session_id))
    db.commit()
    return Response(status_code=204)


@router.get("/generation/options", response_model=list[GenerationOptionOut])
def list_generation_options(db: DbSession, user: CurrentUser, kind: str = "image") -> list[GenerationOptionOut]:
    """能用来生成的 (连接 × 模型)。设置页里加了什么,这里就有什么 —— 同一个来源。"""
    return [GenerationOptionOut(**option) for option in generation_options(db, kind, user_id=user.id)]


@router.get("/generation/missing", response_model=GenerationMissingOut)
def explain_missing_model(
    db: DbSession,
    user: CurrentUser,
    provider_profile_id: str = Query(max_length=64),
    model: str = Query(min_length=1, max_length=160),
    kind: str = Query(default="image", pattern="^(image|video|audio)$"),
) -> GenerationMissingOut:
    """记着的 (连接, 模型) 不在生成选项里时:它叫什么、为什么不在、怎么修。会话、画板格子、工作流节点据此照常显示记着的
    那个、说原因、不让跑(ADR 0045 修订之一)。插件连接会去问插件(ComfyUI 要列一次目录)。"""

    found = explain_missing(db, user_id=user.id, provider_profile_id=provider_profile_id, model=model, kind=kind)
    return GenerationMissingOut(**found.read(get_current_locale()))


@router.get("/generation/capability-profile-schema", response_model=CapabilityProfileSchemaOut)
def get_capability_profile_schema(kind: str = "image") -> CapabilityProfileSchemaOut:
    """参数组可视表单的结构描述 —— 34 个字段的键/形状/分组,和这个 kind 的参数与素材角色。

    前端的语义表单由它驱动:加一个字段只改后端 custom_profiles 一处,表单自动长出
    对应的控件。键名与分组的翻译在前端(messages.ts),后端不出文案。
    """


    if kind not in GENERATION_KINDS:
        raise HTTPException(status_code=422, detail=tr("routeErr_badGenerationKind"))
    return CapabilityProfileSchemaOut(**profile_form_schema(kind))


@router.get("/generation/capability-refs")
def list_capability_refs(
    db: DbSession, user: CurrentUser, kind: str = "image", profile_id: str | None = None
) -> dict[str, list[Any]]:
    """设置页里「这一行的生成参数按什么来」能选什么。

    两组,对应那一列的两种写法:

      `models`   目录认得的 (provider, model) —— 「它和 X 一样」。**首选** ,因为它是指针:
                 以后我们把 X 的描述符改宽了,指着它的行跟着变。
      `profiles` 能力档案本身 —— 目录里没有对应模型时(某个中转独有的组合)才用得上。

    两边都带上 `parameter_keys`,好让用户在选之前就看得见"选它会得到哪几项",而不是选完
    回去翻界面。
    """
    profile = require_own_profile(db, user, profile_id) if profile_id else None
    return capability_ref_choices(db, kind, profile)


@router.post("/generation/optimize-prompt", response_model=PromptOptimizeResponse)
def optimize_prompt(body: PromptOptimizeRequest, db: Tx, user: CurrentUser) -> PromptOptimizeResponse:
    """把提示词按目标图像平台(provider/model)的习惯优化。前端「优化」按钮与智能助手技能共用。"""
    fields = body.model_dump()
    result = generation.optimize_prompt(db, user, fields.pop("workspace_id"), **fields)
    return PromptOptimizeResponse(**result)


@router.post("/generation/jobs", response_model=GenerationCreateResponse)
def create_generation(body: GenerationCreate, db: Tx, user: CurrentUser) -> GenerationCreateResponse:
    fields = body.model_dump(exclude={"pose"})
    try:
        created, job = generation.generate(db, user, fields.pop("workspace_id"), origin=STUDIO_ORIGIN, pose=body.pose, **fields)
    except GenerationDomainError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return GenerationCreateResponse(
        generation=GenerationJobOut.model_validate(created),
        job=job,
    )


@router.post("/generation/speech", response_model=GenerationCreateResponse)
def create_speech(body: SpeechCreate, db: Tx, user: CurrentUser) -> GenerationCreateResponse:
    """创作页「语音」(ADR 0055):念一段字,记成会话里的一条。活儿由配音那一族做(任务种类还是 `tts`)。
    远端引擎念配音库里的嗓子、这个账号还没同意上传时回 409 `remote_voice_consent_required`(ADR 0037),界面弹确认框。"""
    fields = body.model_dump(exclude={"voice"})
    try:
        created, job = generation.speak(
            db, user, fields.pop("workspace_id"), **fields, voice=body.voice.ref() if body.voice is not None else None,
        )
    except (GenerationDomainError, VoiceError, CapabilityUnavailable) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return GenerationCreateResponse(generation=GenerationJobOut.model_validate(created), job=job)


@router.post("/generation/podcast", response_model=GenerationCreateResponse)
def create_podcast(body: PodcastCreate, db: Tx, user: CurrentUser) -> GenerationCreateResponse:
    """创作页「播客」(ADR 0055 §6):改写材料、聊一个主题、照稿念,记成会话里的一条(任务种类还是 `podcast`)。"""
    fields = body.model_dump()
    try:
        created, job = generation.podcast(db, user, fields.pop("workspace_id"), **fields)
    except (GenerationDomainError, VoiceError, CapabilityUnavailable) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return GenerationCreateResponse(generation=GenerationJobOut.model_validate(created), job=job)


@router.post("/generation/jobs/{generation_id}/retrieve", response_model=GenerationCreateResponse)
def retrieve_generation(generation_id: str, db: Tx, user: CurrentUser) -> GenerationCreateResponse:
    """重新取回:服务商那边已经做完的那一次,不重新提交、不再付钱,再问它要一次结果。只对 `retrievable` 的记录有效,
    别的一律 409。谁能点和「停止」同一条(会话主人)。"""
    try:
        record, job = generation.retrieve(db, user, generation_id)
    except GenerationDomainError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return GenerationCreateResponse(generation=GenerationJobOut.model_validate(record), job=job)


@router.post("/generation/jobs/{generation_id}/again", response_model=GenerationCreateResponse)
def repeat_generation(generation_id: str, db: Tx, user: CurrentUser) -> GenerationCreateResponse:
    """再来一次:照这一条记着的模型和参数重新提交一次,收在同一条会话里(见 use_cases.again)。和发送一样花钱。
    不能照原样再来的(工作台画布上那张图、数字人生成)、模型现在用不了的,422 说为什么。"""
    try:
        created, job = generation.again(db, user, generation_id)
    except GenerationDomainError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return GenerationCreateResponse(generation=GenerationJobOut.model_validate(created), job=job)


@router.get("/generation/jobs", response_model=list[GenerationJobOut])
def list_generation_jobs(
    workspace_id: str,
    db: DbSession,
    user: CurrentUser,
    response: Response,
    kind: str | None = None,
    session_id: str | None = None,
    before: str | None = Query(default=None, description="上一页最旧一条的 cursor;不传从最新开始"),
    limit: int | None = Query(default=None, ge=1, le=1000),
) -> list[GenerationJob]:
    """生成记录,按时间正序。`limit`:只要最近的那么多条;`before`:从这条游标往前取一页(创作页往上翻)。
    每条记录的 `cursor` 就是它在历史里的位置,拿这一页最旧那条的 cursor 交回来即可。"""
    try:
        generations, more = generation.history(
            db, user, workspace_id, kind=kind, session_id=session_id, before=before, limit=limit
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=tr("routeErr_badPaginationCursor")) from exc
    response.headers["X-Mosael-More"] = "true" if more else "false"
    return generations
