"""图像、视频与音频生成 Adapter 的能力契约。

Adapter 把已经通过领域校验的请求转换为本地媒体文件；素材登记、任务状态和计量仍由
domain runner 持有。调用方只依赖本 Module 的 Interface，不依赖具体供应商 Implementation。
"""

from __future__ import annotations

import base64
import math
import mimetypes
import re
from abc import ABC, abstractmethod
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit
from collections.abc import Callable, Generator
from collections import Counter
from typing import Any


from app.core.i18n import LocalizedError
from app.core.token_estimate import estimate_text_tokens

MAX_NUM_IMAGES = 4
#: 歌词这一栏的形状兜底(字符数)。每个模型自己的上限在描述符的 `max_lyrics_chars` 里,由提交前
#: 的统一校验拦;这里只防一段明显不是歌词的东西(整本书)被直接发出去。
MAX_LYRICS_CHARS = 20_000


class GenerationAdapterError(LocalizedError, RuntimeError):
    """Adapter 做不成。带文案 key(`providerErr_*`,见 core/i18n),`str(exc)` 按读的人的语言翻。

    上游(供应商)回的原话作为参数(通常叫 `detail`)放进翻好的句子里 —— 我们不翻、也不猜它;
    必须已经脱敏(见 `sanitize_adapter_error`)。仍然是 RuntimeError:调用方原本就这么接。
    """


#: 一份输入素材**拿来干什么**。
#:
#: 各家的接口本来就带这个概念 —— Seedance / MiniMax 的 content 数组按 `role` 区分,
#: 可灵分 `image` 与 `image_tail`。我们这一层此前把它抹平成一个扁平的 Path 元组,谁是首帧
#: 靠「第 0 个」这条约定。于是尾帧、参考图、参考视频都没地方放:再加一个位置约定,每个适配器
#: 都得记住第几个是什么,而记错了不会报错,只会生成出别的东西。
FIRST_FRAME = "first_frame"
LAST_FRAME = "last_frame"
REFERENCE_IMAGE = "reference_image"
REFERENCE_VIDEO = "reference_video"
REFERENCE_AUDIO = "reference_audio"

#: **拿一段现成的视频当输入**,这是第三条路,和前两条都不一样。
#:
#: `source_video` 是**被改的那一段**:输出是它改过之后的样子,长度和内容都对得上(万相的
#: 视频编辑就是这个 —— 「把画面改成水彩风格」)。
#: `first_clip` 是**被接着往下拍的那一段**:输出以它开头,再往后长出新的内容(视频续写)。
#:
#: 两者都不是 `reference_video`:参考视频只提供风格和主体,它自己一帧都不出现在成片里。
#: 把三者混成一个角色的话,用户选「续写」拿到的会是一段重新生成的视频,而看不出哪里不对。
SOURCE_VIDEO = "source_video"
FIRST_CLIP = "first_clip"

#: **拿一段音频驱动画面** —— 口型同步、动作卡点。它不是参考音频(那只是"照这个风格来"),
#: 成片的节奏和口型是跟着它走的,所以两者不能混:选错了拿到的是一段对不上嘴的视频。
DRIVING_AUDIO = "driving_audio"

#: **蒙版**:和要改的那张图一起给,白色是要改的地方(局部重绘)。它不是参考图 —— 参考图说「照这个来」,
#: 蒙版说「只动这一块」;混成参考图的话,整张图都会被重画。
MASK = "mask"

#: **姿势参考**:只约束体态与构图，不传画风与长相(ADR 0091 §5)。
POSE_REFERENCE = "pose_reference"

#: 全部角色。描述符(domain/generation_catalog)声明某个模型认哪几种,界面和智能体都读它。
SOURCE_ROLES = (
    FIRST_FRAME,
    LAST_FRAME,
    REFERENCE_IMAGE,
    POSE_REFERENCE,
    REFERENCE_VIDEO,
    REFERENCE_AUDIO,
    SOURCE_VIDEO,
    FIRST_CLIP,
    DRIVING_AUDIO,
    MASK,
)

