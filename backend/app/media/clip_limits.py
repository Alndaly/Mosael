"""片段上那几项数的合法范围和缺省值。写进片段之前由 domain/sequences 按它们校验;前端读的时候按同一组钳。"""

from __future__ import annotations

#: 变换:缩放是倍数,x / y 是相对半个画幅的偏移(x=1 就是中心往右挪半个画幅),旋转是度。
#: **全项目唯一一份**,由 contracts/transform-cases.json 钉住(前端是 TransformOverlay.readTransform)。
TRANSFORM_DEFAULTS: dict[str, float] = {"scale": 1.0, "x": 0.0, "y": 0.0, "rotation": 0.0, "opacity": 1.0}
TRANSFORM_BOUNDS: dict[str, tuple[float, float]] = {
    "scale": (0.01, 4.0),
    "x": (-10.0, 10.0),
    "y": (-10.0, 10.0),
    "rotation": (-180.0, 180.0),
    "opacity": (0.0, 1.0),
}

#: 擦除入场 / 出场最短、最长几秒(contracts/clip-wipe-cases.json)。
WIPE_SECONDS = (0.05, 10.0)

#: 没设过画布底色时的黑。
DEFAULT_BACKGROUND = "#000000"
