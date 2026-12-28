"""macOS Vision. All Swift code comes from the installed package, never from the invocation."""

import json
import subprocess
import sys
from pathlib import Path

from offline_runtime import Unavailable, markdown, message, serve
from offline_vision import box, detection, sample_times


def _run(arguments):
    result = subprocess.run(
        ["/usr/bin/swift", str(Path(__file__).with_name("VisionLocal.swift"))],
        input=json.dumps(arguments).encode(),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if result.returncode:
        raise Unavailable(
            message(
                "Vision 处理失败，请检查系统开发工具和文件格式。",
                "Vision failed. Check developer tools and the file type.",
            )
        )
    return json.loads(result.stdout)


def native(tool, payload):
    if (
        sys.platform != "darwin"
        or not Path("/usr/bin/swift").is_file()
        or subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True).returncode
    ):
        raise Unavailable(message("需要 macOS 和 Xcode 命令行工具。", "Requires macOS and Xcode Command Line Tools."))
    if tool == "check_environment":
        return _run({"mode": "check"})
    source = Path(payload["file"])
    if tool == "document_parse":
        return markdown(_run({"mode": "ocr", "path": str(source)})["pages"])
    mode = "face" if payload.get("method") == "face" else "saliency"
    video = payload.get("kind") == "video" or source.suffix.lower() in {".mp4", ".mov", ".m4v"}
    duration, times = 0, []
    if video:
        duration = _run({"mode": "duration", "path": str(source)})["duration"]
        times = sample_times(duration, payload.get("times"), payload.get("count", 4))
    data = _run({"mode": mode, "path": str(source), "times": times})
    frames = []
    for seconds, rows in zip(times or [0], data["frames"], strict=True):
        # Vision's origin is at the bottom left.
        subjects = [box(x, 1 - y - h, w, h, score, mode) for x, y, w, h, score in rows]
        frames.append({"seconds": seconds, "subjects": subjects})
    return detection(frames, duration)


if __name__ == "__main__":
    serve("document_parse", "subject_detect", native=native)
