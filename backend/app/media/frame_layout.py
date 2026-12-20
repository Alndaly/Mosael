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
from collections import OrderedDict
from collections.abc import Callable, Hashable, Iterable, Mapping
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

#: 字比画幅短边的这个比例还小,手机上就读不出来(1080p 约 32 像素)。
SMALLEST_TEXT = 32 / 1080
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
#: 相邻像素的明暗差到这么多(0–255)才算一道清楚的边:别的字、界面的线、网点画都是,云和虚化的背景不是。
CLEAR_EDGE = 64
#: 字底下最挤的那一格(一个字大)里清楚的边占到这么多,就是压在别的字或密集线条上。真片子里量过:压在界面文字、线稿上的
#: 是 0.32–0.78,压在天空、夜景、人物上的都不到 0.28。
BUSY_SPOT = 0.3
#: 图片四边都有这么宽的一圈纯色,算自带底色(占图片边长)。
OWN_MARGIN = 0.02
#: 图片四边那一圈里,颜色差多少以内算同一种(0–255):自带的底色常有一点渐变和压缩噪点。
SAME_COLOR = 10
#: 两大片纯色挨在一起,差到这么多就看得出边界(0–255)。比上面严得多:差 4 级的浅灰方板在成片里看得见。
SEAMLESS = 2
#: 比画面高的这个比例还矮的脸不算(界面截图里的头像、缩略图)。
SMALLEST_FACE = 0.08
#: 重叠的面积占较小那一块的多少才算叠上了。几行字的外接框有空角,擦个边不算。
OVERLAP = 0.12
#: 字的笔画离一块画面的边不到短边的这个比例,就挤在一起了。
CROWDED = 0.01
#: 淡到这个不透明度以下,算正在进场或退场,碰到谁都不要紧。
FADING = 0.5
#: 要有画面才看得出的、关于字的问题。其余的只看摆在哪儿就知道。
NEEDS_PICTURE = frozenset({"text_hard_to_read", "text_over_detail", "text_over_face"})
#: 一次预览最多给几条没露过面的标题补看一眼(一眼约两秒,四眼一起看)。
EXTRA_LOOKS = 24
#: 补看挑标题在场那一段的后半:入场动画早完了、退场还没开始,推拉的镜头也走得最远 —— 真片子里一条标题中段有 4% 看不清,
#: 到后段底下换成了浅色信封,是 24%。
LATE_LOOK = 0.8
#: 没抽查到的时间里,每个元素看它在场那一段的这几个时刻:头、尾,和中间会走到极端的地方。
CHECKPOINTS = (0.0, 0.25, 0.5, 0.75, 1.0)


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
    #: 观众看得见的那一块:有底框是整块,没有就是笔画的外接框(`box` 还带着行高和字距的空白)。画面不分这两样。
    visible: Box | None = None
    opacity: float = 1.0

    @property
    def seen(self) -> Box:
        return self.visible or self.box


class TextInk(NamedTuple):
    color: str
    shape: Image.Image


class MeasuredText(NamedTuple):
    """一种字排出来的框有多大,和它的笔画(和框一样大的灰度图,255 = 字芯)。"""

    width: float
    height: float
    ink: Image.Image


class MeasuredPicture(NamedTuple):
    """一个素材看上去多大(探不出来是 None),和它自带的那圈底色(没有是空串)。"""

    size: tuple[int, int] | None
    plate: str = ""


#: 一种字(文字 + 样式 + 是不是字幕)→ 排出来的样子;没量到是 None。
TextSizes = Callable[[str, TextStyleSpec, bool], MeasuredText | None]
#: 素材的 file_key → 量出来的样子。
PictureSizes = Mapping[str, MeasuredPicture]


#: 量过的字。一条要 0.1 秒,而一轮轮预览之间大多数字没变。
_MEASURED: OrderedDict[Hashable, MeasuredText] = OrderedDict()
#: 最多记多少条(一条几十 KB)。
REMEMBERED_TEXTS = 600


