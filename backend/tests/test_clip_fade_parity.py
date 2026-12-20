"""画面淡变:和前端 clipFade.parity.test.ts 跑同一份 contracts/clip-fade-cases.json。"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from app.core.config import settings
from app.media.render_executor import _fade_filters
from app.media.render_plan import _video_fades

CONTRACT = json.loads((Path(__file__).parents[2] / "contracts" / "clip-fade-cases.json").read_text("utf-8"))
FPS = 50


@pytest.mark.parametrize("case", CONTRACT["cases"], ids=lambda case: case["name"])
def test_fades_match_the_shared_cases(case: dict) -> None:
    expected, duration = case["expected"], case["duration"]
    fades = _video_fades({"effects": case["effects"]}, duration)
    assert fades == pytest.approx((expected["fade_in"], expected["fade_out"]), abs=1e-5)
    # 一张白画面过一遍导出用的那段滤镜,每帧缩成一个像素:读到的就是亮度。
    frames = subprocess.run(
        [
            settings.ffmpeg, "-v", "error", "-f", "lavfi", "-i", f"color=white:s=16x16:r={FPS}:d={duration},format=gbrp",
            "-vf", f"null{_fade_filters(*fades, duration, audio=False)},scale=1:1,format=gray", "-f", "rawvideo", "-",
        ],
        capture_output=True, check=True,
    ).stdout
    for moment in expected["at"]:
        assert frames[round(moment["elapsed"] * FPS)] / 255 == pytest.approx(moment["brightness"], abs=0.02), moment
