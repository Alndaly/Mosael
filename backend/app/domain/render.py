from __future__ import annotations

import errno
import logging
import shutil
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.unit_of_work import unit_of_work
from app.core.i18n import tr
from app.domain.jobs import (
    RENDER_SLOTS,
    dispatch_job,
    say,
    create_job,
    emit_job_event,
    finish_job,
    register_job_child,
    unregister_job_child,
)
from app.db.models import Asset, Clip, Font, Job, Lut, Sequence, Track
from app.domain.assets.importer import register_file_asset
from app.domain.assets.lineage import EXPORT, FRAME, derived
from app.domain.export_presets import QUALITY_PRESETS, RESOLUTION_PRESETS
from app.media.paths import resolve_key
from app.media.scratch import EXPORT as EXPORT_SCRATCH, scratch_dir
from app.media.credits import stock_credits
from app.media.export_checks import check_export
from app.media import looks
from app.media.film.page import ensure_film_can_be_drawn
from app.media.film.render import (
    PHASE_ENCODE,
    PHASE_FALLBACK,
    PHASE_FINALIZE,
    PHASE_PREPARE,
    PHASE_REENCODE,
    RenderProgress,
    RenderWatch,
    render_film,
)
from app.media.film.stills import render_still
from app.media.film.work import RenderExecutionError
from app.media.render_plan import (
    FilmAsset,
    OutputSettings,
    PictureSource,
    RenderPlan,
    RenderPlanError,
    build_render_plan,
    clip_end,
    heard_clips,
)
from app.media.scene import is_visual_clip, text_layers
from app.media.video_encoding import audio_bitrate_kbps, target_bitrate_kbps
from app.domain.assets import lineage


logger = logging.getLogger(__name__)

#: 渲染完成后、写成功结果前的扩展钩子(分析域登记语义视觉质检;render 不认识分析域,避免包循环)。
_export_review_hooks: list[Callable[[Session, Asset, str | None], dict[str, Any] | None]] = []


def add_export_review(hook: Callable[[Session, Asset, str | None], dict[str, Any] | None]) -> None:
    if hook not in _export_review_hooks:
        _export_review_hooks.append(hook)


def _run_export_review(db: Session, asset: Asset, actor: str | None) -> dict[str, Any] | None:
    for hook in list(_export_review_hooks):
        try:
            result = hook(db, asset, actor)
        except Exception as exc:  # noqa: BLE001 质检失败不能把已导出的成片判失败
            logger.warning("export visual review failed for %s: %s", asset.id, exc)
            result = {"status": "error", "error": str(exc)[:300]}
        if result is not None:
            return result
    return None


def resolve_export_output(sequence: Sequence, export_params: dict | None) -> OutputSettings:
    """把导出参数(对话框可调,全部可省略,几档见 export_presets)落成输出设置。"""
    chosen = export_params or {}
    width, height, fps = sequence.width, sequence.height, sequence.fps
    short_side = min(width, height)
    target_short = RESOLUTION_PRESETS.get(str(chosen.get("resolution") or ""))
    if target_short and target_short < short_side:
        # 等比缩放到目标短边(偶数对齐)。
        scale = target_short / short_side
        width, height = (max(2, round(side * scale / 2) * 2) for side in (width, height))
    if chosen.get("fps"):
        fps = max(1.0, min(120.0, float(chosen["fps"])))
    crf, encode_preset = QUALITY_PRESETS.get(str(chosen.get("quality") or ""), QUALITY_PRESETS["standard"])
    return OutputSettings(
        width=width, height=height, fps=fps, crf=crf, encode_preset=encode_preset,
        loudnorm=bool(chosen.get("loudness_normalize")), container=str(chosen.get("format") or "mp4"),
    )


