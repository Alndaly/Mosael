"""主体定位:人脸/运动/显著区域回退和半画幅坐标输出。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from app.media import subjects


def test_saliency_finds_a_bright_subject_and_returns_half_frame_focus(tmp_path: Path) -> None:
    image = Image.new("RGB", (320, 180), (8, 8, 12))
    draw = ImageDraw.Draw(image)
    draw.rectangle((205, 45, 285, 140), fill=(255, 225, 40))
    path = tmp_path / "subject.png"
    image.save(path)
    result = subjects.locate(path, "image", method="saliency")
    assert result["detected_method"] == "saliency"
    assert result["focus"]["x"] > 0.25
    assert result["focus"]["y"] < 0.05
    assert result["frames"][0]["subjects"][0]["cx"] > 0.25


def test_motion_detects_moving_box() -> None:
    before = np.zeros((120, 200, 3), dtype=np.uint8)
    after = np.zeros((120, 200, 3), dtype=np.uint8)
    after[25:80, 120:175] = 255
    box = subjects._motion_box(before, after)  # noqa: SLF001
    assert box is not None
    assert box["method"] == "motion"
    assert box["cx"] > 0.15 and box["cy"] < 0


def test_unknown_method_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "x.png"
    Image.new("RGB", (16, 16)).save(path)
    try:
        subjects.locate(path, "image", method="sam")
    except subjects.SubjectError as raised:
        assert "sam" in str(raised)
    else:
        raise AssertionError("unknown method accepted")
