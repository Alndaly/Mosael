"""Run a local MediaPipe Object Detector on an image or independently sampled video frames."""

import os
from pathlib import Path

from offline_runtime import Unavailable, message, serve, setting
from offline_vision import box, detection, sample_times


def _subjects(detector, image):
    items = []
    for found in detector.detect(image).detections:
        if not found.categories:
            continue
        category = max(found.categories, key=lambda item: item.score)
        bounds = found.bounding_box
        items.append(
            box(
                bounds.origin_x / image.width,
                bounds.origin_y / image.height,
                bounds.width / image.width,
                bounds.height / image.height,
                category.score,
                category.category_name or "",
            )
        )
    return items


def _video(source, detector, mp, payload):
    import cv2

    capture = cv2.VideoCapture(str(source), cv2.CAP_FFMPEG)
    try:
        fps = capture.get(cv2.CAP_PROP_FPS)
        frames = capture.get(cv2.CAP_PROP_FRAME_COUNT)
        if not capture.isOpened() or fps <= 0 or frames < 1:
            raise Unavailable(message("无法解码视频。", "Could not decode the video."))
        duration = frames / fps
        times = sample_times(duration, payload.get("times"), payload.get("count", 4))
        result = []
        for seconds in times:
            if not capture.set(cv2.CAP_PROP_POS_FRAMES, min(int(seconds * fps), frames - 1)):
                raise Unavailable(message("无法跳转到指定帧。", "Could not seek to the selected frame."))
            ok, frame = capture.read()
            if not ok:
                raise Unavailable(message("无法读取指定帧。", "Could not read the selected frame."))
            image = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            result.append({"seconds": seconds, "subjects": _subjects(detector, image)})
        return detection(result, duration)
    finally:
        capture.release()


def worker(tool, payload):
    model = setting("MODEL_FILE")
    if model.suffix.lower() != ".tflite":
        raise Unavailable(
            message("MODEL_FILE 需要是 .tflite 检测模型。", "MODEL_FILE must be a .tflite detection model.")
        )
    # Restrict FFmpeg before loading OpenCV. Never follow a network playlist or select a camera.
    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "protocol_whitelist;file|format_whitelist;mov,matroska,avi,mpegts"
    import cv2
    import mediapipe as mp

    vision = mp.tasks.vision
    options = vision.ObjectDetectorOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(model)), score_threshold=0.35, max_results=6
    )
    with vision.ObjectDetector.create_from_options(options) as detector:
        if tool == "check_environment":
            return {"ready": True, "mediapipe": mp.__version__, "opencv": cv2.__version__}
        source = Path(payload["file"])
        if payload.get("kind") == "video" or source.suffix.lower() in {".mp4", ".mov", ".avi", ".webm", ".mkv", ".m4v"}:
            return _video(source, detector, mp, payload)
        image = mp.Image.create_from_file(str(source))
        return detection([{"seconds": 0, "subjects": _subjects(detector, image)}], 0)


if __name__ == "__main__":
    serve("subject_detect")
