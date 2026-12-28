"""素材和时间线上的确认卡工具:改时间线、导出、字幕配音、分离、降噪、转 GIF、从链接下载。

这几件事的共同点是**要么改用户的片子、要么让这台机器忙很久**,所以都得先开卡。"""

from __future__ import annotations

from typing import Any

from pydantic import Field
from sqlalchemy.orm import Session

from app.core.i18n import fragment, tr, t
from app.domain.agent.confirmable.registry import CardRequest, ConfirmableTool, Summary, confirmable_tool
from app.domain.agent.errors import ConfirmationError
from app.db.models import Project, Sequence, Asset
from app.domain.sequences import operations as seq_ops
from app.domain.sequences.errors import SequenceDomainError
from app.ai.providers.contracts.denoise import DenoiseError, checked_strength
from app.domain.export_presets import ExportOptions
from app.domain import render
from app.domain.media_script import sandbox as media_script_sandbox
from app.domain.media_script.errors import MediaScriptError
from app.domain.assets import denoise, video_gif, beautify
from app.domain.assets.denoise import DENOISABLE_KINDS
from app.domain.assets.frames import AssetFrameError, last_frame_time, save_frame_as_asset
from app.domain.assets.from_url import UrlImportError, start_url_import
from app.domain.assets.image_crop import CropBox, ImageCropError, crop_image
from app.domain.assets.image_grid import GRIDS, ImageGridError, parse_grid, split_image_grid
from app.domain.assets.audio_extract import AudioExtractError, extract_audio_asset
from app.domain.assets.masks import MaskAssetError, make_mask_asset
from app.domain.assets.scrub.engine import ScrubError
from app.domain.assets.scrub.task import require_video, start_scrub_job
from app.domain.assets.separation import start_separation_job
from app.domain.assets.trim import TrimError, clip_range, start_trim
from app.domain.audio_capabilities import DENOISE, SEPARATION
from app.domain.capabilities import CapabilityUnavailable
from app.domain.documents import CAPABILITY
from app.domain.documents.extraction import start_parse
from app.domain.documents.local import DocumentParseError
from app.domain.voices import subtitle_dub
from app.domain.voices.engine_catalog import pick_speech
from app.domain.voices.agent_choice import select_agent_voice
from app.domain.voices.errors import VoiceError
from app.domain.voices.original_audio import DEFAULT_ORIGINAL_AUDIO, ORIGINAL_AUDIO_MODES
from app.domain.voices.remote import RemoteConsentRequired
from app.domain.voices.speech import SpeechProviderUnavailable
from app.domain.voices.subtitle_dub import DEFAULT_MATCH_DURATION, dub_targets
from app.media.masks import LUMINANCE, SOURCES

#: 时间线操作的种类由**序列域**说了算 —— 那是「能对时间线做什么」的清单,不是智能体这一个入口的清单。
EDIT_OP_KINDS = seq_ops.EDIT_OP_KINDS

#: 卡上说清原声会怎样 —— 静音和「只去掉人声」都会改变成片的样子,用户得在批准前知道。
#: 原声怎么处理 —— **值是文案 key,不是文案**:它会被拼进落库的那句话里,写死就等于把语言
#: 冻在写它那天(和 NODE_TYPES 的 label 同一条规矩)。
_ORIGINAL_AUDIO_SUMMARY = {
    "duck": "confirm_originalDuck",
    "mute": "confirm_originalMute",
    "keep": "confirm_originalKeep",
    "separate": "confirm_originalSeparate",
}



def _sequence_in(db: Session, workspace_id: str, payload: dict[str, Any]) -> None:
    """这次要动的那条时间线,**收进这个工作区** —— 改时间线、导出、字幕配音都是"拿一个
    sequence_id 去动一条时间线",没有理由各判各的。"""
    sequence_id = str(payload.get("sequence_id", ""))
    sequence = db.get(Sequence, sequence_id)
    if sequence is None or sequence.workspace_id != workspace_id:
        _not_a_sequence(db, workspace_id, sequence_id)
        raise ConfirmationError("Sequence not found in this workspace")


def _not_a_sequence(db: Session, workspace_id: str, sequence_id: str) -> None:
    """拿错的 id 若是这个工作区的一个**项目**,直接说出来,连同它的时间线。

    两种 id 长得一样(都是 32 位十六进制),list_projects 又把项目 id 和 active_sequence_id 摆在同一行 —— 拿错是很自然
    的事。只说「Sequence not found」的话,模型分不出是时间线被删了还是工作区不对,用户会话里它就这么重试了六次。
    """
    project = db.get(Project, sequence_id)
    if project is None or project.workspace_id != workspace_id:
        return
    timelines = sorted(project.sequences, key=lambda one: one.updated_at, reverse=True)
    if not timelines:
        raise ConfirmationError("confirmErr_projectHasNoTimeline", id=project.id, project=project.name)
    raise ConfirmationError(
        "confirmErr_projectIdNotSequence",
        id=project.id,
        project=project.name,
        timelines=tr("punct_listSep").join(f"{one.id} ({one.name})" for one in timelines),
    )



def _subtitle_cue_count(db: Session, payload: dict[str, Any]) -> int | None:
    """整条字幕轨到底有多少条 —— **用执行时的那一个函数去数**。

    卡上说的必须就是待会儿真要做的:另写一遍「怎么算整条轨」的话,两份实现迟早分叉,而分叉了
    没有任何地方会报错 —— 用户看到的条数和真正配的条数不一样,却只有账单知道。

    只在 clip_ids 留空(= 整条轨)时需要;点名了条目的话条数本来就在 payload 里。
    数不出来就返回 None,卡照旧退回不带条数的说法 —— 为了一个数字让确认卡开不出来是本末倒置。
    """
    if payload.get("clip_ids") or []:
        return None
    try:
        from app.domain.voices.subtitle_dub import subtitle_clip_ids

        return len(subtitle_clip_ids(db, str(payload.get("sequence_id") or ""), str(payload.get("track_id") or "")))
    except Exception:  # noqa: BLE001 — 数不出来不该挡住确认卡
        return None