#: **首尾帧**和**参考素材**是两回事,不是同一个东西的两种叫法。
#:
#: 首尾帧说的是「画面从这一格开始、到那一格结束」——它落在成片的第一帧和最后一帧上。
#: 参考素材说的是「照着这个人/这种风格/这段动作来」——它一帧都不出现在成片里,只influence。
#:
#: 两家接口都把这条界线画成**硬约束**,而不是建议。火山原话:
#:   `first/last frame content cannot be mixed with reference media content`
#: 所以描述符里它们分属两个互斥组:给了首帧就不能再给参考图,反过来也一样。此前我们把
#: 五个角色平铺成一串,界面上可以同时勾首帧和参考图 —— 提交必然 400,而用户看不出为什么。
KEYFRAME_ROLES = (FIRST_FRAME, LAST_FRAME)
REFERENCE_ROLES = (REFERENCE_IMAGE, REFERENCE_VIDEO, REFERENCE_AUDIO)
VIDEO_INPUT_ROLES = (SOURCE_VIDEO, FIRST_CLIP)
DRIVING_ROLES = (DRIVING_AUDIO,)
#: 交进去的**图**(计量里的 `source_images` 只数这几种):原视频、驱动音频、参考视频不是图。
IMAGE_INPUT_ROLES = (FIRST_FRAME, LAST_FRAME, REFERENCE_IMAGE, MASK)


def source_image_count(request: "GenerationRequest") -> int:
    """这次请求交进去几张图。此前数的是全部素材 —— 改口型的原视频加驱动音频被记成两张参考图。"""
    return sum(1 for item in request.sources if item.role in IMAGE_INPUT_ROLES)


#: 能原样交给供应商去下载的媒体后缀。**判的是"这是不是一条直链",不是"这是不是网址"** ——
#: 从 yt-dlp 导入的素材,`source_url` 记的是一个**页面**地址(B 站 / YouTube 的播放页),
#: 把它当直链发过去,对面下载到的是一坨 HTML。
_DIRECT_MEDIA_SUFFIXES = (
    ".mp4", ".mov", ".m4v", ".webm",
    ".mp3", ".wav", ".m4a", ".aac", ".flac",
    ".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp",
)


def direct_media_url(url: str | None) -> str | None:
    """这条地址能不能原样交给供应商去下载;不能就返回 None。"""
    text = (url or "").strip()
    if not text.lower().startswith(("http://", "https://")):
        return None
    return text if urlsplit(text).path.lower().endswith(_DIRECT_MEDIA_SUFFIXES) else None


@dataclass(frozen=True)
class SourceAsset:
    """一份输入素材,带着它的用途和**它能怎么被交付**。

    `public_url`:这份素材在公网上的直链 —— 只有"从这样一条链接导入的"素材才有。

    **一份素材有两种交付方式:内联字节(base64 data URL)或者一条链接。** 哪一种可用是
    供应商按角色定的,不是我们选的:方舟的参考图两种都收,参考视频**只收链接**
    (公网 http(s) 直链,或它自家素材库的 `asset://<ID>`;官方文档明写不收 Base64)。
    而本地文件这条路发出去的正是 base64。

    所以这一格存在:有直链时优先用直链 —— 既让参考视频真的可用,也免去把一段最大 200MB
    的视频编码进 JSON 请求体。
    """

    role: str
    path: Path
    public_url: str | None = None
    #: 参考图属于哪个**主体**。只对「先建主体再引用」的模型有意义(可灵,描述符的 `reference_subjects`):
    #: 同一个值的几张图建成一个主体。空 = 不分组(手挂的参考图)。这里只是一个分组标签,不认识它背后是什么。
    subject: str = ""


#: 首帧 / 尾帧在请求体里放哪(描述符的 `frame_fields`,提交时记进生成记录、由运行器交到这里)。
#: 默认是 `image_urls` 数组按位置认帧;有的型号用两个单独的字段(Evolink 上的可灵 4 / O3、万相 3.0、MiniMax H3 的
#: `image_start` / `image_end`)。这是**型号的接口事实**,由描述符说，不由适配器按模型名猜 —— 目录不认识的模型
#: 一律走默认形状(ADR 0015:请求形状与模型名无关)。
FRAME_FIELDS_IMAGE_URLS = "image_urls"
FRAME_FIELDS_START_END = "start_end"


@dataclass(frozen=True)
class GenerationRequest:
    kind: str  # "image" | "video" | "audio"(见 domain/generation_catalog.GENERATION_KINDS)
    model: str
    prompt: str
    negative_prompt: str = ""
    parameters: dict[str, Any] = field(default_factory=dict)
    sources: tuple[SourceAsset, ...] = ()
    #: 调用方交来的一整张图,跑它而不是模型存着的那张(ComfyUI 工作台的「运行」,ADR 0038 §6):`prompt`(API 格式)、
    #: `workflow`(界面格式)、`client_id`。只有插件的生成适配器转交它;别的供应商没有「图」,不看这一格。
    graph: dict[str, Any] | None = None
    #: 这次逻辑提交的稳定身份。**必须在重试之间保持不变** —— 用它给幂等键(今天只有 Cloud 用):
    #: 进程在"请求已发出、回执还没落库"之间死掉时,下一次 `generate` 拿同一个键去提交,远端不会
    #: 再扣一次费。为空时适配器只能退回随机值(如直接调 Adapter 的测试),不保证跨重启幂等。
    idempotency_key: str = ""
    #: 见 FRAME_FIELDS_*。
    frame_fields: str = FRAME_FIELDS_IMAGE_URLS

    def source_for(self, role: str) -> Path | None:
        """取这个角色的素材;没有就是 None。同一角色给了多份时取第一份。"""
        for item in self.sources:
            if item.role == role:
                return item.path
        return None

    def sources_for(self, role: str) -> tuple[Path, ...]:
        """取这个角色的**全部**素材 —— 参考图可以给多张。"""
        return tuple(item.path for item in self.sources if item.role == role)


