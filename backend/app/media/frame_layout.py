"""量一帧的版面:画面上每一块实际落在哪儿、多大,以及客观上不对劲的地方。

给「看着图改版面」的那一方(智能体的 `preview_frames`)用。缩略图看得出好不好看,看不出「标题比副标题靠右 14 像素」
「右边超出画面 3%」;而花字按中心定位,占多宽要排出来才知道。这里把量得出来的交出去,**不管版式该长什么样** ——
片子是推广片、口播还是教程,都是同一套量法。

坐标和片段的 `transform` 同一套半帧单位(-1 左 / 上边缘,0 中心,1 右 / 下边缘):要把一条边挪到哪儿,两个数相减就是
x / y 要加多少。

每一块的位置和大小由画成片的那张页量(前端 `filmExport/filmMeasure`),这里只说哪里不对劲。
"""

from __future__ import annotations

import base64
import io
from collections.abc import Iterable
from dataclasses import dataclass
from functools import reduce
from pathlib import Path
from typing import Any, NamedTuple

from PIL import Image, ImageChops, ImageFilter

from app.media.scene import Span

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
#: 一次预览最多给几条没露过面的标题补看一眼。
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


def read_elements(measured: dict[str, Any], plates: dict[str, str]) -> list[list[Element]]:
    """导出页量出来的(`FilmPage.measure`)→ 每个时刻画面上的每一块,从下到上。`plates` 见 `own_plate`。"""
    inks = [Image.open(io.BytesIO(base64.b64decode(one.partition(",")[2]))).convert("L") for one in measured["inks"]]

    def element(one: dict[str, Any]) -> Element:
        return Element(
            kind=one["kind"], clip_id=one["clip_id"], box=Box(*one["box"]), visible=Box(*one["visible"]), opacity=one["opacity"],
            text=one["text"], align=one["align"], text_px=one["text_px"], zoom=one["zoom"], outlined=one["outlined"],
            ink=None if one["ink"] is None else TextInk(one["bare_color"], inks[one["ink"]]),
            plate="" if one["masked"] else plates.get(one["asset_id"], ""),
        )

    return [[element(one) for one in moment] for moment in measured["moments"]]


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


def unseen_titles(spans: Iterable[Span], looked: Iterable[float]) -> list[float]:
    """`looked` 这几个时刻里一次都没露过面的标题,各挑一个时刻补看。同时在场的几条共用一眼。"""
    seen = list(looked)
    extra: list[float] = []
    for title in sorted((span for span in spans if span.kind == "title"), key=lambda span: (span.start, span.end)):
        if not any(title.start <= at < title.end for at in seen):
            extra.append(title.start + (title.end - title.start) * LATE_LOOK)
            seen.append(extra[-1])
    return extra[:EXTRA_LOOKS]


def checkpoints(spans: Iterable[Span]) -> list[float]:
    """整条时间线上值得查位置的时刻:每一段的头、尾和中间几处。推拉的镜头走到极端、标题快退场时最容易撞上。"""
    lengths = [(span.start, span.end - span.start) for span in spans]
    return sorted({round(start + min(share * length, max(length - 0.02, 0.0)), 3) for start, length in lengths for share in CHECKPOINTS})


def issues_between(
    moments: Iterable[tuple[float, list[Element]]], frame: tuple[int, int], told: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    """这些时刻里摆放的问题,去掉 `told`(抽查的那几帧已经说过的)。同一件事并成一条,带上从哪一秒到哪一秒。"""
    known = {_identity(issue) for issue in told}
    moments = [(at, [one for one in elements if one.opacity >= FADING]) for at, elements in moments]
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
