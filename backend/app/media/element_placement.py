"""把一个元素(上层画面、带变换的底轨片段、花字)摆到画面上:透明度、缩放、旋转、位置 —— 导出这一侧。

预览是 canvas,图可以画在任意小数位置上;ffmpeg 的 `scale` 只出整数尺寸,`overlay` 只认整数位置(4:2:0 的画面上
还要再退到偶数)。停着不动时差这一两个像素看不出来;**一动起来,每一层每一帧各自取各自的整**,推拉镜头时画面、
描边和字就一格一格地抖,彼此还对不齐(实测抖动是浏览器渲出来的 5–10 倍)。所以分两条路:

- **不动的元素**照整数像素摆:不重采样第二遍,最清楚;
- **动的元素**(位置、缩放、旋转任一打了关键帧)走 `_moving`:先缩到不小于目标的整数尺寸 —— 这一步管抗锯齿;
  再用一次亚像素的仿射(`perspective`)补上剩下的零点几像素和旋转。叠上去时框的位置是偶数,小数全在框里面。
"""

from __future__ import annotations

import math
from typing import NamedTuple

from app.media.frame_grid import nearest_frame
from app.media.render_plan import Transform

#: 框比元素最大时四周至少各留这么多像素:插值要看邻居,框的位置退到偶数又会让出一截。
_MARGIN = 3
#: 取整前先挪这么一点。停稳的位置常常正好是整数,几处各算一遍、浮点差 1e-13 就会取到两边去。
_NUDGE = 0.001
#: 插值前把颜色和 alpha 压到这个上限以内,给冲过头的部分留地方(三次插值在硬边旁边约冲过 7%)。
_HEADROOM = 224
_MOVING_PROPS = ("scale", "rotation", "x", "y")


class Placement(NamedTuple):
    """摆好的元素:接上 `filters`,再把 `[label]` 叠到画面的 (x, y) —— 给 overlay 用的整数或表达式。"""

    filters: list[str]
    label: str
    x: str
    y: str


def even(value: float) -> int:
    """取到最近的偶数。"""
    rounded = int(round(value))
    return rounded if rounded % 2 == 0 else rounded + 1


def keyframe_expression(points: tuple[tuple[float, float], ...], progress: str) -> str:
    """一个属性的关键帧 → ffmpeg 表达式(逐段直线)。

    `points` 按 t 升序,t 在 [0, 1];`progress` 是当前进度的表达式(如 "(t)/3.2")。头一个点之前、末一个点之后
    停在端点值,和前端 sampleProp 一致。

    各段按**二分**套 if(lt(progress,t),左半,右半),嵌套深度是 log2(段数)。ffmpeg 的表达式解析器只认 100 层:
    一段一层地往里套的话,一百来个关键帧(整组镜头动画、烘开的缓动,几个动作就到)的片段取帧、导出都会
    报 Invalid argument。一段写得尽量短:动的元素同一条曲线要用在好几处,一部片子有几十个这样的元素。"""
    if not points:
        return "0"
    pieces = [f"{points[0][1]:.6f}"]
    for (t0, v0), (t1, v1) in zip(points, points[1:]):
        slope = (v1 - v0) / (t1 - t0) if t1 - t0 > 1e-6 else 0.0
        pieces.append(f"{v0:.6f}{slope:+.6f}*({progress}-{t0:.6f})" if slope else f"{v0:.6f}")
    pieces.append(f"{points[-1][1]:.6f}")

    def between(first: int, last: int) -> str:
        """第 first 截到第 last 截(含)。第 k 截和下一截的分界是第 k 个关键帧。"""
        if first == last:
            return pieces[first]
        middle = (first + last) // 2
        return f"if(lt({progress},{points[middle][0]:.6f}),{between(first, middle)},{between(middle + 1, last)})"

    return between(0, len(points)) if len(points) > 1 else pieces[0]


def is_moving(transform: Transform) -> bool:
    """位置、缩放、旋转里有没有哪一样在动。只有透明度在变的不算:它不挪地方。"""
    return any(len(transform.keyed(prop)) >= 2 for prop in _MOVING_PROPS)


def place_element(
    in_label: str, transform: Transform, frame: tuple[int, int], prefix: str, *, fps: float,
    size: tuple[int, int], start: float = 0.0, duration: float = 1.0, skip: float = 0.0,
) -> Placement:
    """`size` 是 `[in_label]` 的画面尺寸。`start` / `duration` 是片段在这一路时间上的起点和长短(关键帧的进度按它算),
    `skip` 是从片段内第几秒开始有画面(只渲一截时)。"""
    filters, label = _faded(in_label, transform, prefix, start=start, duration=duration)
    if is_moving(transform):
        placed = _moving(
            label, transform, frame, prefix, fps=fps, size=size, start=start, duration=duration, skip=skip,
        )
    else:
        placed = _resting(label, transform, frame, prefix, size=size)
    return placed._replace(filters=[*filters, *placed.filters])