@dataclass(frozen=True)
class GenerationResult:
    """一次生成的产出。

    **是一串,不是一个。** 图像接口的 `n`(num_images)一次会返回多张,而这里长期只有一个
    `output_path`,于是 provider 取 data[0]、其余的当场丢掉 —— 用户选了 4 张、按 4 张计了费,
    拿回来一张。视频那几家一次只出一段,给一个单元素的列表,不为此再开一条单数的路。
    """

    output_paths: list[Path]
    usage: dict[str, Any] = field(default_factory=dict)
    raw_usage: dict[str, Any] = field(default_factory=dict)
    #: 每份产出**实际用的**参数(和 output_paths 一一对应,空的就是照请求):一次请求里各份不一样时才有 ——
    #: ComfyUI 没有画布的图出 N 张是循环提交 N 次,每张一个种子。运行器记进任务结果和每份素材的生成参数。
    output_parameters: list[dict[str, Any]] = field(default_factory=list)
    #: 给人看的一句说明(「3 张里出了 2 张;第 2 张失败:…」)。运行器把它当这一次的最后一句话。
    note: str = ""


@dataclass(frozen=True)
class GenerationAdapterContext:
    connection_id: str | None
    vendor_id: str
    api_key: str
    base_url: str = ""
    configured_model_id: str = ""
    options: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GenerationProgressCallbacks:
    """Optional live channel from an Adapter's poll loop back to the job.

    on_progress reports a coarse fraction (0..1) plus a user-facing message; is_cancelled
    is checked between provider round-trips so a user cancel can stop the remote work
    (a plugin provider such as ComfyUI interrupts its task) instead of merely abandoning it. Adapters that opt in set
    supports_progress_callbacks and accept the keyword; everyone else keeps the old signature —
    the runner only passes callbacks where they are understood.
    """

    on_progress: Any  # Callable[[float, str], None]
    is_cancelled: Any  # Callable[[], bool]


@dataclass(frozen=True)
class ReportedUsage:
    """回包里**服务商自己报的**用量与扣费。

    请求侧的计量(请求了几张、几秒、什么分辨率,`metering_from_request`)是我们自己说的;这一份是服务商
    说的 —— 图像 / 视频实际计费的 token 数、平台回报的扣费。记账以它为准:叠在请求侧计量上
    (`with_reported`),有扣费就直接记扣费,不再拿价目去估。

    `cost_micros` + `currency` 是服务商回报的这一次实际扣了多少钱(币种照它报的,不换算);没报为 None。

    `observed` 是回包里**拿来核对、不拿来计价**的事实:出了几秒、什么分辨率档、token 明细。键和计量同名
    (`video_seconds` / `resolution` / `input_tokens` …),运行器拿它和记下的那份比,对不上记日志、在账上留底
    (见 generation.runner)。
    """

    units: dict[str, Any] = field(default_factory=dict)
    cost_micros: int | None = None
    currency: str = ""
    observed: dict[str, Any] = field(default_factory=dict)


