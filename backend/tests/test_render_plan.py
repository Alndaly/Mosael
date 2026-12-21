"""一次导出要做什么(media/render_plan):片长、格式、哪些时间线导不了、缓存用的指纹。"""

from __future__ import annotations

from types import SimpleNamespace
from typing import get_args

import pytest

from app.api.schemas.sequences import ExportRequest
from app.core.i18n import tr
from app.domain.render import resolve_export_output
from app.media.render_plan import AUDIO_CONTAINERS, MICRO_FADE, VIDEO_CONTAINERS, RenderPlanError
from tests.film_timeline import audio, clip, subtitles, timeline, video

ASSETS = {"a": "a.mp4", "m": "m.wav"}


def test_the_film_lasts_until_the_last_thing_ends() -> None:
    """哪一种最后结束都算:画面、声音、字幕。"""
    picture = video(clip("p", 0, 3, asset_id="a"))
    assert timeline(picture, assets=ASSETS).timeline_duration == 3
    assert timeline(picture, audio(clip("s", 1, 5, asset_id="m")), assets=ASSETS).timeline_duration == 6
    assert timeline(picture, subtitles(clip("t", 2, 8, text_override="尾巴")), assets=ASSETS).timeline_duration == 10
    assert timeline(video(clip("p", 1, 4, asset_id="a", speed=2)), assets=ASSETS).timeline_duration == 5


def test_an_empty_timeline_is_refused_in_plain_words() -> None:
    with pytest.raises(RenderPlanError) as caught:
        timeline(video())
    assert str(caught.value) == tr("renderErr_nothingToExport")


@pytest.mark.parametrize(("fields", "said"), [({"speed": 9.0}, "speed"), ({"src_out": 0.0}, "duration")])
def test_a_clip_that_cannot_be_played_is_refused(fields: dict, said: str) -> None:
    with pytest.raises(RenderPlanError, match=said):
        timeline(video({**clip("p", 0, 3, asset_id="a"), **fields}), assets=ASSETS)


def test_export_formats_match_the_api() -> None:
    """导出请求能选的格式 == 渲染计划认的格式:两边各写一份,靠这条钉住。"""
    assert set(get_args(ExportRequest.model_fields["format"].annotation)) == set(VIDEO_CONTAINERS + AUDIO_CONTAINERS)


@pytest.mark.parametrize("output", [{"container": "avi"}, {"crf": 99}, {"encode_preset": "warp-speed"}])
def test_output_settings_nobody_knows_are_refused(output: dict) -> None:
    with pytest.raises(RenderPlanError):
        timeline(video(clip("p", 0, 1, asset_id="a")), assets=ASSETS, **output)


@pytest.mark.parametrize(("container", "audio_only"), [("mp4", False), ("webm", False), ("mp3", True), ("wav", True)])
def test_sound_only_formats_are_told_apart(container: str, audio_only: bool) -> None:
    assert timeline(video(clip("p", 0, 1, asset_id="a")), assets=ASSETS, container=container).output.audio_only is audio_only


def test_the_fingerprint_follows_the_content() -> None:
    def fingerprint(**fields) -> str:
        return timeline(video(clip("p", 0, 4, asset_id="a", **fields)), assets=ASSETS).render_plan_hash

    assert fingerprint() == fingerprint()
    assert len({fingerprint(), fingerprint(gain=0.5), fingerprint(transform={"scale": 0.5}), fingerprint(effects={"look": {"id": "bw"}})}) == 4


def test_the_chosen_size_rate_and_quality() -> None:
    def output(width: int, height: int, **chosen):
        made = resolve_export_output(SimpleNamespace(width=width, height=height, fps=30.0), chosen)
        return made.width, made.height, made.fps, made.crf, made.encode_preset

    assert output(1920, 1080, resolution="720p", fps=24, quality="compact") == (1280, 720, 24.0, 26, "veryfast")
    assert output(1080, 1920, resolution="720p")[:2] == (720, 1280), "竖屏按短边对齐"
    assert output(1920, 1080, resolution="original")[:2] == (1920, 1080)
    assert output(640, 360, resolution="1080p")[:2] == (640, 360), "不放大"
    assert output(1920, 1080) == (1920, 1080, 30.0, 20, "veryfast")


def test_neighbouring_sounds_get_a_tiny_fade_unless_the_user_set_one() -> None:
    plan = timeline(video(
        clip("a", 0, 1, asset_id="a"), clip("b", 1, 1, asset_id="a", effects={"fade_out": 0.3}), clip("c", 2, 1, asset_id="a"),
        clip("d", 3.5, 1, asset_id="a", effects={"fade_in": 3.0, "fade_out": 3.0}),
    ), assets=ASSETS)
    fades = [(item.fade_in, item.fade_out) for item in plan.sounds]
    assert fades[:3] == [(0, MICRO_FADE), (MICRO_FADE, 0.3), (MICRO_FADE, 0)], "最后一段后面隔着空档,不补"
    assert fades[3] == (0.5, 0.5), "淡入淡出加起来比片段长:按比例一起缩"
