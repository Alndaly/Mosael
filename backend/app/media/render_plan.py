from __future__ import annotations

import hashlib
import json
import math
import re

from dataclasses import asdict, dataclass, field, replace
from typing import Any

from app.core.i18n import tr
from app.media import text_looks
from app.media.looks import GRADE_FIELDS, apply as apply_look, read_look
from app.media.scene import subtitle_frames, subtitle_text

"""
RenderPlan kernel (plan §11): converts a sequence's materialized clips into a
pure, hashable description of what to render. No SQLAlchemy, no FFmpeg —
preview and export must both consume this same semantics, and it must be
unit-testable with plain dicts.
"""


@dataclass(frozen=True)
class ClipSource:
    asset_id: str
    file_key: str
    src_in: float
    src_out: float


@dataclass(frozen=True)
class Transform:
    """A video clip's free-element placement, mirroring the preview compositor's
    ``translate(x·50%, y·50%) scale(s) rotate(r)`` + opacity. The element is the source fitted to the
    frame at its own aspect ratio (cover; contain for a base clip in a contain/blur sequence), or the
    centred square of the frame for a circular clip — see clip_shape.element_size.
    x/y are center offsets in half-frame units (x=1 → center shifted right by half the frame);
    scale multiplies the frame-sized element; rotation is degrees; opacity is 0..1.

    keyframes animates scale/x/y/opacity over the clip: a flat, hashable tuple of
    (t, prop, value) where t is the clip's normalized progress 0..1 — the same per-property
    model the editor keys and previews, compiled to FFmpeg time expressions at render (see
    render_executor). Empty tuple → the static scalars above hold for the whole clip."""

    scale: float = 1.0
    x: float = 0.0
    y: float = 0.0
    rotation: float = 0.0
    opacity: float = 1.0
    keyframes: tuple[tuple[float, str, float], ...] = ()

    @property
    def is_identity(self) -> bool:
        return not self.keyframes and (self.scale, self.x, self.y, self.rotation, self.opacity) == (1.0, 0.0, 0.0, 0.0, 1.0)

    def keyed(self, prop: str) -> tuple[tuple[float, float], ...]:
        """Sorted (t, value) points for one property — empty if it isn't animated."""
        pts = sorted((t, v) for t, p, v in self.keyframes if p == prop)
        return tuple(pts)

    @property
    def animates(self) -> bool:
        return any(len(self.keyed(p)) >= 2 for p in ("scale", "x", "y", "opacity"))


#: 「什么样的 transform 是合法的」—— **全项目唯一一份**,由 contracts/transform-cases.json 钉住。
#: 放在 Transform 类型旁边:范围是这个类型定义的一部分。写入侧(domain.sequences.operations
#: 的 clean_transform)引它做校验,读取侧(_read_transform / _read_keyframes)引它做防御 ——
#: 方向是 domain → media,和这个仓库里其余 16 处一致。
#:
#: 此前有三份互不相同的:写入 scale≤4、这里 scale≤10、关键帧 rotation±3600,而前端一处都不钳。
TRANSFORM_DEFAULTS: dict[str, float] = {"scale": 1.0, "x": 0.0, "y": 0.0, "rotation": 0.0, "opacity": 1.0}
TRANSFORM_BOUNDS: dict[str, tuple[float, float]] = {
    "scale": (0.01, 4.0),
    "x": (-10.0, 10.0),
    "y": (-10.0, 10.0),
    "rotation": (-180.0, 180.0),
    "opacity": (0.0, 1.0),
}

IDENTITY_TRANSFORM = Transform()


@dataclass(frozen=True)
class MaskSpec:
    """A geometric alpha mask applied in the clip's local coordinate space.

    ``circle`` is a true centred circle (the renderer centre-crops a square first), while
    ``rounded`` keeps the media rectangle and uses ``radius`` as a fraction of its shorter side.
    ``polygon`` cuts ``points`` out of the picture: corners in the media's own coordinates
    (0..1 from its top-left), so a crop, a slanted comic panel and any other straight-edged
    cut-out are the same thing.
    """

    shape: str = "none"  # none | rounded | circle | polygon
    radius: float = 0.0  # 0..0.5, used by rounded
    points: tuple[tuple[float, float], ...] = ()  # used by polygon


#: 多边形蒙版最少 / 最多几个角。
MASK_POINTS_RANGE = (3, 32)


@dataclass(frozen=True)
class BorderSpec:
    """A line drawn **inside** the element's edge (whatever its mask). ``width`` is in frame pixels at
    scale 1 and grows with the clip — it belongs to the picture, unlike the shadow."""

    enabled: bool = False
    color: str = "#ffffff"
    width: float = 8.0


@dataclass(frozen=True)
class WipeSpec:
    """A straight edge sweeping across the element: what it has passed is revealed (``wipe_in``) or gone
    (``wipe_out``). ``angle`` is the direction of travel in degrees: 0 → rightwards, 90 → downwards; anything
    in between sweeps with a slanted edge."""

    duration: float
    angle: float = 0.0


@dataclass(frozen=True)
class ShadowSpec:
    """Drop shadow in frame pixels, drawn under the element **after** placement: offset and blur do not
    follow the clip's scale or rotation (contracts/clip-shadow-cases.json). blur is the canvas shadowBlur, σ = blur / 2."""

    enabled: bool = False
    color: str = "#000000"
    opacity: float = 0.4
    blur: float = 24.0
    offset_x: float = 0.0
    offset_y: float = 12.0


@dataclass(frozen=True)
class ClipAppearance:
    mask: MaskSpec = MaskSpec()
    border: BorderSpec = BorderSpec()
    shadow: ShadowSpec = ShadowSpec()


DEFAULT_APPEARANCE = ClipAppearance()


@dataclass(frozen=True)
class Segment:
    """One contiguous piece of the output timeline: a clip or a gap.

    duration is output-timeline time: source duration divided by speed.
    fade_in/fade_out are the AUDIO fade lengths (afade); video_fade_in/out are the picture
    fade lengths (fade to/from black) — they're independent per the inspector's 音频/画面 split.
    """

    kind: str  # "clip" | "gap"
    duration: float
    source: ClipSource | None = None
    #: 时间线上的哪一段(版面测量按它指给人看);空档是空串。
    clip_id: str = ""
    #: 这一段在成片里有没有声音(图片 / 静音片段不算);剪口微淡变只加在有声的相邻段上。
    has_audio: bool = False
    speed: float = 1.0
    fade_in: float = 0.0
    fade_out: float = 0.0
    video_fade_in: float = 0.0
    video_fade_out: float = 0.0
    wipe_in: WipeSpec | None = None
    wipe_out: WipeSpec | None = None
    # A video-track clip carries its own audio (like PR/DaVinci) — gain/mute mix it.
    gain: float = 1.0
    muted: bool = False
    # 滤镜库那一级(ADR 0117 §1),在手动调色之前施加:按强度换算好的滑杆值 / 曲线 / 颗粒。没套滤镜 = 三者皆空。
    look_grade: tuple[tuple[str, float], ...] = ()
    look_curves: tuple[tuple[str, str], ...] = ()
    grain: float = 0.0
    # Manual grade: sorted (name, value) pairs, names from GRADE_FIELDS, values
    # clamped to [-1, 1] (0 entries dropped). Mirrors the predecessor project's color panel.
    grade: tuple[tuple[str, float], ...] = ()
    # Tone curves (DaVinci-style Luma/R/G/B), pre-formatted per channel as
    # (ffmpeg_key, "x/y x/y ...") — identity channels dropped, near-dup points
    # removed at plan time. Empty when all channels are identity.
    curves: tuple[tuple[str, str], ...] = ()
    # 3D LUT file_key (resolved to a path by the executor and burned in with
    # lut3d, after the slider/curve grade). Empty when no LUT is applied.
    lut: str = ""
    # Free-element placement over the frame (Canvas Phase 1b). Identity → the clip fills
    # the frame per fill_mode (fast path); otherwise it's composited over black.
    transform: Transform = IDENTITY_TRANSFORM
    appearance: ClipAppearance = DEFAULT_APPEARANCE
    # 音量关键帧:(t, gain) 归一化时间点,让片段自带音频的增益随时间插值(volume 时间表达式)。
    gain_keyframes: tuple[tuple[float, float], ...] = ()


#: 导出能选的格式。视频三种都带声音;音频三种只出整条时间线混好的声音 —— 画面那几层(底轨画面、上层、字幕、
#: 花字、AI 标识)执行时整条不建,见 render_executor。各自的编码见 render_executor 的 _CONTAINER_AUDIO / _video_encode_args。
VIDEO_CONTAINERS = ("mp4", "mov", "webm")
AUDIO_CONTAINERS = ("mp3", "wav", "m4a")


#: 没设过画布底色时的黑。
DEFAULT_BACKGROUND = "#000000"