class GenerationAdapter(ABC):
    vendor_id: str
    media_kind: str
    #: Adapters that accept generate(..., callbacks=...) set this True.
    supports_progress_callbacks: bool = False

    #: **这个 Adapter 能发出去的标量参数。** 它描述的是我们自己构造的那个请求,不是对供应商
    #: API 的推测 —— 代码就在下面,发哪几项一目了然。目录查不到某个模型时,界面据此仍能给出
    #: 参数(见 domain/generation_catalog.capabilities_for),而不是一个只剩提示词的空壳。
    #:
    #: **素材角色不在其中**(first_frame / reference_image / …)。那些是"这个模型做哪种任务",
    #: 按模型变得厉害(text-to-video 和 image-to-video 本来就是两件事),猜错就是给文生视频
    #: 摆一个首帧槽位。见 ADR 0015 决策 3。
    parameter_surface: tuple[str, ...] = ()
    #: 上面那个面**依不依赖模型名**。默认 True = 保守,不参与兜底。
    #:
    #: 声明 False 的,要同时满足两条,`tests/test_adapter_parameter_surface.py` 逐条盯着:
    #:   1. 构造请求时不按模型名分支 —— 任何模型名得到同一个形状;
    #:   2. 面里每一项**没设就不发**(或它的默认值正是今天已经在发的那个)。
    #: 第 2 条是"暴露它是安全的"的理由:用户不动它,线上一个字节都不变。
    surface_depends_on_model: bool = True

    def requires_credentials(self) -> bool:
        return True

    def reported_usage(self, raw_usage: dict[str, Any]) -> ReportedUsage:
        """从这家的回包(`GenerationResult.raw_usage`)里读出服务商报的用量与扣费。

        **只读回包,不看请求** —— 运行器记账时用它,补算老账的迁移也对着库里存的回包用它,两边读出来
        的必然是同一个数。没有可读的就什么都不报(默认)。
        """
        return ReportedUsage()

    def validate_request(self, request: GenerationRequest) -> None:
        """Adapter-neutral shape guardrails; model limits live in the capability catalog.

        A shared Adapter base cannot own a vendor/model allowlist: 2K/4K and 15/30-second
        models are valid product capabilities. The domain entry point validates those exact
        bounds before the runner reaches this seam; this method only rejects malformed values
        so direct/legacy callers cannot submit nonsense.
        """
        # 提示词要不要写按模型走(描述符的 `prompt`:放大工作流不收、视频配声可以不写、歌曲只给
        # 歌词也行),由提交前的 domain 校验(operations.validate_text_inputs)统一判 —— 这里不再按
        # 种类写死一条「图像和视频必须有提示词」,那会把声明了不收提示词的模型挡在门外。
        if request.kind == "image":
            num_images = int(request.parameters.get("num_images", 1))
            if not 1 <= num_images <= MAX_NUM_IMAGES:
                raise GenerationAdapterError("providerErr_numImagesRange", max=MAX_NUM_IMAGES)
        if request.kind == "video":
            duration = float(request.parameters.get("duration_seconds", 5))
            if not math.isfinite(duration) or (duration != -1 and duration <= 0):
                raise GenerationAdapterError("providerErr_durationInvalid")
            if "resolution" in request.parameters and not str(request.parameters["resolution"]).strip():
                raise GenerationAdapterError("providerErr_resolutionEmpty")
        if request.kind == "audio":
            # 音频的时长**可以不给** —— 多数音乐模型按歌词长短自己定曲长,没给就不替它编一个 5 秒。
            if "duration_seconds" in request.parameters:
                duration = float(request.parameters["duration_seconds"])
                if not math.isfinite(duration) or duration <= 0:
                    raise GenerationAdapterError("providerErr_durationInvalid")
            lyrics = request.parameters.get("lyrics")
            if lyrics is not None and (not isinstance(lyrics, str) or len(lyrics) > MAX_LYRICS_CHARS):
                raise GenerationAdapterError("providerErr_lyricsInvalid", max=MAX_LYRICS_CHARS)

    #: 能不能接着取回一个**已经提交过**的远端任务(见 `resume`)。走异步任务的那几家都是。
    supports_resume: bool = False

    @abstractmethod
    def generate(self, request: GenerationRequest, context: GenerationAdapterContext, output_dir: Path) -> GenerationResult:
        """Run submit→poll→download synchronously; return the media file plus provider usage."""

    def resume(
        self,
        poll_path: str,
        request: GenerationRequest,
        context: GenerationAdapterContext,
        output_dir: Path,
    ) -> GenerationResult:
        """**不再提交**,接着等 `poll_path` 那个远端任务,取回成片。

        `generate` = 提交 + 这一半。拆开是因为"提交"那一下就花了钱,而"等"和"取"是可以
        重来的:后端重启、线程被杀,远端任务照样在生成、照样扣费。此前重启一律判"中断,请重新
        发起",用户照做就是**再付一次**,而第一次那条成片永远没人去取。

        `poll_path` 是那一家自己的轮询路径(由 `poll_until_ready` 在开始等的那一刻报给运行器
        落库,见 `watching_remote_tasks`)。
        """
        raise GenerationAdapterError("providerErr_resumeUnsupported", vendor=self.vendor_id)

    def cancel_remote(self, poll_path: str, request: GenerationRequest, context: GenerationAdapterContext) -> bool:
        """在服务商那边撤掉一个**已经提交**的远端任务。撤成了(服务商确认不会再做、不会再扣这一次的钱)回 True;
        这家没有撤销接口、或者任务已经在做撤不掉,回 False —— 那样它照样会做完、照样扣钱,运行器接着把它等到终态、
        照实记账(见 runner._settle_after_cancel)。

        本地取消只是我们不等了:付费实测里配音失败把同一拍正在生成的视频取消掉,账上记 ¥0,方舟照样把那段视频做完、
        扣了 ¥1.87。默认撤不掉。
        """
        return False


