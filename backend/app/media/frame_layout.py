"""量一帧的版面:画面上每一块实际落在哪儿、多大,以及客观上不对劲的地方。

给「看着图改版面」的那一方(智能体的 `preview_frames`)用。缩略图看得出好不好看,看不出「标题比副标题靠右 14 像素」
「右边超出画面 3%」;而花字按中心定位,占多宽要排出来才知道。这里把量得出来的交出去,**不管版式该长什么样** ——
片子是推广片、口播还是教程,都是同一套量法。

坐标和片段的 `transform` 同一套半帧单位(-1 左 / 上边缘,0 中心,1 右 / 下边缘):要把一条边挪到哪儿,两个数相减就是
x / y 要加多少。

字的大小来自导出用的那张渲染页(TextRasterizer),不是估的;那张页起不来时只量画面,不量字。
"""

from __future__ import annotations

import io
import logging
import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from functools import reduce
from typing import Any, NamedTuple

from PIL import Image, ImageChops, ImageFilter

from app.media.clip_shape import element_size, fills_frame, is_free_element
from app.media.probe import displayed_size_many
from app.media.render_plan import (
    OverlayItem,
    RenderPlan,
    Segment,
    TextStyleSpec,
    Transform,
    emphasis_visible_text,
    subtitle_box_origin,
)
from app.media.text_looks import sample_track
from app.media.text_render import TextRasterizer, uploaded_fonts

logger = logging.getLogger(__name__)

#: 字比画幅短边的这个比例还小,手机上就读不出来(1080p 约 26 像素)。
SMALLEST_TEXT = 0.024
#: 字离画面边缘不到短边的这个比例,算贴边。
EDGE_MARGIN = 0.03
#: 两行字同一种对齐、边却差出这么多像素(1920 宽的画面上)以内:是没对齐,不是有意错开。
MISALIGNED = (3.0, 48.0)
#: 素材放大到自己像素的几倍以上会看出发虚。
BLURRY_ZOOM = 1.25
#: 字色和紧挨着它的底图,明暗对比(WCAG 的算法)低于这个数就分不清笔画。
LOWEST_CONTRAST = 2.0
#: 字的周围有多大一部分对比不够,算读不清。真片子里量过:看得清的都在 0.02 以下,白字压在黑白网点画上是 0.21–0.23。
UNREADABLE_SHARE = 0.15
#: 图片四边都有这么宽的一圈纯色,算自带底色(占图片边长)。
OWN_MARGIN = 0.02
#: 颜色差多少以内算同一种(0–255)。
SAME_COLOR = 10
#: 比画面高的这个比例还矮的脸不算(界面截图里的头像、缩略图)。
SMALLEST_FACE = 0.08
#: 重叠的面积占较小那一块的多少才算叠上了。字的框带着行高的空白,擦个边不算。
OVERLAP = 0.12


class Box(NamedTuple):
    """画面像素里的一块。"""

    left: float
    top: float
    right: float
    bottom: float

    @property
    def area(self) -> float:
        return max(0.0, self.right - self.left) * max(0.0, self.bottom - self.top)

    def shared(self, other: Box) -> float:
        """和另一块重叠的面积。"""
        return Box(max(self.left, other.left), max(self.top, other.top),
                   min(self.right, other.right), min(self.bottom, other.bottom)).area


@dataclass(frozen=True)
class Element:
    """画面上的一块。`text_px` 只有字有(这一刻画出来多大);`zoom` 只有画面有(素材的一个像素画成几个)。"""

    kind: str  # picture | title | subtitle
    clip_id: str
    box: Box
    text: str = ""
    align: str = ""
    text_px: float = 0.0
    zoom: float = 0.0
    #: 字直接压在画面上时(没有底框、没有描边):字色和笔画的形状,用来看它和底图分不分得开。
    ink: TextInk | None = None
    #: 图片自带的一圈不透明纯色底(图标、Logo、截图常有);没有、或者已经被蒙版剪掉的是空串。
    plate: str = ""
    #: 加了投影或描边:它们沿着整张图的外框画,会把自带的底色显成一块方框。
    outlined: bool = False