@dataclass(frozen=True)
class OutputSettings:
    width: int
    height: int
    fps: float
    fill_mode: str = "cover"  # cover 裁剪 / contain 留边 / blur 模糊背景
    #: 画布底色(#rrggbb):没有画面的地方、contain 留的边、底轨片段缩小之后露出来的地方。
    background: str = DEFAULT_BACKGROUND
    # 编码参数(导出对话框可调):CRF 越小画质越高;preset 是 x264 速度档。
    crf: int = 20
    encode_preset: str = "veryfast"
    #: 写进成片文件的元数据(key, value),比如 AI 生成内容的 AIGC 隐式标识(ADR 0028 §5)。
    metadata: tuple[tuple[str, str], ...] = ()
    #: 响度标准化(导出对话框的开关):整条混音拉到 −14 LUFS / −1 dBTP。限幅不看它,总是有。
    loudnorm: bool = False
    #: 成片的格式(就是扩展名)。视频那几种画面 + 声音;音频那几种只出混好的声音(见 AUDIO_CONTAINERS)。
    container: str = "mp4"

    @property
    def audio_only(self) -> bool:
        return self.container in AUDIO_CONTAINERS


@dataclass(frozen=True)
class OverlayItem:
    """An upper-video-track clip composited over the base, positioned by its transform
    (Canvas Phase 1b — every video clip is a free element, same model as the base track)."""

    start: float
    duration: float
    source: ClipSource
    clip_id: str = ""
    transform: Transform = IDENTITY_TRANSFORM
    appearance: ClipAppearance = DEFAULT_APPEARANCE
    speed: float = 1.0
    look_grade: tuple[tuple[str, float], ...] = ()
    look_curves: tuple[tuple[str, str], ...] = ()
    grain: float = 0.0
    grade: tuple[tuple[str, float], ...] = ()
    curves: tuple[tuple[str, str], ...] = ()
    lut: str = ""
    video_fade_in: float = 0.0
    video_fade_out: float = 0.0
    wipe_in: WipeSpec | None = None
    wipe_out: WipeSpec | None = None


@dataclass(frozen=True)
class AudioItem:
    """An audio-track clip mixed over the base audio."""

    start: float
    duration: float
    source: ClipSource
    gain: float
    speed: float = 1.0
    fade_in: float = 0.0
    fade_out: float = 0.0
    # Ducking (闪避): timeline-time windows where this clip's gain is lowered because a
    # non-ducked audio source (e.g. a voiceover on another track) overlaps it.
    duck_windows: tuple[tuple[float, float], ...] = ()
    # From an overlay video track: its source may have no audio stream (silent video / image),
    # so the executor probes and skips it. Audio-track clips (optional=False) are always mixed.
    optional: bool = False
    # 音量关键帧:(t, gain) 归一化时间点,让这条音频的增益随时间插值(volume 时间表达式)。
    gain_keyframes: tuple[tuple[float, float], ...] = ()
    #: 哪条轨道上的声音:剪口微淡变只加在同一轨道的相邻片段之间。
    track_id: str = ""


@dataclass(frozen=True)
class SubtitleItem:
    """一框字幕,烧进成片:这段时间里各字幕轨上在场的字合成的那一框(见 scene.subtitle_frames)。
    text 里一道一行;框整体按序列字幕样式定位,和一条字幕自己写了几行没有区别。

    `glyphs`:逐字入场(ADR 0117 §3、0128)这一步画哪几个字、各是什么姿势;`animation`:入场 / 出场动效(按这一框的时长收好),
    有它的那一框不能并进静止的字幕轨,导出时单独一路、走元素变换管线。"""

    start: float
    duration: float
    text: str
    glyphs: text_looks.GlyphPhase = text_looks.WHOLE_TEXT
    animation: text_looks.AnimationPlan | None = None


#: 花字外描边的上限:字形轮廓外那一圈最宽是字号的多少。描边画在字外,再粗字芯也还在;但过了
#: 这条线,笔画之间的空隙被糊成一整块,尖角处的斜接尖刺也开始比字还显眼(霞鹜文楷实测)。
#: 前端 textStyle.ts 有一份同名常量(预览要在浏览器里自己算),两份都对着
#: contracts/text-stroke-cases.json 的 max_outer_ratio 测。
TEXT_STROKE_MAX_OUTER_RATIO = 0.15


def emphasis_segments(text: str) -> list[tuple[str, bool]]:
    """字幕 / 花字里的重点词(ADR 0117 §6):`**词**` 返回 `[(可见文字, 是否重点), ...]`,标记本身不出现。

    没有配对的 `**` 按普通文字原样留着;`****`(空内容)同样按普通文字。前端 textStyle.emphasisSegments
    是同一套切法(预览与导出 PNG 由 TextLook 画,libass 回落用这一份换成行内颜色标签)。"""
    out: list[tuple[str, bool]] = []

    def push(value: str, emphasis: bool) -> None:
        if not value:
            return
        if out and out[-1][1] == emphasis:
            out[-1] = (out[-1][0] + value, emphasis)
            return
        out.append((value, emphasis))

    cursor = 0
    while cursor < len(text):
        opened = text.find("**", cursor)
        if opened < 0:
            push(text[cursor:], False)
            break
        push(text[cursor:opened], False)
        closed = text.find("**", opened + 2)
        if closed < 0:
            push(text[opened:], False)
            break
        if closed == opened + 2:
            #: 中间一个字都没有:这对标记是字面星号,不是重点。
            push("**", False)
            cursor = opened + 2
            continue
        push(text[opened + 2:closed], True)
        cursor = closed + 2
    return out


def emphasis_visible_text(text: str) -> str:
    """去掉重点标记之后的可见文字(打字机按可见字计数,ASS 断行按它量宽)。"""
    return "".join(chunk for chunk, _ in emphasis_segments(text))


@dataclass(frozen=True)
class TextStyleSpec:
    """花字(独立文本元素)的逐条外观:每条自带一套样式,区别于序列级统一的 SubtitleStyleSpec。
    描边/阴影编译成 ASS 的 \\bord/\\shad;定位/缩放/旋转/透明度走 transform,不放这里。"""

    font_size: float = 48.0
    color: str = "#ffffff"
    #: 文字里 `**词**` 标出的重点词换这个颜色(ADR 0117 §6);预览 / 导出 PNG 由 TextLook 画,
    #: libass 回落换成行内 \1c 标签。默认暖金,压在深色底上仍然可读。
    emphasis_color: str = "#ffd166"
    stroke_color: str = "#000000"
    stroke_width: float = 0.0
    shadow: float = 0.0
    bold: bool = True
    italic: bool = False
    align: str = "center"  # left | center | right —— 单点定位时的锚点对齐
    font_family: str = ""
    font_id: str = ""  # 上传字体 id;导出侧据此解析真实字族名与 fontsdir
    font_dir: str = ""
    #: ADR 0117 §2 的艺术字字段。PNG 路径由前端 TextLook 原样画出;libass 回落只用得上纯色那几项。
    shadow_color: str = "#000000"
    letter_spacing: float = 0.0  # em
    #: 行高倍数、最大宽度占画幅比例(0 = 不限制)、超出最大宽度时自动缩小字号。
    line_height: float = 1.2
    max_width: float = 0.0
    auto_shrink: bool = False
    gradient: tuple[str, str, float] | None = None  # (from, to, angle°)
    box: tuple[str, float, float, float, float] | None = None  # (color, opacity, radius, padding_x, padding_y) —— 后三个是 em

    @property
    def fill_color(self) -> str:
        """纯色填充(libass 回落):有渐变时取起点色。"""
        return self.gradient[0] if self.gradient else self.color

    def view(self) -> dict:
        """交给前端 TextLook 的那份(和 clip.effects.text_style 同一个形状;导出缩放过的字号 / 描边 / 阴影已经乘进去)。"""
        view = {
            "font_size": self.font_size, "color": self.color, "stroke_color": self.stroke_color,
            "emphasis_color": self.emphasis_color,
            "stroke_width": self.stroke_width, "shadow": self.shadow, "shadow_color": self.shadow_color,
            "bold": self.bold, "italic": self.italic, "align": self.align, "letter_spacing": self.letter_spacing,
            "gradient": {"from": self.gradient[0], "to": self.gradient[1], "angle": self.gradient[2]} if self.gradient else None,
            "box": ({"color": self.box[0], "opacity": self.box[1], "radius": self.box[2], "padding_x": self.box[3],
                     "padding_y": self.box[4]} if self.box else None),
            "font_family": self.font_family, "font_id": self.font_id,
        }
        # 新字段只有非默认才下发,旧的 text-style 契约与已有工程输出保持不变。
        if self.line_height != 1.2:
            view["line_height"] = self.line_height
        if self.max_width > 0:
            view["max_width"] = self.max_width
        if self.auto_shrink:
            view["auto_shrink"] = True
        return view

    @property
    def outer_stroke_px(self) -> float:
        """描边在字形轮廓**外**那一圈的宽度(帧像素)。三条路径都只画这一圈:预览与导出 PNG 用
        `paint-order: stroke fill` 让填充盖回向内的那一半,libass 的 \\bord 本来就是纯外描边。

        stroke_width 是历史上「居中描边」的线宽 —— 一半在字外、一半压进字里,细笔画字体的白芯
        因此被吃掉。外圈取它的一半,正好是那时向外伸出的部分:已有花字的外轮廓一个像素都不动,
        不用迁移数据,还回来的只有字芯。再按字号封顶(见 TEXT_STROKE_MAX_OUTER_RATIO)。"""
        return min(self.stroke_width / 2, self.font_size * TEXT_STROKE_MAX_OUTER_RATIO)