def build_plan_for_sequence(db: Session, sequence_id: str, export_params: dict | None = None) -> RenderPlan:
    """时间线 → 一次导出要做什么。做不了的(素材没了、调色文件没了、时间线是空的)在这里抛,不等任务跑起来。"""
    sequence = db.scalar(
        select(Sequence).where(Sequence.id == sequence_id).options(selectinload(Sequence.tracks).selectinload(Track.clips))
    )
    if sequence is None:
        raise LookupError("Sequence not found")
    _refuse_offline_clips(sequence)
    assets = _timeline_assets(db, sequence)
    tracks = [_track_view(track) for track in sequence.tracks]
    picture = _picture_source(db, sequence, tracks, assets)
    texts = text_layers(tracks)
    heard = heard_clips(tracks, assets)
    output = resolve_export_output(sequence, export_params)
    #: 成片里用了 AI 生成 / 合成的素材就加标识(ADR 0028 §5):**隐式的总写**(不影响画面,没有关掉的理由),
    #: 画面上的「AI 生成」**只在导出时明确打开才画**(默认关,见 ADR 0028 后续修正 2026-10-06)。听得见的才算:静音的音频片段不进成片。
    generated = ai_generated_assets(db, {*picture.assets, *(one.clip["asset_id"] for one in heard)})
    return build_render_plan(
        sequence_id=sequence.id,
        revision=sequence.revision,
        output=replace(output, metadata=aigc_metadata(sequence)) if generated else output,
        picture=picture,
        shown=[*picture.clips(), *(clip for clip in [*texts.titles, *texts.subtitles] if (clip["text_override"] or "").strip())],
        heard=heard,
        ai_label=tr("exportAiLabelText") if generated and (export_params or {}).get("ai_label") is True else "",
    )


def _refuse_offline_clips(sequence: Sequence) -> None:
    """**脱机片段挡在导出之前。** 素材被删掉之后,引用它的片段既不是画面片段(查不到 kind)也不是文字片段(没有
    text_override),后面每一条筛选都会把它漏掉 —— 于是导出静默地少一段,等发出去才发现。时间线上它是看得见的
    红色占位,导出时也必须看得见。"""
    offline = [clip for track in sequence.tracks for clip in track.clips if clip.offline]
    if not offline:
        return
    names = sorted({str((clip.offline_asset or {}).get("name") or "?") for clip in offline})
    raise RenderPlanError(
        f"有 {len(offline)} 个片段的素材已被删除({'、'.join(names[:3])}"
        f"{' 等' if len(names) > 3 else ''}):请先把这些片段从时间线上删掉,或换上别的素材。"
    )


def _timeline_assets(db: Session, sequence: Sequence) -> dict[str, FilmAsset]:
    """时间线上引用到的每一份素材。"""
    used = {clip.asset_id for track in sequence.tracks for clip in track.clips if clip.asset_id}
    found = {asset.id: asset for asset in db.scalars(select(Asset).where(Asset.id.in_(used)))} if used else {}
    for track in sequence.tracks:
        for clip in track.clips:
            if clip.asset_id and (clip.asset_id not in found or not found[clip.asset_id].file_key):
                raise RenderPlanError(f"Clip {clip.id} references an asset without a file")
    return {asset.id: FilmAsset(kind=asset.kind, file_key=asset.file_key) for asset in found.values()}


#: 画法要看片段的这几项。和接口的 ClipOut 同名同义。
_CLIP_FIELDS = (
    "id", "asset_id", "timeline_start", "src_in", "src_out", "speed", "gain", "muted", "text_override", "effects", "transform",
)
_TRACK_FIELDS = ("id", "kind", "position", "muted", "hidden", "solo", "duck")


def _track_view(track: Track) -> dict[str, Any]:
    """轨道和它的片段,形状和剪辑台从接口读到的一样 —— 导出页拿到的就是它。"""
    clips = [{field: getattr(clip, field) for field in _CLIP_FIELDS} for clip in track.clips]
    return {**{field: getattr(track, field) for field in _TRACK_FIELDS}, "clips": clips}


