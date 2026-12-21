"""`{kind, ...args}` 形式的时间线操作的入参:每种操作一个 pydantic 模型。

这是智能体的 `edit_timeline`、工作流的时间线节点这类「拿一串 JSON 改时间线」的入口认的那一份。此前它们把字典
原样 `**` 进领域的 dataclass,于是:

- 文档写的参数名和真实的对不上(split_clip 文档写 `at` 实际是 `src_time`,改画幅写 `fit` 实际是 `fill_mode`),
  模型照着文档下单,报的是 Python 的 `unexpected keyword argument`;
- `move_clips_batch` 的 moves 是字典,领域要的是 ClipMove,当场 AttributeError;
- `set_clip_gain` 只给 muted 就缺参数崩;数字给成字符串,比大小时 TypeError;
- 而这些全都要等用户**批准之后**才炸 —— 卡开出来了,批了,失败。

现在每种操作的参数在这里声明一次:多给的名字、缺的必填、不是数的数、NaN / Infinity 当场拒,报错里带着正确写法;
智能体看到的说明(`usage`)也从这里生成,文档和校验不可能再是两份。
"""

from __future__ import annotations

import types
import typing
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.domain.sequences.clip_properties import (
    ApplyMotionPreset,
    DetachClipAudio,
    PatchClipEffects,
    SetClipEffects,
    SetClipGain,
    SetClipSpeed,
    SetClipTransform,
    SetSequenceReframe,
)
from app.domain.sequences.cutting import ClipRangeCuts, CutClipRange, CutClipRangesBatch, SplitClip
from app.domain.sequences.errors import SequenceDomainError
from app.domain.sequences.group_animation import AnimateGroup
from app.domain.sequences.history import HistoryStep
from app.domain.sequences.media_swap import ReplaceClipMedia
from app.domain.sequences.placement import (
    ClipMove,
    DeleteClip,
    DuplicateClips,
    InsertClip,
    MoveClip,
    MoveClipsBatch,
    RippleDeleteClip,
    TrimClip,
)
from app.domain.sequences.text import (
    GenerateSubtitles,
    InsertTextClip,
    MarkIllustration,
    SetClipText,
    SetClipTextsBatch,
    SetSubtitleStyle,
    SubtitlesToTitles,
)
from app.domain.sequences.tracks import AddTrack, RemoveTrack, SetTrackState
from app.media import motion_presets, text_looks
from app.media.easing import EASES
from app.media.looks import catalog
from app.media.clip_limits import TRANSFORM_BOUNDS
from app.media.text_style import HEX_COLOR, TEXT_STYLE_BOUNDS


class _Args(BaseModel):
    """所有入参的共同约束:不认识的名字算错(写错的参数名不能被静默丢掉),数必须是有限的数。"""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class OpArgs(_Args):
    #: 说明里跟在签名后面的那半句(可空)。写给模型看,越短越好 —— 工具定义每轮重发。
    note: ClassVar[str] = ""

    @classmethod
    def note_text(cls) -> str:
        """说明里的那半句。大多是常量 `note`;要随目录变的(滤镜 id 列表)覆盖这个方法。"""
        return cls.note

    def to_request(self, actor_id: str | None) -> Any:  # pragma: no cover — 每个子类都覆盖
        raise NotImplementedError


class _Linked(OpArgs):
    """作用于链接组的操作(见 sequences/links):挪、修剪、切、删、变速默认带上同组的片段(画面和分离出去的音频),
    `linked: false` 只动点名的这一段。这个开关每种都有、意思都一样,说明里不逐条列出 —— 签名上标一个 `*`,
    开头说一次(见 LINKED_MARK)。"""

    linked: bool = True


#: 说明里给「作用于链接组」的操作名后面标的记号;它的意思由工具说明的开头说一次。
LINKED_MARK = "*"


class InsertClipArgs(OpArgs):
    track_id: str
    asset_id: str
    timeline_start: float
    src_out: float
    src_in: float = 0.0
    ripple: bool = False
    speed: float = Field(default=1.0, ge=0.25, le=4.0)

    def to_request(self, actor_id: str | None) -> InsertClip:
        return InsertClip(actor_id=actor_id, **self.model_dump())