def _validate_edit_timeline(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    """开卡前把这组操作**完整地认一遍、真做一遍**:参数按每种操作的模型认(写错的参数名、缺的必填、不是数的数,
    报错里带着正确写法),再在一个保存点里照着现在的时间线做一遍然后撤掉 —— 片段不存在、轨道类型不对、
    切点越界这类只有做的时候才知道的错,在这里就告诉智能体,而不是等用户批准之后才失败。

    卡上存的是认过之后的那一份(补齐了缺省值):卡上写的、批准后做的,就是校验过的那一份。
    """
    _sequence_in(db, workspace_id, payload)
    try:
        payload["operations"] = seq_ops.normalized_edit_operations(payload.get("operations"))
    except SequenceDomainError as exc:
        raise ConfirmationError.relay(exc) from exc
    _rehearse_edit_timeline(db, str(payload["sequence_id"]), payload["operations"], actor)


def _rehearse_edit_timeline(db: Session, sequence_id: str, operations: list[dict[str, Any]], actor: str | None) -> None:
    """在保存点里逐条做一遍,做完(或做不下去)都回滚。逐条做是为了说清**第几条**做不了。"""
    savepoint = db.begin_nested()
    try:
        for index, operation in enumerate(operations, start=1):
            try:
                seq_ops.apply_edit_operations(db, sequence_id, [operation], actor_id=actor)
            except SequenceDomainError as exc:
                raise ConfirmationError(
                    "confirmErr_timelineOpFails", index=index, kind=operation["kind"], reason=str(exc)
                ) from exc
    finally:
        savepoint.rollback()
        # 版本号是用条件 UPDATE 改的(见 _record_operation),会话里那条序列的 revision 跟着变了,
        # 回滚保存点不一定把它带回来 —— 让它下次读的时候重新取。
        sequence = db.get(Sequence, sequence_id)
        if sequence is not None:
            db.expire(sequence)


def _summarize_edit_timeline(db: Session, payload: dict[str, Any]) -> Summary:
    kinds = [operation.get("kind", "?") for operation in payload.get("operations", [])]
    return "confirm_editTimeline", {
        "count": len(kinds),
        "kinds": ", ".join(kinds[:6]) + ("…" if len(kinds) > 6 else ""),
    }


#: 结果里最多逐段列出这么多条被盖住的片段(一整条字幕重铺时可能有上千条),总数另给。
_COVERED_SHOWN = 20


def _execute_edit_timeline(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload
    sequence_id = str(payload["sequence_id"])
    outcome = seq_ops.apply_edit_operations(db, sequence_id, payload["operations"], actor_id=actor)
    sequence = db.get(Sequence, sequence_id)
    result: dict[str, Any] = {
        "applied_operations": outcome.applied, "sequence_revision": sequence.revision if sequence else None,
    }
    if outcome.covered:
        result["covered_clips"] = list(outcome.covered[:_COVERED_SHOWN])
        result["covered_count"] = len(outcome.covered)
        result["covered_note"] = (
            "A track shows one clip at a time: what you placed cut into these clips on the same track "
            "(start/end = before, left = what remains, null = gone). If both should be on screen together, "
            "put one of them on another track."
        )
    return result


def _validate_render_sequence(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    _sequence_in(db, workspace_id, payload)


def _summarize_render_sequence(db: Session, payload: dict[str, Any]) -> Summary:
    return "confirm_renderSequence", {}


def _execute_render_sequence(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload

    request = RenderSequenceRequest.model_validate(payload)
    params = request.model_dump(exclude={"sequence_id"}, exclude_none=True, exclude_unset=True)
    job = render.start_export(db, request.sequence_id, params or None, created_by=actor)
    return {"job_id": job.id}


def _validate_render_proxy(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    _sequence_in(db, workspace_id, payload)


def _summarize_render_proxy(db: Session, payload: dict[str, Any]) -> Summary:
    return "confirm_renderProxy", {}


def _execute_render_proxy(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    job = render.start_export(
        db,
        str(confirmation.payload["sequence_id"]),
        {"resolution": "480p", "quality": "compact"},
        created_by=actor,
    )
    return {"job_id": job.id}


def _validate_dub_subtitles(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    _sequence_in(db, workspace_id, payload)

    if str(payload.get("line") or "all") not in {"all", "first", "last"}:
        raise ConfirmationError("confirmErr_badLine")
    clip_ids = payload.get("clip_ids")
    if clip_ids is not None and not isinstance(clip_ids, list):
        raise ConfirmationError("confirmErr_clipIdsNotArray")

    if str(payload.get("original_audio") or DEFAULT_ORIGINAL_AUDIO) not in ORIGINAL_AUDIO_MODES:
        raise ConfirmationError("confirmErr_badOriginalAudio", modes=" / ".join(ORIGINAL_AUDIO_MODES))
    #: 引擎和音色在**开卡时**就定成确定的一对、写回卡上,和 generate_audio 同一个认法(engine_catalog.pick_speech):
    #: 引擎按名字或 id 认,只给了音色就按音色认出是哪一家,点名的引擎现在就得用得上、克隆音色得在这个工作区。
    #: 此前这里只认引擎、不看音色:一个不存在的音色(或别的工作区的克隆音色)照样开卡,用户批了之后每一句都合成失败。

    try:
        engine, voice = pick_speech(
            db,
            engine=str(payload.get("engine") or ""),
            voice=str(payload.get("engine_voice") or payload.get("voice_id") or ""),
            user_id=actor,
            workspace_id=workspace_id,
        )
        choice = select_agent_voice(
            db, engine=engine, voice=voice, model=payload.get("model") or "",
            connection=payload.get("connection") or "", user_id=actor, workspace_id=workspace_id,
        )
    except (SpeechProviderUnavailable, VoiceError, RemoteConsentRequired) as exc:
        raise ConfirmationError.relay(exc) from exc
    payload.update(engine=choice.engine, voice_id=choice.cloned_voice, engine_voice=choice.voice,
                   connection=choice.connection, model=choice.model)


def _summarize_dub_subtitles(db: Session, payload: dict[str, Any]) -> str:
    count = len(payload.get("clip_ids") or [])
    # **这里有两个不同的零。** `len(clip_ids) == 0` 的意思是「没点名 = 整条轨」,不是
    # 「零条字幕」—— 直接写成「0 条」会让人以为什么都不会发生,所以此前退回了「整条字幕轨」。
    # 但那一退把**量级**也丢了:这是一次花钱的动作(卡上挂着「AI 成本」),而整条轨可能是
    # 3 条也可能是 300 条。真去数一遍,零就是真的零,那时写出来反而是对的。
    subtitle_cues = _subtitle_cue_count(db, payload)
    if count:
        scope = fragment("confirm_dubScopeClips", count=count)
    elif subtitle_cues is None:
        scope = fragment("confirm_dubScopeTrack")
    else:
        scope = fragment("confirm_dubScopeTrackCounted", count=subtitle_cues)

    fit = fragment("confirm_dubFit") if payload.get("match_duration", DEFAULT_MATCH_DURATION) else ""

    original = fragment(_ORIGINAL_AUDIO_SUMMARY.get(str(payload.get("original_audio") or DEFAULT_ORIGINAL_AUDIO), ""))
    return "confirm_dubSubtitles", {"scope": scope, "fit": fit, "original": original}


def _execute_dub_subtitles(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload

    sequence_id = str(payload.get("sequence_id") or "")
    named = [str(one) for one in (payload.get("clip_ids") or []) if str(one).strip()]
    clip_ids = dub_targets(db, sequence_id, named, str(payload.get("track_id") or ""))
    #: 卡上存的是开卡时定好的「引擎 + 一格音色」(`engine_voice` 或 `voice_id`,二者只有一个),到这里才变成一把嗓子。
    choice = select_agent_voice(
        db, engine=str(payload.get("engine") or ""), workspace_id=confirmation.workspace_id,
        connection=payload.get("connection") or "", model=payload.get("model") or "",
        voice=str(payload.get("engine_voice") or payload.get("voice_id") or ""), user_id=actor,
    )
    job = subtitle_dub.start_subtitle_dub(
        db,
        sequence_id=sequence_id,
        clip_ids=clip_ids,
        match_duration=bool(payload.get("match_duration", DEFAULT_MATCH_DURATION)),
        line=str(payload.get("line") or "all"),
        created_by=actor,
        voice=choice,
        speed=float(payload.get("speed") or 1.0),
        original_audio=str(payload.get("original_audio") or DEFAULT_ORIGINAL_AUDIO),
    )
    return {"job_id": job.id}


def _validate_separate_audio(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:

    asset = db.get(Asset, str(payload.get("asset_id") or ""))
    if asset is None or asset.workspace_id != workspace_id:
        raise ConfirmationError("confirmErr_assetNotInWorkspace")
    if asset.kind not in {"audio", "video"}:
        raise ConfirmationError("confirmErr_separateNeedsAudio")

    named = str(payload.get("engine") or "").strip()
    payload["engine"] = _named_provider(db, actor, SEPARATION, named).id if named and named != "auto" else ""


def _summarize_separate_audio(db: Session, payload: dict[str, Any]) -> Summary:
    return "confirm_separateAudio", {}


def _execute_separate_audio(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload

    asset = db.get(Asset, str(payload["asset_id"]))
    if asset is None or asset.workspace_id != confirmation.workspace_id:
        raise ConfirmationError("confirmErr_assetNotFound")
    # **起任务,不在这里同步跑完** —— 批准确认卡的那个请求不该挂十几分钟
    # (和 convert_video_to_gif 同款:返回 job_id,智能体按它问进度)。
    job = start_separation_job(db, asset=asset, created_by=actor, engine=str(payload.get("engine") or ""))
    return {"job_id": job.id}


def _validate_denoise_audio(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:

    asset = db.get(Asset, str(payload.get("asset_id") or ""))
    if asset is None or asset.workspace_id != workspace_id:
        raise ConfirmationError("confirmErr_assetNotInWorkspace")
    if asset.kind not in DENOISABLE_KINDS:
        raise ConfirmationError("confirmErr_denoiseNeedsAudio")
    # 引擎和档位在**开卡之前**就判:批准一张注定失败的卡,只是把同一句话推迟到点完之后。
    #: 引擎按名字或 id 认(内置引擎、配好的降噪插件都行,ADR 0032),认出来就换成提供方 id 存下。

    named = str(payload.get("engine") or "").strip()
    payload["engine"] = _named_provider(db, actor, DENOISE, named).id if named and named != "auto" else ""
    try:
        payload["strength"] = checked_strength(str(payload.get("strength") or ""))
        adapter = denoise.ready_adapter(db, actor, str(payload.get("engine") or ""))
        # 卡上要说的话(用哪个、会不会去掉音乐)在这里就定下来 —— _summarize 不查注册表。
        payload["resolved_engine"] = adapter.engine_id
        payload["engine_name"] = t(adapter.label_key)
        payload["removes_music"] = adapter.removes_music
        payload["has_strengths"] = bool(adapter.strengths)
    except DenoiseError as exc:
        raise ConfirmationError(str(exc)) from exc


#: 强度档的文案 key。**值是 key 不是文案** —— 这张表本身也会被读到界面上。
_DENOISE_STRENGTH = {
    "light": "confirm_denoiseLight",
    "medium": "confirm_denoiseMedium",
    "strong": "confirm_denoiseStrong",
}


def _summarize_denoise_audio(db: Session, payload: dict[str, Any]) -> Summary:
    level_key = _DENOISE_STRENGTH.get(str(payload.get("strength")), "")
    strength = ""
    if payload.get("has_strengths", True) and level_key:
        strength = fragment("confirm_denoiseStrength", level=fragment(level_key))
    return "confirm_denoiseAudio", {
        "engine": payload.get("engine_name") or fragment("confirm_denoiseDefaultEngine"),
        "strength": strength,
        "music": fragment("confirm_denoiseRemovesMusic") if payload.get("removes_music") else "",
    }


def _execute_denoise_audio(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload

    asset = db.get(Asset, str(payload["asset_id"]))
    if asset is None or asset.workspace_id != confirmation.workspace_id:
        raise ConfirmationError("confirmErr_assetNotFound")
    job = denoise.start_denoise_job(
        db,
        asset=asset,
        created_by=actor,
        engine=str(payload.get("engine") or ""),
        strength=str(payload.get("strength") or ""),
    )
    return {"job_id": job.id}


def _validate_beautify_video(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:

    asset = db.get(Asset, str(payload.get("asset_id") or ""))
    if asset is None or asset.workspace_id != workspace_id:
        raise ConfirmationError("confirmErr_assetNotInWorkspace")
    if asset.kind != "video":
        raise ConfirmationError("confirmErr_beautifyNeedsVideo")
    # 档位在开卡之前判:批准一张注定失败的卡,只是把同一句话推迟到点完之后。
    try:
        payload["strength"] = beautify.checked_strength(str(payload.get("strength") or ""))
    except beautify.BeautifyError as exc:
        raise ConfirmationError(str(exc)) from exc


#: 强度档的文案 key。值是 key 不是文案 —— 这张表本身也会被读到界面上。
_BEAUTIFY_STRENGTH = {
    "light": "confirm_beautifyLight",
    "medium": "confirm_beautifyMedium",
    "strong": "confirm_beautifyStrong",
}


def _summarize_beautify_video(db: Session, payload: dict[str, Any]) -> Summary:
    level_key = _BEAUTIFY_STRENGTH.get(str(payload.get("strength")), "")
    level = fragment(level_key) if level_key else fragment("confirm_beautifyMedium")
    return "confirm_beautifyVideo", {"strength": fragment("confirm_beautifyStrength", level=level)}


def _execute_beautify_video(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload

    asset = db.get(Asset, str(payload["asset_id"]))
    if asset is None or asset.workspace_id != confirmation.workspace_id:
        raise ConfirmationError("confirmErr_assetNotFound")
    job = beautify.start_beautify_job(
        db,
        asset=asset,
        created_by=actor,
        strength=str(payload.get("strength") or ""),
    )
    return {"job_id": job.id, "source_asset_id": asset.id}


def _validate_convert_video_to_gif(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:

    asset = db.get(Asset, str(payload.get("asset_id") or ""))
    if asset is None or asset.workspace_id != workspace_id:
        raise ConfirmationError("confirmErr_videoNotInWorkspace")
    if asset.kind != "video":
        raise ConfirmationError("confirmErr_gifNeedsVideo")
    try:
        fps = int(payload.get("fps") or 12)
        width = int(payload.get("width") or 720)
        start = float(payload.get("start") or 0)
        duration = payload.get("duration")
        duration = float(duration) if duration not in (None, "") else None
    except (TypeError, ValueError) as exc:
        raise ConfirmationError("confirmErr_gifBadParams") from exc
    if fps < 1 or fps > 30 or width < 64 or width > 1920 or start < 0 or (duration is not None and duration <= 0):
        raise ConfirmationError("confirmErr_gifParamsOutOfRange")


def _summarize_convert_video_to_gif(db: Session, payload: dict[str, Any]) -> Summary:
    duration = payload.get("duration")
    return "confirm_videoToGif", {
        "fps": payload.get("fps", 12),
        "width": payload.get("width", 720),
        "clip": fragment("confirm_gifClip", duration=duration) if duration not in (None, "") else "",
    }


def _execute_convert_video_to_gif(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload

    asset = db.get(Asset, str(payload["asset_id"]))
    if asset is None or asset.workspace_id != confirmation.workspace_id:
        raise ConfirmationError("confirmErr_assetNotFound")
    duration = payload.get("duration")
    job = video_gif.start_video_to_gif(
        db,
        asset=asset,
        created_by=actor,
        fps=int(payload.get("fps") or 12),
        width=int(payload.get("width") or 720),
        start=float(payload.get("start") or 0),
        duration=float(duration) if duration not in (None, "") else None,
    )
    return {"job_id": job.id, "source_asset_id": asset.id}

def _validate_grab_video_frame(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    asset = db.get(Asset, str(payload.get("asset_id") or ""))
    if asset is None or asset.workspace_id != workspace_id:
        raise ConfirmationError("confirmErr_assetNotInWorkspace")
    if asset.kind != "video":
        raise ConfirmationError("assetErr_framesOnlyFromVideo")
    if payload.get("at") in (None, ""):
        try:
            last_frame_time(asset)
        except AssetFrameError as exc:
            raise ConfirmationError(exc.key) from exc


def _summarize_grab_video_frame(db: Session, payload: dict[str, Any]) -> Summary:
    at = payload.get("at")
    return "confirm_grabVideoFrame", {
        "moment": fragment("confirm_frameLast") if at in (None, "") else fragment("confirm_frameAt", at=at),
    }


def _execute_grab_video_frame(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload
    asset = db.get(Asset, str(payload["asset_id"]))
    if asset is None or asset.workspace_id != confirmation.workspace_id:
        raise ConfirmationError("confirmErr_assetNotFound")
    at = payload.get("at")
    frame = save_frame_as_asset(db, asset, float(at) if at not in (None, "") else last_frame_time(asset), project_id=None)
    return {"asset_id": frame.id, "source_asset_id": asset.id}


def _clip_span(payload: dict[str, Any]) -> dict[str, Any]:
    """卡上那几个数 → `clip_range` 的参数。"""
    end = payload.get("end")
    return {
        "last_seconds": float(payload.get("last_seconds") or 0),
        "start": float(payload.get("start") or 0),
        "end": float(end) if end not in (None, "") else None,
    }


def _validate_clip_media(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    asset = db.get(Asset, str(payload.get("asset_id") or ""))
    if asset is None or asset.workspace_id != workspace_id:
        raise ConfirmationError("confirmErr_assetNotInWorkspace")
    #: 截不了的在开卡之前就拒:范围不对、读不出时长,都是一张注定执行不了的卡。
    try:
        clip_range(asset, **_clip_span(payload))
    except (TypeError, ValueError) as exc:
        raise ConfirmationError(exc.key if isinstance(exc, TrimError) else "trimErr_endBeforeStart") from exc


def _summarize_clip_media(db: Session, payload: dict[str, Any]) -> Summary:
    last_seconds = payload.get("last_seconds")
    span = (
        fragment("confirm_clipLast", seconds=last_seconds) if last_seconds
        else fragment("confirm_clipSpan", start=payload.get("start") or 0, end=payload.get("end") or "…")
    )
    return "confirm_clipMedia", {"span": span}


def _execute_clip_media(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload
    asset = db.get(Asset, str(payload["asset_id"]))
    if asset is None or asset.workspace_id != confirmation.workspace_id:
        raise ConfirmationError("confirmErr_assetNotFound")
    start, end = clip_range(asset, **_clip_span(payload))
    job = start_trim(db, asset=asset, start=start, end=end, created_by=actor)
    return {"job_id": job.id, "source_asset_id": asset.id}


def _validate_scrub_video_metadata(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:

    asset = db.get(Asset, str(payload.get("asset_id") or ""))
    if asset is None or asset.workspace_id != workspace_id:
        raise ConfirmationError("confirmErr_assetNotInWorkspace")
    payload["provenance"] = bool(payload.get("provenance"))
    #: 说不通(不是视频、没有本地文件)在**开卡之前**就拒 —— 一张注定执行不了的卡没有让用户去点的道理。
    try:
        require_video(asset)
    except ScrubError as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc


def _summarize_scrub_video_metadata(db: Session, payload: dict[str, Any]) -> Summary:
    asks_provenance = bool(payload.get("provenance"))
    return "confirm_scrubMetadata", {
        "provenance": fragment(
            "confirm_scrubMetadataProvenance" if asks_provenance else "confirm_scrubMetadataKeepProvenance"),
    }


def _execute_scrub_video_metadata(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload

    asset = db.get(Asset, str(payload["asset_id"]))
    if asset is None or asset.workspace_id != confirmation.workspace_id:
        raise ConfirmationError("confirmErr_assetNotFound")
    #: 只起任务(和 convert_video_to_gif 同款:返回 job_id,智能体按它问进度)。
    job = start_scrub_job(db, asset=asset, created_by=actor, provenance=bool(payload.get("provenance")))
    return {"job_id": job.id, "source_asset_id": asset.id}


def _validate_split_image_grid(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:

    asset = db.get(Asset, str(payload.get("asset_id") or ""))
    if asset is None or asset.workspace_id != workspace_id:
        raise ConfirmationError("confirmErr_assetNotFound")
    if asset.kind != "image":
        raise ConfirmationError("confirmErr_gridNeedsImage")
    try:
        parse_grid(str(payload.get("grid") or "3x3"))
    except ImageGridError as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc


def _summarize_split_image_grid(db: Session, payload: dict[str, Any]) -> Summary:

    rows, cols = GRIDS.get(str(payload.get("grid") or "3x3"), (3, 3))
    return "confirm_splitImageGrid", {"rows": rows, "cols": cols, "count": rows * cols}


def _execute_split_image_grid(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    """本机切,一两秒的事,不起后台任务:确认完直接交回切出来的那几张。"""
    payload = confirmation.payload

    asset = db.get(Asset, str(payload["asset_id"]))
    if asset is None or asset.workspace_id != confirmation.workspace_id:
        raise ConfirmationError("confirmErr_assetNotFound")
    try:
        pieces = split_image_grid(
            db, asset, grid=str(payload.get("grid") or "3x3"), gutter=bool(payload.get("trim_gutter")),
        )
    except ImageGridError as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc
    return {"asset_ids": [piece.id for piece in pieces], "source_asset_id": asset.id}


def _crop_box(payload: dict[str, Any]) -> CropBox:
    """卡上那四个比例 → 框(夹进图里)。"""
    return CropBox(float(payload.get("x") or 0), float(payload.get("y") or 0),
                   float(payload.get("width") if payload.get("width") is not None else 1),
                   float(payload.get("height") if payload.get("height") is not None else 1)).clamped()


def _validate_crop_image(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:

    asset = db.get(Asset, str(payload.get("asset_id") or ""))
    if asset is None or asset.workspace_id != workspace_id:
        raise ConfirmationError("confirmErr_assetNotFound")
    if asset.kind != "image":
        raise ConfirmationError("confirmErr_cropNeedsImage")


def _summarize_crop_image(db: Session, payload: dict[str, Any]) -> Summary:

    box = _crop_box(payload)
    percent = lambda value: round(value * 100)  # noqa: E731
    return "confirm_cropImage", {"left": percent(box.x), "top": percent(box.y),
                                 "width": percent(box.width), "height": percent(box.height)}


def _execute_crop_image(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    """本机切,一下子的事,不起后台任务:确认完直接交回切出来的那张(ADR 0110)。"""
    payload = confirmation.payload

    asset = db.get(Asset, str(payload["asset_id"]))
    if asset is None or asset.workspace_id != confirmation.workspace_id:
        raise ConfirmationError("confirmErr_assetNotFound")
    try:
        piece = crop_image(db, asset, _crop_box(payload))
    except ImageCropError as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc
    return {"asset_id": piece.id, "source_asset_id": asset.id}


def _mask_options(payload: dict[str, Any]) -> Any:
    """卡上「切成什么形状」那半句:反选、扩张 / 收缩、羽化,各自是一条文案,连起来说。

    一项都没有时返回空串,整句就不出现(分号挂在 confirm_maskOptions 上,不挂在每一项上)——
    挂错地方的话「没羽化」会变成一句「;」。
    """
    options = []
    if payload.get("invert"):
        options.append(fragment("confirm_maskInvert"))
    grow = int(payload.get("grow") or 0)
    if grow > 0:
        options.append(fragment("confirm_maskGrow", px=grow))
    elif grow < 0:
        options.append(fragment("confirm_maskShrink", px=abs(grow)))
    feather = float(payload.get("feather") or 0)
    if feather:
        #: 整数就不摆小数点:「羽化 1.0 像素」是机器写的,人写的是「羽化 1 像素」。
        pixels = round(feather, 2)
        options.append(fragment("confirm_maskFeather", px=int(pixels) if float(pixels).is_integer() else pixels))
    return fragment("confirm_maskOptions", items=options) if options else ""


def _mask_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """把这一次要算的几项**当成真要算的那几项**读出来:缺省值补齐、数按数读。

    卡上写的是补齐之后的这一份,批准时算的也是这一份 —— 两边各读一遍 payload 迟早分叉。
    """

    source = str(payload.get("source") or LUMINANCE)
    return {
        "asset_id": str(payload.get("asset_id") or ""),
        "source": source if source in SOURCES else LUMINANCE,
        "threshold": float(payload.get("threshold") if payload.get("threshold") is not None else 0.5),
        "invert": bool(payload.get("invert")),
        "grow": int(payload.get("grow") or 0),
        "feather": float(payload.get("feather") or 0),
    }


def _validate_create_mask(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:

    asset = db.get(Asset, str(payload.get("asset_id") or ""))
    if asset is None or asset.workspace_id != workspace_id:
        raise ConfirmationError("confirmErr_assetNotFound")
    if asset.kind != "image":
        raise ConfirmationError("confirmErr_maskNeedsImage")
    if str(payload.get("source") or "luminance") not in SOURCES:
        raise ConfirmationError("maskErr_unknownSource", source=str(payload.get("source")))
    #: 认过之后的那一份写回卡上:卡上写的、批准后算的,是同一组参数。
    payload.update(_mask_payload(payload))


def _summarize_create_mask(db: Session, payload: dict[str, Any]) -> Summary:

    asset = db.get(Asset, str(payload.get("asset_id") or ""))
    basis = "confirm_maskBasisAlpha" if payload.get("source") == "alpha" else "confirm_maskBasisLuminance"
    return "confirm_createMask", {
        "name": asset.name if asset is not None else str(payload.get("asset_id") or ""),
        "basis": fragment(basis),
        "threshold": f"{round(float(payload.get('threshold') or 0) * 100)}%",
        "options": _mask_options(payload),
    }


def _execute_create_mask(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    """本机算,一眨眼的事,不起后台任务:确认完直接交回那张新蒙版。原素材不动。"""
    payload = _mask_payload(confirmation.payload)

    asset = db.get(Asset, payload["asset_id"])
    if asset is None or asset.workspace_id != confirmation.workspace_id:
        raise ConfirmationError("confirmErr_assetNotFound")
    try:
        mask = make_mask_asset(
            db, asset, source=payload["source"], threshold=payload["threshold"], invert=payload["invert"],
            grow=payload["grow"], feather=payload["feather"],
        )
    except MaskAssetError as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc
    return {"asset_id": mask.id, "source_asset_id": asset.id}

def _named_provider(db: Session, actor: str | None, capability: Any, name_or_id: str):
    """智能体按名字点一家(ADR 0032 §3):认不出就说清楚配好了的有哪几家。"""
    from app.domain import capabilities

    found = capabilities.resolve_named(db, actor, capability, name_or_id)
    if found is None:
        ready = [one.name for one in capabilities.providers(db, actor, capability) if not one.missing]
        raise ConfirmationError("confirmErr_unknownProvider", name=name_or_id, choices=tr("punct_listSep").join(ready))
    return found


def _document_parser(db: Session, actor: str | None, name_or_id: str):

    return _named_provider(db, actor, CAPABILITY, name_or_id)


def _validate_reparse_document(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:

    asset = db.get(Asset, str(payload.get("asset_id") or ""))
    if asset is None or asset.workspace_id != workspace_id:
        raise ConfirmationError("confirmErr_assetNotFound")
    if asset.kind != "document":
        raise ConfirmationError("confirmErr_parseNeedsDocument")
    _document_parser(db, actor, str(payload.get("parser") or ""))


def _summarize_reparse_document(db: Session, payload: dict[str, Any]) -> Summary:
    #: 选的是插件(MinerU)时文档会离开本机 —— 卡上总说一句,不在这里再去查是哪一种。
    return "confirm_reparseDocument", {"parser": str(payload.get("parser") or "")}


def _execute_reparse_document(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    """起一次解析,交回解析任务;读正文用 read_document(它会等一小会儿,云端解析常要几分钟,还在解析就过一会儿再读)。"""
    payload = confirmation.payload

    asset = db.get(Asset, str(payload["asset_id"]))
    if asset is None or asset.workspace_id != confirmation.workspace_id:
        raise ConfirmationError("confirmErr_assetNotFound")
    provider = _document_parser(db, actor, str(payload.get("parser") or ""))
    try:
        extraction = start_parse(db, asset, owner_user_id=actor, provider_id=provider.id, created_by=actor)
    except (CapabilityUnavailable, DocumentParseError) as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc
    return {"asset_id": asset.id, "extraction_id": extraction.id, "job_id": extraction.job_id, "parser": provider.name}

class EditTimelineRequest(CardRequest):
    """`edit_timeline` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    sequence_id: str
    operations: list[dict[str, Any]]


confirmable_tool(ConfirmableTool(
    name="edit_timeline",
    request=EditTimelineRequest,
    permission="edit",
    cost="none",
    writes=("sequences",),
    summarize=_summarize_edit_timeline,
    execute=_execute_edit_timeline,
    validate=_validate_edit_timeline,
))


class RenderSequenceRequest(ExportOptions, CardRequest):
    """`render_sequence` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    sequence_id: str


confirmable_tool(ConfirmableTool(
    name="render_sequence",
    request=RenderSequenceRequest,
    permission="render-cost",
    cost="render",
    #: 只起导出任务;成片由任务做完时刷新
    writes=(),
    summarize=_summarize_render_sequence,
    execute=_execute_render_sequence,
    validate=_validate_render_sequence,
))


class RenderProxyRequest(CardRequest):
    """`render_proxy` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    sequence_id: str


confirmable_tool(ConfirmableTool(
    name="render_proxy",
    request=RenderProxyRequest,
    permission="render-cost",
    cost="render",
    writes=(),
    summarize=_summarize_render_proxy,
    execute=_execute_render_proxy,
    validate=_validate_render_proxy,
))


def _validate_media_script(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    try:
        media_script_sandbox.validate_request(db, workspace_id, payload, actor)
    except MediaScriptError as exc:
        raise ConfirmationError.relay(exc) from exc


def _summarize_media_script(db: Session, payload: dict[str, Any]) -> Summary:
    return "confirm_mediaScript", {
        "chars": len(str(payload.get("script") or "")),
        "assets": int(payload.get("_asset_count") or 0),
        "timeout": int(payload.get("_timeout_seconds") or media_script_sandbox.DEFAULT_TIMEOUT_SECONDS),
    }


def _execute_media_script(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    try:
        return media_script_sandbox.execute(db, confirmation, actor)
    except MediaScriptError as exc:
        raise ConfirmationError.relay(exc) from exc


class MediaScriptRequest(CardRequest):
    """`media_script` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    script: str
    asset_ids: list[str] = []
    sequence_id: str = ""
    output_names: list[str] = []
    timeout_seconds: int = 120
    name: str = ""


confirmable_tool(ConfirmableTool(
    name="media_script",
    request=MediaScriptRequest,
    permission="external",
    cost="none",
    writes=(),
    gate="media_script",
    gate_label="沙箱执行媒体脚本",
    summarize=_summarize_media_script,
    execute=_execute_media_script,
    validate=_validate_media_script,
))


class DubSubtitlesRequest(CardRequest):
    """`dub_subtitles` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    sequence_id: str
    clip_ids: Any = None
    track_id: str | None = None
    match_duration: Any = None
    line: str | None = None
    voice_id: str | None = None
    engine: str | None = None
    engine_voice: str | None = None
    model: str = ""
    connection: str = ""
    speed: float = Field(default=1.0, ge=0.25, le=3.0)
    original_audio: str | None = None


confirmable_tool(ConfirmableTool(
    name="dub_subtitles",
    request=DubSubtitlesRequest,
    permission="ai-cost",
    cost="ai",
    #: 只起配音任务;时间线、素材由任务做完时刷新
    writes=(),
    summarize=_summarize_dub_subtitles,
    execute=_execute_dub_subtitles,
    validate=_validate_dub_subtitles,
    capability="speech",
))


class SeparateAudioRequest(CardRequest):
    """`separate_audio` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    asset_id: str
    engine: str | None = None


confirmable_tool(ConfirmableTool(
    name="separate_audio",
    request=SeparateAudioRequest,
    permission="render-cost",
    cost="render",
    #: 只起任务
    writes=(),
    capability="audio_separation",
    summarize=_summarize_separate_audio,
    execute=_execute_separate_audio,
    validate=_validate_separate_audio,
))


class DenoiseAudioRequest(CardRequest):
    """`denoise_audio` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    asset_id: str
    engine: str | None = None
    strength: str | None = None


confirmable_tool(ConfirmableTool(
    name="denoise_audio",
    request=DenoiseAudioRequest,
    permission="render-cost",
    cost="render",
    #: 只起任务
    writes=(),
    capability="audio_denoise",
    summarize=_summarize_denoise_audio,
    execute=_execute_denoise_audio,
    validate=_validate_denoise_audio,
))


class BeautifyVideoRequest(CardRequest):
    """`beautify_video` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    asset_id: str
    strength: str | None = None


confirmable_tool(ConfirmableTool(
    name="beautify_video",
    request=BeautifyVideoRequest,
    permission="render-cost",
    cost="render",
    #: 只起任务
    writes=(),
    summarize=_summarize_beautify_video,
    execute=_execute_beautify_video,
    validate=_validate_beautify_video,
))


def _validate_import_from_url(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    from app.domain import browser as browser_domain

    url = str(payload.get("url") or "").strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        raise ConfirmationError("confirmErr_browserHttpOnly")
    if str(payload.get("kind") or "video") not in ("video", "audio"):
        raise ConfirmationError("urlImportErr_badKind")
    profile_id = str(payload.get("profile_id") or "").strip()
    if profile_id:
        try:
            profile = browser_domain.get_profile(db, workspace_id, profile_id)
        except browser_domain.BrowserDomainError as exc:
            raise ConfirmationError(str(exc)) from exc
        # 卡上要点名借的是哪个登录身份(摘要拿不到库里的名字)。
        payload["profile_name"] = profile.name


def _summarize_import_from_url(db: Session, payload: dict[str, Any]) -> Summary:
    name = str(payload.get("profile_name") or payload.get("profile_id") or "").strip()
    return "confirm_importFromUrl", {
        "url": str(payload.get("url") or ""),
        "kind": fragment("confirm_importAudio" if payload.get("kind") == "audio" else "confirm_importVideo"),
        "login": fragment("confirm_importWithProfile", name=name) if name else "",
    }


def _execute_import_from_url(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    from app.domain import sharing

    payload = confirmation.payload
    profile_id = str(payload.get("profile_id") or "").strip()
    try:
        # 借登录态是用档案主人的身份:批准的人自己得能用这个档案,别人的私有档案在这里被拒(见 browser.usable_profile)。
        job = start_url_import(
            db,
            workspace_id=confirmation.workspace_id,
            project_id=None,
            items=[{"url": str(payload["url"]), "title": ""}],
            kind=str(payload.get("kind") or "video"),
            created_by=actor,
            profile_id=profile_id or None,
        )
    except (UrlImportError, sharing.NotUsableError) as exc:
        raise ConfirmationError(str(exc)) from exc
    return {"job_id": job.id}


class ImportFromUrlRequest(CardRequest):
    """`import_from_url` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    url: str
    kind: str | None = None
    profile_id: str | None = None


confirmable_tool(ConfirmableTool(
    name="import_from_url",
    request=ImportFromUrlRequest,
    permission="external",
    cost="none",
    #: 只起任务
    writes=(),
    summarize=_summarize_import_from_url,
    execute=_execute_import_from_url,
    validate=_validate_import_from_url,
))


class GrabVideoFrameRequest(CardRequest):
    """`grab_video_frame` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    asset_id: str
    at: float | None = None


confirmable_tool(ConfirmableTool(
    name="grab_video_frame",
    request=GrabVideoFrameRequest,
    permission="render-cost",
    cost="render",
    writes=("assets",),
    summarize=_summarize_grab_video_frame,
    execute=_execute_grab_video_frame,
    validate=_validate_grab_video_frame,
))


class ClipMediaRequest(CardRequest):
    """`clip_media` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    asset_id: str
    last_seconds: float | None = None
    start: float | None = None
    end: float | None = None


confirmable_tool(ConfirmableTool(
    name="clip_media",
    request=ClipMediaRequest,
    permission="render-cost",
    cost="render",
    #: 只起任务
    writes=(),
    summarize=_summarize_clip_media,
    execute=_execute_clip_media,
    validate=_validate_clip_media,
))


def _validate_extract_audio(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    asset = db.get(Asset, str(payload.get("asset_id") or ""))
    if asset is None or asset.workspace_id != workspace_id:
        raise ConfirmationError("confirmErr_assetNotInWorkspace")
    if asset.kind != "video":
        raise ConfirmationError("audioErr_extractNeedsVideo")


def _summarize_extract_audio(db: Session, payload: dict[str, Any]) -> Summary:
    return "confirm_extractAudio", {}


def _execute_extract_audio(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload
    asset = db.get(Asset, str(payload["asset_id"]))
    if asset is None or asset.workspace_id != confirmation.workspace_id:
        raise ConfirmationError("confirmErr_assetNotFound")
    try:
        made = extract_audio_asset(db, asset)
    except AudioExtractError as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc
    return {"asset_id": made.id, "source_asset_id": asset.id}


class ExtractAudioRequest(CardRequest):
    """`extract_audio` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    asset_id: str


confirmable_tool(ConfirmableTool(
    name="extract_audio",
    request=ExtractAudioRequest,
    permission="render-cost",
    cost="render",
    writes=("assets",),
    summarize=_summarize_extract_audio,
    execute=_execute_extract_audio,
    validate=_validate_extract_audio,
))


class ConvertVideoToGifRequest(CardRequest):
    """`convert_video_to_gif` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    asset_id: str
    fps: int | None = None
    width: int | None = None
    start: float | None = None
    duration: float | None = None


confirmable_tool(ConfirmableTool(
    name="convert_video_to_gif",
    request=ConvertVideoToGifRequest,
    permission="render-cost",
    cost="render",
    #: 只起任务
    writes=(),
    summarize=_summarize_convert_video_to_gif,
    execute=_execute_convert_video_to_gif,
    validate=_validate_convert_video_to_gif,
))


class ScrubVideoMetadataRequest(CardRequest):
    """`scrub_video_metadata` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    asset_id: str
    provenance: Any = None


confirmable_tool(ConfirmableTool(
    name="scrub_video_metadata",
    request=ScrubVideoMetadataRequest,
    #: 不花钱,但会**多出一份**素材(整份写一遍)。撤得回:删掉那份产出就回去了,所以是 edit。
    permission="edit",
    cost="none",
    #: 只起任务,产出的登记由任务那一侧按 `JobKind.affects` 刷新。
    writes=(),
    summarize=_summarize_scrub_video_metadata,
    execute=_execute_scrub_video_metadata,
    validate=_validate_scrub_video_metadata,
))


class SplitImageGridRequest(CardRequest):
    """`split_image_grid` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    asset_id: str
    grid: str | None = None
    trim_gutter: bool | None = None


confirmable_tool(ConfirmableTool(
    name="split_image_grid",
    request=SplitImageGridRequest,
    permission="edit",
    cost="none",
    writes=("assets",),
    summarize=_summarize_split_image_grid,
    execute=_execute_split_image_grid,
    validate=_validate_split_image_grid,
))


class CropImageRequest(CardRequest):
    """`crop_image` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    asset_id: str
    x: float | None = None
    y: float | None = None
    width: float | None = None
    height: float | None = None


confirmable_tool(ConfirmableTool(
    name="crop_image",
    request=CropImageRequest,
    permission="edit",
    cost="none",
    writes=("assets",),
    summarize=_summarize_crop_image,
    execute=_execute_crop_image,
    validate=_validate_crop_image,
))


class CreateMaskRequest(CardRequest):
    """`create_mask` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    asset_id: str
    source: str | None = None
    threshold: float | None = None
    invert: bool | None = None
    grow: int | None = None
    feather: float | None = None


confirmable_tool(ConfirmableTool(
    name="create_mask",
    request=CreateMaskRequest,
    permission="edit",
    cost="none",
    #: 产出是**新的一份**素材,原素材一个字节都不动。
    writes=("assets",),
    summarize=_summarize_create_mask,
    execute=_execute_create_mask,
    validate=_validate_create_mask,
))


class ReparseDocumentRequest(CardRequest):
    """`reparse_document` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    asset_id: str
    parser: str


confirmable_tool(ConfirmableTool(
    name="reparse_document",
    request=ReparseDocumentRequest,
    permission="edit",
    cost="none",
    #: 那份文档当场变成「解析中」
    writes=("assets",),
    capability="document_parse",
    summarize=_summarize_reparse_document,
    execute=_execute_reparse_document,
    validate=_validate_reparse_document,
))