#: 请求侧按提示词估 token 时写进的格(见 metering_from_request)。服务商报了 token 数,它们就让位。
_ESTIMATED_TOKEN_KEYS = ("input_tokens", "output_tokens", "total_tokens")
_TOKEN_KEYS = frozenset({*_ESTIMATED_TOKEN_KEYS, "image_input_tokens", "cache_read_tokens", "cache_write_tokens"})


def with_reported(units: dict[str, Any], reported: dict[str, Any]) -> dict[str, Any]:
    """请求侧计量叠上服务商回报的计量(`ReportedUsage.units`),服务商说的为准。

    请求侧按提示词估的 token(`token_estimate`)在服务商报了 token 数之后整组让位:Seedance 只报成片的
    token,不报提示词的;留着那个估的输入数,账上就成了一半是服务商的、一半是我们猜的,而且看不出哪一半。
    提示词有多长(`input_characters`)照旧留着。
    """
    merged = dict(units)
    if merged.get("token_estimate") and any(key in _TOKEN_KEYS for key in reported):
        merged.pop("token_estimate")
        for key in _ESTIMATED_TOKEN_KEYS:
            merged.pop(key, None)
    merged.update(reported)
    return merged


#: 请求侧计量里**不是数量**的那几格:给价目分档用(分辨率、尺寸、比例)。
_REQUEST_ATTRIBUTES = ("resolution", "size", "aspect_ratio")


def reported_on_failure(request_units: dict[str, Any], reported: dict[str, Any]) -> dict[str, Any]:
    """失败的调用只按服务商报的计:请求侧的数量(请求了几秒、几张、按提示词估的 token)一概不算,
    只留下给价目分档用的属性,再叠上服务商报的那几格。

    成功的调用,请求了 5 秒就是 5 秒;失败的调用,请求了多少不等于扣了多少 —— 扣了多少只有服务商说了算。
    """
    return {**{key: request_units[key] for key in _REQUEST_ATTRIBUTES if key in request_units}, **reported}


def metering_from_request(request: GenerationRequest) -> dict[str, Any]:
    """Provider-neutral metering facts that can be priced even before a provider returns usage."""
    units: dict[str, Any] = {"requests": 1}
    prompt_text = "\n".join(part for part in (request.prompt, request.negative_prompt) if part.strip())
    if prompt_text:
        units["input_characters"] = len(prompt_text)
        units["input_tokens"] = estimate_text_tokens(prompt_text)
        units["total_tokens"] = units["input_tokens"]
        units["token_estimate"] = True
    if request.kind == "image":
        size = str(request.parameters.get("size") or "")
        units.update(
            {
                "images": int(request.parameters.get("num_images", 1)),
                "source_images": source_image_count(request),
            }
        )
        if size:
            units["size"] = size.replace("*", "x")
    elif request.kind == "video":
        units.update(
            {
                "videos": 1,
                "aspect_ratio": str(request.parameters.get("aspect_ratio", "")),
                "source_images": source_image_count(request),
            }
        )
        #: 分辨率只记请求说了的(模型声明了默认值的,漏斗已经把默认值写进请求)。此前没说就记一个猜的 720p ——
        #: 改口型的成片跟着原视频(真跑交回 640×640),账上却是 720p,按分辨率分档的价目会算错档。
        if str(request.parameters.get("resolution") or "").strip():
            units["resolution"] = str(request.parameters["resolution"])
        # 秒数只在请求说了时长时才记。数字人(说话照片、改口型)的成片长度跟着驱动音频走,请求里没有时长 ——
        # 此前一律按 5 秒记,一段 60 秒的口播被记成 5 秒。没说的由运行器按产出的真实时长补
        # (runner._record_generation_usage,和音频同一条);先记一个猜的值,那一格就改不回真实值了。
        if request.parameters.get("duration_seconds") is not None:
            units["video_seconds"] = float(request.parameters["duration_seconds"])
    elif request.kind == "audio":
        # **按条**(每首 / 每段)是请求时就知道的;**按秒**要等产出回来才知道 —— 多数音乐模型的
        # 曲长由歌词决定,请求里的时长(有的话)只是个期望。所以这里不记 `audio_seconds`:
        # 供应商回报了计费时长的由 Adapter 记;没报的由运行器在登记素材后按探测到的真实时长补
        # (runner._record_generation_usage)。先记一个请求值的话,那一格就再也改不回真实值了。
        units["audios"] = 1
        lyrics = str(request.parameters.get("lyrics") or "")
        if lyrics.strip():
            units["lyrics_characters"] = len(lyrics)
    return units