def _progress(clock: str, start: float, duration: float) -> str:
    length = max(duration, 1e-6)
    return f"({clock}-{start:.6f})/{length:.6f}" if start else f"({clock})/{length:.6f}"


def _faded(in_label: str, transform: Transform, prefix: str, *, start: float, duration: float) -> tuple[list[str], str]:
    """透明度。**先于缩放**:geq 不接受中途变尺寸的帧,而缩放打了关键帧时每一帧尺寸都在变。alpha 乘一个系数和
    重采样可交换,先乘后缩画出来一样。"""
    points = transform.keyed("opacity")
    if len(points) >= 2:
        curve = keyframe_expression(points, _progress("T", start, duration))  # geq 的时间变量是大写的 T
        return [
            f"[{in_label}]format=yuva420p,geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':"
            f"a='alpha(X,Y)*clip(({curve}),0,1)'[{prefix}o]"
        ], f"{prefix}o"
    if transform.opacity < 1.0:
        return [f"[{in_label}]format=yuva420p,colorchannelmixer=aa={transform.opacity:.4f}[{prefix}o]"], f"{prefix}o"
    return [], in_label


def _resting(
    label: str, transform: Transform, frame: tuple[int, int], prefix: str, *, size: tuple[int, int],
) -> Placement:
    """不动的元素:尺寸取偶数,位置取整数。"""
    width, height = max(2, even(size[0] * transform.scale)), max(2, even(size[1] * transform.scale))
    filters = [f"[{label}]scale={width}:{height}[{prefix}s]"]
    label = f"{prefix}s"
    if transform.rotation != 0:
        box = even(math.hypot(width, height))
        filters.append(
            f"[{label}]format=yuva420p,pad={box}:{box}:{(box - width) // 2}:{(box - height) // 2}:color=black@0,"
            f"rotate='{math.radians(transform.rotation):.6f}':ow={box}:oh={box}:c=none[{prefix}r]"
        )
        label, width, height = f"{prefix}r", box, box
    x, y = resting_corner(transform, frame, (width, height))
    return Placement(filters, label, str(x), str(y))


def resting_corner(transform: Transform, frame: tuple[int, int], size: tuple[int, int]) -> tuple[int, int]:
    """不动的元素左上角落在哪个像素。overlay 在 4:2:0 的画面上只认偶数,这里先取好:并进字幕轨的花字不经过
    overlay 的取整,也得落在同一个像素上。"""
    x = (0.5 + transform.x * 0.5) * frame[0] - size[0] / 2
    y = (0.5 + transform.y * 0.5) * frame[1] - size[1] / 2
    return int(x) & ~1, int(y) & ~1


def _every_plane(value: str) -> str:
    """颜色和 alpha 过同一条 8 位映射。"""
    return "lutrgb=" + ":".join(f"{plane}='{value}'" for plane in "rgba")


