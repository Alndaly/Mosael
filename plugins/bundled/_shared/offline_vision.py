"""Image-space boxes to Mosael timeline coordinates, in half-frame units."""

import math
from statistics import median


def sample_times(duration, times, count):
    if not math.isfinite(duration) or duration <= 0 or not 1 <= count <= 12:
        raise ValueError("duration/count")
    if not times:
        return [duration * (i + 0.5) / count for i in range(count)]
    if len(times) > 12 or any(not 0 <= value <= duration + 0.01 for value in times):
        raise ValueError("times")
    return [max(0, min(duration - 0.04, value)) for value in times]


def box(x, y, width, height, score, label):
    x1, y1, x2, y2 = [2 * min(1, max(0, n)) - 1 for n in (x, y, x + width, y + height)]
    return {
        "cx": (x1 + x2) / 2,
        "cy": (y1 + y2) / 2,
        "width": x2 - x1,
        "height": y2 - y1,
        "score": min(1, max(0, score)),
        "label": label,
    }


def detection(frames, duration):
    strongest = [max(frame["subjects"], key=lambda item: item["score"]) for frame in frames if frame["subjects"]]
    focus = {
        key: median(item[field] for item in strongest) if strongest else 0
        for key, field in (("x", "cx"), ("y", "cy"), ("score", "score"))
    }
    return {"frames": frames, "focus": focus, "duration_seconds": duration}