def sanitize_adapter_error(message: str, credential: str | None) -> str:
    """Strip secrets and noise before an error can reach logs or clients (plan §18.5)."""
    text = message
    if credential:
        text = text.replace(credential, "***")
    text = re.sub(r"(Bearer\s+)[A-Za-z0-9._-]+", r"\1***", text)
    text = re.sub(r"(api[_-]?key[\"'=:\s]+)[A-Za-z0-9._-]+", r"\1***", text, flags=re.IGNORECASE)
    return text[:500]


def image_file_to_base64(path: Path) -> tuple[str, str]:
    """Return (mime_type, base64) for a local image source file."""
    mime_type = mimetypes.guess_type(path.name)[0] or "image/png"
    return mime_type, base64.b64encode(path.read_bytes()).decode("ascii")


def image_file_to_data_url(path: Path) -> str:
    """Return a data URL for providers that accept image URLs or base64-like image fields."""
    mime_type, data = image_file_to_base64(path)
    return f"data:{mime_type};base64,{data}"


#: **这个上限只防"供应商永远不回话",不是"我们等烦了"。**
#:
#: 此前是 300 秒,而它是按"一条视频大概多久"定的 —— 可远端任务一旦提交就在花钱,我们这边
#: 放弃等待并不会让它停下。真机上付过账:Seedance 并发三条,各自 5 分 40 秒到 7 分钟生成完、
#: 扣了费,而我们在第 300 秒就把三条都判成「Generation timed out」,远端任务号只在一个局部变量
#: 里,判完就再也找不回来。供应商有自己的终态和过期时间(方舟的 execution_expires_after 是
#: 48 小时),真正的结束只有两种:远端给出终态,或者用户取消。
POLL_TIMEOUT_SECONDS = 6 * 3600.0


@dataclass(frozen=True)
class RemoteTaskWatch:
    """运行器交给轮询循环的三样东西。

    `remember(poll_path)`:远端任务一出现就记下来 —— 从这一刻起它在花钱,丢了回执就是丢了钱。
    `is_cancelled()`:用户取消了就停下来,别再替一个没人要的结果等下去。
    `settled(payload)`:服务商的终态回包(成功或失败)一到手就交出来 —— 那里面写着这一次用了多少、
    扣了多少。接下来下载失败、结果地址没给全,异常往外抛,回包要是还只在适配器的局部变量里,运行器就
    只能把一次已经扣了费的调用记成 0(见 runner._record_generation_usage)。

    经由 contextvar 传进 `poll_until_ready`,**不经过适配器**:七家各自把 task_id 放在局部变量
    里,让每家都记得去报,等于让每家都有机会忘记。轮询循环是它们唯一共同经过的地方。
    """

    remember: Callable[[str], None]
    is_cancelled: Callable[[], bool]
    settled: Callable[[dict[str, Any]], None]
    #: `side_call(model, units, raw)`:适配器为这次生成**顺带**调了另一个按次计费的模型(见 report_side_call)。
    side_call: Callable[[str, dict[str, Any], dict[str, Any]], None] = lambda _model, _units, _raw: None
    #: `interrupted(n)`:等远端时连续第 n 次没问到(断网、5xx、网关页),轮询循环退避后接着问;`n == 0` 是又问到了。
    #: 运行器据此在任务上写一句「连接中断,正在重新连接」—— 不然用户只看见进度停住,以为卡死了。
    interrupted: Callable[[int], None] = lambda _failures: None
    #: 要不要成片。`False` = 只等终态记账:任务已经被停下,撤不掉的远端任务替记账跟到终态(见 runner._settle_after_cancel)。
    #: 轮询循环交完终态回包就抛 `RemoteTaskSettled` 停下,不往下载那一步走 —— 成片拉回来也是马上删掉,白占带宽和磁盘。
    collect: bool = True


_REMOTE_TASK_WATCH: ContextVar[RemoteTaskWatch | None] = ContextVar("remote_task_watch", default=None)


@contextmanager
def watching_remote_tasks(watch: RemoteTaskWatch) -> Generator[None]:
    """在这段里发出去的远端任务,都报给 `watch`。运行器在调适配器前后包一层。"""
    token = _REMOTE_TASK_WATCH.set(watch)
    try:
        yield
    finally:
        _REMOTE_TASK_WATCH.reset(token)


def remember_remote_task(receipt: str) -> None:
    """把一张远端回执报给运行器(没装 watch 时什么都不做)。

    `poll_until_ready` 在开始等之前调它;**不走那个轮询循环的**适配器 —— 插件提供的生成供应商
    (ADR 0020),回执由插件进程在对面交回来 —— 在收到的那一刻调它。两条路报的是同一格
    (`Job.payload.remote_task`),重启后运行器照同一个判据决定接着取。
    """
    watch = _REMOTE_TASK_WATCH.get()
    if watch is not None:
        watch.remember(receipt)


