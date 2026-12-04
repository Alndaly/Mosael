"""人像局部美颜的编解码层(ADR 0117 §6 第 7 步)。

**只在人脸肤色区域磨皮,不动五官。** 检测用随应用带的 YuNet(`FaceDetectorYN`,MIT,228 KB),
按秒抽帧;每帧在脸框里画一个椭圆(额头 + 两颊),再抠掉眼睛带和嘴,最后和肤色范围
(YCrCb ∩ HSV)相交。得到的蒙版羽化后按强度缩放,交给 ffmpeg 的 `maskedmerge`:
底图原样,叠一份双边滤波(边缘保留)的平滑副本,只在蒙版为白的地方取平滑副本。

这里只有编解码,不认识素材库和任务(和 `media/video_gif` 同一个位置)。
没有检测到人脸时**原样重封装一份**而不是失败 —— 用户按下「美颜」,拿到一份可用的新素材,
和「这张脸没找到」之间的差别写在结果里(`BeautifyResult.applied`),不是一条报错。
"""

from __future__ import annotations

import logging
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from app.core.child_process import run_logged
from app.core.config import settings
from app.core.i18n import LocalizedError
from app.media.probe import probe_media

logger = logging.getLogger(__name__)

STRENGTHS = ("light", "medium", "strong")
DEFAULT_STRENGTH = "medium"

#: 每档:(双边滤波空间 sigma, 值域 sigma, 蒙版不透明度)。越强磨得越平、盖得越实。
STRENGTH_PRESETS: dict[str, tuple[float, float, float]] = {
    "light": (4.0, 0.04, 0.45),
    "medium": (7.0, 0.08, 0.65),
    "strong": (11.0, 0.12, 0.85),
}

#: 抽帧宽(检测与蒙版都在这个尺度上算,再由 ffmpeg 拉到成片尺寸)。
SAMPLE_WIDTH = 640
#: 最多抽这么多帧;长视频按比例降采样,而不是只看开头。
MAX_SAMPLES = 180
#: 一个抽帧像素对应的最小秒数间隔(防止超短视频抽不到帧)。
MIN_SAMPLE_INTERVAL = 0.5


class BeautifyError(LocalizedError, RuntimeError):
    """美颜被拒 / 失败。带文案 key(`beautifyErr_*`),按读的人的语言翻。"""


def checked_strength(value: Any) -> str:
    """档位只认三个词;`None` / 空串按默认档。"""
    text = str(value or DEFAULT_STRENGTH).strip().lower()
    if text not in STRENGTHS:
        raise BeautifyError("beautifyErr_badStrength", strengths=" / ".join(STRENGTHS))
    return text


@dataclass(frozen=True)
class BeautifyResult:
    """做完了:抽到的最大人脸数,以及蒙版是否真的改到了画面。"""

    faces: int
    applied: bool


# ---------------------------------------------------------------------------
# 人脸 → 蒙版(纯计算;测试用合成脸框直接量)
# ---------------------------------------------------------------------------
def _cv2() -> Any:
    # 24 MB 的 OpenCV 只在真要用的时候 import —— 后端启动、大部分请求都不碰它。
    import cv2  # noqa: PLC0415

    return cv2


#: OpenCV 5 移除了 Haar `CascadeClassifier`,只留 DNN `FaceDetectorYN`。检测器不是线程安全的;
#: RENDER_SLOTS 允许几件活同时跑。
_DETECTOR: Any = None
_DETECT_LOCK = threading.Lock()
#: 随应用带的 YuNet 模型(见同目录 LICENSE-yunet.txt)。不依赖用户额外下载。
_YUNET_MODEL = Path(__file__).resolve().parent / "models" / "face_detection_yunet_2023mar.onnx"