class MoveClipArgs(_Linked):
    clip_id: str
    timeline_start: float
    track_id: str | None = None
    ripple: bool = False

    def to_request(self, actor_id: str | None) -> MoveClip:
        return MoveClip(actor_id=actor_id, **self.model_dump())


class _Move(_Args):
    clip_id: str
    timeline_start: float
    track_id: str | None = None


class MoveClipsBatchArgs(_Linked):
    moves: list[_Move] = Field(min_length=1)

    def to_request(self, actor_id: str | None) -> MoveClipsBatch:
        moves = tuple(ClipMove(**move.model_dump()) for move in self.moves)
        return MoveClipsBatch(moves=moves, linked=self.linked, actor_id=actor_id)


class TrimClipArgs(_Linked):
    clip_id: str
    timeline_start: float
    src_in: float
    src_out: float

    def to_request(self, actor_id: str | None) -> TrimClip:
        return TrimClip(actor_id=actor_id, **self.model_dump())


class SplitClipArgs(_Linked):
    clip_id: str
    src_time: float

    def to_request(self, actor_id: str | None) -> SplitClip:
        return SplitClip(actor_id=actor_id, **self.model_dump())


class DeleteClipArgs(_Linked):
    clip_id: str

    def to_request(self, actor_id: str | None) -> DeleteClip:
        return DeleteClip(actor_id=actor_id, **self.model_dump())


class RippleDeleteClipArgs(_Linked):
    note = "closes the gap; all_tracks = every unlocked track"
    clip_id: str
    all_tracks: bool = False

    def to_request(self, actor_id: str | None) -> RippleDeleteClip:
        return RippleDeleteClip(actor_id=actor_id, **self.model_dump())


class CutClipRangeArgs(_Linked):
    note = "rest closes up"
    clip_id: str
    src_start: float
    src_end: float

    def to_request(self, actor_id: str | None) -> CutClipRange:
        return CutClipRange(actor_id=actor_id, **self.model_dump())


class _Range(_Args):
    src_start: float
    src_end: float


class _ClipCuts(_Args):
    clip_id: str
    ranges: list[_Range] = Field(min_length=1)


class CutClipRangesBatchArgs(_Linked):
    note = "one entry per clip"
    cuts: list[_ClipCuts] = Field(min_length=1)

    def to_request(self, actor_id: str | None) -> CutClipRangesBatch:
        cuts = tuple(
            ClipRangeCuts(clip_id=cut.clip_id, ranges=tuple((one.src_start, one.src_end) for one in cut.ranges))
            for cut in self.cuts
        )
        return CutClipRangesBatch(cuts=cuts, linked=self.linked, actor_id=actor_id)


class DuplicateClipsArgs(OpArgs):
    note = "keeps spacing; default: right after the originals; overwrites what it lands on"
    clip_ids: list[str] = Field(min_length=1, max_length=2000)
    #: 整组副本的起点;不给就紧接在原片段组的末尾之后。
    timeline_start: float | None = Field(default=None, ge=0)
    #: 整组放到这条轨上;不给就各回各的原轨。
    track_id: str | None = None

    def to_request(self, actor_id: str | None) -> DuplicateClips:
        return DuplicateClips(
            clip_ids=tuple(self.clip_ids), timeline_start=self.timeline_start, track_id=self.track_id, actor_id=actor_id
        )


class AddTrackArgs(OpArgs):
    note = "index 0 = top row; default: video top, others bottom"
    track_kind: Literal["video", "audio", "subtitle"] = "video"
    #: 放在第几行。越界(大于现有轨数)由领域在开卡试做时拒 —— 这里只认得出它不是负数。
    index: int | None = Field(default=None, ge=0)

    def to_request(self, actor_id: str | None) -> AddTrack:
        return AddTrack(kind=self.track_kind, index=self.index, actor_id=actor_id)


class RemoveTrackArgs(OpArgs):
    track_id: str
    with_clips: bool = False

    def to_request(self, actor_id: str | None) -> RemoveTrack:
        return RemoveTrack(actor_id=actor_id, **self.model_dump())


