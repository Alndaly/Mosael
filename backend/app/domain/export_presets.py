"""导出的几档取值:剪辑页的导出对话框、工作流的「导出时间线」节点、画板时间线格的导出读的是这同一张表。

单独成一个不依赖任何人的模块:工作流的节点声明要列出这些取值,而导出本身(domain/render)很重。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

#: resolution 是目标短边档位,只降不升。
RESOLUTION_PRESETS = {"1080p": 1080, "720p": 720, "480p": 480}
#: quality 映射 (CRF, x264 preset)。
QUALITY_PRESETS = {"high": (18, "medium"), "standard": (20, "veryfast"), "compact": (26, "veryfast")}

#: 可选的分辨率:原样,或降到某一档。
EXPORT_RESOLUTIONS = ("original", *RESOLUTION_PRESETS)
EXPORT_QUALITIES = tuple(QUALITY_PRESETS)

ExportFormat = Literal["mp4", "mov", "webm", "mp3", "wav", "m4a"]
ExportQuality = Literal["high", "standard", "compact"]
ExportResolution = Literal["original", "1080p", "720p", "480p"]


class ExportOptions(BaseModel):
    """导出参数;整个 body 可省略(老调用方/工作流节点按默认档导出)。"""

    model_config = ConfigDict(allow_inf_nan=False)

    resolution: ExportResolution = "original"
    fps: float | None = Field(default=None, ge=1, le=120)
    quality: ExportQuality = "standard"
    #: 成片里用了 AI 生成 / 合成的素材时,片头和画面一角加「AI 生成」(ADR 0028 §5)。**默认关,要时打开**;
    #: 开不开都写 AIGC 隐式标识。
    ai_label: bool = False
    #: 响度标准化到 −14 LUFS / −1 dBTP。**默认关**:单遍 loudnorm 会改动混音的起伏、预览里听不到它;
    #: 平台播放时多半自己归一。限幅不受它影响,总是有(见 sound_mix.master_bus)。
    loudness_normalize: bool = False
    #: 成片的格式,就是文件的扩展名。mp4 / mov / webm 是视频;mp3 / wav / m4a 只导出声音(分辨率、帧率、画质、
    #: AI 标识这几项对它不起作用)。取值和 render_plan 的 VIDEO_CONTAINERS + AUDIO_CONTAINERS 是同一份(测试钉着)。
    format: ExportFormat = "mp4"
