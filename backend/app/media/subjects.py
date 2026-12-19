"""本地主体定位:人脸(YuNet)优先,其次视频运动区域,最后静态显著区域。

坐标与时间线 transform 的 x/y 一致:半画幅单位,-1 左/上,0 中心,1 右/下。
零成本、只读;语义级判断交给 analyze_asset,需要自定义分割模型时可走 media_script。
"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from app.core.i18n import LocalizedError
from app.media import inspection
from app.media.beautify import detect_faces
from app.media.probe import probe_media, probe_picture_seconds


class SubjectError(LocalizedError, ValueError):
    """主体的图片/视频定位失败。"""


def _decode(data: bytes) -> np.ndarray:
    with Image.open(BytesIO(data)) as image:
        pixels = np.asarray(image.convert("RGB"), dtype=np.uint8)
    return pixels[:, :, ::-1].copy()


def _normalize_box(x: float, y: float, w: float, h: float, width: int, height: int, **extra: Any) -> dict[str, Any]:
    x1 = max(0.0, min(width, x)) / width * 2.0 - 1.0
    y1 = max(0.0, min(height, y)) / height * 2.0 - 1.0
    x2 = max(0.0, min(width, x + w)) / width * 2.0 - 1.0
    y2 = max(0.0, min(height, y + h)) / height * 2.0 - 1.0
    return {
        "x1": round(x1, 4), "y1": round(y1, 4), "x2": round(x2, 4), "y2": round(y2, 4),
        "cx": round((x1 + x2) / 2.0, 4), "cy": round((y1 + y2) / 2.0, 4),
        "width": round(x2 - x1, 4), "height": round(y2 - y1, 4),
        **extra,
    }


def face_boxes(data: bytes) -> list[tuple[int, int, int, int]]:
    """一张图里的正脸,`(x, y, w, h)` 像素。"""
    return [box for box in detect_faces(_decode(data)) if box[2] > 0 and box[3] > 0]


def _faces(frame: np.ndarray) -> list[dict[str, Any]]:
    height, width = int(frame.shape[0]), int(frame.shape[1])
    found = detect_faces(frame)
    boxes = [
        _normalize_box(x, y, w, h, width, height, method="face",
                       score=round((w * h) / (width * height), 4))
        for x, y, w, h in found
        if w > 0 and h > 0
    ]
    boxes.sort(key=lambda item: float(item["score"]), reverse=True)
    return boxes


def _largest_component(mask: np.ndarray) -> tuple[int, int, int, int] | None:
    import cv2

    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype("uint8"), 8)
    best: tuple[int, int, int, int] | None = None
    best_area = 0
    for index in range(1, count):
        x, y, w, h, area = (int(value) for value in stats[index])
        if area > best_area:
            best = (x, y, w, h)
            best_area = area
    return best


def _motion_box(previous: np.ndarray, current: np.ndarray) -> dict[str, Any] | None:
    import cv2

    height, width = int(current.shape[0]), int(current.shape[1])
    prev_gray = cv2.cvtColor(previous, cv2.COLOR_BGR2GRAY)
    curr_gray = cv2.cvtColor(current, cv2.COLOR_BGR2GRAY)
    diff = cv2.absdiff(prev_gray, curr_gray)
    diff = cv2.GaussianBlur(diff, (5, 5), 0)
    _, mask = cv2.threshold(diff, 18, 255, cv2.THRESH_BINARY)
    mask = cv2.dilate(mask, np.ones((7, 7), np.uint8), iterations=2)
    box = _largest_component(mask)
    if box is None:
        return None
    x, y, w, h = box
    if w * h < width * height * 0.002:
        return None
    return _normalize_box(x, y, w, h, width, height, method="motion",
                          score=round(float(diff[mask > 0].mean() / 255.0), 4))


def _saliency_box(frame: np.ndarray) -> dict[str, Any] | None:
    import cv2

    height, width = int(frame.shape[0]), int(frame.shape[1])
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    energy = cv2.magnitude(gx, gy)
    yy, xx = np.mgrid[0:height, 0:width]
    distance = ((xx - width / 2.0) / max(width / 2.0, 1.0)) ** 2 + ((yy - height / 2.0) / max(height / 2.0, 1.0)) ** 2
    weighted = energy / (1.0 + 0.8 * distance.astype(np.float32))
    active = weighted[weighted > 1.0]
    if active.size == 0:
        return None
    cutoff = float(np.percentile(active, 65))
    mask = (weighted >= cutoff).astype(np.uint8) * 255
    mask = cv2.dilate(mask, np.ones((9, 9), np.uint8), iterations=3)
    box = _largest_component(mask)
    if box is None:
        return None
    x, y, w, h = box
    if w * h > width * height * 0.92:
        return None
    return _normalize_box(x, y, w, h, width, height, method="saliency",
                          score=round(float(energy[mask > 0].mean() / 255.0), 4))


def _sample_times(source: Path, kind: str, times: list[float] | None, count: int) -> tuple[list[float], float]:
    if kind == "image":
        return [0.0], 0.0
    duration = probe_picture_seconds(source) or probe_media(source).get("duration") or 0.0
    if duration <= 0:
        raise SubjectError("mediaFeedbackErr_noFrames", name=source.name)
    if count < 1 or count > 12:
        raise SubjectError("mediaFeedbackErr_badCount", max=12)
    if times is not None:
        if not 1 <= len(times) <= 12:
            raise SubjectError("mediaFeedbackErr_badTimes", max=12)
        picked = []
        for value in times:
            number = float(value)
            if not np.isfinite(number) or number < 0 or number > duration + 0.01:
                raise SubjectError("mediaFeedbackErr_badTimes", max=12)
            picked.append(max(0.0, min(duration - 0.04, number)))
        return picked, float(duration)
    return [duration * (index + 0.5) / count for index in range(count)], float(duration)


def _frames_for(source: Path, kind: str, times: list[float]) -> list[tuple[float, np.ndarray]]:
    if kind == "image":
        return [(0.0, _decode(source.read_bytes()))]
    extracted = inspection.extract_video_frames(source, times, width=640)
    return [(seconds, _decode(data)) for seconds, data in extracted]


def locate(source: Path, kind: str, *, times: list[float] | None = None, count: int = 4,
           method: str = "auto") -> dict[str, Any]:
    if kind not in ("image", "video"):
        raise SubjectError("mediaFeedbackErr_notVisual", name=source.name)
    if method not in ("auto", "face", "motion", "saliency"):
        raise SubjectError("subjectErr_badMethod", method=method)
    picked, duration = _sample_times(source, kind, times, count)
    frames = _frames_for(source, kind, picked)
    if not frames:
        raise SubjectError("mediaFeedbackErr_noFrames", name=source.name)

    use_motion = method in ("auto", "motion") and kind == "video" and len(frames) >= 2
    results: list[dict[str, Any]] = []
    previous: np.ndarray | None = None
    used = "saliency"
    for seconds, frame in frames:
        subjects: list[dict[str, Any]] = []
        if method in ("auto", "face"):
            subjects = _faces(frame)
            if subjects:
                used = "face"
        if not subjects and use_motion and previous is not None:
            box = _motion_box(previous, frame)
            if box is not None:
                subjects = [box]
                used = "motion"
        if not subjects and method in ("auto", "saliency"):
            box = _saliency_box(frame)
            if box is not None:
                subjects = [box]
                used = "saliency"
        results.append({"seconds": round(seconds, 3), "subjects": subjects[:6]})
        previous = frame

    strongest = [
        max(frame["subjects"], key=lambda item: float(item.get("score", 0.0)))
        for frame in results if frame["subjects"]
    ]
    if strongest:
        focus_x = float(np.median([float(item["cx"]) for item in strongest]))
        focus_y = float(np.median([float(item["cy"]) for item in strongest]))
        coverage = float(np.median([float(item.get("score", 0.0)) for item in strongest]))
    else:
        focus_x = focus_y = 0.0
        coverage = 0.0
    return {
        "method": method,
        "detected_method": used if strongest else "none",
        "duration_seconds": round(duration, 3),
        "frames": results,
        "focus": {
            "x": round(max(-1.0, min(1.0, focus_x)), 4),
            "y": round(max(-1.0, min(1.0, focus_y)), 4),
            "score": round(coverage, 4),
        },
    }