class SetTrackStateArgs(OpArgs):
    track_id: str
    muted: bool | None = None
    solo: bool | None = None
    duck: bool | None = None
    locked: bool | None = None
    hidden: bool | None = None

    def to_request(self, actor_id: str | None) -> SetTrackState:
        return SetTrackState(actor_id=actor_id, **self.model_dump())


class DetachClipAudioArgs(OpArgs):
    clip_id: str

    def to_request(self, actor_id: str | None) -> DetachClipAudio:
        return DetachClipAudio(actor_id=actor_id, **self.model_dump())


class ReplaceClipMediaArgs(OpArgs):
    note = "keeps position, length and settings"
    clip_ids: list[str] = Field(min_length=1, max_length=2000)
    asset_id: str

    def to_request(self, actor_id: str | None) -> ReplaceClipMedia:
        return ReplaceClipMedia(clip_ids=tuple(self.clip_ids), asset_id=self.asset_id, actor_id=actor_id)


class SetClipEffectsArgs(OpArgs):
    note = (
        "REPLACES all effects of the clip (start from its current ones). appearance:{mask:{shape:none|rounded|circle|polygon,"
        "radius:0..0.5,points:[[x,y]…] 3–32 corners in the picture's own 0..1 coordinates — crop, slanted panel},"
        "border:{enabled,color,width px},shadow:{enabled,color,opacity,blur,offset_x,offset_y}}; "
        "wipe_in / wipe_out:{duration s, angle deg: 0 → right, 90 → down, 15 = slanted edge}: reveal / hide by a sweeping edge; "
        "video_fade_in/out, fade_in/out s"
    )
    clip_id: str
    effects: dict[str, Any]

    def to_request(self, actor_id: str | None) -> SetClipEffects:
        return SetClipEffects(actor_id=actor_id, **self.model_dump())


def _look_note() -> str:
    """滤镜 id 按分类列出来(ADR 0117 §1):模型看到的就是检查器里那些名字。"""
    groups: dict[str, list[str]] = {}
    for look in catalog().looks:
        groups.setdefault(look.category, []).append(look.id)
    return "filter library; look ids — " + "; ".join(f"{category}: {', '.join(ids)}" for category, ids in groups.items())


class ApplyLookArgs(OpArgs):
    clip_ids: list[str] = Field(min_length=1, max_length=2000)
    look: str
    #: 强度 0..1,缺省 1
    intensity: float = Field(default=1.0, ge=0, le=1)

    @classmethod
    def note_text(cls) -> str:
        return _look_note()

    def to_request(self, actor_id: str | None) -> PatchClipEffects:
        if catalog().get(self.look) is None:
            raise SequenceDomainError("seqErr_unknownLook", look=self.look,
                                      available=", ".join(look.id for look in catalog().looks))
        return PatchClipEffects(clip_ids=tuple(self.clip_ids), patch={"look": {"id": self.look, "intensity": self.intensity}},
                                actor_id=actor_id)


class ClearLookArgs(OpArgs):
    note = "removes the filter-library look; the clip's own grade stays"
    clip_ids: list[str] = Field(min_length=1, max_length=2000)

    def to_request(self, actor_id: str | None) -> PatchClipEffects:
        return PatchClipEffects(clip_ids=tuple(self.clip_ids), patch={"look": None}, actor_id=actor_id)


class SetClipTransformArgs(OpArgs):
    note = (
        "scale/x/y/rotation/opacity; optional keyframes:[{t,scale,x,y,rotation,opacity,ease}] "
        f"t=0..1 linear; ease on a point shapes the segment leaving it: {'|'.join(EASES)} "
        "(linear if omitted; whip = camera whip-pan, back-out overshoots), baked as intermediate points; x/y half-frame (-1 left/top, 1 right/bottom); "
        "zoom to point (px,py): x≈-px*(scale-1), y≈-py*(scale-1)"
    )
    clip_id: str
    transform: dict[str, Any]

    def to_request(self, actor_id: str | None) -> SetClipTransform:
        return SetClipTransform(actor_id=actor_id, **self.model_dump())