DEFAULT_TEXT_STYLE = TextStyleSpec()


#: 字幕的默认字体栈(和前端 subtitleStyle.ts 的 SYSTEM_FONT_STACK 同一串,由 contracts/subtitle-cases.json 钉住):
#: 字幕默认用系统黑体,和花字继承的应用字体不同。
SUBTITLE_FONT_STACK = 'system-ui, -apple-system, "PingFang SC", "Microsoft YaHei", "Helvetica Neue", sans-serif'
#: 字幕框的排版:最宽占画面宽的 86%、行高 1.45 —— 字幕会折行,花字不会,这是字幕独有的两项。
SUBTITLE_MAX_WIDTH_RATIO = 0.86
SUBTITLE_LINE_HEIGHT = 1.45
SUBTITLE_ANCHORS = ("bottom", "center", "top")

#: 平台安全区(ADR 0117 §6):右侧按钮、底部说明栏压住画面的那一圈。(top, right, bottom, left) 是画幅比例。
#: 竖屏的右侧按钮更宽、底部说明栏更高。前端 subtitleStyle.ts 的 SUBTITLE_SAFE_INSETS 是同一组数,
#: 由 contracts/subtitle-cases.json 钉住。
SUBTITLE_SAFE_INSETS = {
    "portrait": (0.08, 0.15, 0.20, 0.05),
    "landscape": (0.08, 0.08, 0.12, 0.08),
}


def subtitle_safe_insets(width: float, height: float) -> tuple[float, float, float, float]:
    """画幅朝上为竖屏(高 > 宽);方形按横屏算。"""
    return SUBTITLE_SAFE_INSETS["portrait" if height > width else "landscape"]


@dataclass(frozen=True)
class SubtitleStyleSpec:
    """序列级字幕样式(ADR 0117 §3):外观是一份 TextLook(和花字同一个组件画),位置是锚点。

    `x / y` 和 transform 同一套半帧单位(x=0 水平居中,y=1 画面底边);`anchor` 说这个点是框的哪条边 ——
    底部字幕折成两行时要往上长、顶部的往下长,只给一个中心点做不到。`animation` 是每一框都用的入场 / 出场
    (`(槽, id, 时长或 None)`;不含循环)。"""

    look: TextStyleSpec
    x: float = 0.0
    y: float = 0.84
    anchor: str = "bottom"
    #: 平台安全区开关:开着的导出把框拉进避让区内;关着一字不改(ADR 0117 §6)。
    safe_area: bool = False
    animation: tuple[tuple[str, str, float | None], ...] = ()

    def animation_raw(self) -> dict[str, dict[str, Any]]:
        return {slot: {"id": anim_id, **({"duration": duration} if duration is not None else {})}
                for slot, anim_id, duration in self.animation}

    def view(self) -> dict[str, Any]:
        """和 sequence.subtitle_style 同一个形状(前端 readSubtitleStyle 读出来的也是它)。"""
        return {**self.look.view(), "x": self.x, "y": self.y, "anchor": self.anchor,
                "safe_area": self.safe_area, "animation": self.animation_raw()}


#: 字幕的默认:外观和花字同一份 TextLook,只是默认不同 —— 32 号系统黑体、半透明黑底框,底部离边 8%。
#: 读取时缺的、读不了的字段回落到这里(显式写了 `box: null` 是不要底框,不回落)。
DEFAULT_SUBTITLE_STYLE = SubtitleStyleSpec(
    look=TextStyleSpec(font_size=32.0, box=("#000000", 0.5, 0.33, 0.55, 0.16), font_family=SUBTITLE_FONT_STACK),
)


def subtitle_box_origin(style: SubtitleStyleSpec, bw: float, bh: float, w: int, h: int) -> tuple[int, int]:
    """字幕框左上角坐标(ADR 0117 §3):`x` 是框的水平中心,`y` 是 `anchor` 那条边 —— 底部锚点时框往上长、
    顶部锚点往下长、居中上下各长一半。坐标和 transform 同一套半帧单位(镜像预览 subtitlePlacementCss)。

    开了平台安全区(ADR 0117 §6)时再整体拉进避让区以内 —— 先算、后钳,最后才四舍五入;预览拖放用同一组
    比例按实际框矩形吸回去,`subtitleBoxOrigin` 这里是同一个式子。

    由 contracts/subtitle-cases.json 钉住,前端 subtitleStyle.parity.test.ts 跑同一份语料。`bw / bh` 是**框**的尺寸
    (渲出来的 PNG 四周还有一圈留给描边投影的边,调用方自己减)。"""
    cx = (0.5 + style.x * 0.5) * w
    ay = (0.5 + style.y * 0.5) * h
    left = cx - bw / 2
    top = {"bottom": ay - bh, "center": ay - bh / 2}.get(style.anchor, ay)
    if style.safe_area:
        top_inset, right_inset, bottom_inset, left_inset = subtitle_safe_insets(w, h)
        #: 框比安全区还宽 / 高时贴住安全区的左上角,不反向钳。
        left = max(left_inset * w, min(w - right_inset * w - bw, left))
        top = max(top_inset * h, min(h - bottom_inset * h - bh, top))
    #: 四舍五入(.5 进位,和前端 Math.round 一致;Python 的 round 是银行家舍入)
    return math.floor(left + 0.5), math.floor(top + 0.5)


@dataclass(frozen=True)
class TextOverlayItem:
    """video 轨上的花字:文字 + 逐条样式 + transform 定位(与画面自由元素同一套 transform)。"""

    start: float
    duration: float
    text: str
    style: TextStyleSpec = DEFAULT_TEXT_STYLE
    transform: Transform = field(default_factory=Transform)
    #: 逐字入场(ADR 0117 §2、0128)的这一步:画哪几个字、各是什么姿势。一条逐字入场的花字展开成几条相邻的条目。
    glyphs: text_looks.GlyphPhase = text_looks.WHOLE_TEXT
    clip_id: str = ""


@dataclass(frozen=True)
class AiLabelItem:
    """「AI 生成」显式标识的一块(ADR 0028 §5)。不是花字:用户改不了它的样子,它也不跟画面走。

    样式固定成**半透明深色底框 + 白字**,压在纯黑、纯白、花哨的画面上都读得出 —— 此前借花字的样式
    (白字 + 黑描边),浏览器的描边是骑在字形轮廓上画的,小字号下黑边把白芯吃掉大半,压在深色画面上
    几乎看不见。字号、边距都是**输出像素**,按画幅短边算(_ai_label_items):换分辨率导出跟着缩放。

    placement:top_left 是片头那一块大字,贴左上角;top_right 是整片右上角那一行。两块都**按边距贴边**:标识的
    外沿离画面边缘 margin 像素,长短不同的文字(「AI 生成」/「AI-generated」)都不会被裁。

    片头那块此前在画面**正中**:数字人出镜、口播的片头,人脸正好在中间,那块大字整整三秒压在主播嘴上(付费实测)。
    挪到左上角:起始画面上照样显著(标识办法要的是「起始画面」加显著提示,没有要求居中),而人脸在中间、字幕在
    下方,左上角两样都不挡。"""

    start: float
    duration: float
    text: str
    font_size: float
    placement: str  # top_left | top_right
    margin: float = 0.0


