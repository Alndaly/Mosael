"""时间线上哪些片段看得见、各从哪一秒到哪一秒。

某一刻画面长什么样不归这里管 —— 那只有前端一份实现,预览和成片都用它(ADR 0132)。后端要知道的少得多:导出要备哪些素材、
片子有多长、哪里换了画面、标题什么时候在场。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, NamedTuple

from app.media.render_plan import PictureSource, clip_end

#: 进画面的只有这两种素材;音频素材放在视频轨上也不进。
VISUAL_ASSET_KINDS = frozenset({"video", "image"})


@dataclass(frozen=True)
class TextLayers:
    #: 没隐藏的字幕轨上的片段。
    subtitles: list[dict[str, Any]]
    #: 视频轨上的花字,从下到上。不看静音:静音只管声音。
    titles: list[dict[str, Any]]


class Span(NamedTuple):
    """看得见的一段。"""

    kind: str  # cut(主轨换画面)| layer(上面叠的一层)| title(花字)
    clip_id: str
    start: float
    end: float


def is_visual_clip(clip: dict[str, Any], kinds: dict[str, str]) -> bool:
    """带素材、且素材是视频或图片。`kinds` 是素材 id → 种类。"""
    return kinds.get(str(clip["asset_id"])) in VISUAL_ASSET_KINDS


def text_layers(tracks: list[dict[str, Any]]) -> TextLayers:
    """要画出来的字幕与花字。轨道上两个开关各管一件事:`hidden` 只管字幕显示,`muted` 只管声音。"""
    subtitles = [clip for track in tracks if track["kind"] == "subtitle" and not track["hidden"] for clip in track["clips"]]
    titles = [clip for track in reversed(_video_tracks(tracks)) for clip in track["clips"] if not clip["asset_id"] and clip["text_override"]]
    return TextLayers(subtitles=subtitles, titles=titles)


def shown_spans(picture: PictureSource) -> list[Span]:
    """整条时间线上看得见的每一段(字幕除外)。最下面有画面的那条视频轨是主轨,其余是叠在上面的层。"""
    tracks = picture.sequence["tracks"]
    kinds = {asset_id: asset.kind for asset_id, asset in picture.assets.items()}
    pictures = [[clip for clip in track["clips"] if is_visual_clip(clip, kinds)] for track in reversed(_video_tracks(tracks))]
    found = [("cut" if depth == 0 else "layer", clip) for depth, clips in enumerate(filter(None, pictures)) for clip in clips]
    found += [("title", clip) for clip in text_layers(tracks).titles]
    return [Span(kind, str(clip["id"]), float(clip["timeline_start"]), clip_end(clip)) for kind, clip in found]


def _video_tracks(tracks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """视频轨,时间线上从上到下。"""
    return sorted((track for track in tracks if track["kind"] == "video"), key=lambda track: track["position"])