class TextInk(NamedTuple):
    color: str
    shape: Image.Image


class MeasuredText(NamedTuple):
    """一种字排出来的框有多大,和它的笔画(和框一样大的灰度图,255 = 字芯)。"""

    width: float
    height: float
    ink: Image.Image


#: 一种字(文字 + 样式 + 是不是字幕)→ 排出来的样子;没量到是 None。
TextSizes = Callable[[str, TextStyleSpec, bool], MeasuredText | None]


def measure_texts(plan: RenderPlan, times: Iterable[float]) -> TextSizes:
    """这几个时刻在场的字各排成什么样(整句都出来之后)。几个时刻一起量,只起一次 Chromium。"""
    wanted: dict[tuple[str, TextStyleSpec, bool], None] = {}
    for at in times:
        for item in _present(plan.text_overlays, at):
            wanted[item.text, item.style, False] = None
        for item in _present(plan.subtitles, at):
            wanted[item.text, plan.subtitle_style.look, True] = None
    sizes: dict[tuple[str, TextStyleSpec, bool], MeasuredText] = {}
    if wanted:
        try:
            fonts = uploaded_fonts(style for _, style, _ in wanted)
            with TextRasterizer(plan.output.width, plan.output.height, fonts=fonts) as page:
                for text, style, is_subtitle in wanted:
                    raster = page.render_subtitle(text, plan.subtitle_style) if is_subtitle else page.render_huazi(text, style)
                    with Image.open(io.BytesIO(raster.png)) as png:
                        inner = (raster.pad, raster.pad, png.width - raster.pad, png.height - raster.pad)
                        #: 投影是半透明的,不算字芯。
                        ink = png.convert("RGBA").getchannel("A").crop(inner).point(lambda alpha: 255 if alpha > 240 else 0)
                    sizes[text, style, is_subtitle] = MeasuredText(*ink.size, ink)
        except Exception:  # noqa: BLE001 — 量不到字不该让预览看不成图;烧字那条路自己会说清楚缺什么
            logger.warning("版面测量:字排不出来,这次只量画面", exc_info=True)
    return lambda text, style, is_subtitle: sizes.get((text, style, is_subtitle))


def elements_at(plan: RenderPlan, at: float, resolve: Callable[[str], Path], text_size: TextSizes) -> list[Element]:
    """`at` 这一刻画面上的每一块,从下到上。"""
    pictures: list[tuple[Segment | OverlayItem, float, bool]] = []
    start = 0.0
    for segment in plan.video_segments:
        if start <= at < start + segment.duration and segment.source is not None:
            pictures.append((segment, start, True))
        start += segment.duration
    pictures += [(item, item.start, False) for item in _present(plan.overlays, at)]
    media = displayed_size_many(resolve(item.source.file_key) for item, _, _ in pictures if item.source is not None)
    found = [_picture(plan, item, resolve(item.source.file_key), media[resolve(item.source.file_key)], begin, at, is_base)
             for item, begin, is_base in pictures if item.source is not None]

    frame = (plan.output.width, plan.output.height)
    for item in _present(plan.subtitles, at):
        size = text_size(item.text, plan.subtitle_style.look, True)
        if size:
            left, top = subtitle_box_origin(plan.subtitle_style, size.width, size.height, *frame)
            look = plan.subtitle_style.look
            found.append(Element("subtitle", "", Box(left, top, left + size.width, top + size.height),
                                 emphasis_visible_text(item.text), look.align, look.font_size, ink=_bare_ink(look, size)))
    for item in _present(plan.text_overlays, at):
        size = text_size(item.text, item.style, False)
        if size:
            now = _transform_at(item.transform, (at - item.start) / max(item.duration, 1e-6))
            ink = _bare_ink(item.style, size) if now.rotation == 0 and now.opacity > 0.9 else None
            found.append(Element("title", item.clip_id, _placed((size.width, size.height), now, frame),
                                 emphasis_visible_text(item.text), item.style.align, item.style.font_size * now.scale, ink=ink))
    return found