@dataclass(frozen=True)
class RenderPlan:
    sequence_id: str
    sequence_revision: int
    timeline_duration: float
    video_segments: tuple[Segment, ...]
    output: OutputSettings
    overlays: tuple[OverlayItem, ...] = ()
    audio_overlays: tuple[AudioItem, ...] = ()
    subtitles: tuple[SubtitleItem, ...] = ()
    subtitle_style: SubtitleStyleSpec = DEFAULT_SUBTITLE_STYLE
    text_overlays: tuple[TextOverlayItem, ...] = ()
    #: 「AI 生成」显式标识,画在最上面(字幕、花字之上)。
    ai_labels: tuple[AiLabelItem, ...] = ()
    # Solo: silence the base video track's audio (a soloed track elsewhere took over).
    mute_base_audio: bool = False
    # 基底视频轨自己的声音被闪避的时间窗。**它和 AudioItem.duck_windows 不是一回事**:
    # 上层视频轨的声音走 audio_overlays(每段一份窗口),而基底轨的声音是 concat 出来的
    # 一整条,只能整条压 —— 译配正是这个形状(原片在基底轨上,配音在音频轨上)。
    base_audio_duck_windows: tuple[tuple[float, float], ...] = ()
    render_plan_hash: str = field(default="")

    def with_hash(self) -> "RenderPlan":
        digest = hashlib.sha256(
            json.dumps(asdict(self), sort_keys=True, default=str).encode()
        ).hexdigest()[:32]
        return RenderPlan(
            sequence_id=self.sequence_id,
            sequence_revision=self.sequence_revision,
            timeline_duration=self.timeline_duration,
            video_segments=self.video_segments,
            output=self.output,
            overlays=self.overlays,
            audio_overlays=self.audio_overlays,
            subtitles=self.subtitles,
            subtitle_style=self.subtitle_style,
            text_overlays=self.text_overlays,
            ai_labels=self.ai_labels,
            mute_base_audio=self.mute_base_audio,
            base_audio_duck_windows=self.base_audio_duck_windows,
            render_plan_hash=digest,
        )


class RenderPlanError(ValueError):
    pass


GAP_EPSILON = 1e-6
#: 剪口去爆音(ADR 0117 §5):相邻两段声音都没有用户淡变时,各加 10 ms 微淡入 / 淡出。
#: 只改计划,不改片段;预览 audioMix 用同一个数,两边听起来一致。
MICRO_FADE = 0.010

_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")




X264_PRESETS = frozenset(
    {"ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"}
)


def build_render_plan(
    *,
    sequence_id: str,
    revision: int,
    width: int,
    height: int,
    fps: float,
    clips: list[dict],
    assets: dict[str, dict],
    overlay_clips: list[dict] | None = None,
    audio_clips: list[dict] | None = None,
    subtitle_clips: list[dict] | None = None,
    subtitle_style: dict | None = None,
    text_overlays: list[dict] | None = None,
    luts: dict[str, str] | None = None,
    fill_mode: str = "cover",
    background: str = DEFAULT_BACKGROUND,
    solo_active: bool = False,
    mute_base_audio: bool = False,
    duck_base_audio: bool = False,
    crf: int = 20,
    encode_preset: str = "veryfast",
    ai_label: str = "",
    metadata: tuple[tuple[str, str], ...] = (),
    loudness_normalize: bool = False,
    pixel_scale: float = 1.0,
    container: str = "mp4",
) -> RenderPlan:
    """
    clips: [{id, asset_id, timeline_start, src_in, src_out, has_audio}] from the base video track.
        has_audio marks a clip whose sound ducked tracks must yield to (a video, not an image).
    overlay_clips: clips from upper video tracks (may carry effects.pip {x,y,scale}).
    audio_clips: clips from audio tracks ({..., gain, muted}).
    assets: {asset_id: {file_key}}.
    Overlaps on the base track are rejected; gaps become silent segments of the canvas background colour.
    ai_label: 显式标识的那几个字(空 = 不加);见 _ai_label_items。metadata: 写进文件的元数据。
    pixel_scale: 输出画幅 ÷ 序列画幅(降分辨率导出时 < 1)。片段里以序列像素记的量 —— 字幕 / 花字的字号、描边、
        阴影,画面元素投影的模糊和偏移 —— 都乘它;位置、缩放这些按画幅比例记的量不用。
    """
    if container not in VIDEO_CONTAINERS + AUDIO_CONTAINERS:
        raise RenderPlanError(f"Unknown export format {container!r}")
    ordered = sorted(clips, key=lambda c: float(c["timeline_start"]))
    segments: list[Segment] = []
    #: 基底轨上有声音的那几段(时间线时间)。闪避轨要给它们让路,见下面的 key_spans。
    base_sound_spans: list[tuple[float, float]] = []
    cursor = 0.0
    for clip in ordered:
        start = float(clip["timeline_start"])
        speed, duration = _clip_timing(clip)
        if start < cursor - GAP_EPSILON:
            raise RenderPlanError(f"Clip {clip['id']} overlaps the previous clip")
        asset = assets.get(clip["asset_id"])
        if asset is None or not asset.get("file_key"):
            raise RenderPlanError(f"Clip {clip['id']} references an asset without a file")
        if start > cursor + GAP_EPSILON:
            segments.append(Segment(kind="gap", duration=round(start - cursor, 6)))
        fade_in, fade_out = _clip_fades(clip, duration)
        effects = clip.get("effects") or {}
        segments.append(
            Segment(
                kind="clip",
                clip_id=str(clip["id"]),
                duration=round(duration, 6),
                source=ClipSource(
                    asset_id=clip["asset_id"],
                    file_key=asset["file_key"],
                    src_in=float(clip["src_in"]),
                    src_out=float(clip["src_out"]),
                ),
                speed=speed,
                fade_in=fade_in,
                fade_out=fade_out,
                gain=float(clip.get("gain", 1.0)),
                gain_keyframes=_read_gain_keyframes(effects),
                muted=bool(clip.get("muted")),
                has_audio=bool(clip.get("has_audio")) and not bool(clip.get("muted")),
                **_visual_effects(clip, duration, luts),
                transform=_read_transform(clip),
                appearance=_scale_appearance(_read_appearance(effects), pixel_scale),
            )
        )
        #: 基底轨的环境声(雨声、水滴)仍然混进成片,但不当作闪避的触发源:它不是说话的人,
        #: 让它把配乐压下去只会让整段更轻。见 clip_properties.clean_effects 的 ambience。
        if clip.get("has_audio") and not clip.get("muted") and not effects.get("ambience"):
            base_sound_spans.append((start, start + duration))
        cursor = start + duration

    # 基底轨空着(只有音频轨、只有字幕、只有上层画面)不是错:底下整条是黑场,和中间的空档、尾巴上的空档
    # 同一种黑,由下面补尾巴那一步补上。此前这里直接拒绝(「Sequence has no clips to render」),
    # 只有声音的时间线因此导不出来 —— 连导出音频都没有路走。真正什么都没有的,在算完时长之后拒绝。
    duration = cursor
    overlays: list[OverlayItem] = []
    #: 叠放次序就是传进来的次序(scene.overlay_tracks:下面的轨在前)。**不按开始时间重排** —— 那样一段后开始的
    #: 下层画面会盖住先开始的上层画面,而预览按轨道叠,成片就不是用户看到的那样。
    for clip in overlay_clips or []:
        source = _require_source(assets, clip)
        speed, clip_duration = _clip_timing(clip)
        overlays.append(
            OverlayItem(
                start=float(clip["timeline_start"]),
                duration=round(clip_duration, 6),
                source=source,
                clip_id=str(clip["id"]),
                speed=speed,
                **_visual_effects(clip, clip_duration, luts),
                transform=_read_transform(clip),
                appearance=_scale_appearance(_read_appearance(clip.get("effects") or {}), pixel_scale),
            )
        )
        duration = max(duration, float(clip["timeline_start"]) + clip_duration)

    # Solo silences non-soloed clips; then a ducked clip's gain is lowered during windows
    # where a non-ducked audible clip (e.g. a voiceover on another track) overlaps it.
    audible: list[tuple[dict, ClipSource, float, float]] = []
    for clip in sorted(audio_clips or [], key=lambda c: float(c["timeline_start"])):
        if clip.get("muted"):
            continue
        if solo_active and not clip.get("solo"):
            continue
        source = _require_source(assets, clip)
        speed, clip_duration = _clip_timing(clip)
        audible.append((clip, source, float(clip["timeline_start"]), clip_duration))

    key_spans = [(start, start + dur) for clip, _, start, dur in audible if not clip.get("duck")]
    # **基底轨的声音也是「别的声音」。** 最常见的闪避就是这个形状:人声在基底视频里,音乐在音频轨上
    # 标了闪避。此前触发源只认音频轨 / 上层视频轨,于是这种片子里按下闪避什么都不发生。
    # 基底轨被静音、被独奏关掉、或者自己也标了闪避(它自己在让路)时不算。
    if not mute_base_audio and not duck_base_audio:
        key_spans += base_sound_spans
    audio_overlays: list[AudioItem] = []
    for clip, source, start, clip_duration in audible:
        fade_in, fade_out = _clip_fades(clip, clip_duration)
        windows = _duck_windows(start, start + clip_duration, key_spans) if clip.get("duck") else ()
        audio_overlays.append(
            AudioItem(
                start=start,
                duration=round(clip_duration, 6),
                source=source,
                speed=_clip_timing(clip)[0],
                gain=float(clip.get("gain", 1.0)),
                gain_keyframes=_read_gain_keyframes(clip.get("effects") or {}),
                fade_in=fade_in,
                fade_out=fade_out,
                duck_windows=windows,
                optional=bool(clip.get("optional")),
                track_id=str(clip.get("track_id") or ""),
            )
        )
        duration = max(duration, start + clip_duration)

    # 字幕:同一时刻各字幕轨上在场的字合成一框(clip["lane"] 是它在框里排第几道,见 scene.subtitle_lanes),
    # 按「那一框字不变」切成段。每条先过一遍 _clip_timing:倍速越界、时长非正照旧在这里拒绝。
    drawn_subtitles = [clip for clip in subtitle_clips or [] if subtitle_text(clip)]
    for clip in drawn_subtitles:
        _clip_timing(clip)
    lanes = {str(clip["id"]): int(clip.get("lane") or 0) for clip in drawn_subtitles}
    frames = subtitle_frames(drawn_subtitles, lanes)
    subtitle_style_spec = read_subtitle_style(subtitle_style)
    subtitles = [item for frame in frames for item in _subtitle_items(frame, subtitle_style_spec)]
    duration = max([duration, *(frame.end for frame in frames)])

    # 花字:video 轨上无 asset 的文本元素,每条自带样式,用 transform 定位(与画面元素同一套)。
    text_items: list[TextOverlayItem] = []
    #: 次序同上:scene.text_layers 给的就是从下到上。
    for clip in text_overlays or []:
        text = str(clip.get("text_override") or "").strip()
        if not text:
            continue
        speed, clip_duration = _clip_timing(clip)
        text_items.extend(_text_overlay_items(clip, text, clip_duration, pixel_scale))
        duration = max(duration, float(clip["timeline_start"]) + clip_duration)

    # 底轨(base = 最底有片段的视频轨)若比上层视频/音频/字幕短,给画面补一段尾部黑场,
    # 让视频延伸到整条时间线时长。否则视频在 base 结束处就截断——上层视频(叠加层)、音频、
    # 字幕还在往后走,画面却没了,导出比预览短一大截、内容对不上(用户报的「预览与导出完全不同」)。
    if duration <= GAP_EPSILON:
        raise RenderPlanError(tr("renderErr_nothingToExport"))
    if cursor < duration - GAP_EPSILON:
        segments.append(Segment(kind="gap", duration=round(duration - cursor, 6)))
    segments = _apply_micro_fades(segments)
    audio_overlays = _apply_audio_micro_fades(audio_overlays)

    plan = RenderPlan(
        sequence_id=sequence_id,
        sequence_revision=revision,
        timeline_duration=round(duration, 6),
        video_segments=tuple(segments),
        output=OutputSettings(
            width=width, height=height, fps=fps, fill_mode=fill_mode if fill_mode in ("cover", "contain", "blur") else "cover",
            background=read_color(background, DEFAULT_BACKGROUND),
            crf=max(0, min(51, int(crf))), encode_preset=encode_preset if encode_preset in X264_PRESETS else "veryfast",
            metadata=tuple(metadata),
            loudnorm=loudness_normalize,
            container=container,
        ),
        overlays=tuple(overlays),
        audio_overlays=tuple(audio_overlays),
        subtitles=tuple(subtitles),
        subtitle_style=_scale_subtitle_style(subtitle_style_spec, pixel_scale),
        text_overlays=tuple(text_items),
        ai_labels=_ai_label_items(ai_label, duration, width, height) if ai_label and duration > 0 else (),
        mute_base_audio=mute_base_audio,
        # 基底轨被静音时无所谓闪避;窗口按整条时间线算 —— 基底声音是 concat 出来的一整条,
        # 哪几段有声音要到执行时探过才知道,而在没有声音的地方压音量本来就是空操作。
        base_audio_duck_windows=(
            _duck_windows(0.0, duration, key_spans) if duck_base_audio and not mute_base_audio else ()
        ),
    )
    return plan.with_hash()


