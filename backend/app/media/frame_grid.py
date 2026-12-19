"""时间线上的一刻落在成片的第几帧。**取整只写在这里**:一层从哪一帧起显示、它的第一张图放在哪一帧、底轨一段占哪几帧,
都问同一个函数。各取各的整,落在两帧正中间的时刻就会一处往前、一处往后 —— 那一帧该显示了,图却还没到,闪一下空白
(逐字入场每一步的起点常常正好在半帧上,整行字因此一闪一闪)。
"""

from __future__ import annotations

import math


def nearest_frame(at: float, fps: float) -> int:
    """时间线上的一刻落在第几帧:四舍五入,正好半帧时往后(浮点误差不让它两边倒)。"""
    #: 时间线上的时刻只存到小数点后六位,乘回帧数最多差这么多。
    return math.floor(at * fps + 0.5 + 1e-4)


def on_grid(at: float, fps: float) -> float:
    """挪到帧格上的那一刻(秒)。"""
    return nearest_frame(at, fps) / fps


def shown_during(start: float, end: float, fps: float) -> str:
    """一个叠层在时间线 [start, end) 里画 —— overlay 的 enable 表达式,**右开**:相邻两段的交界帧只画后一段。

    边界写在两帧正中间:帧时间是 k/fps 的浮点数,边界恰好压在某一帧上时,1e-9 的误差就会两边倒。"""
    first, stop = nearest_frame(start, fps), nearest_frame(end, fps)
    return f"gte(t,{(first - 0.5) / fps:.6f})*lt(t,{(stop - 0.5) / fps:.6f})"