def _bare_ink(style: TextStyleSpec, size: MeasuredText) -> TextInk | None:
    """有底框、有描边的字自己带着反差,不用看底图。"""
    return None if style.box or style.stroke_width > 0 else TextInk(style.fill_color, size.ink)


def unreadable_share(one: Element, picture: Image.Image) -> float:
    """字的笔画外面那一圈里,和字色分不开的占多少(0..1)。`picture` 是这一刻的成片画面(投影已经在里面,它确实让字更好认)。"""
    if one.ink is None:
        return 0.0
    left, top, right, bottom = (round(value) for value in one.box)
    size = (right - left, bottom - top)
    if min(size) < 8:
        return 0.0
    shape = one.ink.shape.resize(size)
    reach = max(2, round(one.text_px * 0.04))
    near, far = (shape.filter(ImageFilter.MaxFilter(2 * by + 1)) for by in (2, 2 + reach))
    ring = ImageChops.subtract(far, near)
    #: 超出画面的那一截没有底图可看,裁出来是黑的;不算进去。
    ring = ImageChops.multiply(ring, Image.new("L", picture.size, 255).crop((left, top, right, bottom)))
    own = _luminance_of(one.ink.color)
    low, high = (own + 0.05) / LOWEST_CONTRAST - 0.05, (own + 0.05) * LOWEST_CONTRAST - 0.05
    counts = picture.crop((left, top, right, bottom)).convert("L").histogram(ring.point(lambda value: 255 if value > 127 else 0))
    close = sum(count for level, count in enumerate(counts) if low < _linear(level) < high)
    return close / max(sum(counts), 1)


def _linear(level: float) -> float:
    """8 位灰度 → 线性亮度(sRGB)。"""
    value = level / 255
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def _luminance_of(color: str) -> float:
    red, green, blue = (_linear(int(color[at : at + 2], 16)) for at in (1, 3, 5))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _present(items: Iterable[Any], at: float) -> list[Any]:
    return [item for item in items if item.start <= at < item.start + item.duration]


def _transform_at(transform: Transform, progress: float) -> Transform:
    def value(prop: str) -> float:
        return sample_track(list(transform.keyed(prop)), progress, getattr(transform, prop))

    return Transform(**{prop: value(prop) for prop in ("scale", "x", "y", "rotation", "opacity")})


#: 一整块,没有剪掉任何一截。
WHOLE = Box(0, 0, 1, 1)


def _placed(size: tuple[float, float], transform: Transform, frame: tuple[int, int], part: Box = WHOLE) -> Box:
    """`size` 大的一块(或它里面 `part` 那一截,0..1)按变换摆到画面上,取外接框。"""
    width, height = size[0] * transform.scale, size[1] * transform.scale
    cx, cy = (0.5 + transform.x * 0.5) * frame[0], (0.5 + transform.y * 0.5) * frame[1]
    turn = math.radians(transform.rotation)
    xs, ys = [], []
    for px in (part.left, part.right):
        for py in (part.top, part.bottom):
            dx, dy = (px - 0.5) * width, (py - 0.5) * height
            xs.append(cx + dx * math.cos(turn) - dy * math.sin(turn))
            ys.append(cy + dx * math.sin(turn) + dy * math.cos(turn))
    return Box(min(xs), min(ys), max(xs), max(ys))