#: 片头那一块显式标识停多久(秒)。《人工智能生成合成内容标识办法》要求视频在**起始画面**和播放区域周边加提示。
AI_LABEL_OPENING_SECONDS = 3.0


#: 标识的大小按画幅**短边**的比例给(输出像素):1080 宽的竖屏片头字 65 px、角标 30 px;720 宽的 43 / 20 px。
AI_LABEL_OPENING_SIZE = 0.06
AI_LABEL_CORNER_SIZE = 0.028
AI_LABEL_CORNER_MARGIN = 0.03
#: 角标再小就读不出了(480p 的短边乘出来只有 13 px)。
AI_LABEL_MIN_SIZE = 16.0


def _ai_label_items(text: str, duration: float, width: int, height: int) -> tuple[AiLabelItem, ...]:
    """显式标识(ADR 0028 §5):片头左上角一块大字,整片右上角一行小字。成片里有,预览里没有(预览不是要发布的东西)。"""
    short = min(width, height)
    margin = round(short * AI_LABEL_CORNER_MARGIN)
    return (
        AiLabelItem(start=0.0, duration=round(min(AI_LABEL_OPENING_SECONDS, duration), 6), text=text,
                    font_size=round(max(AI_LABEL_MIN_SIZE, short * AI_LABEL_OPENING_SIZE), 1), placement="top_left",
                    margin=margin),
        AiLabelItem(start=0.0, duration=round(duration, 6), text=text,
                    font_size=round(max(AI_LABEL_MIN_SIZE, short * AI_LABEL_CORNER_SIZE), 1), placement="top_right",
                    margin=margin),
    )


def _clip_timing(clip: dict) -> tuple[float, float]:
    speed = float(clip.get("speed") if clip.get("speed") is not None else 1.0)
    if not 0.25 <= speed <= 4.0:
        raise RenderPlanError(f"Clip {clip['id']} has speed outside [0.25, 4]")
    duration = (float(clip["src_out"]) - float(clip["src_in"])) / speed
    if duration <= 0:
        raise RenderPlanError(f"Clip {clip['id']} has non-positive duration")
    return speed, duration


def _visual_effects(clip: dict, duration: float, luts: dict[str, str] | None) -> dict:
    effects = clip.get("effects") or {}
    try:
        chosen = read_look(effects.get("look"))
    except KeyError as exc:
        raise RenderPlanError(f"Clip {clip['id']} uses an unknown look {exc.args[0]!r}") from None
    applied = apply_look(*chosen) if chosen else None
    grade = effects.get("color") or {}
    lut_id = str(grade.get("lut") or "")
    lut_key = (luts or {}).get(lut_id, "")
    if lut_id and not lut_key:
        raise RenderPlanError(f"Clip {clip['id']} references an unknown LUT {lut_id!r}")
    fade_in, fade_out = _video_fades(clip, duration)
    wipe_in, wipe_out = clip_wipes(effects, duration)
    look = dict(
        look_grade=tuple(sorted((name, value) for name, value in applied.grade.items())) if applied else (),
        look_curves=_curve_specs({channel: list(points) for channel, points in applied.curves.items()}) if applied else (),
        grain=applied.grain if applied else 0.0,
    )
    return dict(**look, grade=tuple((name, _grade_value(grade, name)) for name in GRADE_FIELDS if _grade_value(grade, name)),
                curves=_curve_specs(grade.get("curves")), lut=lut_key,
                video_fade_in=fade_in, video_fade_out=fade_out, wipe_in=wipe_in, wipe_out=wipe_out)


def _duck_windows(
    start: float, end: float, key_spans: list[tuple[float, float]]
) -> tuple[tuple[float, float], ...]:
    """Merged timeline-time windows within [start, end] that overlap any key span (the spans of
    non-ducked audible clips). These are where a ducked clip's gain gets lowered."""
    raw = sorted(
        (max(start, k0), min(end, k1)) for k0, k1 in key_spans if min(end, k1) - max(start, k0) > 0.01
    )
    if not raw:
        return ()
    merged: list[list[float]] = [list(raw[0])]
    for lo, hi in raw[1:]:
        if lo <= merged[-1][1] + 0.01:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    return tuple((round(lo, 6), round(hi, 6)) for lo, hi in merged)


# 降分辨率导出:以序列像素记的量乘输出比例(见 build_render_plan 的 pixel_scale)。此前只有字幕字号跟着缩
# (而且是在 domain 里改字典),花字的字号 / 描边 / 阴影、画面元素投影的模糊 / 偏移都还是原尺寸 —— 1080 的竖屏
# 导成 720,花字比预览大一半,投影糊成一片。读取函数(和前端对账的那几个)不动,缩放是读完之后单独一步。

def _scale_subtitle_style(style: SubtitleStyleSpec, k: float) -> SubtitleStyleSpec:
    return style if k == 1.0 else replace(style, look=_scale_text_style(style.look, k))