class RemoteTaskSettled(Exception):
    """远端任务做成了,而这一次不要成片(`RemoteTaskWatch.collect` 是 False)。终态回包已经交给了运行器。"""


def result_wanted() -> bool:
    """这一次要不要成片(没装 watch 时要)。见 `RemoteTaskWatch.collect`。"""
    watch = _REMOTE_TASK_WATCH.get()
    return watch is None or watch.collect


def remote_task_cancelled() -> bool:
    """用户取消了吗(没装 watch 时是 False)。见 `remember_remote_task`。"""
    watch = _REMOTE_TASK_WATCH.get()
    return bool(watch is not None and watch.is_cancelled())


def remote_task_interrupted(failures: int) -> None:
    """等远端时连续第 `failures` 次没问到;0 = 又问到了(没装 watch 时什么都不做)。见 RemoteTaskWatch.interrupted。"""
    watch = _REMOTE_TASK_WATCH.get()
    if watch is not None:
        watch.interrupted(failures)


def report_side_call(model: str, units: dict[str, Any], raw: dict[str, Any] | None = None) -> None:
    """适配器为这次生成**顺带**调了另一个按次计费的模型 —— 百炼说话照片之前的人像预检(wan2.2-s2v-detect):报给运行器,
    单独记一笔(没装 watch 时什么都不做)。

    那一笔和这次生成成不成无关:预检不通过也扣(文档原话「无论检测是否通过,只要请求成功就计费」),所以不能等生成结束、
    随生成那一条账一起记 —— 预检没过时生成那一条是「失败、没扣费」,预检那 ¥0.004 就没了(付费实测时它一笔都没进账)。
    """
    watch = _REMOTE_TASK_WATCH.get()
    if watch is not None:
        watch.side_call(model, dict(units), dict(raw or {}))


def provider_payload_settled(payload: dict[str, Any]) -> None:
    """服务商这一次的终态回包到手了,交给运行器(没装 watch 时什么都不做)。

    `poll_until_ready` 拿到终态时调它;**同步接口**的适配器在回包到手、开始下载之前调它 —— 那一刻钱已经
    扣了,后面下载失败也不能让这份回包跟着异常丢掉。
    """
    watch = _REMOTE_TASK_WATCH.get()
    if watch is not None and isinstance(payload, dict):
        watch.settled(payload)


#: 轮询到手的产物形状由那一家决定:一个地址,或者一串(图像接口的 n 一次给多张)。
#: 每个角色对应的「直接给个 url」参数名。界面既可以选素材库里的图,也可以粘一个外链;
#: 两条路进来的东西是同一样,所以在这里合流,而不是让每个适配器各写一遍回落。
ROLE_URL_PARAMETERS = {
    FIRST_FRAME: ("first_frame_url",),
    LAST_FRAME: ("last_frame_url",),
    REFERENCE_IMAGE: ("reference_image_url",),
    POSE_REFERENCE: ("pose_reference_url",),
    REFERENCE_VIDEO: ("reference_video_url",),
    REFERENCE_AUDIO: ("reference_audio_url",),
    SOURCE_VIDEO: ("source_video_url", "video_url"),
    FIRST_CLIP: ("first_clip_url",),
    DRIVING_AUDIO: ("driving_audio_url",),
    MASK: ("mask_url",),
}


def source_url_values(parameters: dict[str, Any], role: str, kind: str) -> tuple[str, ...]:
    """某个语义角色通过 URL 参数提供的全部值，去重且保持输入顺序。

    这是 URL 参数名到领域角色的唯一映射入口。Adapter 不应再自行拼
    ``<role>_url``，否则 ``video_url`` 这类别名以及 ``image_url`` 的按 kind 解释会分叉。
    """
    names = list(ROLE_URL_PARAMETERS.get(role, ()))
    if _UNTYPED_IMAGE_ROLE_BY_KIND.get(kind) == role:
        names.append(_UNTYPED_IMAGE_URL)
    values: list[str] = []
    for name in names:
        for value in _as_list(parameters.get(name)):
            text = str(value)
            if text not in values:
                values.append(text)
    return tuple(values)


def allowed_source_url_parameters(roles: set[str], kind: str) -> set[str]:
    """这些领域角色允许使用的 URL 参数名（含兼容别名）。"""
    allowed = {name for role in roles for name in ROLE_URL_PARAMETERS.get(role, ())}
    untyped_role = _UNTYPED_IMAGE_ROLE_BY_KIND.get(kind)
    if untyped_role in roles:
        allowed.add(_UNTYPED_IMAGE_URL)
    return allowed