class ApplyMotionPresetArgs(OpArgs):
    @classmethod
    def note_text(cls) -> str:
        return (
            motion_presets.catalog_note()
            + "; focus_x/focus_y: subject point in half-frame (-1..1); strength 0..2; "
            "composes over existing clip transform, one undo step"
        )

    clip_ids: list[str] = Field(min_length=1, max_length=200)
    preset: str
    focus_x: float = Field(default=0.0, ge=-1.0, le=1.0)
    focus_y: float = Field(default=0.0, ge=-1.0, le=1.0)
    strength: float = Field(default=1.0, ge=0.0, le=2.0)

    def to_request(self, actor_id: str | None) -> ApplyMotionPreset:
        return ApplyMotionPreset(
            clip_ids=tuple(self.clip_ids),
            preset=self.preset,
            focus_x=self.focus_x,
            focus_y=self.focus_y,
            strength=self.strength,
            actor_id=actor_id,
        )


class AnimateGroupArgs(OpArgs):
    note = (
        "group transform applied to all clip_ids as one unit: scale/x/y/rotation/opacity + optional "
        "keyframes:[{t,scale,x,y,rotation,opacity,ease}] over the group timeline span (t=0..1); "
        "pivot=[x,y] half-frame (omitted = average current clip center); group scale moves clip centers "
        "around pivot; baked into each clip, one undo step"
    )
    clip_ids: list[str] = Field(min_length=1, max_length=200)
    transform: dict[str, Any]
    pivot: tuple[float, float] | None = Field(default=None)

    def to_request(self, actor_id: str | None) -> AnimateGroup:
        return AnimateGroup(
            clip_ids=tuple(self.clip_ids),
            transform=self.transform,
            pivot=self.pivot,
            actor_id=actor_id,
        )


class SetClipSpeedArgs(_Linked):
    note = "0.25–4; ripple: later clips follow"
    clip_id: str
    speed: float = Field(ge=0.25, le=4.0)
    ripple: bool = True

    def to_request(self, actor_id: str | None) -> SetClipSpeed:
        return SetClipSpeed(actor_id=actor_id, **self.model_dump())


class SetClipGainArgs(OpArgs):
    note = "omitted = unchanged"
    clip_id: str
    gain: float | None = Field(default=None, ge=0.0, le=4.0)
    muted: bool | None = None

    def to_request(self, actor_id: str | None) -> SetClipGain:
        return SetClipGain(actor_id=actor_id, **self.model_dump())


class SetSequenceReframeArgs(OpArgs):
    note = "canvas size, how the base track fills it, background colour behind everything (omitted = unchanged)"
    width: int = Field(ge=16, le=8192)
    height: int = Field(ge=16, le=8192)
    fill_mode: Literal["cover", "contain", "blur"] = "cover"
    background: str | None = Field(default=None, pattern=HEX_COLOR)

    def to_request(self, actor_id: str | None) -> SetSequenceReframe:
        return SetSequenceReframe(actor_id=actor_id, **self.model_dump())


def _text_preset_note() -> str:
    """模板 / 动效的 id 从目录生成(ADR 0117 §5):模型看到的就是检查器里那些名字。"""
    by_kind: dict[str, list[str]] = {}
    for one in text_looks.animations():
        by_kind.setdefault(one.kind, []).append(one.id)
    return (
        f"presets: {', '.join(one.id for one in text_looks.presets())}; "
        f"enter: {', '.join(by_kind.get('in', []))}; exit: {', '.join(by_kind.get('out', []))}; "
        f"loop: {', '.join(by_kind.get('loop', []))}"
    )


def _text_style_patch(preset: str | None, style: dict[str, Any] | None) -> dict[str, Any]:
    """模板(外观各键整组换掉)+ 单独改的几项(覆盖在模板上)→ 合并进 text_style 的那一份。

    换上上传的字体时默认不加粗:一个文件只有它自己那一种字重,再加粗是把笔画硬描粗,小字会糊。要描粗就明写 `bold`。
    前端选字体同一条规则(FontFaces.pickUploadedFont)。"""
    for field, (low, high, unit) in TEXT_STYLE_BOUNDS.items():
        value = (style or {}).get(field)
        if isinstance(value, (int, float)) and not low <= value <= high:
            raise SequenceDomainError(f"seqErr_textStyleRange_{unit}", field=field, value=f"{value:g}", low=f"{low:g}", high=f"{high:g}")
    patch: dict[str, Any] = {}
    if preset is not None:
        found = text_looks.preset_patch(preset)
        if found is None:
            raise SequenceDomainError("seqErr_unknownTextPreset", preset=preset,
                                      available=", ".join(one.id for one in text_looks.presets()))
        patch.update(found)
    patch.update(style or {})
    if style and style.get("font_id") and style.get("bold") is None:
        patch["bold"] = False
    return patch