def _subtitle_items(frame: Any, style: SubtitleStyleSpec) -> list[SubtitleItem]:
    """一框字幕 → 渲染条目。每一框都用序列字幕样式里的入场 / 出场(ADR 0117 §3):逐字入场切成几条相邻的静止条目
    (照样并进字幕轨);变换类的动效整框带着 `animation`,导出时单独一路走元素变换管线。"""
    duration = round(frame.end - frame.start, 6)
    plan = text_looks.read_animation(style.animation_raw(), duration)
    visible = emphasis_visible_text(frame.text)
    if plan.by_glyph:
        moving = replace(plan, entry=None, entry_duration=0.0)
        return [
            SubtitleItem(start=round(frame.start + begin, 6), duration=round(end - begin, 6), text=frame.text,
                         glyphs=phase,
                         #: 逐字入场切出来的那几条里只有最后一条带着出场(时间窗按它自己的算)
                         animation=_window_plan(moving, duration, begin, end))
            for begin, end, phase in text_looks.glyph_phases(visible, plan, duration)
            if end - begin > GAP_EPSILON
        ]
    moving = plan if any(spec is not None and spec.moves_whole_text for spec in (plan.entry, plan.exit)) else None
    return [SubtitleItem(start=frame.start, duration=duration, text=frame.text, animation=moving)]


def _window_plan(plan: text_looks.AnimationPlan, total: float, begin: float, end: float) -> text_looks.AnimationPlan | None:
    """逐字入场切开之后,出场动效只落在最后一段里:那一段够长就照用,否则按它的长度收。"""
    if plan.exit is None or not plan.exit.keys or total - end > GAP_EPSILON:
        return None
    span = end - begin
    return replace(plan, exit_duration=round(min(plan.exit_duration, span), 6))


def _text_overlay_items(clip: dict, text: str, clip_duration: float, pixel_scale: float) -> list[TextOverlayItem]:
    """一条花字片段 → 渲染条目。文字动效(ADR 0117 §2)在这里烘焙进 transform 的关键帧(和预览 textAnimation 同一套);
    逐字入场按先后切成几条相邻的条目,每条画当时在场的那几个字,关键帧按各自的时间窗切开。"""
    effects = clip.get("effects") or {}
    clip_id = str(clip.get("id") or "")
    start = float(clip["timeline_start"])
    style = _scale_text_style(_read_text_style(effects.get("text_style")), pixel_scale)
    plan = text_looks.read_animation(effects.get("text_animation"), clip_duration)
    transform = bake_transform(_read_transform(clip), plan, clip_duration)
    if not plan.by_glyph:
        return [TextOverlayItem(start=start, duration=round(clip_duration, 6), text=text, style=style, transform=transform,
                                clip_id=clip_id)]
    visible = emphasis_visible_text(text)
    return [
        TextOverlayItem(
            clip_id=clip_id,
            start=round(start + begin, 6), duration=round(end - begin, 6), text=text, style=style,
            transform=_slice_transform(transform, begin / clip_duration, end / clip_duration),
            glyphs=phase,
        )
        for begin, end, phase in text_looks.glyph_phases(visible, plan, clip_duration)
        if end - begin > GAP_EPSILON
    ]


def bake_transform(transform: Transform, plan: text_looks.AnimationPlan, duration: float) -> Transform:
    """把动效烘焙进 transform。烘焙后一直不变的属性收回成静态值,只把真在动的留成关键帧(表达式短、ASS 段少)。"""
    if not any(spec is not None and spec.moves_whole_text for spec in (plan.entry, plan.exit, plan.loop)):
        return transform
    by_time: dict[float, dict[str, float]] = {}
    for t, prop, value in transform.keyframes:
        by_time.setdefault(t, {"t": t})[prop] = value
    base = {prop: getattr(transform, prop) for prop in text_looks.PROPS}
    baked = text_looks.bake(base, [by_time[t] for t in sorted(by_time)], plan, duration)
    statics: dict[str, float] = {}
    keyframes: list[tuple[float, str, float]] = []
    for prop in text_looks.PROPS:
        values = {point[prop] for point in baked}
        if len(values) == 1:
            statics[prop] = values.pop()
        else:
            keyframes += [(point["t"], prop, point[prop]) for point in baked]
    return replace(transform, keyframes=tuple(sorted(keyframes)), **statics)


def _slice_transform(transform: Transform, t0: float, t1: float) -> Transform:
    """关键帧轨的一段 [t0, t1] 重新归一化成 [0, 1](逐字入场每一条只占片段的一小段时间)。

    这一段里正好没动的属性也留着头尾两个点:不动的元素按偶数像素摆,动的按小数摆(ADR 0130)。同一条字这一步不动、
    下一步跟着镜头动,换一种摆法就会跳一两个像素。透明度不挪地方,不变就收回成静态值。"""
    if not transform.keyframes or t1 - t0 <= 1e-9:
        return transform
    statics: dict[str, float] = {}
    keyframes: list[tuple[float, str, float]] = []
    for prop in text_looks.PROPS:
        points = list(transform.keyed(prop))
        if not points:
            continue
        inner = [((t - t0) / (t1 - t0), value) for t, value in points if t0 < t < t1]
        edges = [(0.0, text_looks.sample_track(points, t0, 0.0)), *inner, (1.0, text_looks.sample_track(points, t1, 0.0))]
        sliced = [(round(t, 6), prop, round(value, 6)) for t, value in edges]
        if len({value for _t, _p, value in sliced}) > 1:
            keyframes += sliced
        elif prop == "opacity":
            statics[prop] = sliced[0][2]
        else:
            keyframes += [sliced[0], sliced[-1]]
    return replace(transform, keyframes=tuple(sorted(keyframes)), **statics)


def _scale_text_style(style: TextStyleSpec, k: float) -> TextStyleSpec:
    if k == 1.0:
        return style
    return replace(style, font_size=round(style.font_size * k, 3), stroke_width=round(style.stroke_width * k, 3),
                   shadow=round(style.shadow * k, 3))


def _scale_appearance(appearance: ClipAppearance, k: float) -> ClipAppearance:
    if k == 1.0:
        return appearance
    shadow, border = appearance.shadow, appearance.border
    return replace(appearance, border=replace(border, width=round(border.width * k, 3)), shadow=replace(shadow, blur=round(shadow.blur * k, 3),
                                              offset_x=round(shadow.offset_x * k, 3), offset_y=round(shadow.offset_y * k, 3)))


def read_subtitle_style(raw: dict | None) -> SubtitleStyleSpec:
    """sequence.subtitle_style → 校验过的字幕样式,逐字段回落默认。和前端 readSubtitleStyle 由 contracts/subtitle-cases.json 钉住;
    外观部分就是 `_read_text_style`(缺的键先补字幕自己的默认值)。认不出的动效 id 当没有。"""
    raw = raw if isinstance(raw, dict) else {}
    look = _read_text_style(raw, DEFAULT_SUBTITLE_STYLE.look)

    def coord(key: str, default: float) -> float:
        got = raw.get(key, default)
        try:
            value = float(got)
        except (TypeError, ValueError):
            return default
        return default if isinstance(got, bool) or not math.isfinite(value) else max(-1.0, min(1.0, value))

    anchor = str(raw.get("anchor", DEFAULT_SUBTITLE_STYLE.anchor))
    animation: list[tuple[str, str, float | None]] = []
    slots = raw.get("animation") if isinstance(raw.get("animation"), dict) else {}
    for slot in ("in", "out"):
        entry = slots.get(slot)
        found = text_looks.animation(str(entry.get("id") or "")) if isinstance(entry, dict) else None
        if found is None or found.kind != slot:
            continue
        try:
            duration = None if entry.get("duration") is None else float(entry["duration"])
        except (TypeError, ValueError):
            duration = None
        duration = None if duration is None or not math.isfinite(duration) else max(0.05, min(10.0, duration))
        animation.append((slot, found.id, duration))
    return SubtitleStyleSpec(
        look=look,
        x=coord("x", DEFAULT_SUBTITLE_STYLE.x),
        y=coord("y", DEFAULT_SUBTITLE_STYLE.y),
        anchor=anchor if anchor in SUBTITLE_ANCHORS else DEFAULT_SUBTITLE_STYLE.anchor,
        safe_area=bool(raw["safe_area"]) if raw.get("safe_area") is not None else DEFAULT_SUBTITLE_STYLE.safe_area,
        animation=tuple(animation),
    )