def _picture(
    plan: RenderPlan, item: Segment | OverlayItem, path: Path, media: tuple[int, int] | None, start: float, at: float, is_base: bool,
) -> Element:
    """一段画面。大小和导出同一条规则(clip_shape.element_size);多边形蒙版只算剪下来的那一块,圆只算中间的正方形。"""
    frame = (plan.output.width, plan.output.height)
    covers = not is_base or is_free_element(item.appearance) or plan.output.fill_mode == "cover"
    size = element_size(item.appearance, media, "increase" if covers else "decrease", frame)
    now = _transform_at(item.transform, (at - start) / max(item.duration, 1e-6))
    part = WHOLE
    mask = item.appearance.mask
    if mask.shape == "polygon":
        xs, ys = [x for x, _ in mask.points], [y for _, y in mask.points]
        part = Box(min(xs), min(ys), max(xs), max(ys))
    elif mask.shape == "circle":
        size = (min(size), min(size))
    zoom = 0.0
    if media is not None:
        ratios = (frame[0] / media[0], frame[1] / media[1])
        zoom = (max(ratios) if covers or fills_frame(item.appearance) else min(ratios)) * now.scale
    return Element("picture", item.clip_id, _placed(size, now, frame, part), zoom=zoom,
                   plate=own_plate(path) if mask.shape == "none" else "",
                   outlined=item.appearance.shadow.enabled or item.appearance.border.enabled)


def own_plate(path: Path) -> str:
    """图片四边是不是都有一圈不透明的纯色底;是就回它的颜色。视频和读不了的文件是空串。"""
    try:
        with Image.open(path) as opened:
            opened.thumbnail((400, 400))
            image = opened.convert("RGBA")
    except (OSError, ValueError):
        return ""
    if image.getchannel("A").getextrema()[0] < 255:
        return ""
    solid = image.convert("RGB")
    color = solid.getpixel((0, 0))
    difference = ImageChops.difference(solid, Image.new("RGB", solid.size, color))
    strongest = reduce(ImageChops.lighter, difference.split()).point(lambda value: 255 if value > SAME_COLOR else 0)
    inner = strongest.getbbox()
    if inner is None:
        return ""  # 整张一个颜色:那是色块,不是带底的图
    width, height = solid.size
    margins = (inner[0] / width, inner[1] / height, 1 - inner[2] / width, 1 - inner[3] / height)
    return "#{:02x}{:02x}{:02x}".format(*color) if min(margins) >= OWN_MARGIN else ""


def _around(box: Box, picture: Image.Image) -> tuple[int, int, int] | None:
    """这一块紧外面的底色(左上角外面一点);在画面外就没有。"""
    x, y = round(box.left) - 4, round(box.top) - 4
    return picture.getpixel((x, y)) if 0 <= x < picture.width and 0 <= y < picture.height else None