class _TextAnimationFields(_Args):
    #: 动效 id(目录里对应那一类);"none" = 去掉这一类;不填 = 不变
    enter: str | None = None
    exit: str | None = None
    loop: str | None = None
    #: 入场 / 出场时长(秒),不填用目录默认
    enter_duration: float | None = Field(default=None, ge=0.05, le=10)
    exit_duration: float | None = Field(default=None, ge=0.05, le=10)

    def animation_patch(self) -> dict[str, Any]:
        patch: dict[str, Any] = {}
        for slot, value, duration in (("in", self.enter, self.enter_duration), ("out", self.exit, self.exit_duration),
                                      ("loop", self.loop, None)):
            if value is None:
                continue
            patch[slot] = None if value == "none" else {"id": value, **({"duration": duration} if duration else {})}
        return patch


class InsertTitleArgs(_TextAnimationFields, OpArgs):
    """一条艺术字(花字)放在视频轨上任意位置,可带模板、单项样式与动效 —— 一步、一次撤销。"""

    track_id: str
    text: str = Field(min_length=1, max_length=500)
    timeline_start: float
    duration: float = Field(gt=0)
    preset: str | None = None
    #: text_style 的单项(font_size、color、stroke_width、gradient {from,to,angle}、box {color,opacity,radius,padding}…)
    style: dict[str, Any] | None = None
    #: 中心位置,半帧单位:x=-1 左边缘、1 右边缘;y=-1 顶、1 底;0 居中
    x: float = Field(default=0.0, ge=TRANSFORM_BOUNDS["x"][0], le=TRANSFORM_BOUNDS["x"][1])
    y: float = Field(default=0.0, ge=TRANSFORM_BOUNDS["y"][0], le=TRANSFORM_BOUNDS["y"][1])
    scale: float = Field(default=1.0, ge=TRANSFORM_BOUNDS["scale"][0], le=TRANSFORM_BOUNDS["scale"][1])
    rotation: float = Field(default=0.0, ge=-180, le=180)

    @classmethod
    def note_text(cls) -> str:
        return (
            "an artistic title on a video track; x/y = centre of the text block, align = lines inside it; titles shown together "
            "need a track each; style px = sequence pixels, letter_spacing in em (0.05 = 5% of the font size), max_width 0..1 of the "
            "frame wraps; " + _text_preset_note()
        )

    def to_request(self, actor_id: str | None) -> InsertTextClip:
        effects: dict[str, Any] = {}
        style = {key: value for key, value in _text_style_patch(self.preset, self.style).items() if value is not None}
        if style:
            effects["text_style"] = style
        animation = {slot: value for slot, value in self.animation_patch().items() if value is not None}
        if animation:
            effects["text_animation"] = animation
        return InsertTextClip(
            track_id=self.track_id, text=self.text, timeline_start=self.timeline_start, duration=self.duration,
            effects=effects or None, transform={"x": self.x, "y": self.y, "scale": self.scale, "rotation": self.rotation},
            actor_id=actor_id,
        )


class SetTextStyleArgs(OpArgs):
    """改一组花字的外观:套模板(外观整组换掉,字体字号留着)和 / 或改单项;没提到的项不变。"""

    clip_ids: list[str] = Field(min_length=1, max_length=2000)
    preset: str | None = None
    style: dict[str, Any] | None = None

    @classmethod
    def note_text(cls) -> str:
        return "title look; " + _text_preset_note()

    def to_request(self, actor_id: str | None) -> PatchClipEffects:
        patch = _text_style_patch(self.preset, self.style)
        if not patch:
            raise SequenceDomainError("seqErr_opsEmpty")
        return PatchClipEffects(clip_ids=tuple(self.clip_ids), patch={"text_style": patch},
                                merge=frozenset({"text_style"}), actor_id=actor_id)