def source_value(request: GenerationRequest, role: str) -> str | None:
    """取某个角色的素材,拿成可以直接塞进请求体的字符串:**先看参数里的 url,再回落上传的文件**。

    住在这里而不是某一家的模块里 —— 各家取法完全一样,而它此前(只有首帧那一版)定义在
    kling.py:万相得反过来 import 那一家,seedance 干脆整段抄了一遍。一个共享约定住在某个
    供应商的文件里,读的人只会以为它是那家特有的东西。
    """
    urls = source_url_values(request.parameters, role, request.kind)
    if urls:
        return urls[0]
    path = request.source_for(role)
    return image_file_to_data_url(path) if path is not None else None


#: `image_url` 是个**不说角色的别名**:它只说"这张图是输入",而它到底是什么角色,取决于在生成
#: 什么 —— 视频的输入图是首帧(画面从它动起来),图像的输入图是参考图(图像没有"首帧"这回事)。
#:
#: 写成一条按 kind 分的规则,而不是让每个适配器各自解释一遍:此前火山图像那边自己读
#: `image_url` 当参考图,而 base 这里把它列在首帧名下 —— 同一个参数名,两处含义,谁都没写错,
#: 但读代码的人没法从任何一处看出全貌。
_UNTYPED_IMAGE_URL = "image_url"
_UNTYPED_IMAGE_ROLE_BY_KIND = {"video": FIRST_FRAME, "image": REFERENCE_IMAGE}


def source_values(request: GenerationRequest, role: str) -> tuple[str, ...]:
    """取某个角色的**全部**素材。

    参考图可以给九张、参考视频三段(见 domain/generation_catalog 里各家的 `source_limits`),
    而 `source_value` 只会返回第一份。适配器此前一律走单数那个,于是用户挑了九张参考图,
    真正发出去的只有第一张 —— 不报错,只是效果不对,而且没人看得出来少了八张。

    首尾帧这种天然只有一份的角色照样可以用它,拿回来的元组长度就是 1。
    """
    urls = list(source_url_values(request.parameters, role, request.kind))
    for item in request.sources:
        if item.role != role:
            continue
        # 视频和音频**优先走直链**:base64 在这两类上要么被拒(方舟的参考视频),要么把一段
        # 几十上百 MB 的文件编码进 JSON 请求体。图片保持内联 —— 那是各家都收的形式,而且
        # 不依赖对方能不能访问到我们给的地址。
        inline_only = role in KEYFRAME_ROLES or role == REFERENCE_IMAGE
        urls.append(item.public_url if item.public_url and not inline_only else image_file_to_data_url(item.path))
    return tuple(urls)


def subject_groups(request: GenerationRequest, role: str) -> list[tuple[str, ...]]:
    """某个角色的素材**按主体分组**(`SourceAsset.subject`),每组保持原来的先后;组按第一次出现的顺序。

    没分组的(手挂的、外链给的)合成一组,排在最前 —— 和分组之前「全部建成一个主体」是同一件事。
    """
    loose = list(source_url_values(request.parameters, role, request.kind))
    grouped: dict[str, list[str]] = {}
    for item in request.sources:
        if item.role != role:
            continue
        value = image_file_to_data_url(item.path)
        if item.subject:
            grouped.setdefault(item.subject, []).append(value)
        else:
            loose.append(value)
    groups = [tuple(loose)] if loose else []
    groups.extend(tuple(values) for values in grouped.values())
    return groups


def _as_list(value: Any) -> list[Any]:
    """参数里的 `<role>_url` 既可能是一个外链,也可能是一串。"""
    if value is None or value == "":
        return []
    return [one for one in value if one] if isinstance(value, (list, tuple)) else [value]


def roles_supplied_via_url(parameters: dict[str, Any], kind: str) -> Counter[str]:
    """外链(`<role>_url`)实际供了哪些角色、各几份。

    界面和智能体都可以不选素材、直接粘链接 —— 两条路进来的是同一样(见
    ROLE_URL_PARAMETERS)。提交前校验(requires_source / source_limits / requires_companion)
    只数素材库那一路的话,粘链接的用户会被误拦在「必须给一份首帧」上。
    """
    counts: Counter[str] = Counter()
    for role in ROLE_URL_PARAMETERS:
        counts[role] = len(source_url_values(parameters, role, kind))
    return counts


def first_frame_value(request: GenerationRequest) -> str | None:
    """图生视频的首帧。`source_value(request, FIRST_FRAME)` 的简写 —— 用得最多的那一个。"""
    return source_value(request, FIRST_FRAME)