#: 样式里每个数的范围,和它按什么算:px 是序列画幅上的像素,em 是字号的倍数,line 是行高倍数,frame 是画幅宽的比例。
#: 读取时超出的钳回来(旧数据照样画得出);智能体新写的在 op_args 里直接拒 —— 悄悄钳掉的话,它写了 2 像素的字距,
#: 成片里变成半个字宽,还以为写对了。
TEXT_STYLE_BOUNDS: dict[str, tuple[float, float, str]] = {
    "font_size": (4.0, 800.0, "px"),
    "stroke_width": (0.0, 40.0, "px"),
    "shadow": (0.0, 40.0, "px"),
    "letter_spacing": (-0.1, 0.5, "em"),
    "line_height": (0.8, 3.0, "line"),
    "max_width": (0.0, 1.0, "frame"),
}


def _read_text_style(raw: dict | None, defaults: TextStyleSpec = DEFAULT_TEXT_STYLE) -> TextStyleSpec:
    """clip.effects.text_style → 校验过的花字样式,逐字段回落 `defaults`(字幕传它自己的默认:32 号、底框、系统黑体)。
    缺的、读不了的都回落;`gradient` / `box` 写成 null 是「不要」,不回落。"""
    if not isinstance(raw, dict):
        return defaults
    d = defaults

    def num(key: str, default: float) -> float:
        lo, hi, _unit = TEXT_STYLE_BOUNDS[key]
        #: 非数字、布尔、非有限的都回落默认(NaN 过 min/max 会被「钳」成上限;前端 clampNumber 同一条)
        got = raw.get(key, default)
        try:
            value = float(got)
        except (TypeError, ValueError):
            return default
        return default if isinstance(got, bool) or not math.isfinite(value) else max(lo, min(hi, value))

    def color(key: str, default: str) -> str:
        value = str(raw.get(key, default)).strip()
        return value if _HEX_RE.match(value) else default

    def gradient() -> tuple[str, str, float] | None:
        if "gradient" not in raw:
            return d.gradient
        value = raw.get("gradient")
        if not isinstance(value, dict):
            return None
        start, end = str(value.get("from", "")).strip(), str(value.get("to", "")).strip()
        if not (_HEX_RE.match(start) and _HEX_RE.match(end)):
            return None
        try:
            angle = float(value.get("angle", 90.0))
        except (TypeError, ValueError):
            angle = 90.0
        angle = max(0.0, min(360.0, angle)) if math.isfinite(angle) else 90.0
        return start, end, angle

    def box() -> tuple[str, float, float, float, float] | None:
        if "box" not in raw:
            return d.box
        value = raw.get("box")
        if not isinstance(value, dict) or not _HEX_RE.match(str(value.get("color", "")).strip()):
            return None

        def part(key: str, default: float) -> float:
            got = value.get(key, default)
            try:
                number = float(got)
            except (TypeError, ValueError):
                return default
            return default if isinstance(got, bool) or not math.isfinite(number) else max(0.0, min(1.0, number))

        return (str(value["color"]).strip(), part("opacity", 1.0), part("radius", 0.2), part("padding_x", 0.3),
                part("padding_y", 0.15))

    align = str(raw.get("align", d.align))
    return TextStyleSpec(
        font_size=num("font_size", d.font_size),
        color=color("color", d.color),
        emphasis_color=color("emphasis_color", d.emphasis_color),
        stroke_color=color("stroke_color", d.stroke_color),
        stroke_width=num("stroke_width", d.stroke_width),
        shadow=num("shadow", d.shadow),
        bold=d.bold if raw.get("bold") is None else bool(raw["bold"]),
        italic=d.italic if raw.get("italic") is None else bool(raw["italic"]),
        align=align if align in ("left", "center", "right") else d.align,
        font_family=str(raw.get("font_family", d.font_family) or "")[:200],
        font_id=str(raw.get("font_id", d.font_id) or "")[:64],
        font_dir=str(raw.get("font_dir", d.font_dir) or "")[:500],
        shadow_color=color("shadow_color", d.shadow_color),
        letter_spacing=num("letter_spacing", d.letter_spacing),
        line_height=num("line_height", d.line_height),
        max_width=num("max_width", d.max_width),
        auto_shrink=bool(raw["auto_shrink"]) if raw.get("auto_shrink") is not None else d.auto_shrink,
        gradient=gradient(),
        box=box(),
    )


def _read_gain_keyframes(effects: dict) -> tuple[tuple[float, float], ...]:
    """clip.effects.gain_keyframes([{t,gain}]) → 排序、钳制的 (t, gain) 轨(t∈[0,1], gain∈[0,4])。
    单点或空视作无动画,由调用方走静态 gain。"""
    raw = (effects or {}).get("gain_keyframes")
    if not isinstance(raw, list):
        return ()
    pts: list[tuple[float, float]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            t = max(0.0, min(1.0, float(item["t"])))
            g = max(0.0, min(4.0, float(item["gain"])))
        except (KeyError, TypeError, ValueError):
            continue
        pts.append((t, g))
    return tuple(sorted(pts))


#: 颜色只认 `#rrggbb` 这一种写法。
HEX_COLOR = r"^#[0-9a-fA-F]{6}$"


def read_color(value: object, default: str) -> str:
    """`#rrggbb`(小写);别的一律当没写。"""
    return value.lower() if isinstance(value, str) and re.match(HEX_COLOR, value) else default


def _read_mask_points(raw: object) -> tuple[tuple[float, float], ...]:
    """多边形蒙版的角,逐个钳到 0..1。凑不成一个形状(少于三个角、读不出数)就当没有。"""
    if not isinstance(raw, list) or not MASK_POINTS_RANGE[0] <= len(raw) <= MASK_POINTS_RANGE[1]:
        return ()
    points: list[tuple[float, float]] = []
    for one in raw:
        if not isinstance(one, list) or len(one) != 2:
            return ()
        if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) for value in one):
            return ()
        points.append((max(0.0, min(1.0, float(one[0]))), max(0.0, min(1.0, float(one[1])))))
    return tuple(points)


#: 擦除入场 / 出场最短、最长几秒。
WIPE_SECONDS = (0.05, 10.0)


def read_wipe(raw: object) -> WipeSpec | None:
    """`effects.wipe_in` / `wipe_out` = `{duration, angle?}`;时长不是正数就当没有。"""
    if not isinstance(raw, dict):
        return None
    duration, angle = raw.get("duration"), raw.get("angle", 0.0)
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) for value in (duration, angle)):
        return None
    if duration <= 0:
        return None
    return WipeSpec(duration=max(WIPE_SECONDS[0], min(WIPE_SECONDS[1], float(duration))), angle=max(-180.0, min(180.0, float(angle))))


def clip_wipes(effects: dict, duration: float) -> tuple[WipeSpec | None, WipeSpec | None]:
    """这一段的擦除入场、出场,时长按片段长短收好(两段加起来比片段长就按比例一起缩,和淡变同一条)。"""
    entrance, exit_ = read_wipe(effects.get("wipe_in")), read_wipe(effects.get("wipe_out"))
    total = sum(wipe.duration for wipe in (entrance, exit_) if wipe is not None)
    if total <= duration:
        return entrance, exit_
    ratio = duration / total
    return tuple(wipe and replace(wipe, duration=round(wipe.duration * ratio, 6)) for wipe in (entrance, exit_))  # type: ignore[return-value]


def _read_appearance(effects: object) -> ClipAppearance:
    """Read the versioned-in-place ``effects.appearance`` contract defensively.

    Effects are user/project JSON and may come from older builds, so every leaf is validated here.
    Export never consumes the untrusted mapping directly; preview mirrors this reader in TypeScript.
    """
    if not isinstance(effects, dict) or not isinstance(effects.get("appearance"), dict):
        return DEFAULT_APPEARANCE
    raw = effects["appearance"]
    raw_mask = raw.get("mask") if isinstance(raw.get("mask"), dict) else {}
    shape = raw_mask.get("shape")
    points = _read_mask_points(raw_mask.get("points"))
    if shape not in {"none", "rounded", "circle", "polygon"} or (shape == "polygon" and not points):
        shape = "none"

    def number(value: object, default: float, lo: float, hi: float) -> float:
        if isinstance(value, bool):
            return default
        try:
            return max(lo, min(hi, float(value)))
        except (TypeError, ValueError):
            return default

    radius = number(raw_mask.get("radius"), 0.0, 0.0, 0.5)
    raw_shadow = raw.get("shadow") if isinstance(raw.get("shadow"), dict) else {}
    raw_border = raw.get("border") if isinstance(raw.get("border"), dict) else {}
    return ClipAppearance(
        mask=MaskSpec(shape=shape, radius=radius, points=points if shape == "polygon" else ()),
        border=BorderSpec(
            enabled=raw_border.get("enabled") is True,
            color=read_color(raw_border.get("color"), "#ffffff"),
            width=number(raw_border.get("width"), 8.0, 0.0, 200.0),
        ),
        shadow=ShadowSpec(
            enabled=raw_shadow.get("enabled") is True,
            color=read_color(raw_shadow.get("color"), "#000000"),
            opacity=number(raw_shadow.get("opacity"), 0.4, 0.0, 1.0),
            blur=number(raw_shadow.get("blur"), 24.0, 0.0, 200.0),
            offset_x=number(raw_shadow.get("offset_x"), 0.0, -500.0, 500.0),
            offset_y=number(raw_shadow.get("offset_y"), 12.0, -500.0, 500.0),
        ),
    )