class SetTextAnimationArgs(_TextAnimationFields, OpArgs):
    """给一组花字设入场 / 出场 / 循环动效("none" 去掉;不填的那一类不变)。"""

    clip_ids: list[str] = Field(min_length=1, max_length=2000)

    @classmethod
    def note_text(cls) -> str:
        return "title animation; " + _text_preset_note()

    def to_request(self, actor_id: str | None) -> PatchClipEffects:
        patch = self.animation_patch()
        if not patch:
            raise SequenceDomainError("seqErr_opsEmpty")
        return PatchClipEffects(clip_ids=tuple(self.clip_ids), patch={"text_animation": patch},
                                merge=frozenset({"text_animation"}), actor_id=actor_id)


class InsertTextClipArgs(OpArgs):
    note = "a subtitle cue"
    track_id: str
    text: str = Field(min_length=1)
    timeline_start: float
    duration: float = Field(gt=0)

    def to_request(self, actor_id: str | None) -> InsertTextClip:
        return InsertTextClip(actor_id=actor_id, **self.model_dump())


class _Cue(_Args):
    text: str = Field(min_length=1)
    timeline_start: float
    duration: float = Field(gt=0)


class GenerateSubtitlesArgs(OpArgs):
    track_id: str
    cues: list[_Cue] = Field(min_length=1)

    def to_request(self, actor_id: str | None) -> GenerateSubtitles:
        cues = tuple((cue.text, cue.timeline_start, cue.duration) for cue in self.cues)
        return GenerateSubtitles(track_id=self.track_id, cues=cues, actor_id=actor_id)


class SetClipTextArgs(OpArgs):
    clip_id: str
    text: str = Field(min_length=1)

    def to_request(self, actor_id: str | None) -> SetClipText:
        return SetClipText(actor_id=actor_id, **self.model_dump())


class _Text(_Args):
    clip_id: str
    text: str = Field(min_length=1)


class SetClipTextsBatchArgs(OpArgs):
    texts: list[_Text] = Field(min_length=1)

    def to_request(self, actor_id: str | None) -> SetClipTextsBatch:
        return SetClipTextsBatch(texts=tuple((one.clip_id, one.text) for one in self.texts), actor_id=actor_id)


#: 字幕的三个常用位置(和检查器那三颗按钮同值,前端 SUBTITLE_PLACES)。
_SUBTITLE_PLACES = {"bottom": (0.0, 0.84, "bottom"), "center": (0.0, 0.0, "center"), "top": (0.0, -0.84, "top")}


class SetSubtitleStyleArgs(OpArgs):
    """整条序列的字幕样式(ADR 0117 §3):外观(模板 / 单项,和花字同一套)、位置、每一框的入场 / 出场。只改给了的那几项。"""

    preset: str | None = None
    #: TextLook 的单项(font_size、color、stroke_width、shadow、gradient、box {color,opacity,radius,padding_x,padding_y}…;
    #: box 给 null 是不要底框)
    style: dict[str, Any] | None = None
    #: 常用位置;或者用 x / y(半帧单位,y=1 是底边)+ anchor(这个点是框的哪条边)摆到任意处
    place: Literal["bottom", "center", "top"] | None = None
    x: float | None = Field(default=None, ge=-1, le=1)
    y: float | None = Field(default=None, ge=-1, le=1)
    anchor: Literal["bottom", "center", "top"] | None = None
    #: 动效 id(入场 / 出场);"none" 去掉;不填不变
    enter: str | None = None
    exit: str | None = None
    enter_duration: float | None = Field(default=None, ge=0.05, le=10)
    exit_duration: float | None = Field(default=None, ge=0.05, le=10)

    @classmethod
    def note_text(cls) -> str:
        return "subtitle look/position/animation for the whole sequence; " + _text_preset_note()

    def to_request(self, actor_id: str | None) -> SetSubtitleStyle:
        patch: dict[str, Any] = dict(_text_style_patch(self.preset, self.style))
        if self.place is not None:
            patch["x"], patch["y"], patch["anchor"] = _SUBTITLE_PLACES[self.place]
        patch.update({key: value for key, value in (("x", self.x), ("y", self.y), ("anchor", self.anchor)) if value is not None})
        animation: dict[str, Any] = {}
        for slot, value, duration in (("in", self.enter, self.enter_duration), ("out", self.exit, self.exit_duration)):
            if value is not None:
                animation[slot] = None if value == "none" else {"id": value, **({"duration": duration} if duration else {})}
        if animation:
            patch["animation"] = animation
        if not patch:
            raise SequenceDomainError("seqErr_opsEmpty")
        return SetSubtitleStyle(style=patch, actor_id=actor_id)