def measure_texts(plan: RenderPlan, times: Iterable[float]) -> TextSizes:
    """这几个时刻在场的字各排成什么样(整句都出来之后)。几个时刻一起量,只起一次 Chromium;量过的不再量。"""
    frame = (plan.output.width, plan.output.height)

    def key(text: str, style: TextStyleSpec, is_subtitle: bool) -> Hashable:
        return (frame, text, plan.subtitle_style if is_subtitle else style, is_subtitle)

    wanted: dict[tuple[str, TextStyleSpec, bool], None] = {}
    for at in times:
        for item in _present(plan.text_overlays, at):
            wanted[item.text, item.style, False] = None
        for item in _present(plan.subtitles, at):
            wanted[item.text, plan.subtitle_style.look, True] = None
    sizes = {one: measured for one in wanted if (measured := _MEASURED.get(key(*one))) is not None}
    unknown = [one for one in wanted if one not in sizes]
    if unknown:
        try:
            fonts = uploaded_fonts(style for _, style, _ in unknown)
            with TextRasterizer(*frame, fonts=fonts) as page:
                for text, style, is_subtitle in unknown:
                    raster = page.render_subtitle(text, plan.subtitle_style) if is_subtitle else page.render_huazi(text, style)
                    with Image.open(io.BytesIO(raster.png)) as png:
                        inner = (raster.pad, raster.pad, png.width - raster.pad, png.height - raster.pad)
                        #: 投影是半透明的,不算字芯。
                        ink = png.convert("RGBA").getchannel("A").crop(inner).point(lambda alpha: 255 if alpha > 240 else 0)
                    sizes[text, style, is_subtitle] = _MEASURED[key(text, style, is_subtitle)] = MeasuredText(*ink.size, ink)
        except Exception:  # noqa: BLE001 — 量不到字不该让预览看不成图;烧字那条路自己会说清楚缺什么
            logger.warning("版面测量:字排不出来,这次只量画面", exc_info=True)
    while len(_MEASURED) > REMEMBERED_TEXTS:
        _MEASURED.popitem(last=False)
    return lambda text, style, is_subtitle: sizes.get((text, style, is_subtitle))


def measure_pictures(plan: RenderPlan, resolve: Callable[[str], Path]) -> PictureSizes:
    """时间线上用到的每个素材各量一次。"""
    items = [*plan.video_segments, *plan.overlays]
    paths = {item.source.file_key: resolve(item.source.file_key) for item in items if item.source is not None}
    sizes = displayed_size_many(paths.values())
    return {key: MeasuredPicture(sizes[path], own_plate(path)) for key, path in paths.items()}


def elements_at(plan: RenderPlan, at: float, pictures: PictureSizes, text_size: TextSizes) -> list[Element]:
    """`at` 这一刻画面上的每一块,从下到上。"""
    showing: list[tuple[Segment | OverlayItem, float, bool]] = [
        (segment, start, True) for segment, start in _segment_starts(plan) if start <= at < start + segment.duration
    ]
    showing += [(item, item.start, False) for item in _present(plan.overlays, at)]
    found = [_picture(plan, item, pictures[item.source.file_key], begin, at, is_base)
             for item, begin, is_base in showing if item.source is not None]

    frame = (plan.output.width, plan.output.height)
    for item in _present(plan.subtitles, at):
        size = text_size(item.text, plan.subtitle_style.look, True)
        if size:
            left, top = subtitle_box_origin(plan.subtitle_style, size.width, size.height, *frame)
            look = plan.subtitle_style.look
            part = _visible_part(look, size)
            found.append(Element("subtitle", "", Box(left, top, left + size.width, top + size.height),
                                 emphasis_visible_text(item.text), look.align, look.font_size, ink=_bare_ink(look, size),
                                 visible=Box(left + part.left * size.width, top + part.top * size.height,
                                             left + part.right * size.width, top + part.bottom * size.height)))
    for item in _present(plan.text_overlays, at):
        size = text_size(item.text, item.style, False)
        if size:
            now = _transform_at(item.transform, (at - item.start) / max(item.duration, 1e-6))
            ink = _bare_ink(item.style, size) if now.rotation == 0 and now.opacity > 0.9 else None
            found.append(Element("title", item.clip_id, _placed((size.width, size.height), now, frame),
                                 emphasis_visible_text(item.text), item.style.align, item.style.font_size * now.scale, ink=ink, opacity=now.opacity,
                                 visible=_placed((size.width, size.height), now, frame, _visible_part(item.style, size))))
    return found