def _read_transform(clip: dict) -> Transform:
    """clip.transform → a clamped Transform.

    钳制范围与默认值来自 `domain.sequences.operations.TRANSFORM_BOUNDS` —— **全项目唯一一份**,
    Mirrors the frontend readTransform,
    由 `contracts/transform-cases.json` 钉住,前端 `readTransform` 跑同一份语料。此前这里自己
    写了一套更宽的(scale≤10、x/y±4、rotation % 360),而前端一处都不钳:同一个 clip,预览放
    20 倍、导出放 10 倍。没发作只因为写入路径先钳过一道 —— 那是上游挡住,不是两侧一致。
    """
    raw = clip.get("transform") or {}
    if not isinstance(raw, dict):
        return IDENTITY_TRANSFORM

    def num(key: str) -> float:
        default = TRANSFORM_DEFAULTS[key]
        got = raw.get(key, default)
        # **布尔不是数字。** Python 里 `float(True) == 1.0`(bool 是 int 的子类),于是
        # `{"y": true}` 会被读成 y=1.0,把片段挪到画面外;JS 那侧则当垃圾退回默认。
        # 这是契约逼出来的一处 —— 两侧对"什么算数字"要有同一个答案。
        if isinstance(got, bool):
            return default
        try:
            value = float(got)
        except (TypeError, ValueError):
            return default
        lo, hi = TRANSFORM_BOUNDS[key]
        return max(lo, min(hi, value))

    return Transform(
        scale=num("scale"),
        x=num("x"),
        y=num("y"),
        rotation=num("rotation"),
        opacity=num("opacity"),
        keyframes=_read_keyframes(raw.get("keyframes")),
    )




def _read_keyframes(raw: object) -> tuple[tuple[float, str, float], ...]:
    """[{t, scale?, x?, y?, opacity?}] → flat, clamped, sorted (t, prop, value) tuple.

    Flattened per-property so the executor can pull one property's track and compile it to a
    time expression; clamped to the same ranges as the static scalars(TRANSFORM_BOUNDS)so a
    hostile payload can't inject wild values."""
    if not isinstance(raw, list):
        return ()
    out: list[tuple[float, str, float]] = []
    for kf in raw:
        if not isinstance(kf, dict):
            continue
        try:
            t = max(0.0, min(1.0, float(kf.get("t"))))
        except (TypeError, ValueError):
            continue
        for prop, (lo, hi) in TRANSFORM_BOUNDS.items():
            value = kf.get(prop)
            if isinstance(value, (int, float)):
                out.append((round(t, 6), prop, max(lo, min(hi, float(value)))))
    return tuple(sorted(out))


def _grade_value(grade: dict, key: str) -> float:
    """Manual color values clamped to [-1, 1]; anything unparsable is 0."""
    try:
        return max(-1.0, min(1.0, float(grade.get(key) or 0.0)))
    except (TypeError, ValueError):
        return 0.0


def _curve_spec(points: object) -> str:
    """One channel's points → ffmpeg curves spec ``"x/y x/y ..."``, or "" if identity.

    ffmpeg's curves filter rejects the WHOLE chain ("points too close / not strictly
    increasing") if two points round to the same x at .3f — since color and subtitle
    burn-in share this vf, one bad point would crash both. So drop near-duplicates
    (< 0.004 apart) rather than let it through."""
    if not isinstance(points, (list, tuple)):
        return ""
    valid: list[tuple[float, float]] = []
    for p in points:
        if isinstance(p, (list, tuple)) and len(p) == 2:
            try:
                valid.append((max(0.0, min(1.0, float(p[0]))), max(0.0, min(1.0, float(p[1])))))
            except (TypeError, ValueError):
                continue
    if len(valid) < 2:
        return ""
    valid.sort()
    deduped: list[tuple[float, float]] = []
    for x, y in valid:
        if deduped and x - deduped[-1][0] < 0.004:
            continue
        deduped.append((x, y))
    if len(deduped) < 2:
        return ""
    if len(deduped) == 2 and deduped[0] == (0.0, 0.0) and deduped[1] == (1.0, 1.0):
        return ""  # identity → skip
    return " ".join(f"{x:.3f}/{y:.3f}" for x, y in deduped)


def _curve_specs(curves: object) -> tuple[tuple[str, str], ...]:
    """{luma|r|g|b: points} → ffmpeg per-channel specs. ffmpeg composes master∘channel."""
    if not isinstance(curves, dict):
        return ()
    out: list[tuple[str, str]] = []
    for channel, ff_key in (("luma", "master"), ("r", "r"), ("g", "g"), ("b", "b")):
        spec = _curve_spec(curves.get(channel))
        if spec:
            out.append((ff_key, spec))
    return tuple(out)


def _fades(clip: dict, duration: float, in_key: str, out_key: str) -> tuple[float, float]:
    """Fade lengths from clip effects (in_key/out_key), clamped so in+out never exceed the clip."""
    effects = clip.get("effects") or {}
    fade_in = max(0.0, float(effects.get(in_key) or 0.0))
    fade_out = max(0.0, float(effects.get(out_key) or 0.0))
    total = fade_in + fade_out
    if total > duration and total > 0:
        ratio = duration / total
        fade_in *= ratio
        fade_out *= ratio
    return round(fade_in, 6), round(fade_out, 6)


def _clip_fades(clip: dict, duration: float) -> tuple[float, float]:
    """Audio fade lengths (afade) — the inspector's 音频淡变."""
    return _fades(clip, duration, "fade_in", "fade_out")


def _video_fades(clip: dict, duration: float) -> tuple[float, float]:
    """Picture fade lengths (fade to/from black) — the inspector's 画面淡变, independent of audio."""
    return _fades(clip, duration, "video_fade_in", "video_fade_out")


def _apply_micro_fades(segments: list[Segment]) -> list[Segment]:
    """相邻两段都有声音、又都没有用户淡变时,各补 10 ms 淡入 / 淡出(ADR 0117 §5)。

    只在同一块画面轨的相邻片段之间加:中间隔着黑场 / 静音的空档,切点本来就是静音,不需要。
    片段很短时按它的一半收,避免淡变比这一段还长(和用户淡变「总长不超过片段」同一条)。
    """
    if len(segments) < 2:
        return segments
    starts: list[float] = []
    at = 0.0
    for segment in segments:
        starts.append(round(at, 6))
        at += segment.duration
    out = list(segments)
    for index in range(1, len(out)):
        left, right = out[index - 1], out[index]
        if left.kind != "clip" or right.kind != "clip" or not left.has_audio or not right.has_audio:
            continue
        if abs(starts[index - 1] + left.duration - starts[index]) > GAP_EPSILON:
            continue
        fade = min(MICRO_FADE, left.duration / 2, right.duration / 2)
        if fade <= 0:
            continue
        if left.fade_out <= 0:
            out[index - 1] = replace(left, fade_out=round(fade, 6))
        if right.fade_in <= 0:
            out[index] = replace(right, fade_in=round(fade, 6))
    return out


def _apply_audio_micro_fades(items: list[AudioItem]) -> list[AudioItem]:
    """音频轨 / 上层视频轨的相邻片段:同一轨道、首尾相接、没有用户淡变,才加微淡变。"""
    if len(items) < 2:
        return items
    grouped: dict[str, list[int]] = {}
    for index, item in enumerate(items):
        grouped.setdefault(item.track_id, []).append(index)
    out = list(items)
    for indices in grouped.values():
        indices.sort(key=lambda index: out[index].start)
        for previous, current in zip(indices, indices[1:]):
            left, right = out[previous], out[current]
            if abs(left.start + left.duration - right.start) > GAP_EPSILON:
                continue
            fade = min(MICRO_FADE, left.duration / 2, right.duration / 2)
            if fade <= 0:
                continue
            if left.fade_out <= 0:
                out[previous] = replace(left, fade_out=round(fade, 6))
            if right.fade_in <= 0:
                out[current] = replace(right, fade_in=round(fade, 6))
    return out


def _require_source(assets: dict[str, dict], clip: dict) -> ClipSource:
    asset = assets.get(clip["asset_id"])
    if asset is None or not asset.get("file_key"):
        raise RenderPlanError(f"Clip {clip['id']} references an asset without a file")
    return ClipSource(
        asset_id=clip["asset_id"],
        file_key=asset["file_key"],
        src_in=float(clip["src_in"]),
        src_out=float(clip["src_out"]),
    )