class SubtitlesToTitlesArgs(OpArgs):
    note = "each subtitle becomes a title with the current subtitle look, position and animation; the subtitle is removed"
    clip_ids: list[str] = Field(min_length=1, max_length=2000)
    #: 花字落在哪条视频轨(要压在画面之上:没有空的就先 add_track)
    track_id: str

    def to_request(self, actor_id: str | None) -> SubtitlesToTitles:
        return SubtitlesToTitles(clip_ids=tuple(self.clip_ids), track_id=self.track_id, actor_id=actor_id)


class MarkIllustrationArgs(OpArgs):
    note = "a small corner note over picture clips used as illustration (stock footage, b-roll), so viewers don't take it as real"
    clip_ids: list[str] = Field(min_length=1, max_length=500)
    #: 标注落在哪条视频轨(在画面那条轨之上;没有空的就先 add_track)
    track_id: str
    text: str = Field(default="场景示意", min_length=1, max_length=40)

    def to_request(self, actor_id: str | None) -> MarkIllustration:
        return MarkIllustration(clip_ids=tuple(self.clip_ids), track_id=self.track_id, text=self.text, actor_id=actor_id)


class HistoryArgs(OpArgs):
    note = "refused if the revision moved"
    expected_revision: int | None = None

    def to_request(self, actor_id: str | None) -> HistoryStep:
        return HistoryStep(expected_revision=self.expected_revision, actor_id=actor_id)


def usage(kind: str, model: type[OpArgs]) -> str:
    """`split_clip*(clip_id, src_time)` —— 从模型的字段生成:可选的带 `?`,枚举写出取值,嵌套的列表写出条目的样子;
    作用于链接组的标 `*`(那个 `linked` 开关不逐条写,见 _Linked)。"""
    linked = issubclass(model, _Linked)
    text = f"{kind}{LINKED_MARK if linked else ''}({_fields(model, skip=('linked',) if linked else ())})"
    note = model.note_text()
    return f"{text} — {note}" if note else text


def _fields(model: type[BaseModel], skip: tuple[str, ...] = ()) -> str:
    parts = []
    for name, field in model.model_fields.items():
        if name in skip:
            continue
        mark = "" if field.is_required() else "?"
        parts.append(f"{name}{mark}{_shape(field.annotation)}")
    return ", ".join(parts)


def _shape(annotation: Any) -> str:
    """字段类型里值得写给模型看的那部分:枚举的取值、嵌套条目的字段。标量就只写名字。"""
    origin = typing.get_origin(annotation)
    args = [arg for arg in typing.get_args(annotation) if arg is not type(None)]
    if origin is Literal:
        return ":" + "|".join(str(arg) for arg in typing.get_args(annotation))
    if origin is list and args and isinstance(args[0], type) and issubclass(args[0], BaseModel):
        return ":[{" + _fields(args[0]) + "}]"
    if origin in (typing.Union, types.UnionType) and len(args) == 1:
        return _shape(args[0])
    return ""


def parse(kind: str, model: type[OpArgs], raw: dict[str, Any]) -> OpArgs:
    """按这种操作的模型认一遍参数;不对就说清哪里不对、正确的写法是什么(拿错的参数名直接下单的往往是模型)。"""
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        problems = "; ".join(_problem(error) for error in exc.errors())
        raise SequenceDomainError("seqErr_badOpArgs", kind=kind, problems=problems, usage=usage(kind, model)) from None


def _problem(error: Any) -> str:
    where = ".".join(str(part) for part in error.get("loc", ())) or "?"
    if error.get("type") == "extra_forbidden":
        return f"unknown argument '{where}'"
    if error.get("type") == "missing":
        return f"missing '{where}'"
    return f"'{where}': {error.get('msg', '')}"