class _YuNetDetector:
    """OpenCV 5 的 YuNet 包装成 `detect(frame) -> boxes`。"""

    def __init__(self, cv2: Any) -> None:
        if not _YUNET_MODEL.is_file():
            raise BeautifyError("beautifyErr_noDetector")
        self._cv2 = cv2
        self._detector = cv2.FaceDetectorYN_create(str(_YUNET_MODEL), "", (320, 320), 0.6, 0.3, 5000)
        self._size = (0, 0)

    def detect(self, frame: np.ndarray) -> list[tuple[int, int, int, int]]:
        height, width = int(frame.shape[0]), int(frame.shape[1])
        if self._size != (width, height):
            self._detector.setInputSize((width, height))
            self._size = (width, height)
        _, found = self._detector.detect(frame)
        if found is None:
            return []
        return [(int(x), int(y), int(w), int(h)) for x, y, w, h, *_ in found]


def _detector() -> Any:
    global _DETECTOR
    if _DETECTOR is None:
        cv2 = _cv2()
        if hasattr(cv2, "CascadeClassifier"):
            # OpenCV 4 的路径保留:有些部署仍钉在 4.x;5.x 没有这个类。
            path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
            _DETECTOR = cv2.CascadeClassifier(str(path))
        else:
            _DETECTOR = _YuNetDetector(cv2)
    return _DETECTOR


def detect_faces(frame_bgr: np.ndarray, cascade: Any = None) -> list[tuple[int, int, int, int]]:
    """一帧里的正脸框 `(x, y, w, h)`。检测器可注入(测试不依赖真脸)。"""
    detector = cascade if cascade is not None else _detector()
    with _DETECT_LOCK:
        if hasattr(detector, "detectMultiScale"):
            cv2 = _cv2()
            gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
            gray = cv2.equalizeHist(gray)
            found = detector.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(32, 32))
            return [] if found is None else [(int(x), int(y), int(w), int(h)) for x, y, w, h in found]
        return detector.detect(frame_bgr)


def elliptical_face_mask(shape: tuple[int, int], boxes: list[tuple[int, int, int, int]]) -> np.ndarray:
    """脸框 → 不可见的五官之外的椭圆蒙版(0/255)。

    椭圆盖住额头、两颊和下巴;`0.28–0.52` 高的眼睛带整条抠掉,`0.76` 处的嘴再抠一个椭圆。
    这样哪怕检测框偏了一点,也不会把眼睛磨成一片。
    """
    cv2 = _cv2()
    height, width = int(shape[0]), int(shape[1])
    mask = np.zeros((height, width), np.uint8)
    for x, y, fw, fh in boxes:
        if fw <= 0 or fh <= 0:
            continue
        face = np.zeros_like(mask)
        cx = x + fw // 2
        cv2.ellipse(face, (cx, y + int(fh * 0.52)), (int(fw * 0.44), int(fh * 0.46)), 0, 0, 360, 255, -1)
        cv2.rectangle(
            face,
            (x + int(fw * 0.08), y + int(fh * 0.28)),
            (x + int(fw * 0.92), y + int(fh * 0.52)),
            0,
            -1,
        )
        cv2.ellipse(face, (cx, y + int(fh * 0.76)), (int(fw * 0.20), int(fh * 0.10)), 0, 0, 360, 0, -1)
        mask = cv2.bitwise_or(mask, face)
    return mask


def skin_range_mask(frame_bgr: np.ndarray) -> np.ndarray:
    """肤色范围(YCrCb ∩ HSV)。头发、白墙、衣服大多落在这条带子外面。"""
    cv2 = _cv2()
    ycrcb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2YCrCb)
    ycrcb_mask = cv2.inRange(ycrcb, (40, 133, 77), (255, 173, 127))
    hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
    warm = cv2.inRange(hsv, (0, 20, 40), (25, 255, 255))
    cool = cv2.inRange(hsv, (160, 20, 40), (180, 255, 255))
    skin = cv2.bitwise_and(ycrcb_mask, cv2.bitwise_or(warm, cool))
    kernel = np.ones((5, 5), np.uint8)
    return cv2.morphologyEx(skin, cv2.MORPH_CLOSE, kernel)