def find_issues(elements: list[Element], faces: list[Box], picture: Image.Image) -> list[dict[str, Any]]:
    """客观上不对劲的地方。`faces` 和 `picture`(这一刻的成片画面)都是画幅大小的坐标。只说量得出来的事实,不评版式;有意为之的(出血、压着画面边的大字)由看图的人决定留着。"""
    frame = picture.size
    short = min(frame)
    issues: list[dict[str, Any]] = []

    def add(kind: str, message: str, *who: Element) -> None:
        issues.append({"kind": kind, "clip_ids": [one.clip_id for one in who if one.clip_id], "message": message})

    texts = [one for one in elements if one.kind != "picture"]
    cards = [one for one in elements if one.kind == "picture" and not _covers(one.box, frame)]

    for one in texts:
        margins = _margins(one.box, frame)
        side, least = min(margins.items(), key=lambda pair: pair[1])
        if least < -1:
            add("text_cut_off", f"「{_short(one.text)}」{side}边有 {-least:.0f} 像素在画面外", one)
        elif least < EDGE_MARGIN * short:
            add("text_at_edge", f"「{_short(one.text)}」离画面{side}边只有 {max(least, 0):.0f} 像素", one)
        if one.text_px < SMALLEST_TEXT * short:
            add("text_too_small", f"「{_short(one.text)}」只有 {one.text_px:.0f} 像素高,手机上读不出来", one)
        unreadable = unreadable_share(one, picture)
        if unreadable > UNREADABLE_SHARE:
            add("text_hard_to_read", f"「{_short(one.text)}」周围有 {unreadable:.0%} 的底图和字色太接近,笔画看不清", one)
        for face in faces:
            if one.box.shared(face) > OVERLAP * min(one.box.area, face.area):
                add("text_over_face", f"「{_short(one.text)}」压在脸上", one)
        for card in cards:
            share = one.box.shared(card.box) / max(one.box.area, 1)
            if OVERLAP < share < 1 - OVERLAP:
                add("text_crosses_picture_edge", f"「{_short(one.text)}」有 {share:.0%} 压在一块画面上,其余在它外面", one, card)

    for index, one in enumerate(texts):
        for other in texts[index + 1:]:
            if one.box.shared(other.box) > OVERLAP * min(one.box.area, other.box.area):
                add("texts_overlap", f"「{_short(one.text)}」和「{_short(other.text)}」叠在一起", one, other)
            elif one.kind == other.kind == "title" and one.align == other.align:
                off = _edge(other, one.align) - _edge(one, one.align)
                if MISALIGNED[0] <= abs(off) * 1920 / frame[0] <= MISALIGNED[1]:
                    side = {"left": "左边", "right": "右边"}.get(one.align, "中线")
                    add("almost_aligned", f"「{_short(other.text)}」的{side}比「{_short(one.text)}」偏"
                        f"{'右' if off > 0 else '左'} {abs(off):.0f} 像素", one, other)

    for card in cards:
        margins = _margins(card.box, frame)
        touching = [side for side, gap in margins.items() if gap < 1]
        #: 从上到下(或从左到右)撑满的是分屏,不算顶到边。
        spans = {"上", "下"} <= set(touching) or {"左", "右"} <= set(touching)
        if touching and not spans:
            out = max(0.0, -min(margins.values()))
            add("picture_touches_edge", f"一块没铺满的画面顶到了{'、'.join(touching)}边"
                + (f",有 {out:.0f} 像素在画面外" if out >= 1 else ""), card)
        if plate := card.plate:
            own = tuple(int(plate[at : at + 2], 16) for at in (1, 3, 5))
            behind = _around(card.box, picture)
            stands_out = behind is not None and max(abs(a - b) for a, b in zip(own, behind, strict=True)) > SAME_COLOR
            if card.outlined or stands_out:
                why = "投影 / 描边沿着这圈底的外框画" if card.outlined else "和画面底色不一样"
                add("picture_shows_its_plate", f"这张图自带一圈 {plate} 的纯色底,{why},看上去是一块方板托着里面的东西。"
                    "图标、Logo 通常要去掉投影并让画面底色和它一致,或者把这圈剪掉、抠掉;本来就该是一张卡片的留着", card)
    for one in elements:
        if one.kind == "picture" and one.zoom > BLURRY_ZOOM:
            add("picture_enlarged", f"素材放大到了自己像素的 {one.zoom:.2f} 倍,会发虚", one)
    return issues


def _margins(box: Box, frame: tuple[int, int]) -> dict[str, float]:
    return {"左": box.left, "上": box.top, "右": frame[0] - box.right, "下": frame[1] - box.bottom}


def _covers(box: Box, frame: tuple[int, int]) -> bool:
    return all(gap < 1 for gap in _margins(box, frame).values())


def _edge(one: Element, align: str) -> float:
    return {"left": one.box.left, "right": one.box.right}.get(align, (one.box.left + one.box.right) / 2)


def _short(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= 14 else f"{line[:13]}…"


def describe(element: Element, frame: tuple[int, int]) -> dict[str, Any]:
    """一块的样子,坐标换成半帧单位。"""
    box = describe_box(element.box, frame)
    if element.kind == "picture":
        return {"kind": "picture", "clip_id": element.clip_id, **box, **({"zoom": round(element.zoom, 2)} if element.zoom else {})}
    who = {"clip_id": element.clip_id} if element.clip_id else {}
    return {"kind": element.kind, **who, "text": _short(element.text), **box, "text_px": round(element.text_px)}


def describe_box(box: Box, frame: tuple[int, int]) -> dict[str, float]:
    width, height = frame
    return {"x1": round(box.left / width * 2 - 1, 3), "y1": round(box.top / height * 2 - 1, 3),
            "x2": round(box.right / width * 2 - 1, 3), "y2": round(box.bottom / height * 2 - 1, 3)}
