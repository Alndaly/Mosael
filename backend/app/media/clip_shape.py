"""片段的外形:元素有多大、蒙版、描边、擦除入场 / 出场 —— 导出这一侧。

预览那一侧是 `frontend/src/features/editor/playback/scenePaint.ts`;两边由三份契约钉住:
`clip-free-element-geometry`(元素多大)、`clip-appearance`(字段怎么读)、`clip-wipe`(擦到哪儿了)。

**形状画成图,不写成逐像素表达式。** 蒙版和描边各是一张 PNG(Pillow 画,放大几倍再缩回来,边缘是抗锯齿的),
擦除是一大张半黑半白的图在元素上滑过去(`crop` 的偏移随时间走)。ffmpeg 只做查表和相乘:此前蒙版走 `geq`,
每个像素每一帧都要求值一遍,形状越复杂越慢,边缘还是锯齿的。

图用 `movie=` 滤镜读进来,不占命令行的 `-i`:输入的序号由 render_executor 按层数,这里多一张少一张不影响它。
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Callable, Sequence
from pathlib import Path

from app.media.filter_paths import escape_filter_path
from app.media.render_plan import ClipAppearance, MaskSpec, WipeSpec

#: 形状按几倍大画、再缩回来(抗锯齿)。
_SUPERSAMPLE = 3


def is_free_element(appearance: ClipAppearance) -> bool:
    """有蒙版、描边或投影的片段是「自由元素」:脱开画幅的填充模式,自己成一块叠在背景上。
    和预览 scenePaint 的 freeElement 同一条判据:看**开没开**,不看外观字典和默认值是否逐字段相等
    (关着的投影改过颜色,也还是没有投影)。"""
    return appearance.mask.shape != "none" or appearance.border.enabled or appearance.shadow.enabled


def fills_frame(appearance: ClipAppearance) -> bool:
    """这一块是不是先裁成画幅那么大(圆角、圆、只有投影),而不是保持素材自己的宽高比。

    多边形是「从这张画上剪下一块」,点记在素材自己的坐标里;描边沿着素材(或剪下那块)的边走 —— 两样都
    不能先被裁掉一圈。契约 contracts/clip-free-element-geometry.json。"""
    if appearance.mask.shape in ("rounded", "circle"):
        return True
    return appearance.mask.shape == "none" and appearance.shadow.enabled and not appearance.border.enabled


def element_size(
    appearance: ClipAppearance, media: tuple[int, int], fit: str, frame: tuple[int, int],
) -> tuple[int, int]:
    """素材放进画幅之后,元素多大(像素,偶数)。fit: increase 铺满 / decrease 装进。"""
    if fills_frame(appearance):
        return frame
    ratios = (frame[0] / media[0], frame[1] / media[1])
    scale = max(ratios) if fit == "increase" else min(ratios)
    return _even(media[0] * scale), _even(media[1] * scale)


def needs_media_size(appearance: ClipAppearance, wipes: tuple[WipeSpec | None, WipeSpec | None]) -> bool:
    """要不要先探素材的画面尺寸:形状要画成和元素一样大的图,元素大小随素材的宽高比走时才用得上。"""
    shaped = appearance.mask.shape == "polygon" or appearance.border.enabled or any(wipes)
    return shaped and not fills_frame(appearance)


def fit_filter(appearance: ClipAppearance, fit: str, frame: tuple[int, int], size: tuple[int, int] | None) -> str:
    """素材 → 元素的那一步缩放(不带前后逗号)。`size` 给了就正好缩到那么大(形状图要和它一个像素不差)。"""
    width, height = frame
    if fills_frame(appearance):
        return f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
    if size is not None:
        return f"scale={size[0]}:{size[1]}"
    return f"scale={width}:{height}:force_original_aspect_ratio={fit}:force_divisible_by=2"


def shape_filters(
    in_label: str,
    appearance: ClipAppearance,
    wipes: tuple[WipeSpec | None, WipeSpec | None],
    size: tuple[int, int],
    prefix: str,
    workdir: Path,
    *,
    start: float,
    duration: float,
    fps: float,
    skip: float = 0.0,
) -> tuple[list[str], str, bool]:
    """在元素自己的坐标里(摆位之前)画上描边、套上蒙版和擦除。

    `start` / `duration` 是片段在这一路的时间上的起点和长短;`skip` 是从片段内第几秒开始有画面(只渲一截时)。
    返回 (滤镜, 输出标签, 元素是不是另有尺寸 —— 圆要先裁成正方形)。投影**不在这里**:它按画面像素画,
    要等元素摆好之后(见 render_executor._with_shadow)。"""
    filters: list[str] = []
    label = in_label
    width, height = size
    circle = appearance.mask.shape == "circle"
    if circle:
        width = height = min(size)
        filters.append(f"[{label}]crop={width}:{height}:(iw-{width})/2:(ih-{height})/2[{prefix}crop]")
        label = f"{prefix}crop"

    if appearance.border.enabled and appearance.border.width > 0:
        ring = _border_image(appearance, (width, height), workdir)
        filters += [
            f"[{label}]format=yuva420p[{prefix}plain]",
            f"{_still(ring)}[{prefix}ring]",
            f"[{prefix}plain][{prefix}ring]overlay=0:0:format=yuv420[{prefix}line]",
        ]
        label = f"{prefix}line"

    alphas: list[str] = []
    if appearance.mask.shape != "none":
        mask = _mask_image(appearance.mask, (width, height), workdir)
        alphas.append(f"{_still(mask)},format=gray")
    entrance, exit_ = wipes
    if entrance is not None:
        alphas.append(_wipe_chain(entrance, appearance.mask, (width, height), workdir, begin=start, leaving=False,
                                  since=start + skip, until=start + duration, fps=fps))
    if exit_ is not None:
        alphas.append(_wipe_chain(exit_, appearance.mask, (width, height), workdir, begin=start + duration - exit_.duration,
                                  leaving=True, since=start + skip, until=start + duration, fps=fps))
    for index, chain in enumerate(alphas):
        # 乘到元素原有的 alpha 上(抠好的 PNG 自己就带透明),不是替掉它。
        p = f"{prefix}m{index}"
        filters += [
            f"{chain}[{p}mask]",
            f"[{label}]format=yuva420p,split=2[{p}src][{p}own]",
            f"[{p}own]alphaextract[{p}alpha]",
            f"[{p}alpha][{p}mask]blend=all_mode=multiply[{p}cut]",
            f"[{p}src][{p}cut]alphamerge[{p}]",
        ]
        label = p
    return filters, label, circle


def wipe_threshold(angle: float, corners: Sequence[tuple[float, float]], progress: float) -> float:
    """擦到哪儿了:元素上 `x·cos + y·sin` 小于它的那一侧已经擦过(像素,元素左上角为原点)。

    `corners` 是**看得见的形状**的角(visible_corners):从它的一头走到另一头。按整张素材算的话,裁掉很多的画
    有一大半时间在扫看不见的地方 —— 画面迟迟不动,动起来又一闪而过。
    进度走 in-out 二次缓动。契约 contracts/clip-wipe-cases.json,前端 clipWipe.wipeThreshold 同义。"""
    low, high = _sweep(angle, corners)
    f = max(0.0, min(1.0, progress))
    eased = 2 * f * f if f < 0.5 else 1 - 2 * (1 - f) * (1 - f)
    return low + (high - low) * eased


def visible_corners(mask: MaskSpec, size: tuple[int, int]) -> list[tuple[float, float]]:
    """看得见的形状的角(元素像素):多边形是它自己的角,别的按整个元素的矩形算。"""
    points = mask.points if mask.shape == "polygon" else ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))
    return [(x * size[0], y * size[1]) for x, y in points]


def _sweep(angle: float, corners: Sequence[tuple[float, float]]) -> tuple[float, float]:
    """擦除线沿它的方向从哪儿走到哪儿:那几个角在那个方向上的最小 / 最大投影。"""
    cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    along = [x * cos + y * sin for x, y in corners]
    return min(along), max(along)


def _wipe_chain(
    wipe: WipeSpec, mask: MaskSpec, size: tuple[int, int], workdir: Path, *, begin: float, leaving: bool,
    since: float, until: float, fps: float,
) -> str:
    """一条灰度流:元素那么大,白的地方看得见。

    画一张比元素长出一截的半黑半白图,让取景框在上面滑:框往前挪 d 像素,边界在框里就往回退 d。只沿分界线
    走得快的那根轴滑(水平为主的擦除沿 x,竖直为主的沿 y),斜边画在图里,滑动不改变它的角度。"""
    width, height = size
    cos, sin = math.cos(math.radians(wipe.angle)), math.sin(math.radians(wipe.angle))
    low, high = _sweep(wipe.angle, visible_corners(mask, size))
    along_x = abs(cos) >= abs(sin)
    lead = cos if along_x else sin
    travel = math.ceil((high - low) / abs(lead))
    edge = high if lead > 0 else low  # 取景框在图的 0 处时,分界线正好在这儿
    sheet_size = (width + travel, height) if along_x else (width, height + travel)
    sheet = _half_plane_image(cos, sin, edge, sheet_size, leaving, workdir)
    f = f"clip((t-{begin:.6f})/{wipe.duration:.6f},0,1)"
    eased = f"if(lt({f},0.5),2*pow({f},2),1-2*pow(1-{f},2))"
    offset = f"{travel}*(1-({eased}))" if lead > 0 else f"{travel}*({eased})"
    x, y = (offset, "0") if along_x else ("0", offset)
    first = max(0, math.floor(since * fps) - 1)  # 早一帧起,元素的第一帧不会落在蒙版前面
    frames = math.ceil((until - since) * fps) + 3
    return (
        f"movie=filename='{escape_filter_path(sheet)}',format=gray,loop=loop={frames}:size=1,"
        f"settb=1/{fps:g},setpts=N+{first},crop={width}:{height}:x='{x}':y='{y}'"
    )


def _still(image: Path) -> str:
    """一张图当一帧读进来。时间基取 1 秒:不去改变和它对齐的那一路的时间戳(framesync 取两边的公约数)。"""
    return f"movie=filename='{escape_filter_path(image)}',settb=1,setpts=0"


def _even(value: float) -> int:
    rounded = max(2, int(round(value)))
    return rounded if rounded % 2 == 0 else rounded + 1


def _cached(workdir: Path, kind: str, key: tuple, draw: Callable[[], object]) -> Path:
    """同样的形状、同样的尺寸只画一次,几个片段共用一张。"""
    digest = hashlib.sha1(repr((kind, key)).encode()).hexdigest()[:16]
    path = workdir / "shapes" / f"{kind}-{digest}.png"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        draw().save(path)  # type: ignore[attr-defined]
    return path


def _mask_image(mask: MaskSpec, size: tuple[int, int], workdir: Path) -> Path:
    return _cached(workdir, "mask", (mask, size), lambda: _silhouette(mask, size))


def _border_image(appearance: ClipAppearance, size: tuple[int, int], workdir: Path) -> Path:
    """描边画在形状**里面**:一圈 width 宽的色带贴着边,不会让元素变大。"""
    border, mask = appearance.border, appearance.mask

    def draw():
        from PIL import Image, ImageChops

        ring = ImageChops.multiply(_silhouette(mask, size), _outline(mask, size, border.width))
        image = Image.new("RGBA", size, border.color)
        image.putalpha(ring)
        return image

    return _cached(workdir, "border", (border, mask, size), draw)


def _corners(mask: MaskSpec, size: tuple[int, int]) -> list[tuple[float, float]]:
    """直边形状的顶点(放大后的像素)。"""
    return [(x * _SUPERSAMPLE, y * _SUPERSAMPLE) for x, y in visible_corners(mask, size)]


def _drawn(size: tuple[int, int], paint: Callable[[object, tuple[int, int]], None]):
    from PIL import Image, ImageDraw

    big = (size[0] * _SUPERSAMPLE, size[1] * _SUPERSAMPLE)
    image = Image.new("L", big, 0)
    paint(ImageDraw.Draw(image), big)
    return image.resize(size, Image.Resampling.BOX)


def _silhouette(mask: MaskSpec, size: tuple[int, int]):
    def paint(draw, big) -> None:
        if mask.shape == "circle":
            draw.ellipse((0, 0, big[0] - 1, big[1] - 1), fill=255)
        elif mask.shape == "rounded":
            draw.rounded_rectangle((0, 0, big[0] - 1, big[1] - 1), radius=min(big) * mask.radius, fill=255)
        else:
            draw.polygon(_corners(mask, size), fill=255)

    return _drawn(size, paint)


def _outline(mask: MaskSpec, size: tuple[int, int], width: float):
    band = max(1, round(width * _SUPERSAMPLE))

    def paint(draw, big) -> None:
        box = (0, 0, big[0] - 1, big[1] - 1)
        if mask.shape == "circle":
            draw.ellipse(box, outline=255, width=band)
        elif mask.shape == "rounded":
            draw.rounded_rectangle(box, radius=min(big) * mask.radius, outline=255, width=band)
        else:
            corners = _corners(mask, size)
            for (x0, y0), (x1, y1) in zip(corners, [*corners[1:], corners[0]]):
                draw.line((x0, y0, x1, y1), fill=255, width=band * 2)
            for x, y in corners:  # 拐角补圆,和 canvas 的 lineJoin = "round" 一样
                draw.ellipse((x - band, y - band, x + band, y + band), fill=255)

    return _drawn(size, paint)


def _half_plane_image(
    cos: float, sin: float, edge: float, size: tuple[int, int], leaving: bool, workdir: Path,
) -> Path:
    """`x·cos + y·sin < edge` 的那半边是白的(leaving 时反过来)。"""

    def draw():
        # 半平面 = 一个大到盖住整张图的四边形:从分界线往已经擦过的那一侧铺出去。
        reach = size[0] + size[1] + abs(edge)
        foot = (edge * cos, edge * sin)
        side = -1 if not leaving else 1
        quad = [
            (foot[0] - sin * reach, foot[1] + cos * reach),
            (foot[0] + sin * reach, foot[1] - cos * reach),
            (foot[0] + sin * reach + side * cos * reach, foot[1] - cos * reach + side * sin * reach),
            (foot[0] - sin * reach + side * cos * reach, foot[1] + cos * reach + side * sin * reach),
        ]
        return _drawn(size, lambda canvas, _big: canvas.polygon([(x * _SUPERSAMPLE, y * _SUPERSAMPLE) for x, y in quad], fill=255))

    key = (round(cos, 6), round(sin, 6), round(edge, 3), size, leaving)
    return _cached(workdir, "wipe", key, draw)

