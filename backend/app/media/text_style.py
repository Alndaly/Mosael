"""字的样式:花字一条一份、字幕整条时间线一份。这里只管「什么样的样式是合法的」和缺省值 —— 写进片段、写进序列之前先过这一道。

画出来是什么样在前端(`features/editor/TextLook`、`SceneText`),预览和成片是同一份代码;两边读同一份样式读出同一个结果,
由 contracts/text-style-cases.json 和 contracts/subtitle-cases.json 钉住。
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from app.media import text_looks

#: 颜色只认 `#rrggbb` 这一种写法。
HEX_COLOR = r"^#[0-9a-fA-F]{6}$"
_HEX_RE = re.compile(HEX_COLOR)


def read_color(value: object, default: str) -> str:
    """`#rrggbb`(小写);别的一律当没写。"""
    return value.lower() if isinstance(value, str) and _HEX_RE.match(value) else default


def emphasis_segments(text: str) -> list[tuple[str, bool]]:
    """字幕 / 花字里的重点词(ADR 0117 §6):`**词**` 返回 `[(可见文字, 是否重点), ...]`,标记本身不出现。

    没有配对的 `**` 按普通文字原样留着;`****`(空内容)同样按普通文字。前端 textStyle.emphasisSegments
    是同一套切法。"""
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
    """去掉重点标记之后的可见文字。"""
    return "".join(chunk for chunk, _ in emphasis_segments(text))


@dataclass(frozen=True)
class TextStyleSpec:
    """一条字的外观。花字每条自带一份,字幕整条时间线共用一份;定位、缩放、旋转、透明度走 transform,不在这里。
    尺寸是序列画幅上的像素。"""

    font_size: float = 48.0
    color: str = "#ffffff"
    #: 文字里 `**词**` 标出的重点词换这个颜色(ADR 0117 §6)。默认暖金,压在深色底上仍然可读。
    emphasis_color: str = "#ffd166"
    stroke_color: str = "#000000"
    stroke_width: float = 0.0
    shadow: float = 0.0
    bold: bool = True
    italic: bool = False
    align: str = "center"  # left | center | right
    font_family: str = ""
    font_id: str = ""  # 上传字体 id;空 = 内置字体
    shadow_color: str = "#000000"
    letter_spacing: float = 0.0  # em
    #: 行高倍数、最大宽度占画幅比例(0 = 不限制)、超出最大宽度时自动缩小字号。
    line_height: float = 1.2
    max_width: float = 0.0
    auto_shrink: bool = False
    gradient: tuple[str, str, float] | None = None  # (from, to, angle°)
    box: tuple[str, float, float, float, float] | None = None  # (color, opacity, radius, padding_x, padding_y) —— 后三个是 em

    def view(self) -> dict[str, Any]:
        """和 clip.effects.text_style 同一个形状。"""
        view: dict[str, Any] = {
            "font_size": self.font_size, "color": self.color, "stroke_color": self.stroke_color,
            "emphasis_color": self.emphasis_color,
            "stroke_width": self.stroke_width, "shadow": self.shadow, "shadow_color": self.shadow_color,
            "bold": self.bold, "italic": self.italic, "align": self.align, "letter_spacing": self.letter_spacing,
            "gradient": {"from": self.gradient[0], "to": self.gradient[1], "angle": self.gradient[2]} if self.gradient else None,
            "box": ({"color": self.box[0], "opacity": self.box[1], "radius": self.box[2], "padding_x": self.box[3],
                     "padding_y": self.box[4]} if self.box else None),
            "font_family": self.font_family, "font_id": self.font_id,
        }
        # 这几项只有非默认才写。
        if self.line_height != 1.2:
            view["line_height"] = self.line_height
        if self.max_width > 0:
            view["max_width"] = self.max_width
        if self.auto_shrink:
            view["auto_shrink"] = True
        return view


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
    #: 平台安全区开关:开着就把框拉进避让区内(ADR 0117 §6)。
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

    开了平台安全区(ADR 0117 §6)时再整体拉进避让区以内 —— 先算、后钳,最后才四舍五入。

    由 contracts/subtitle-cases.json 钉住,前端 subtitleStyle.parity.test.ts 跑同一份语料。"""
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


def read_subtitle_style(raw: dict | None) -> SubtitleStyleSpec:
    """sequence.subtitle_style → 校验过的字幕样式,逐字段回落默认。和前端 readSubtitleStyle 由 contracts/subtitle-cases.json 钉住;
    外观部分就是 `read_text_style`(缺的键先补字幕自己的默认值)。认不出的动效 id 当没有。"""
    raw = raw if isinstance(raw, dict) else {}
    look = read_text_style(raw, DEFAULT_SUBTITLE_STYLE.look)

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


def read_text_style(raw: dict | None, defaults: TextStyleSpec = DEFAULT_TEXT_STYLE) -> TextStyleSpec:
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
        shadow_color=color("shadow_color", d.shadow_color),
        letter_spacing=num("letter_spacing", d.letter_spacing),
        line_height=num("line_height", d.line_height),
        max_width=num("max_width", d.max_width),
        auto_shrink=bool(raw["auto_shrink"]) if raw.get("auto_shrink") is not None else d.auto_shrink,
        gradient=gradient(),
        box=box(),
    )