def _picture_source(db: Session, sequence: Sequence, tracks: list[dict[str, Any]], assets: dict[str, FilmAsset]) -> PictureSource:
    kinds = {asset_id: asset.kind for asset_id, asset in assets.items()}
    pictures = [clip for track in tracks if track["kind"] == "video" for clip in track["clips"] if is_visual_clip(clip, kinds)]
    _refuse_unknown_looks(pictures)
    styles = [sequence.subtitle_style or {}, *((clip["effects"] or {}).get("text_style") or {} for clip in text_layers(tracks).titles)]
    return PictureSource(
        sequence={
            "width": sequence.width, "height": sequence.height, "reframe": sequence.reframe or {},
            "subtitle_style": sequence.subtitle_style or {}, "tracks": tracks,
        },
        assets={clip["asset_id"]: assets[clip["asset_id"]] for clip in pictures},
        luts=_used_luts(db, pictures),
        fonts=_used_fonts(db, sequence.workspace_id, styles),
    )


def _refuse_unknown_looks(pictures: list[dict[str, Any]]) -> None:
    for clip in pictures:
        look = str(((clip["effects"] or {}).get("look") or {}).get("id") or "")
        if look and looks.catalog().get(look) is None:
            raise RenderPlanError(f"Clip {clip['id']} uses an unknown look {look!r}")


def _used_luts(db: Session, pictures: list[dict[str, Any]]) -> dict[str, str]:
    """这些片段用到的调色文件:id → file_key。找不到的在这里说,不让片段悄悄以没调过的样子进成片。"""
    asked = {str((clip["effects"] or {}).get("color", {}).get("lut") or ""): clip["id"] for clip in pictures}
    asked.pop("", None)
    found = {lut.id: lut.file_key for lut in db.scalars(select(Lut).where(Lut.id.in_(asked)))} if asked else {}
    for lut, clip_id in asked.items():
        if lut not in found:
            raise RenderPlanError(f"Clip {clip_id} references an unknown LUT {lut!r}")
    return found


def _used_fonts(db: Session, workspace_id: str, styles: list[dict[str, Any]]) -> dict[str, str]:
    """这几种样式用到的上传字体:字族名 → file_key。文件不在的不算 —— 预览里它也是换成后备字体。"""
    ids = {str(style.get("font_id") or "") for style in styles} - {""}
    fonts = db.scalars(select(Font).where(Font.id.in_(ids), Font.workspace_id == workspace_id)) if ids else []
    return {font.family: font.file_key for font in fonts if resolve_key(font.file_key).is_file()}


#: 由数字人片段拼接出来的素材(如「译配对口型」把几块改口型结果接成的整段):它不是任何一条生成记录的产出,
#: 生成记录认不出它,登记时就标上这个来源。
DIGITAL_HUMAN_SOURCE = "digital_human"


def ai_generated_assets(db: Session, asset_ids: set[str]) -> set[str]:
    """这几份素材里哪些是 AI 生成 / 合成的 —— 成片里有它们,导出就加显式与隐式标识。

    《人工智能生成合成内容标识办法》管的是 AI 生成合成的文本、图片、音频、视频,《深度合成管理规定》第十七条
    点名了合成人声、仿声、人脸生成与操控 —— 不只数字人。此前只认数字人(生成时带驱动音频),文生 / 图生视频、
    AI 图片、AI 配音进了成片什么标识都没有。

    判据只有一份:素材登记时定下、顺着出处继承的 ai_generated(assets/lineage)。时间线上片段的「AI」角标、
    导出对话框里那个开关出不出现,看的也是它 —— 两边各认各的,就会出现「角标亮着、成片没标」。"""

    return lineage.ai_generated_assets(db, asset_ids)


def aigc_metadata(sequence: Sequence) -> tuple[tuple[str, str], ...]:
    """隐式标识:写进成片元数据的 AIGC 字段(《人工智能生成合成内容标识办法》第五条、GB 45438 的字段名)。
    ProduceID 是这条时间线和它的修订 —— 能对回是哪一次导出。

    **写在 MP4 的标准键里**(comment / description,iTunes 那组原子),不用自定义键:自定义键要
    `use_metadata_tags` 写成 mdta,而平台转码、用户自己 `ffmpeg -c copy` 一遍,mdta 里认不出的键直接丢
    (审查实测 remux 之后 AIGC 没了,只剩 comment)。comment 在 MP4、MOV 的 remux 和重编码后都还在 ——
    机读的那份 JSON 就放在它里面,外层包一个 "AIGC" 键,字段名不丢;description 放一句人读得懂的话。"""
    import json

    label = {"Label": "1", "ContentProducer": "Mosael", "ProduceID": f"{sequence.id}:{sequence.revision}",
             "ReservedCode1": "", "ContentPropagator": "", "PropagateID": "", "ReservedCode2": ""}
    return (("comment", json.dumps({"AIGC": label}, ensure_ascii=False, separators=(",", ":"))),
            ("description", "Contains AI-generated content (AIGC) · Mosael"))


