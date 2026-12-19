"""时间线编辑操作表:唯一那张编辑操作表,以及按表派发的那一层。算子本身住在各子模块,调用方直接从那里取。

算子按职责住在同包的子模块里:放置(placement)、轨道(tracks)、文本与字幕(text)、
片段属性(clip_properties)、切分(cutting),共用底座在 _timeline。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Clip, Sequence, SequenceOperation
from app.domain.sequences.clip_properties import (
    apply_motion_preset,
    detach_clip_audio,
    patch_clip_effects,
    set_clip_effects,
    set_clip_gain,
    set_clip_speed,
    set_clip_transform,
    set_sequence_reframe,
)
from app.domain.sequences.coverage import clip_end
from app.domain.sequences.cutting import cut_clip_range, cut_clip_ranges_batch, split_clip
from app.domain.sequences.group_animation import animate_group
from app.domain.sequences.errors import SequenceDomainError
from app.domain.sequences.media_swap import replace_clip_media
from app.domain.sequences.placement import (
    delete_clip,
    duplicate_clips,
    insert_clip,
    move_clip,
    move_clips_batch,
    ripple_delete_clip,
    trim_clip,
)
from app.domain.sequences.text import (
    generate_subtitles,
    insert_text_clip,
    mark_illustration,
    set_clip_text,
    set_clip_texts_batch,
    set_subtitle_style,
    subtitles_to_titles,
)
from app.domain.sequences.tracks import add_track, remove_track, set_track_state
from app.domain.sequences import history, op_args

__all__ = [
    "EDIT_OP_KINDS",
    "apply_edit_operations",
    "edit_operation_usage",
    "normalized_edit_operations",
    "parse_edit_operations",
]


#: 一组时间线操作的种类。**这是"能对时间线做什么"的清单**,不是某一个界面的清单 ——
#: 智能体的 edit_timeline、工作流的时间线节点、将来任何别的入口,认的都是这一份。
#: **「能对时间线做什么」的唯一那份数据。**
#:
#: 智能体的 `edit_timeline`、工作流的时间线节点、将来任何别的入口,认的都是这一份;
#: `EDIT_OP_KINDS` 和派发都从它算出来,所以**两者不可能漂**。
#:
#: 此前清单和派发是两份手写的元组与 `if/elif`,恰好对得上,而没有任何东西比对它们 ——
#: 加一项忘了另一边:加在元组里 → 运行时"不认识的时间线操作";加在派发里 → 校验先把它拦掉。
#: 这正是"两个数碰巧相等所以一直没人发现"那个形状。
#:
#: 而且它**当时不是全集**:28 个变更操作里只列了 10 个。于是"把这段调成 1.5 倍速"、
#: "把这条字幕的样式改一下"在对话里和工作流里都做不到 —— 而领域层做得到。
#: 缺席的表现是**功能缺失**,不是报错,用户只会觉得"智能体不会调速"。
#:
#: 每一项是 (入参模型, 处理函数):入参模型(op_args)认 JSON 里的参数、生成给智能体看的说明,再造出领域的请求体。
_EDIT_OPS: dict[str, tuple[type[op_args.OpArgs], Any]] = {
    "insert_clip": (op_args.InsertClipArgs, insert_clip),
    "move_clip": (op_args.MoveClipArgs, move_clip),
    "move_clips_batch": (op_args.MoveClipsBatchArgs, move_clips_batch),
    "trim_clip": (op_args.TrimClipArgs, trim_clip),
    "split_clip": (op_args.SplitClipArgs, split_clip),
    "delete_clip": (op_args.DeleteClipArgs, delete_clip),
    "ripple_delete_clip": (op_args.RippleDeleteClipArgs, ripple_delete_clip),
    "cut_clip_range": (op_args.CutClipRangeArgs, cut_clip_range),
    #: 同一段上连剪几刀。逐条 cut_clip_range 做不到:第一刀之后原片段就换成了切出来的新片段,第二刀找不到它。
    "cut_clip_ranges_batch": (op_args.CutClipRangesBatchArgs, cut_clip_ranges_batch),
    #: 复制在剪辑页里是一等操作(复制粘贴、Alt 拖),智能体此前只能拿 insert_clip 去凑:速度、调色、关键帧、
    #: 花字的文字全丢,字幕 / 花字(没有素材)根本插不进去。
    "duplicate_clips": (op_args.DuplicateClipsArgs, duplicate_clips),
    "add_track": (op_args.AddTrackArgs, add_track),
    "remove_track": (op_args.RemoveTrackArgs, remove_track),
    "set_track_state": (op_args.SetTrackStateArgs, set_track_state),
    "detach_clip_audio": (op_args.DetachClipAudioArgs, detach_clip_audio),
    #: 换素材而片段留在原地。删掉再插一份会把这一段上做过的调整全丢掉(见 media_swap)。
    "replace_clip_media": (op_args.ReplaceClipMediaArgs, replace_clip_media),
    "set_clip_effects": (op_args.SetClipEffectsArgs, set_clip_effects),
    #: 滤镜库(ADR 0117 §1):套 / 清一组片段的滤镜,一步撤销;片段自己的调色不动。
    "apply_look": (op_args.ApplyLookArgs, patch_clip_effects),
    "clear_look": (op_args.ClearLookArgs, patch_clip_effects),
    "set_clip_transform": (op_args.SetClipTransformArgs, set_clip_transform),
    "apply_motion_preset": (op_args.ApplyMotionPresetArgs, apply_motion_preset),
    "animate_group": (op_args.AnimateGroupArgs, animate_group),
    "set_clip_speed": (op_args.SetClipSpeedArgs, set_clip_speed),
    "set_clip_gain": (op_args.SetClipGainArgs, set_clip_gain),
    "set_sequence_reframe": (op_args.SetSequenceReframeArgs, set_sequence_reframe),
    # 字幕条就是一段没有素材的文本片段。它此前不在清单里,于是"给这个视频加字幕"在对话里
    # 根本做不到 —— 而那是这个应用最常被要求做的几件事之一。
    "insert_text_clip": (op_args.InsertTextClipArgs, insert_text_clip),
    "insert_title": (op_args.InsertTitleArgs, insert_text_clip),
    "set_text_style": (op_args.SetTextStyleArgs, patch_clip_effects),
    "set_text_animation": (op_args.SetTextAnimationArgs, patch_clip_effects),
    #: 一整条字幕一次铺上去、一次改完文字:一条操作、一步撤销(逐条插 N 条就是 N 次撤销)。
    "generate_subtitles": (op_args.GenerateSubtitlesArgs, generate_subtitles),
    "set_clip_text": (op_args.SetClipTextArgs, set_clip_text),
    "set_clip_texts_batch": (op_args.SetClipTextsBatchArgs, set_clip_texts_batch),
    "set_subtitle_style": (op_args.SetSubtitleStyleArgs, set_subtitle_style),
    #: 单条字幕要单独的样子:转成花字(外观、位置、动效照搬),原字幕拿掉,一步撤销(ADR 0117 §3)。
    "subtitles_to_titles": (op_args.SubtitlesToTitlesArgs, subtitles_to_titles),
    #: 网络素材 / 空镜当示意画面:左上角压一行「场景示意」(ADR 0117 §6),一步撤销。
    "mark_illustration": (op_args.MarkIllustrationArgs, mark_illustration),
    "undo": (op_args.HistoryArgs, history.undo_step),
    "redo": (op_args.HistoryArgs, history.redo_step),
}

EDIT_OP_KINDS = tuple(_EDIT_OPS)


def edit_operation_usage() -> list[str]:
    """每种操作一行 `kind(参数…)` —— 智能体工具说明和 docs/MCP.md 都从这里生成,和校验是同一份模型。"""
    return [op_args.usage(kind, model) for kind, (model, _handler) in _EDIT_OPS.items()]


def parse_edit_operations(operations: Any) -> list[tuple[str, op_args.OpArgs]]:
    """一组 `{kind, ...args}` 逐条认参数,不碰数据库。不认识的操作、错的参数名、缺的必填、不是有限数的数都在这里拒,
    报错里带着正确写法。"""
    if not isinstance(operations, list) or not operations:
        raise SequenceDomainError("seqErr_opsEmpty")
    parsed = []
    for operation in operations:
        if not isinstance(operation, dict):
            raise SequenceDomainError("seqErr_opNotObject")
        kind = operation.get("kind")
        spec = _EDIT_OPS.get(kind) if isinstance(kind, str) else None
        if spec is None:
            raise SequenceDomainError("seqErr_unknownOp", kind=kind)
        args = {key: value for key, value in operation.items() if key != "kind"}
        parsed.append((kind, op_args.parse(kind, spec[0], args)))
    return parsed


def normalized_edit_operations(operations: Any) -> list[dict[str, Any]]:
    """认过参数、补齐缺省值之后的样子 —— 确认卡存这一份:卡上写的、批准后执行的,就是校验过的那一份。"""
    return [{"kind": kind, **args.model_dump()} for kind, args in parse_edit_operations(operations)]


@dataclass(frozen=True)
class EditOutcome:
    """一组编辑做完了什么。"""

    applied: int
    #: 没被点名、却被后放上来的片段盖住的几段:原来占哪一段时间(`start`、`end`)、现在还剩哪一段(`left`,整段没了是 None)。
    covered: tuple[dict[str, Any], ...] = ()


def apply_edit_operations(
    db: Session, sequence_id: str, operations: list[dict[str, Any]], *, actor_id: str | None = None
) -> EditOutcome:
    """把一组 `{kind, ...args}` 应用到一条序列上。**先整组认完参数再动手** —— 第三条写错了参数名,
    前两条不该已经做了一半。`actor_id` 是这些编辑算在谁头上(确认卡是批准的那个人)。

    **住在这里而不是某个入口里。** 这段派发此前长在 domain/agent/confirmations 里 ——
    它和智能体没有关系,那只是第一个用到它的地方。工作流要用同一套时,要么 import 智能体域
    (方向反了),要么抄一份(于是两处会漂)。
    """
    parsed = parse_edit_operations(operations)
    before = db.scalar(select(Sequence.revision).where(Sequence.id == sequence_id)) or 0
    for kind, args in parsed:
        handler = _EDIT_OPS[kind][1]
        handler(db, sequence_id, args.to_request(actor_id))
    return EditOutcome(applied=len(parsed), covered=tuple(_covered_since(db, sequence_id, before)))


def _covered_since(db: Session, sequence_id: str, revision: int) -> list[dict[str, Any]]:
    """这个版本之后的编辑顺带盖住了哪几段(改动日志里注明的,见 coverage.cover),同一段只说一次、从它最初的样子算起。"""
    payloads = db.scalars(
        select(SequenceOperation.payload)
        .where(SequenceOperation.sequence_id == sequence_id, SequenceOperation.revision_after > revision)
        .order_by(SequenceOperation.revision_after)
    )
    first: dict[str, dict[str, Any]] = {}
    for payload in payloads:
        for entry in payload.get("changes") or []:
            if was := entry.get("covered"):
                first.setdefault(was["clip_id"], was)
    covered = []
    for was in first.values():
        clip = db.get(Clip, was["clip_id"])
        covered.append({**was, "left": None if clip is None else [clip.timeline_start, clip_end(clip)]})
    return covered