def _moving(
    label: str, transform: Transform, frame: tuple[int, int], prefix: str, *, fps: float, size: tuple[int, int],
    start: float, duration: float, skip: float,
) -> Placement:
    """动的元素:一张尺寸固定的透明框跟着它走(框的位置取偶数),元素在框里按小数位置画。

    三步:缩到不小于目标的整数尺寸 → 贴进框里(整数位置)→ `perspective` 把它挪到、转到、缩到正好的地方。最后这步
    先乘 alpha 再插值、插完除回来:透明处的颜色是黑的,直接插会在边上镶一圈黑。插值在硬边旁边会冲过头,颜色和 alpha
    冲得一样多,除回来正好抵消 —— 前提是两个都没顶到 255,所以插值前整体压低一截(`_HEADROOM`)。

    框正好装得下这一段里最大的元素;比画面还大的那个方向取画面那么大、贴着画面不动,画面外的不画。要旋转时框取
    对角线那么大,不按画面裁 —— 画面外的那一截转进来时得在。

    每一步都按**同一个时刻**求值,差一帧就会错位:元素和框的帧都落在输出的帧格上,`perspective` 不给时间、只给
    第几帧,所以由起始帧号加出来。"""
    first_frame = nearest_frame(start, fps) + round(skip * fps)
    rotating = len(transform.keyed("rotation")) >= 2 or transform.rotation != 0
    biggest = max([value for _, value in transform.keyed("scale")] or [transform.scale])
    reach = [side * biggest for side in size]
    if rotating:
        reach = [math.hypot(*reach)] * 2
    box = [even(math.ceil(side) + 2 * _MARGIN) for side in reach]
    travels = [rotating or box[axis] < frame[axis] for axis in (0, 1)]
    box = [box[axis] if travels[axis] else frame[axis] for axis in (0, 1)]

    def curve(prop: str) -> str:
        """这一刻的值。进度先存在 9 号变量里:曲线里要用几十次,每次都写全,命令就长得没法看。"""
        points = transform.keyed(prop)
        return f"({keyframe_expression(points, 'ld(9)')})" if points else f"{getattr(transform, prop):.6f}"

    scale = curve("scale")
    centers = [f"(0.5+{curve(prop)}*0.5)*{frame[axis]}" for axis, prop in enumerate(("x", "y"))]
    at_time = f"st(9,{_progress('t', start, duration)})"
    # `perspective` 的时刻从帧号算:`on` 是框的第几帧,从 1 数起。
    at_frame = f"st(9,{_progress(f'({first_frame - 1}+on)/{fps:g}', start, duration)})"

    def origin(axis: int, center: str) -> str:
        """框的左上角在画面的哪儿(偶数)。"""
        return f"2*floor(({center}-{box[axis] / 2:g}+{_NUDGE})/2)" if travels[axis] else "0"

    def pixels(axis: int, scale: str) -> str:
        """缩到多少个整数像素:不小于真正的大小。"""
        return f"max(2,ceil({size[axis]}*{scale}-{_NUDGE}))"

    def inside(axis: int) -> str:
        """元素贴在框里的哪个整数位置。"""
        return f"{at_time};st(0,{centers[axis]});floor(ld(0)-{origin(axis, 'ld(0)')}-{size[axis] / 2:g}*{scale}+{_NUDGE})"

    def corner(axis: int, column: int, row: int) -> str:
        """框的一个角在贴好的图上对应哪儿(像素下标)。从元素中心量出去,转回去,再按「整数尺寸 / 真正尺寸」放大。"""
        # 0 缩放;1、2 中心(画面坐标);3、4 中心(框里);5、6 从中心到这个角;7 角度
        lines = [at_frame, f"st(0,{scale})"]
        for one in (0, 1) if rotating else (axis,):
            lines += [f"st({1 + one},{centers[one]})",
                      f"st({3 + one},ld({1 + one})-{origin(one, f'ld({1 + one})')})",
                      f"st({5 + one},{(column, row)[one] * box[one] + 0.5:g}-ld({3 + one}))"]
        along = f"ld({5 + axis})"
        if rotating:
            lines.append(f"st(7,{curve('rotation')}*PI/180)")
            along = "cos(ld(7))*ld(5)+sin(ld(7))*ld(6)" if axis == 0 else "cos(ld(7))*ld(6)-sin(ld(7))*ld(5)"
        whole = pixels(axis, "ld(0)")
        lines.append(
            f"floor(ld({3 + axis})-{size[axis] / 2:g}*ld(0)+{_NUDGE})+{whole}*(0.5+({along})/({size[axis]}*ld(0)))-0.5"
        )
        return ";".join(lines)

    corners = ":".join(
        f"{name}{index}='{corner(axis, index % 2, index // 2)}'"
        for index in range(4) for axis, name in enumerate(("x", "y"))
    )
    on_grid = f"settb=1/{fps:g},setpts=N+{first_frame}"
    filters = [
        f"[{label}]{on_grid},scale=w='{at_time};{pixels(0, scale)}':h='{at_time};{pixels(1, scale)}':eval=frame,"
        f"format=gbrap[{prefix}s]",
        f"color=black@0:s={box[0]}x{box[1]}:r={fps:g}:d={max(duration - skip, 1 / fps) + 1 / fps:.6f},format=gbrap,{on_grid}"
        f"[{prefix}box]",
        f"[{prefix}box][{prefix}s]overlay=x='{inside(0)}':y='{inside(1)}':format=gbrp:eof_action=repeat,"
        f"premultiply=inplace=1,{_every_plane(f'ceil(val*{_HEADROOM}/255)')},"
        f"perspective={corners}:interpolation=cubic:eval=frame,"
        f"unpremultiply=inplace=1,lutrgb=a='min(255,round(val*255/{_HEADROOM}))'[{prefix}m]",
    ]
    x, y = (f"{at_time};st(0,{centers[axis]});{origin(axis, 'ld(0)')}" if travels[axis] else "0" for axis in (0, 1))
    return Placement(filters, f"{prefix}m", x, y)