def build_face_mask(
    frame_bgr: np.ndarray,
    boxes: list[tuple[int, int, int, int]],
    *,
    opacity: float = 1.0,
    blur: int | None = None,
) -> np.ndarray:
    """一帧的最终蒙版:椭圆 ∩ 肤色,边缘羽化,再按强度乘上不透明度。"""
    cv2 = _cv2()
    geometry = elliptical_face_mask(frame_bgr.shape[:2], boxes)
    mask = cv2.bitwise_and(geometry, skin_range_mask(frame_bgr))
    if blur is None:
        widest = max((box[2] for box in boxes), default=0)
        blur = max(3, int(widest * 0.12) | 1)
    if blur > 1:
        mask = cv2.GaussianBlur(mask, (blur, blur), 0)
    return np.clip(mask.astype(np.float32) * float(opacity), 0, 255).astype(np.uint8)


# ---------------------------------------------------------------------------
# 真正的处理:抽帧 → 蒙版序列 → ffmpeg maskedmerge
# ---------------------------------------------------------------------------
def _sample_rate(duration: float | None) -> float:
    """采样帧率:整个视频均匀取,最多 `MAX_SAMPLES` 帧。"""
    seconds = max(float(duration or 1.0), 0.2)
    count = min(MAX_SAMPLES, max(1, int(round(seconds))))
    return min(1.0, max(count / seconds, 1.0 / MAX_SAMPLES / 10))


def _sample_frames(source: Path, work: Path, rate: float) -> list[Path]:
    args = [
        settings.ffmpeg,
        "-y",
        "-v",
        "error",
        "-i",
        str(source),
        "-vf",
        f"fps={rate:.8f},scale='min({SAMPLE_WIDTH},iw)':-2",
        "-frames:v",
        str(MAX_SAMPLES),
        str(work / "sample_%04d.png"),
    ]
    try:
        run_logged(args, check=True, capture_output=True, timeout=600, what="美颜抽帧")
    except (OSError, subprocess.SubprocessError) as exc:
        raise BeautifyError("beautifyErr_sampleFailed") from exc
    return sorted(work.glob("sample_*.png"))


def _write_masks(work: Path, frames: list[Path], *, strength: str) -> tuple[int, bool]:
    """逐帧检测、画蒙版、写 PNG。返回(最大人脸数, 蒙版是否非空)。"""
    cv2 = _cv2()
    _, _, opacity = STRENGTH_PRESETS[strength]
    faces = 0
    any_ink = False
    for index, frame_path in enumerate(frames, start=1):
        frame = cv2.imread(str(frame_path))
        if frame is None:
            cv2.imwrite(str(work / f"mask_{index:04d}.png"), np.zeros((2, 2), np.uint8))
            continue
        boxes = detect_faces(frame)
        faces = max(faces, len(boxes))
        mask = build_face_mask(frame, boxes, opacity=opacity)
        any_ink = any_ink or bool(mask.any())
        cv2.imwrite(str(work / f"mask_{index:04d}.png"), mask)
    return faces, any_ink


def _mask_video(work: Path, rate: float) -> Path:
    target = work / "mask.mp4"
    args = [
        settings.ffmpeg,
        "-y",
        "-v",
        "error",
        "-framerate",
        f"{rate:.8f}",
        "-i",
        str(work / "mask_%04d.png"),
        "-c:v",
        "libx264",
        "-crf",
        "0",
        "-pix_fmt",
        "yuv420p",
        str(target),
    ]
    try:
        run_logged(args, check=True, capture_output=True, timeout=600, what="美颜蒙版编码")
    except (OSError, subprocess.SubprocessError) as exc:
        raise BeautifyError("beautifyErr_maskFailed") from exc
    if not target.is_file() or target.stat().st_size == 0:
        raise BeautifyError("beautifyErr_maskFailed")
    return target


