"""文本与字幕:字幕条、花字、改文本与序列级字幕样式。"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Clip, Sequence
from app.domain.sequences._timeline import (
    MIN_CUT_REMAINDER,
    _record_operation,
    _require_clip,
    _require_sequence,
    _require_target_track,
    _validate_clip_range,
    finite_number,
    too_short,
)
from app.domain.sequences.clip_properties import clean_effects, clean_text_animation, clean_transform
from app.domain.sequences.coverage import TrackCover, clear_range, clip_end, clips_on_track
from app.domain.sequences.errors import SequenceDomainError
from app.domain.sequences.journal import Journal
from app.domain.sequences.text_fonts import effects_with_font_family, with_font_family
from app.media import text_looks
from app.media.render_plan import (
    SUBTITLE_LINE_HEIGHT,
    SUBTITLE_MAX_WIDTH_RATIO,
    SubtitleStyleSpec,
    emphasis_visible_text,
    read_subtitle_style,
    subtitle_box_origin,
)


@dataclass(frozen=True)
class InsertTextClip:
    """A subtitle/text clip: no asset, text lives in text_override.

    花字(video 轨)可以在插入时就带上外观、动效(`effects`)与位置(`transform`)—— 智能体的 insert_title
    一步放好一条艺术字,撤销也只是一步(ADR 0117 §5)。字幕轨的字跟序列走统一样式,不收这两项。"""

    track_id: str
    text: str
    timeline_start: float
    duration: float
    effects: dict[str, Any] | None = None
    transform: dict[str, Any] | None = None
    actor_id: str | None = None


@dataclass(frozen=True)
class GenerateSubtitles:
    """Batch-insert many subtitle cues onto one subtitle track in a single op (一键生成字幕
    from the transcript). cues = tuple of (text, timeline_start, duration)."""

    track_id: str
    cues: tuple[tuple[str, float, float], ...]
    #: 先清掉这条字幕轨上原有的字幕再铺(「重新生成」)。和铺新的记成撤销栈上的一步。
    #: 此前再点一次「生成字幕」,同一条轨上每一句都叠成两份(探针 P5)。
    replace: bool = False
    actor_id: str | None = None


#: 时间线上一条字幕最晚能从第几秒开始 —— 没有任何内容可对照时的兜底(一条一天长的时间线已经不是剪辑了)。
_MAX_CUE_START = 24 * 3600.0
#: 字幕比内容末尾多出这么一点不算越界(转写的句尾常常比素材长几十毫秒)。
_CUE_END_SLACK = 0.05


def generate_subtitles(db: Session, sequence_id: str, op: GenerateSubtitles) -> Sequence:
    sequence = _require_sequence(db, sequence_id)
    track = _require_target_track(db, sequence_id, op.track_id)
    if track.kind != "subtitle":
        raise SequenceDomainError("Subtitles need a subtitle track")
    cues = _checked_cues(db, sequence, op.cues)
    journal = Journal(db, sequence)
    if op.replace:
        # 「重新生成」:先清掉这条轨上原有的字幕,和铺新的记在同一份改动日志里(一步撤销)。放下即覆盖只盖住
        # 新字幕落点上的那几条 —— 重新转写后断句变了,落在新字幕空隙里的旧字幕还会留着。
        for old in clips_on_track(db, track.id):
            journal.delete(old)
    # 一次放下很多条:轨上的片段在内存里排好、二分找落点(见 TrackCover)。逐条 clear_range 是 n² ——
    # 导入两千条字幕 18 秒、全程攥着写锁。
    cover = TrackCover(journal, track.id)
    created = 0
    seen: set[tuple[float, str]] = set()
    for text, start, duration in cues:
        cleaned = (text or "").strip()
        if not cleaned or duration <= 0 or start < 0:
            continue
        # Drop exact duplicate cues (same start + text) — projectTranscript emits a segment
        # once per clip that references its asset, so a reused/overlapping clip would otherwise
        # insert every subtitle twice.
        key = (round(float(start), 3), cleaned)
        if key in seen:
            continue
        seen.add(key)
        clip = journal.create(
            Clip(
                workspace_id=sequence.workspace_id,
                sequence_id=sequence.id,
                track_id=track.id,
                asset_id=None,
                timeline_start=float(start),
                src_in=0,
                src_out=float(duration),
                text_override=cleaned,
            )
        )
        # 和放下一段片段同一条规矩:同一条字幕轨上不叠着两条字幕,后来的这条盖住落点上的。
        cover.place(clip)
        created += 1
    if not created:
        raise SequenceDomainError("No subtitle cues to insert")
    _record_operation(
        db,
        sequence,
        kind="insert_clips_batch",
        payload={"changes": journal.entries},
        summary={"operation": "insert_clips_batch", "count": created},
        actor_id=op.actor_id,
    )
    return sequence


def _checked_cues(
    db: Session, sequence: Sequence, cues: tuple[tuple[str, float, float], ...]
) -> list[tuple[str, float, float]]:
    """字幕的时间先验过再落库:非有限数直接拒;起点落在时间线内容之外的拒(说是第几条);
    尾巴超出内容末尾的截到末尾。时间线上还没有任何内容时,只拦明显荒谬的起点。

    此前一条起点 1e9 秒的字幕照样 200 —— 时间线一下子变成三十年长,导出和缩放全部错乱。
    """
    # 按库查每条轨的末尾(coverage.clips_on_track),不经 append.track_end:append 要 import 编辑算子,
    # 而这里就是编辑算子 —— 那是一个环。
    content_end = max(
        (
            clip_end(clip)
            for track in sequence.tracks or []
            if track.kind != "subtitle" and track.role != "dub"
            for clip in clips_on_track(db, track.id)
        ),
        default=0.0,
    )
    limit = content_end if content_end > 0 else _MAX_CUE_START
    checked: list[tuple[str, float, float]] = []
    for index, (text, start, duration) in enumerate(cues, start=1):
        if not (math.isfinite(start) and math.isfinite(duration)):
            raise SequenceDomainError("seqErr_cueNotFinite", index=index)
        if start >= limit:
            raise SequenceDomainError("seqErr_cueOutsideTimeline", index=index, start=f"{start:g}", end=f"{limit:g}")
        if content_end > 0 and start + duration > content_end + _CUE_END_SLACK:
            duration = content_end - start
        checked.append((text, start, duration))
    return checked


def insert_text_clip(db: Session, sequence_id: str, op: InsertTextClip) -> Sequence:
    sequence = _require_sequence(db, sequence_id)
    track = _require_target_track(db, sequence_id, op.track_id)
    # 字幕轨 = 序列级统一样式的底部字幕;video 轨 = 花字(每条自带样式、transform 定位)。
    if track.kind not in ("subtitle", "video"):
        raise SequenceDomainError("Text clips can only be placed on subtitle or video tracks")
    if not op.text.strip():
        raise SequenceDomainError("Text must not be empty")
    if finite_number("duration", op.duration) <= 0:
        raise SequenceDomainError("Duration must be positive")
    if too_short(op.duration):
        raise SequenceDomainError("seqErr_clipTooShort", min=MIN_CUT_REMAINDER)
    _validate_clip_range(op.timeline_start, 0, op.duration)
    if (op.effects or op.transform) and track.kind != "video":
        raise SequenceDomainError("seqErr_subtitleStyleIsShared")

    journal = Journal(db, sequence)
    clip = journal.create(
        Clip(
            workspace_id=sequence.workspace_id,
            sequence_id=sequence.id,
            track_id=track.id,
            asset_id=None,
            timeline_start=op.timeline_start,
            src_in=0,
            src_out=op.duration,
            text_override=op.text,
            **({"effects": effects_with_font_family(db, sequence.workspace_id, clean_effects(op.effects))} if op.effects else {}),
            **({"transform": clean_transform(op.transform)} if op.transform else {}),
        )
    )
    # 覆盖:同轨落点上已有的字幕 / 花字被盖住的部分裁掉(见 coverage)。
    clear_range(journal, track.id, clip.timeline_start, clip_end(clip), keep={clip.id})
    _record_operation(
        db,
        sequence,
        kind="insert_clip",
        payload={"clip_id": clip.id, "changes": journal.entries},
        summary={"operation": "insert_clip", "clip_id": clip.id, "text": True},
        actor_id=op.actor_id,
    )
    return sequence


@dataclass(frozen=True)
class SubtitlesToTitles:
    """把几条字幕各自转成一条花字(ADR 0117 §3「转成花字」):单条字幕要单独的样子时用。

    花字落在 `track_id`(一条视频轨)上同一段时间,外观是**转换那一刻**的字幕样式(同一份 TextLook)、
    入场 / 出场照搬,位置是字幕框在画面上的中心 —— 转完和转之前是同一个画面,之后各改各的。
    原字幕从字幕轨上拿掉;整批一步撤销。"""

    clip_ids: tuple[str, ...]
    track_id: str
    actor_id: str | None = None


def subtitles_to_titles(db: Session, sequence_id: str, op: SubtitlesToTitles) -> Sequence:
    sequence = _require_sequence(db, sequence_id)
    target = _require_target_track(db, sequence_id, op.track_id)
    if target.kind != "video":
        raise SequenceDomainError("seqErr_titleNeedsVideoTrack")
    if not op.clip_ids:
        raise SequenceDomainError("seqErr_noSubtitleSelected")
    subtitles: list[Clip] = []
    for clip_id in dict.fromkeys(op.clip_ids):
        clip = _require_clip(db, sequence_id, clip_id)
        if clip.track.kind != "subtitle" or not (clip.text_override or "").strip():
            raise SequenceDomainError("seqErr_notASubtitle")
        subtitles.append(clip)

    style = read_subtitle_style(sequence.subtitle_style)
    effects: dict[str, Any] = {"text_style": style.look.view()}
    if style.animation:
        effects["text_animation"] = style.animation_raw()
    journal = Journal(db, sequence)
    created: set[str] = set()
    for subtitle in sorted(subtitles, key=lambda one: one.timeline_start):
        text = subtitle.text_override or ""
        start, duration = subtitle.timeline_start, clip_end(subtitle) - subtitle.timeline_start
        journal.delete(subtitle)
        title = journal.create(
            Clip(
                workspace_id=sequence.workspace_id,
                sequence_id=sequence.id,
                track_id=target.id,
                asset_id=None,
                timeline_start=start,
                src_in=0,
                src_out=duration,
                text_override=text,
                effects=clean_effects(effects),
                transform=clean_transform(subtitle_title_transform(style, text, sequence.width, sequence.height)),
            )
        )
        created.add(title.id)
        clear_range(journal, target.id, start, start + duration, keep=created)
    _record_operation(
        db,
        sequence,
        kind="subtitles_to_titles",
        payload={"changes": journal.entries},
        summary={"operation": "subtitles_to_titles", "count": len(created)},
        actor_id=op.actor_id,
    )
    return sequence


#: 量字宽用的字形宽度(字号的倍数):全角字一个字号宽,其余按半宽多一点算。只用来估字幕框有多大 ——
#: 真实宽度要等浏览器排版,这里只要中心点落对、单行花字不出画面。
_WIDE_GLYPH = 1.0
_NARROW_GLYPH = 0.56


def _line_width(line: str, font_size: float, letter_spacing: float) -> float:
    glyphs = sum(_WIDE_GLYPH if ord(char) >= 0x2E80 else _NARROW_GLYPH for char in line)
    return (glyphs + letter_spacing * len(line)) * font_size


def subtitle_title_transform(style: SubtitleStyleSpec, text: str, width: int, height: int) -> dict[str, float]:
    """这条字幕转成花字后的 transform:中心落在字幕框的中心(锚点、平台安全区都算进去,和导出同一个
    `subtitle_box_origin`)。

    字幕会折行、花字不会:按行估出的单行宽度超过字幕框的最宽(画面宽的 86%)就把花字整体缩到那么宽,
    折成两行的长句转过去不至于冲出画面。框的大小是估的 —— 中心点不受估差影响太多,用户之后照样能拖。"""
    look = style.look
    pad_x, pad_y = ((look.box[3], look.box[4]) if look.box else (0.0, 0.0))
    lines = emphasis_visible_text(text).split("\n") or [""]
    natural = max(_line_width(line, look.font_size, look.letter_spacing) for line in lines)
    room = SUBTITLE_MAX_WIDTH_RATIO * width - 2 * pad_x * look.font_size
    scale = 1.0 if natural <= room or natural <= 0 else max(0.1, room / natural)
    box_w = (natural + 2 * pad_x * look.font_size) * scale
    box_h = (len(lines) * SUBTITLE_LINE_HEIGHT + 2 * pad_y) * look.font_size * scale
    left, top = subtitle_box_origin(style, box_w, box_h, width, height)
    return {
        "x": round(((left + box_w / 2) / width - 0.5) * 2, 4),
        "y": round(((top + box_h / 2) / height - 0.5) * 2, 4),
        "scale": round(scale, 4),
    }


#: 示意标注用的花字模板(目录 text_presets.json)。
ILLUSTRATION_PRESET = "scene-note"
#: 标注的字号是画面短边的这么多 —— 1080p 约 38 像素,横竖屏一样大;离左边、上边各留短边的 4%。
_MARK_FONT_RATIO = 0.035
_MARK_MARGIN_RATIO = 0.04
#: 花字单行的行高(字号的倍数),估标注框有多高用。
_TITLE_LINE_HEIGHT = 1.2


@dataclass(frozen=True)
class MarkIllustration:
    """给几段画面加「场景示意」标注(ADR 0117 §6):网络素材、空镜拿来当示意画面时,在画面左上角压一行小字,
    别让观众把它当成现场拍的。

    每段画面上方放一条花字(模板 `scene-note`),时间和这段画面一样长,落在 `track_id` 这条视频轨上;
    它就是一条普通花字,之后改字、拖位置、删掉都照常。整批一步撤销。"""

    clip_ids: tuple[str, ...]
    track_id: str
    text: str
    actor_id: str | None = None


def mark_illustration(db: Session, sequence_id: str, op: MarkIllustration) -> Sequence:
    sequence = _require_sequence(db, sequence_id)
    target = _require_target_track(db, sequence_id, op.track_id)
    if target.kind != "video":
        raise SequenceDomainError("seqErr_titleNeedsVideoTrack")
    text = op.text.strip()
    if not text:
        raise SequenceDomainError("Text must not be empty")
    pictures: list[Clip] = []
    for clip_id in dict.fromkeys(op.clip_ids):
        clip = db.get(Clip, clip_id)
        if clip is None or clip.sequence_id != sequence_id:
            raise SequenceDomainError("seqErr_markNeedsPicture")
        if clip.track.kind != "video" or not clip.asset_id:
            raise SequenceDomainError("seqErr_markNeedsPicture")
        if clip.track_id == target.id:
            raise SequenceDomainError("seqErr_markSameTrack")
        pictures.append(clip)
    if not pictures:
        raise SequenceDomainError("seqErr_markNeedsPicture")

    style = {**(text_looks.preset_patch(ILLUSTRATION_PRESET) or {}),
             "font_size": max(16.0, round(min(sequence.width, sequence.height) * _MARK_FONT_RATIO))}
    effects = clean_effects({"text_style": style})
    transform = clean_transform(illustration_mark_transform(effects["text_style"], text, sequence.width, sequence.height))
    journal = Journal(db, sequence)
    created: set[str] = set()
    for picture in sorted(pictures, key=lambda one: one.timeline_start):
        start, end = picture.timeline_start, clip_end(picture)
        mark = journal.create(
            Clip(
                workspace_id=sequence.workspace_id,
                sequence_id=sequence.id,
                track_id=target.id,
                asset_id=None,
                timeline_start=start,
                src_in=0,
                src_out=end - start,
                text_override=text,
                effects=copy.deepcopy(effects),
                transform=dict(transform),
            )
        )
        created.add(mark.id)
        clear_range(journal, target.id, start, end, keep=created)
    _record_operation(
        db,
        sequence,
        kind="mark_illustration",
        payload={"changes": journal.entries},
        summary={"operation": "mark_illustration", "count": len(created)},
        actor_id=op.actor_id,
    )
    return sequence


def illustration_mark_transform(style: dict[str, Any], text: str, width: int, height: int) -> dict[str, float]:
    """标注贴在画面左上角:框的左边、上边各离画面边缘短边的 4%(框的大小是估的,见 _line_width)。"""
    font_size = float(style["font_size"])
    box = style.get("box") or {}
    box_w = _line_width(text, font_size, float(style.get("letter_spacing") or 0)) + 2 * float(box.get("padding_x", 0)) * font_size
    box_h = (_TITLE_LINE_HEIGHT + 2 * float(box.get("padding_y", 0))) * font_size
    margin = min(width, height) * _MARK_MARGIN_RATIO
    return {
        "x": round((margin + box_w / 2) / width * 2 - 1, 4),
        "y": round((margin + box_h / 2) / height * 2 - 1, 4),
    }


@dataclass(frozen=True)
class SetClipText:
    clip_id: str
    text: str
    actor_id: str | None = None


def set_clip_text(db: Session, sequence_id: str, op: SetClipText) -> Sequence:
    sequence = _require_sequence(db, sequence_id)
    clip = _require_clip(db, sequence_id, op.clip_id)
    if not op.text.strip():
        raise SequenceDomainError("Text must not be empty")
    previous = clip.text_override
    clip.text_override = op.text
    _record_operation(
        db,
        sequence,
        kind="set_clip_text",
        payload={"clip_id": clip.id, "text": op.text, "previous": previous},
        summary={"operation": "set_clip_text", "clip_id": clip.id},
        actor_id=op.actor_id,
    )
    return sequence


@dataclass(frozen=True)
class SetClipTextsBatch:
    """Retext many clips as ONE operation. Translating a track clip-by-clip produced N requests,
    N revisions and N undo steps, and a failure partway through left the track half-translated
    with no single point to revert to."""

    texts: tuple[tuple[str, str], ...]  # (clip_id, text)
    actor_id: str | None = None


def set_clip_texts_batch(db: Session, sequence_id: str, op: SetClipTextsBatch) -> Sequence:
    sequence = _require_sequence(db, sequence_id)
    if not op.texts:
        raise SequenceDomainError("No texts to apply")
    entries = []
    for clip_id, text in op.texts:
        clip = _require_clip(db, sequence_id, clip_id)
        if not text.strip():
            raise SequenceDomainError("Text must not be empty")
        entries.append({"clip_id": clip.id, "text": text, "previous": clip.text_override})
    # Validate every clip BEFORE mutating any: a bad id halfway through would otherwise leave
    # the track partly rewritten, which is the exact failure this operation exists to remove.
    for entry in entries:
        _require_clip(db, sequence_id, entry["clip_id"]).text_override = entry["text"]
    _record_operation(
        db,
        sequence,
        kind="set_clip_texts_batch",
        payload={"entries": entries},
        summary={"operation": "set_clip_texts_batch", "count": len(entries)},
        actor_id=op.actor_id,
    )
    return sequence


def clean_subtitle_style(raw: dict[str, Any]) -> dict[str, Any]:
    """归一化字幕样式(ADR 0117 §3):外观 + 锚点 + 动效,**就是渲染端读出来的那一份**(`read_subtitle_style(...).view()`)——
    存下来的和预览、导出读到的一模一样,不另写一套范围。动效 id 写错的**拒**(和花字的 `text_animation` 同一条清洗,
    只有入场 / 出场)。"""
    raw = raw or {}
    if raw.get("animation") is not None:
        clean_text_animation("animation", raw["animation"], slots=("in", "out"))
    return read_subtitle_style(raw).view()


@dataclass(frozen=True)
class SetSubtitleStyle:
    style: dict[str, Any]
    actor_id: str | None = None


def merge_subtitle_style(previous: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """改几项就只改几项:合并进原来的样式(值为 None = 回到默认 / 去掉,比如 `box: None` 是不要底框)。
    `animation` 再往里合并一层(某一类给 None 就去掉那一类)。界面每次给整份,结果一样;智能体常常只给要改的那几项。"""
    merged = {**previous, **{key: value for key, value in patch.items() if key != "animation"}}
    if "animation" in patch:
        current = previous.get("animation") if isinstance(previous.get("animation"), dict) else {}
        incoming = patch["animation"] if isinstance(patch["animation"], dict) else {}
        merged["animation"] = {slot: value for slot, value in {**current, **incoming}.items() if value is not None}
    return merged


def set_subtitle_style(db: Session, sequence_id: str, op: SetSubtitleStyle) -> Sequence:
    """字幕全局样式(外观、位置、动效),存在序列上。"""
    sequence = _require_sequence(db, sequence_id)
    previous = dict(sequence.subtitle_style or {})
    sequence.subtitle_style = with_font_family(
        db, sequence.workspace_id, clean_subtitle_style(merge_subtitle_style(previous, op.style)))
    _record_operation(
        db,
        sequence,
        kind="set_subtitle_style",
        payload={"style": sequence.subtitle_style, "previous": previous},
        summary={"operation": "set_subtitle_style"},
        actor_id=op.actor_id,
    )
    return sequence