def grab_sequence_frame(db: Session, sequence_id: str, at: float, *, created_by: str | None) -> Asset:
    """把时间线在 `at` 处的合成画面存成一份新素材。

    **同步返回** —— 画一帧只要两三秒;为它铺一套任务/进度,用户看到的只是一个多余的转圈。而**导出成片是任务**,因为那要几十秒到几分钟。

    产出走 register_file_asset(和渲染成片、AI 生成、配音同一条入库路),所以缩略图、探测、
    代理这些一样也不会少。
    """

    #: 取出来的这一帧是**素材**,不是要发布的成片:不画「AI 生成」标识 —— 片头 3 秒里取一帧,左上角就是一块大字。
    #: 它含不含 AI 由出处记着(lineage,登记时继承),拿它再导出的时候标识照加。
    plan = build_plan_for_sequence(db, sequence_id, {"ai_label": False})
    sequence = db.get(Sequence, sequence_id)
    assert sequence is not None
    with tempfile.TemporaryDirectory(prefix="mosael-still-") as tmp:
        target = Path(tmp) / "frame.jpg"
        render_still(plan, resolve_key, target, at)
        return register_file_asset(
            db,
            workspace_id=sequence.workspace_id,
            project_id=sequence.project_id,
            source_path=target,
            #: 名字带上时间 —— 从同一条时间线取三帧,光看「xxx 的帧」分不出哪张是哪张。
            name=f"{sequence.name} · {at:.1f}s",
            source="generated",
            derived_from=derived(FRAME, *_sources_at(plan, at)),
        )


def _sources_at(plan: RenderPlan, at: float) -> list[str]:
    """`at` 这一刻画面上看得见的素材(取当前帧的出处)。"""
    return list(dict.fromkeys(clip["asset_id"] for clip in plan.picture.clips() if clip["timeline_start"] <= at < clip_end(clip)))


def start_export(db: Session, sequence_id: str, export_params: dict | None = None, *, created_by: str | None) -> Job:
    """做不了的在建任务之前就说;能做就建一条导出任务,在后台线程里画。"""
    plan = build_plan_for_sequence(db, sequence_id, export_params)
    if not plan.output.audio_only:
        ensure_film_can_be_drawn()
    sequence = db.get(Sequence, sequence_id)
    assert sequence is not None
    job = create_job(
        db,
        workspace_id=sequence.workspace_id,
        kind="render",
        created_by=created_by,
        payload={
            "sequence_id": sequence_id,
            "subject": sequence.name,
            "sequence_revision": plan.sequence_revision,
            "render_plan_hash": plan.render_plan_hash,
            **({"export_params": export_params} if export_params else {}),
        },
        message="Export queued",
    )
    # 「怎么跑」在这里,「由谁跑」是任务总线的决定:render 翻成 external 模式时
    # (MOSAEL_EXTERNAL_JOB_KINDS=render),任务留在 queued 等外部 worker 认领,本函数不变。
    job_id = job.id
    dispatch_job(db, job, lambda: _run_export(job_id, plan))
    return job


def _run_export(job_id: str, plan: RenderPlan) -> None:
    """Take an admission slot before touching the database — see run_job_guarded(派发处已经替它套上了兜底)."""
    with RENDER_SLOTS:
        _run_export_body(job_id, plan)


def _format_eta(seconds: float) -> str:
    """预计剩余时间的中文速写:'8 秒' / '1 分 20 秒' / '1 时 5 分'。"""
    total = max(0, int(round(seconds)))
    if total < 60:
        return f"{total} 秒"
    minutes, secs = divmod(total, 60)
    if minutes < 60:
        return f"{minutes} 分 {secs} 秒" if secs else f"{minutes} 分"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} 时 {minutes} 分"