def _merge(source: Path, mask: Path, target: Path, *, strength: str, fps: float, duration: float | None) -> None:
    sigma_s, sigma_r, _ = STRENGTH_PRESETS[strength]
    graph = (
        "[0:v]split=2[base][smooth];"
        f"[smooth]bilateral=sigmaS={sigma_s}:sigmaR={sigma_r}[soft];"
        f"[1:v]fps={fps:.8f},format=gray[maskraw];"
        "[maskraw][base]scale2ref=w=ref_w:h=ref_h[mask][base2];"
        "[base2][soft][mask]maskedmerge=planes=1,format=yuv420p[out]"
    )
    base = [
        settings.ffmpeg,
        "-y",
        "-v",
        "error",
        "-i",
        str(source),
        "-i",
        str(mask),
        "-filter_complex",
        graph,
        "-map",
        "[out]",
        "-map",
        "0:a?",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
    ]
    if duration is not None:
        base += ["-t", f"{duration:.3f}"]
    # 先试直拷音频(mp4 里 aac / mp3 都行);装不进去的容器再退到 aac。
    attempts = (
        base + ["-c:a", "copy", "-movflags", "+faststart", str(target)],
        base + ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(target)],
    )
    last: Exception | None = None
    for args in attempts:
        try:
            run_logged(args, check=True, capture_output=True, timeout=1800, what="人像美颜")
            break
        except (OSError, subprocess.SubprocessError) as exc:
            last = exc
    else:
        target.unlink(missing_ok=True)
        raise BeautifyError("beautifyErr_failed") from last
    if not target.is_file() or target.stat().st_size == 0:
        raise BeautifyError("beautifyErr_noOutput")


def _copy_unchanged(source: Path, target: Path) -> None:
    """没找到人脸(或肤色蒙版为空):原样重封装一份,任务照样有产出。"""
    copies = (
        [settings.ffmpeg, "-y", "-v", "error", "-i", str(source), "-map", "0:v:0", "-map", "0:a?",
         "-c", "copy", "-movflags", "+faststart", str(target)],
        [settings.ffmpeg, "-y", "-v", "error", "-i", str(source), "-map", "0:v:0", "-map", "0:a?",
         "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(target)],
    )
    last: Exception | None = None
    for args in copies:
        try:
            run_logged(args, check=True, capture_output=True, timeout=1800, what="美颜原样拷贝")
            break
        except (OSError, subprocess.SubprocessError) as exc:
            last = exc
    else:
        target.unlink(missing_ok=True)
        raise BeautifyError("beautifyErr_failed") from last
    if not target.is_file() or target.stat().st_size == 0:
        raise BeautifyError("beautifyErr_noOutput")


def beautify_video(source: Path, target: Path, *, strength: str = DEFAULT_STRENGTH) -> BeautifyResult:
    """人像局部美颜 → 新的 mp4。原文件只读。"""
    level = checked_strength(strength)
    info = probe_media(source)
    duration = info.get("duration")
    fps = float(info.get("fps") or 30.0)
    if not (1.0 <= fps <= 240.0):
        fps = 30.0
    rate = _sample_rate(duration)

    with tempfile.TemporaryDirectory(prefix="mosael-beautify-") as tmp:
        work = Path(tmp)
        frames = _sample_frames(source, work, rate)
        faces, applied = _write_masks(work, frames, strength=level) if frames else (0, False)
        if not applied:
            _copy_unchanged(source, target)
            return BeautifyResult(faces=faces, applied=False)
        mask = _mask_video(work, rate)
        _merge(source, mask, target, strength=level, fps=fps, duration=float(duration) if duration else None)
    logger.info("beautified %s (%s, %d face(s))", source, level, faces)
    return BeautifyResult(faces=faces, applied=True)


__all__ = [
    "BeautifyError",
    "BeautifyResult",
    "DEFAULT_STRENGTH",
    "STRENGTHS",
    "beautify_video",
    "build_face_mask",
    "checked_strength",
    "detect_faces",
    "elliptical_face_mask",
    "skin_range_mask",
]