def _segment_starts(plan: RenderPlan) -> Iterable[tuple[Segment, float]]:
    """主轨的每一段和它从哪一秒开始(段与段首尾相接,自己不记)。"""
    start = 0.0
    for segment in plan.video_segments:
        yield segment, start
        start += segment.duration


def _visible_part(style: TextStyleSpec, size: MeasuredText) -> Box:
    """字的框里观众看得见的是哪一截(0..1)。"""
    strokes = None if style.box else size.ink.getbbox()
    if strokes is None:
        return WHOLE
    left, top, right, bottom = strokes
    return Box(left / size.ink.width, top / size.ink.height, right / size.ink.width, bottom / size.ink.height)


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


def busiest_spot(one: Element, picture: Image.Image) -> float:
    """字底下(扣掉字自己)最挤的那一格里,清楚的边占多少(0..1)。按格看而不是整块平均:一行标题只有开头两个字压在
    别的文字上,也是压上了。"""
    if one.ink is None or one.text_px < 8:
        return 0.0
    around = one.text_px * 0.3
    left, top, right, bottom = (round(value) for value in (
        one.seen.left - around, one.seen.top - around, one.seen.right + around, one.seen.bottom + around))
    size = (right - left, bottom - top)
    strokes = Image.new("L", size, 0)
    shape = one.ink.shape.resize((max(1, round(one.box.right - one.box.left)), max(1, round(one.box.bottom - one.box.top))))
    strokes.paste(shape, (round(one.box.left) - left, round(one.box.top) - top))
    #: 笔画往外让开一圈:字自己的边、投影不算底下的东西。画面外的也不算。
    beside = strokes.filter(ImageFilter.MaxFilter(2 * max(5, round(one.text_px * 0.12)) + 1)).point(lambda value: 0 if value > 127 else 255)
    beside = ImageChops.multiply(beside, Image.new("L", picture.size, 255).crop((left, top, right, bottom)))
    below = picture.crop((left, top, right, bottom)).convert("L")
    steps = ImageChops.subtract(below.filter(ImageFilter.MaxFilter(3)), below.filter(ImageFilter.MinFilter(3)))
    edges = ImageChops.multiply(steps.point(lambda value: 255 if value >= CLEAR_EDGE else 0), beside)
    grid = (max(1, round(size[0] / one.text_px)), max(1, round(size[1] / one.text_px)))
    spots = zip(*(layer.resize(grid, Image.Resampling.BOX).tobytes() for layer in (edges, beside)), strict=True)
    #: 几乎全被字盖住的格子看不出底下是什么。
    return max((edge / seen for edge, seen in spots if seen > 50), default=0.0)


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
    plan: RenderPlan, item: Segment | OverlayItem, measured: MeasuredPicture, start: float, at: float, is_base: bool,
) -> Element:
    """一段画面。大小和导出同一条规则(clip_shape.element_size);多边形蒙版只算剪下来的那一块,圆只算中间的正方形。"""
    frame = (plan.output.width, plan.output.height)
    media = measured.size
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
    return Element("picture", item.clip_id, _placed(size, now, frame, part), zoom=zoom, opacity=now.opacity,
                   plate=measured.plate if mask.shape == "none" else "",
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
    """这一块紧外面的底色(左上角外面一小片的平均,不受压缩噪点影响);在画面外就没有。"""
    x, y = round(box.left) - 8, round(box.top) - 8
    if not (0 <= x <= picture.width - 6 and 0 <= y <= picture.height - 6):
        return None
    return picture.crop((x, y, x + 6, y + 6)).resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))


class _Report:
    """攒问题。"""

    def __init__(self) -> None:
        self.issues: list[dict[str, Any]] = []

    def add(self, kind: str, message: str, *who: Element) -> None:
        self.issues.append({"kind": kind, "clip_ids": [one.clip_id for one in who if one.clip_id], "message": message})