def _export_message(phase: str, prog: RenderProgress | None) -> str:
    """按阶段(+编码时的速度/ETA)组织用户可感知的中文进度文案。"""
    if phase == PHASE_PREPARE:
        return "准备导出…"
    if phase == PHASE_REENCODE:
        return "浏览器直接编码不可用,已转常规编码…"
    if phase == PHASE_FALLBACK:
        return "硬件编码不可用,已转软件编码…"
    if phase == PHASE_FINALIZE:
        return "封装文件…"
    # PHASE_ENCODE
    bits = ["编码中"]
    if prog is not None:
        if prog.speed:
            bits.append(f"{prog.speed:.1f}x")
        if prog.eta_seconds is not None:
            bits.append(f"约剩 {_format_eta(prog.eta_seconds)}")
    return " · ".join(bits) if len(bits) > 1 else "编码中…"


def _deleted_since_queued(db: Session, plan: RenderPlan) -> list[str]:
    """计划里用到、而此刻库里已经没有的素材的名字。素材删了,时间线上那几段留着脱机占位,名字记在占位上
    (见 assets.deletion、sequences.offline);找不到就用 id 的头几位。"""
    ids = plan.asset_ids()
    if not ids:
        return []
    present = set(db.scalars(select(Asset.id).where(Asset.id.in_(ids))))
    gone = [one for one in ids if one not in present]
    if not gone:
        return []
    names: dict[str, str] = {}
    for snapshot in db.scalars(
        select(Clip.offline_asset).where(Clip.sequence_id == plan.sequence_id, Clip.asset_id.is_(None))
    ):
        snapshot = snapshot or {}
        if snapshot.get("asset_id") in gone and snapshot.get("name"):
            names[snapshot["asset_id"]] = str(snapshot["name"])
    return [names.get(one) or one[:8] for one in gone]


def _deleted_message(names: list[str]) -> str:
    listed = "」「".join(names[:3]) + (f"」等 {len(names)} 份" if len(names) > 3 else "」")
    return (f"素材「{listed}在导出排队期间被删除了。时间线上用到它的那几段现在是「素材已删除」的占位:"
            "换上别的素材或者删掉那几段,再导出。")


#: 估成片多大时多留的余量:封装、音轨、码率波动。
_EXPORT_SIZE_MARGIN = 1.25


def export_size_estimate(plan: RenderPlan) -> int:
    """这次导出大概要多少字节:目标码率 × 时长(视频;只导出声音时没有)+ 声音的码率,再留余量。只用来判盘够不够。"""
    video_kbps = 0 if plan.output.audio_only else target_bitrate_kbps(plan.output)
    seconds = max(float(plan.timeline_duration or 0.0), 0.0)
    return int((video_kbps + audio_bitrate_kbps(plan.output.container)) * 1000 / 8 * seconds * _EXPORT_SIZE_MARGIN)


def _not_enough_disk(target_dir: Path, needed: int) -> str | None:
    """数据目录所在的盘放不下这次导出时,给人看的那句话;放得下是 None。"""
    free = shutil.disk_usage(target_dir).free
    if free >= needed:
        return None
    return (f"磁盘空间不够:这次导出估计要 {needed / 1_073_741_824:.1f} GB,数据目录所在的盘只剩 "
            f"{free / 1_073_741_824:.1f} GB。腾出空间后再导出。")


