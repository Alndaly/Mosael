"""导出任务上写给人看的那句话:在做什么、多快、还要多久。阶段和进度本身见 test_film_render。"""

from __future__ import annotations

import pytest

from app.domain.render import _export_message, _format_eta
from app.media.film.render import PHASE_ENCODE, PHASE_FALLBACK, PHASE_FINALIZE, PHASE_PREPARE, PHASE_REENCODE, RenderProgress


@pytest.mark.parametrize(
    ("seconds", "text"), [(0, "0 秒"), (8, "8 秒"), (59, "59 秒"), (80, "1 分 20 秒"), (120, "2 分"), (3700, "1 时 1 分")],
)
def test_format_eta(seconds: float, text: str) -> None:
    assert _format_eta(seconds) == text


def test_each_phase_says_what_it_is_doing() -> None:
    assert _export_message(PHASE_PREPARE, None) == "准备导出…"
    assert "常规编码" in _export_message(PHASE_REENCODE, None)
    assert "软件编码" in _export_message(PHASE_FALLBACK, None)
    assert _export_message(PHASE_FINALIZE, None) == "封装文件…"
    assert _export_message(PHASE_ENCODE, None) == "编码中…"


def test_drawing_says_how_fast_and_how_long() -> None:
    assert _export_message(PHASE_ENCODE, RenderProgress(0.5, speed=12.3, eta_seconds=8.0)) == "编码中 · 12.3x · 约剩 8 秒"
    assert _export_message(PHASE_ENCODE, RenderProgress(0.5, speed=8.0, eta_seconds=None)) == "编码中 · 8.0x"