def find_issues(elements: list[Element], faces: list[Box], picture: Image.Image) -> list[dict[str, Any]]:
    """这一帧客观上不对劲的地方。`faces` 和 `picture`(这一刻的成片画面)都是画幅大小的坐标。只说量得出来的事实,不评版式;有意为之的(出血、压着画面边的大字)由看图的人决定留着。"""
    report = _Report()
    for one in elements:
        if one.kind == "picture":
            _check_plate(report, one, picture)
            continue
        unreadable = unreadable_share(one, picture)
        if unreadable > UNREADABLE_SHARE:
            report.add("text_hard_to_read", f"「{_short(one.text)}」周围有 {unreadable:.0%} 的底图和字色太接近,笔画看不清", one)
        elif busiest_spot(one, picture) > BUSY_SPOT:
            report.add("text_over_detail", f"「{_short(one.text)}」压在别的文字或密集的线条上,两层搅在一起。换到空的地方,"
                       "或者把画面缩开、裁开给它留出位置", one)
        for face in faces:
            if one.seen.shared(face) > OVERLAP * min(one.seen.area, face.area):
                report.add("text_over_face", f"「{_short(one.text)}」压在脸上", one)
    return placement_issues(elements, picture.size) + report.issues


def _check_plate(report: _Report, card: Element, picture: Image.Image) -> None:
    if not card.plate or _covers(card.box, picture.size):
        return
    own = tuple(int(card.plate[at : at + 2], 16) for at in (1, 3, 5))
    behind = _around(card.box, picture)
    stands_out = behind is not None and max(abs(a - b) for a, b in zip(own, behind, strict=True)) > SEAMLESS
    if card.outlined or stands_out:
        why = ("投影 / 描边沿着这圈底的外框画" if card.outlined
               else "和它周围的画面底色 #{:02x}{:02x}{:02x} 不一样".format(*behind))
        report.add("picture_shows_its_plate", f"这张图自带一圈 {card.plate} 的纯色底,{why},看上去是一块方板托着里面的东西。"
                   "图标、Logo 通常要去掉投影并让画面底色和它一模一样,或者把这圈剪掉、抠掉;本来就该是一张卡片的留着", card)


def placement_issues(elements: list[Element], frame: tuple[int, int]) -> list[dict[str, Any]]:
    """只看每一块摆在哪儿就知道的问题,不需要画面 —— 所以没抽查到的时刻也能查(见 `issues_between`)。"""
    short = min(frame)
    report = _Report()
    texts = [one for one in elements if one.kind != "picture"]
    cards = [one for one in elements if one.kind == "picture" and not _covers(one.box, frame)]

    for one in texts:
        margins = _margins(one.box, frame)
        side, least = min(margins.items(), key=lambda pair: pair[1])
        if least < -1:
            report.add("text_cut_off", f"「{_short(one.text)}」{side}边有 {-least:.0f} 像素在画面外", one)
        elif least < EDGE_MARGIN * short:
            report.add("text_at_edge", f"「{_short(one.text)}」离画面{side}边只有 {max(least, 0):.0f} 像素", one)
        if one.text_px < SMALLEST_TEXT * short:
            report.add("text_too_small", f"「{_short(one.text)}」只有 {one.text_px:.0f} 像素高,手机上读不出来", one)
        for card in cards:
            _check_text_beside_picture(report, one, card, CROWDED * short)

    for index, one in enumerate(texts):
        for other in texts[index + 1:]:
            if one.kind == other.kind == "title" and one.clip_id == other.clip_id:
                continue  # 逐字出现的标题在计划里是相接的几小段,接缝上会同时在场
            if one.seen.shared(other.seen) > OVERLAP * min(one.seen.area, other.seen.area):
                report.add("texts_overlap", f"「{_short(one.text)}」和「{_short(other.text)}」叠在一起", one, other)
            elif one.kind == other.kind == "title" and one.align == other.align:
                off = _edge(other, one.align) - _edge(one, one.align)
                if MISALIGNED[0] <= abs(off) * 1920 / frame[0] <= MISALIGNED[1]:
                    side = {"left": "左边", "right": "右边"}.get(one.align, "中线")
                    report.add("almost_aligned", f"「{_short(other.text)}」的{side}比「{_short(one.text)}」偏"
                               f"{'右' if off > 0 else '左'} {abs(off):.0f} 像素;它的 x {'减' if off > 0 else '加'} "
                               f"{abs(off) / frame[0] * 2:.3f} 就对齐", one, other)

    for card in cards:
        margins = _margins(card.box, frame)
        touching = [side for side, gap in margins.items() if gap < 1]
        #: 从上到下(或从左到右)撑满的是分屏,不算顶到边。
        spans = {"上", "下"} <= set(touching) or {"左", "右"} <= set(touching)
        if touching and not spans:
            out = max(0.0, -min(margins.values()))
            report.add("picture_touches_edge", f"一块没铺满的画面顶到了{'、'.join(touching)}边"
                       + (f",有 {out:.0f} 像素在画面外" if out >= 1 else ""), card)
    for one in elements:
        if one.kind == "picture" and one.zoom > BLURRY_ZOOM:
            report.add("picture_enlarged", f"素材放大到了自己像素的 {one.zoom:.2f} 倍,会发虚", one)
    return report.issues