def _run_export_body(job_id: str, plan: RenderPlan) -> None:
    with unit_of_work() as db:
        job = db.get(Job, job_id)
        if job is None:
            return
        if not finish_job(db, job, status="running"):
            return
        say(job, _export_message(PHASE_PREPARE, None))
        emit_job_event(db, job.id, "job.running", {"render_plan_hash": plan.render_plan_hash})
        # 「在导出」先落库:编码要几十秒到几分钟,界面要马上看得到;也把 finish_job 拿的写锁放掉。
        db.commit()
        started = time.monotonic()
        #: 成片先写在暂存目录(和素材库同一块盘),编完**搬**进素材库,不再复制一份;进程中途没了,下次启动清掉
        #: (见 media/scratch)。此前写在 <数据目录>/exports,编完再整份复制进素材库:几个 GB 的成片要占两倍的盘,复制到
        #: 一半盘满,刚编完的成片在 finally 里被删掉;后端在导出中途被杀,半截文件永远留在那里(MED-6)。
        #: 也在「真开始了」之后才建,紧挨着删它的那个 try:此前建在最前面,排队时就被取消(或任务已被删)的从上面返回,
        #: 每次在 tmp/export 下留一个空目录,只等下次启动才清。
        workdir = scratch_dir(EXPORT_SCRATCH)
        #: 扩展名就是用户选的格式 —— 素材库按它认种类(mp3 是音频),下载 / 另存的文件名和类型也跟着它走。
        #: 在「真开始了」之后才读计划:排队时就被取消的任务从这里之前就返回了,不碰计划。
        output_path = workdir / f"{job_id}.{plan.output.container}"

        phase = PHASE_PREPARE
        last_fraction = -1.0
        last_write = 0.0

        def write_progress(fraction: float | None, message: str) -> None:
            with unit_of_work() as progress_db:
                progress_job = progress_db.get(Job, job_id)
                if progress_job is not None and finish_job(progress_db, progress_job, status="running"):
                    if fraction is not None:
                        progress_job.progress = round(fraction, 4)
                    say(progress_job, message)

        def on_phase(name: str) -> None:
            nonlocal phase, last_fraction
            phase = name
            if name in (PHASE_FALLBACK, PHASE_REENCODE):
                # 切换编码方式后从头再来:进度条明确回退到 0 并说明原因,而不是无声归零让人以为卡死。
                last_fraction = -1.0
                with unit_of_work() as fb_db:
                    fb_job = fb_db.get(Job, job_id)
                    if fb_job is not None and finish_job(fb_db, fb_job, status="running"):
                        fb_job.progress = 0.0
                        say(fb_job, _export_message(name, None))
                        emit_job_event(fb_db, job_id, "job.encode_fallback", {})
            elif name == PHASE_FINALIZE:
                write_progress(0.99, _export_message(name, None))
            else:
                write_progress(None, _export_message(name, None))

        def on_progress(prog: RenderProgress) -> None:
            nonlocal last_fraction, last_write
            now = time.monotonic()
            # 至少涨 1.5% 或过去 1 秒才落库:既不每秒多写,又让 ETA/速度保持新鲜。
            if prog.fraction - last_fraction < 0.015 and now - last_write < 1.0:
                return
            last_fraction = prog.fraction
            last_write = now
            write_progress(prog.fraction, _export_message(PHASE_ENCODE, prog))

        try:
            #: 计划在建任务时就定死了;排队那一阵(两个导出名额都占着)素材可能被删掉。不先查的话 ffmpeg 打不开文件,
            #: 用户看到的是「文件可能损坏或未录制完整」,去检查一个其实已经删掉的文件(MED-8)。
            gone = _deleted_since_queued(db, plan)
            if gone:
                if finish_job(db, job, status="failed", message="jobMsg_renderFailed", error=_deleted_message(gone)):
                    emit_job_event(db, job.id, "job.failed", {"reason": "asset_deleted"})
                return
            shortage = _not_enough_disk(workdir, export_size_estimate(plan))
            if shortage is not None:
                if finish_job(db, job, status="failed", message="jobMsg_renderFailed", error=shortage):
                    emit_job_event(db, job.id, "job.failed", {"reason": "disk_full"})
                return
            render_film(plan, resolve_key, output_path, RenderWatch(
                on_phase=on_phase, on_progress=on_progress, on_start=lambda work: register_job_child(job_id, work),
            ))
            # Cancelling kills the render, which makes it raise below — but a
            # cancellation landing just as it finished would otherwise be overwritten here, and
            # the export the user stopped would appear in their library as a succeeded job.
            if not finish_job(db, job, status="running"):
                return
            say(job, "jobMsg_renderFinishing")
            # 「封装 / 入库中」先落库再登记(探测、缩略图、波形要几秒),这期间不攥着写锁。
            db.commit()
            sequence = db.get(Sequence, plan.sequence_id)
            try:
                check = check_export(output_path, audio_only=plan.output.audio_only).as_result()
            except Exception as exc:  # 自检是结论,不是导出的一部分:它自己坏了不能把成片判失败
                check = {"decode_ok": False, "summary": "自检没跑起来", "error": str(exc)[:300]}
                logger.warning("export self-check failed for %s: %s", output_path, exc)
            credit_assets = db.scalars(
                select(Asset).where(Asset.id.in_(plan.asset_ids()))
            )
            credits = stock_credits(credit_assets)
            asset = register_file_asset(
                db,
                workspace_id=job.workspace_id,
                project_id=sequence.project_id if sequence else None,
                source_path=output_path,
                name=f"{sequence.name if sequence else 'Sequence'} · Export r{plan.sequence_revision}",
                #: 成片的出处是它用到的每一份素材 —— 其中有 AI 内容的,成片也含 AI 内容(导出再拿去剪、再导出,照样认得出)。
                derived_from=derived(EXPORT, *plan.asset_ids()),
                move=True,
                #: 用户选的就是 mov:别再像导入录屏那样原样换成 mp4,不然下载回来的又是 mp4。
                repackage=False,
            )
            semantic_qa = _run_export_review(db, asset, job.created_by)
            if finish_job(
                db,
                job,
                status="succeeded",
                progress=1.0,
                message="jobMsg_renderDone",
                result={
                    "asset_id": asset.id,
                    "check": check,
                    **({"semantic_qa": semantic_qa} if semantic_qa is not None else {}),
                    "review": {
                        "review_export": {"asset_id": asset.id},
                        "preview_frames": {"asset_id": asset.id},
                        "probe_media": {"asset_id": asset.id},
                    },
                    **({"credits": credits} if credits else {}),
                },
            ):
                emit_job_event(db, job.id, "job.succeeded", {"asset_id": asset.id})
                size_mb = (asset.media_info or {}).get("size", 0) / 1_048_576
                logger.info(
                    "export job %s finished in %.1fs (%.1f MB) → asset %s",
                    job_id,
                    time.monotonic() - started,
                    size_mb,
                    asset.id,
                )
        except RenderExecutionError as exc:
            # A cancelled render fails because we killed ffmpeg; finish_job keeps the
            # cancellation's own message rather than relabelling it "导出失败".
            if not finish_job(db, job, status="failed", message="jobMsg_renderFailed", error=_export_failure(db, job.workspace_id, exc)):
                unregister_job_child(job_id)
                return
            emit_job_event(db, job.id, "job.failed", {"stderr_tail": exc.stderr_tail, "render_plan_hash": plan.render_plan_hash})
        except Exception as exc:  # defensive: a worker thread must never die silently
            out_of_space = isinstance(exc, OSError) and exc.errno == errno.ENOSPC
            error = tr("renderErr_diskFull") if out_of_space else str(exc)[:500]
            if finish_job(db, job, status="failed", message="jobMsg_renderFailed", error=error):
                emit_job_event(db, job.id, "job.failed", {})
        finally:
            # The registry must not outlive the run, or a later cancel would kill a dead
            # process handle — or worse, a recycled one.
            unregister_job_child(job_id)
            # ffmpeg 写的那个文件是**中转**:成功时它已经搬进了素材库,失败和取消时它是个半截。都不该留下。
            shutil.rmtree(workdir, ignore_errors=True)


def _export_failure(db: Session, workspace_id: str, exc: RenderExecutionError) -> str:
    """导出没成时给用户看的那句话。素材读不了的话,说它在素材库里叫什么 —— 渲染那边只知道存盘的文件名。"""
    name = str(exc.params.get("name", ""))
    if exc.key != "renderErr_unreadableSource" or not name:
        return str(exc)
    title = db.scalar(select(Asset.name).where(Asset.workspace_id == workspace_id, Asset.file_key.endswith(name, autoescape=True)).limit(1))
    return tr(exc.key, name=title or name)


__all__ = [
    "build_plan_for_sequence",
    "start_export",
]