def _check_text_beside_picture(report: _Report, text: Element, card: Element, crowded: float) -> None:
    """字要么整个在一块画面里面,要么离它有一点距离。"""
    seen = text.seen
    share = seen.shared(card.box) / max(seen.area, 1)
    if share > 0.99:
        return
    if share > 0:
        report.add("text_crosses_picture_edge", f"「{_short(text.text)}」有 {max(share, 0.01):.0%} 压在一块画面上,其余在它外面", text, card)
        return
    across = max(card.box.left - seen.right, seen.left - card.box.right, 0.0)
    down = max(card.box.top - seen.bottom, seen.top - card.box.bottom, 0.0)
    if max(across, down) < crowded:
        report.add("text_crowds_picture", f"「{_short(text.text)}」和旁边那块画面只隔 {max(across, down):.0f} 像素", text, card)


def _title_spans(plan: RenderPlan) -> dict[str, tuple[float, float]]:
    """每条标题从哪一秒到哪一秒。逐字出现的在渲染计划里是好几小段,合起来看。"""
    spans: dict[str, tuple[float, float]] = {}
    for item in plan.text_overlays:
        begin, end = spans.get(item.clip_id, (item.start, item.start))
        spans[item.clip_id] = (min(begin, item.start), max(end, item.start + item.duration))
    return spans


def unseen_titles(plan: RenderPlan, looked: Iterable[float]) -> list[float]:
    """`looked` 这几个时刻里一次都没露过面的标题,各挑一个时刻补看。同时在场的几条共用一眼。"""
    seen = list(looked)
    extra: list[float] = []
    for begin, end in sorted(_title_spans(plan).values()):
        if not any(begin <= at < end for at in seen):
            extra.append(begin + (end - begin) * LATE_LOOK)
            seen.append(extra[-1])
    return extra[:EXTRA_LOOKS]


def checkpoints(plan: RenderPlan) -> list[float]:
    """整条时间线上值得查位置的时刻:每个元素的头、尾和中间几处。推拉的镜头走到极端、标题快退场时最容易撞上。"""
    spans: list[tuple[float, float]] = [(start, segment.duration) for segment, start in _segment_starts(plan) if segment.source is not None]
    spans += [(item.start, item.duration) for item in plan.overlays]
    spans += [(begin, end - begin) for begin, end in _title_spans(plan).values()]
    return sorted({round(start + min(share * length, max(length - 0.02, 0.0)), 3) for start, length in spans for share in CHECKPOINTS})


def issues_between(plan: RenderPlan, pictures: PictureSizes, text_size: TextSizes, told: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """整条时间线上摆放的问题,去掉 `told`(抽查的那几帧已经说过的)。同一件事并成一条,带上从哪一秒到哪一秒。"""
    frame = (plan.output.width, plan.output.height)
    known = {_identity(issue) for issue in told}
    moments = [(at, [one for one in elements_at(plan, at, pictures, text_size) if one.opacity >= FADING]) for at in checkpoints(plan)]
    #: 弹入的标题头几帧本来就小;长到过够大,就不算小。
    readable = {one.clip_id for _, elements in moments for one in elements if one.text and one.text_px >= SMALLEST_TEXT * min(frame)}
    found: dict[tuple[str, ...], dict[str, Any]] = {}
    for at, elements in moments:
        for issue in placement_issues(elements, frame):
            who = _identity(issue)
            grows = issue["kind"] == "text_too_small" and readable.issuperset(issue["clip_ids"])
            if who not in known and not grows:
                #: 说法取最后一次:推拉是越走越近的。
                first = found[who]["from"] if who in found else round(at, 2)
                found[who] = {**issue, "from": first, "to": round(at, 2)}
    return list(found.values())


def _identity(issue: dict[str, Any]) -> tuple[str, ...]:
    return (issue["kind"], *issue["clip_ids"])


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
