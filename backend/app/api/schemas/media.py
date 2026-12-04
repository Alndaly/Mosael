"""素材库:素材、LUT、字体,以及导入、分析、转码这几类请求。"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Literal

from pydantic import ConfigDict, Field, computed_field, field_validator, model_serializer, model_validator
from app.api.schemas.base import ApiModel, OrmModel
from app.domain.assets.proxies import proxies_possible

class AssetDerivationOut(ApiModel):
    """一项出处:从哪份素材、经过什么操作(op 的取值见 domain/assets/lineage.OPS)。"""

    asset_id: str
    op: str


class AssetMediaInfoOut(ApiModel):
    """素材详情里的 `media_info`:**常读的几项有类型,其余键原样透传**。

    `media_info` 是一份 JSON,写它的地方很多(探测、代理、转写、出处……)。此前响应里它是 `dict`,
    前端拿到的类型是 `{[key]: unknown}`,每个读的人都得自己记住键名、自己 `typeof` 一遍 ——
    读错过不止一次。这里把大家都在读的几项声明出来;别的键照旧带着(`extra="allow"`)。

    两条约束,都是为了「加类型」不改变接口的行为:

    - **读不懂的一格当没有**,和卡片同一个判据(`_card_value`):库里记坏一个数,不该让详情 500;
    - **只回原本就有的键**:没探测过的素材没有 `duration`,响应里也不该多出一个 `"duration": null`。
    """

    model_config = ConfigDict(extra="allow", allow_inf_nan=False)

    duration: float | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    #: 两个布尔也写成可选:没有这个键时响应里就没有它(见 `_only_present`),类型不能说它一定在。
    has_thumbnail: bool | None = None
    #: 导入时抽过波形(见 domain/assets/importer)。
    has_waveform: bool | None = None
    format: str | None = None
    pages: int | None = None
    size_bytes: int | None = None

    @model_validator(mode="before")
    @classmethod
    def _readable(cls, raw: Any) -> Any:
        if not isinstance(raw, dict):
            return raw
        typed = {name: _card_value(name, raw[name]) for name in _MEDIA_INFO_TYPED if name in raw}
        return {**raw, **typed}

    #: 不写返回注解:写了 pydantic 就按注解出 schema,类型化的那几项会退成 `unknown`。
    @model_serializer(mode="wrap")
    def _only_present(self, handler):  # noqa: ANN001, ANN202
        data = handler(self)
        present = self.model_fields_set | set(self.model_extra or {})
        return {key: value for key, value in data.items() if key in present}


class AssetOut(OrmModel):
    id: str
    workspace_id: str
    project_id: str | None
    kind: str
    source: str
    name: str
    original_filename: str
    file_key: str
    media_info: AssetMediaInfoOut
    tags: list[str] = Field(default_factory=list)
    #: 它是从哪几份素材做出来的(截取、转 GIF、导出成片……);导入的素材是空的。
    derived_from: list[AssetDerivationOut] = Field(default_factory=list)
    #: 含 AI 生成 / 合成的内容(自己是,或任一出处是)。导出时据此加 AI 标识。
    ai_generated: bool = False
    #: 中间产物是哪一种(逐句配音的一句……,见 domain/assets/intermediates);空串 = 素材库里的正常素材。
    intermediate: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def derived(self) -> bool:
        """它是不是从别的素材做出来的(有出处)。来源标签只要这一句(见前端 assetOrigin);卡片上也是这一格 ——
        卡片不带整份出处,一段成片的出处可以是它用到的两百多份素材。"""
        return bool(self.derived_from)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def proxy_expected(self) -> bool:
        """这份素材会不会有代理。**前端不该用缺省值去猜后端的配置。**

        预览只走 WebCodecs + 代理这一条路(ADR-0004),画不出来时必须给一个说得清的状态。
        而 `generate_proxies` 关掉时后端既不建任务也不写 `proxy_status` —— 素材上**什么都
        没说**,于是前端读到空串,落进「未知一律当作还在转」那一档:遮罩写「转码中,等一会儿
        就好」,一件永远不会发生的事,外加每 2 秒轮询一次。

        算出来而不是存进 `media_info`:这是一个服务端配置,存进去的话开关一翻就得带迁移,
        而且每份素材里存的都是同一句话。
        """

        return proxies_possible(self)


#: 卡片上要读的那几项 media_info(见 AssetCardMediaOut)。
CARD_MEDIA_FIELDS = ("duration", "width", "height", "fps", "has_thumbnail", "format", "pages", "size_bytes")


class AssetCardMediaOut(ApiModel):
    """卡片上画得出来的那几样:时长、尺寸、帧率、有没有缩略图;文档是格式、页数、大小。

    **只是 media_info 的一个子集**:代理在哪、转写到哪一步、出处网址这些,卡片用不上,详情
    (`GET /api/assets/{id}`)里照旧是完整的。
    """

    duration: float | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    has_thumbnail: bool = False
    format: str | None = None
    pages: int | None = None
    size_bytes: int | None = None
    #: 逐句配音的一句念的是什么(media_info.dub_line.text):这些片段名字都一样,认得出它的是这句话。
    line_text: str | None = None


#: AssetMediaInfoOut 上有类型的那几项;读法和卡片同一个(_card_value)。
_MEDIA_INFO_TYPED = ("duration", "width", "height", "fps", "has_thumbnail", "has_waveform", "format", "pages", "size_bytes")


def _card_value(field: str, value: Any) -> Any:
    """读不懂的一格当没有:一份素材里记坏了一个数(NaN、字符串),不该让整页列表 500。"""
    if field in ("has_thumbnail", "has_waveform"):
        return value is True
    if field == "format":
        return value if isinstance(value, str) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    if field in ("width", "height", "pages", "size_bytes"):
        return int(value)
    return float(value)


class AssetCardOut(OrmModel):
    """素材库列表里的一张卡片:卡片和挑选清单要显示的、筛选和操作要用的,别的不带。"""

    id: str
    workspace_id: str
    project_id: str | None
    kind: str
    source: str
    name: str
    original_filename: str
    tags: list[str] = Field(default_factory=list)
    #: 它是不是从别的素材做出来的(有出处)—— 来源标签只要这一句。**不带整份出处**:一段成片的出处是它用到的
    #: 每一份素材,真实的库里有一段两百多份,一张卡片就是十几 KB。要看出处,详情里有、来源链另取。
    derived: bool = Field(default=False, validation_alias="derived_from")
    ai_generated: bool = False
    #: 中间产物是哪一种;空串 = 素材库里的正常素材(列表默认只给这些)。
    intermediate: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None
    media_info: AssetCardMediaOut
    #: **磁盘上那份文件还在不在**。文件被清理掉(换机器、迁移没带上、手动删了目录)之后,
    #: 数据库这一行还在、缩略图也还躺在那儿 —— 卡片照样画出预览,直到去发布才报「素材文件不在
    #: 这台电脑上」(2026-10-23 真机)。所以由后端说这句话,前端据此画"文件缺失",不发缩略图请求。

    file_missing: bool = False

    @field_validator("derived", mode="before")
    @classmethod
    def _has_origin(cls, origins: Any) -> bool:
        return bool(origins)

    @field_validator("media_info", mode="before")
    @classmethod
    def _pick_card_fields(cls, info: Any) -> dict[str, Any]:
        info = info if isinstance(info, dict) else {}
        line = info.get("dub_line")
        text = line.get("text") if isinstance(line, dict) else None
        return {
            **{field: _card_value(field, info.get(field)) for field in CARD_MEDIA_FIELDS},
            "line_text": text if isinstance(text, str) else None,
        }


class AssetPageOut(ApiModel):
    """素材库的一页。`next_cursor` 交回去取下一页;是 null 就到头了。`total` 是满足条件的一共几份。"""

    items: list[AssetCardOut]
    next_cursor: str | None
    total: int


class AssetFacetsOut(ApiModel):
    """页签上的数字和标签筛选的候选:整个范围里每种各几份、每个标签挂在几份上。"""

    total: int
    kinds: dict[str, int]
    tags: dict[str, int]


class AssetRevisionOut(ApiModel):
    """素材库的轻量修订号:桌面端据此判断「另一台设备刚传了东西」,只在变了时让列表重取。

    `count` 是正常素材数(不含逐句配音这类中间产物),`latest` 是最近一次创建 / 改名 / 改标签的时间。
    """

    count: int
    latest: str | None = None


class AssetLineageNode(ApiModel):
    """来源链上的一项出处。出处已经被删的,name / kind / ai_generated 是 None。"""

    asset_id: str
    op: str
    name: str | None = None
    kind: str | None = None
    ai_generated: bool | None = None
    parents: list[AssetLineageNode] = Field(default_factory=list)


class AssetLineageOut(ApiModel):
    """一份素材的来源链:它的出处,出处的出处……(往上至多几级,见 domain/assets/lineage)。"""

    asset_id: str
    ai_generated: bool
    parents: list[AssetLineageNode]


class AssetUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=240)
    tags: list[str] | None = Field(default=None, max_length=24)
    #: 归入某个项目;空串 = 移出项目(回到"未归档")。工作流的「素材整理」节点一直能做这件事,
    #: 而这个接口收不了 —— 于是同一个能力在两个界面上不一样。
    project_id: str | None = Field(default=None, max_length=64)


class LutOut(OrmModel):
    id: str
    workspace_id: str
    name: str
    original_filename: str
    size: int
    created_at: datetime | None = None


class FontOut(OrmModel):
    id: str
    workspace_id: str
    family: str
    original_filename: str
    size: int
    created_at: datetime | None = None


class LutUpdate(ApiModel):
    name: str = Field(min_length=1, max_length=200)


class LocalImportRequest(ApiModel):
    """按本机绝对路径导入素材(仅桌面端自带后端可用,见 routes/assets.import_local_asset)。"""

    workspace_id: str
    path: str
    project_id: str | None = None


class AnalyzeAssetRequest(ApiModel):
    question: str = Field(default="", max_length=2000)
    profile_id: str | None = None
    #: 视频分析方式:auto(有原生能力就走原生,否则抽帧)/ native(强制原生)/ frames(强制抽帧+转写)。
    mode: str = "auto"


class AnalyzeAssetResponse(ApiModel):
    answer: str
    provider: str
    model: str
    #: 实际走的方式:image / native / frames。
    mode: str = "frames"
    #: 这次交出去的图片数:每镜一张的中点帧,或覆盖全片的联系表张数(原生模式为 0)。
    frames: int = 0
    used_transcript: bool = False


class ImageUrlImportRequest(ApiModel):
    """贴一条图片直链,收进素材库(和内嵌浏览器采集那条路同一套闸)。"""

    workspace_id: str
    project_id: str | None = None
    url: str = Field(min_length=4, max_length=2000)
    name: str | None = Field(default=None, max_length=200)


class UrlProbeRequest(ApiModel):
    workspace_id: str
    url: str = Field(min_length=4, max_length=2000)
    #: 探测也可能需要登录态:私享列表不登录就是"不可用"。
    profile_id: str | None = None
    #: 从列表的第几条开始(1 起)。频道能有上万条,一次探 200 条,往后翻靠它。
    start: int = Field(default=1, ge=1)


class RemoteEntryOut(ApiModel):
    id: str
    url: str
    title: str
    duration: float | None = None
    uploader: str = ""
    thumbnail: str = ""
    #: 这一条实际拿得到的画质高度(从高到低)。空 = 未知(播放列表只做浅层探测),不是"没有"。
    heights: list[int] = Field(default_factory=list)


class UrlProbeResponse(ApiModel):
    title: str
    is_playlist: bool
    entries: list[RemoteEntryOut]
    #: 这一批从第几条开始(1 起)。界面据此说「第 201–400 条」,而不是让人以为总共这么多。
    start: int = 1
    #: 清单被截断了吗。**要如实说** —— 否则用户以为这就是全部,勾完发现少了一半。
    truncated: bool = False


class UrlSupportResponse(ApiModel):
    """Cheap URL classification backed by yt-dlp's installed extractor registry."""

    supported: bool
    extractor: str = ""


class UrlImportItem(ApiModel):
    url: str = Field(min_length=4, max_length=2000)
    title: str = Field(default="", max_length=300)
    #: 从内嵌浏览器的哪一页里找到的(顶栏「下载页面里的视频」)。给了就记进出处,直链下载时还当 Referer 带上。
    page_url: str = Field(default="", max_length=2000)
    page_title: str = Field(default="", max_length=300)


class UrlImportRequest(ApiModel):
    workspace_id: str
    project_id: str | None = None
    items: list[UrlImportItem] = Field(min_length=1, max_length=50)
    #: 下画面还是只下声轨。**不是下完再抽** —— 只要声音的人不该为此付几百 MB 和一次转码。
    kind: str = Field(default="video", pattern="^(video|audio|image)$")
    #: 借哪个浏览器池档案的登录态(会员视频、私享列表需要)。空 = 按公开内容下载。
    profile_id: str | None = None
    #: 画质上限(0 = 不限)。**上限而不是精确值**:同一批里每条能给的画质不一样。
    max_height: int = Field(default=0, ge=0, le=4320)


class VideoToGifRequest(ApiModel):
    """Options for creating a new GIF asset from a video asset."""

    fps: int = Field(default=12, ge=1, le=30)
    width: int = Field(default=720, ge=64, le=1920)
    start: float = Field(default=0, ge=0)
    duration: float | None = Field(default=None, gt=0)


class ScrubAssetRequest(ApiModel):
    """清除元数据(ADR 0062)的选项 —— 前端「导出时勾选」那一条要的形状就是它。

    `provenance` 是**单独一个开关,默认关**:关着只清你自己的隐私(地点、设备、账号、封面);
    打开会连 AI 生成标记(C2PA 清单)一起抹掉。那不是"去掉你的隐私",是抹掉"这段是 AI 生成的"
    这个声明,在要求标注 AI 生成的地方可能让发布违规 —— 界面上这句必须写在开关旁边。
    """

    provenance: bool = Field(default=False, description="也清掉 AI 生成标记(C2PA)。默认关。")


class ScrubReportOut(ApiModel):
    """一份素材上一次清除元数据的对账文本。没清过是 `status="none"`,不是 404。"""

    asset_id: str
    status: Literal["none", "ready"]
    markdown: str = ""


class DenoiseAssetRequest(ApiModel):
    """给一份素材降噪。空 engine = 内置引擎;档位的合法值由契约判(领域层报 422)。"""

    engine: str = Field(default="", max_length=40)
    strength: str = Field(default="medium", max_length=20)


class BeautifyAssetRequest(ApiModel):
    """给一段人像视频做局部美颜。档位的合法值由领域判(报 422);原视频不动。"""

    strength: str = Field(default="medium", max_length=20)


class AssetFrameRequest(ApiModel):
    """从一段视频里取某一时刻的一帧,存成一份新素材。"""

    at: float = 0
    #: 落到哪个项目下。留空跟随原素材。
    project_id: str | None = None


class MaskAssetRequest(ApiModel):
    """按亮度 / alpha 从这张图算一张蒙版,存成一份**新**素材;原图不动(ADR 0056 决定 6)。

    形状四步的先后是定死的:**阈值 → 反选 → 扩张/收缩 → 羽化**(见 media/masks.recipe_mask)。
    顺序由后端定,不交给调用方 —— 同一组参数在两个入口上该得到同一张图。
    """

    #: 阈值按哪一样算:亮度(luminance)还是 alpha。取值就是 media.masks.SOURCES 那两个。
    source: Literal["luminance", "alpha"] = "luminance"
    #: 0..1;亮度 / alpha ≥ 它变白(白 = 要改的地方)。
    threshold: float = Field(default=0.5, ge=0, le=1)
    invert: bool = False
    #: 像素半径:正数扩张、负数收缩。上限 256 —— 再大的半径 media.masks 也会按图像长边封顶,
    #: 放进来只是让一份注定饱和的请求多花几秒。
    grow: int = Field(default=0, ge=-256, le=256)
    #: 羽化半径(像素)。0 = 不羽化。
    feather: float = Field(default=0, ge=0, le=256)
    #: 落到哪个项目下。留空跟随原素材。
    project_id: str | None = None


class AssetExtractionOut(OrmModel):
    """文档的一次解析(ADR 0031 §2)。正文按段读:outline 里每段的标题、页面图和在全文里的起止。"""

    id: str
    asset_id: str
    #: `builtin:local` 或插件连接的 id;parser_name 是给人看的名字。
    parser: str
    parser_name: str = ""
    status: str
    error: str = ""
    job_id: str | None = None
    unit: str = "page"
    sections: int = 0
    chars: int = 0
    outline: list[dict[str, Any]] = Field(default_factory=list)
    #: 按页的页面图(相对解析目录,经 files/ 取)—— 「原版」那一栏。
    page_images: list[str] = Field(default_factory=list)
    #: 给人看的提醒(i18n key,前端翻)。
    notes: list[str] = Field(default_factory=list)
    created_at: datetime
    finished_at: datetime | None = None


class DocumentParseRequest(ApiModel):
    #: 用哪一家解析;不填按这个人在「能力提供方」里的默认(没定就是本地解析)。
    provider_id: str | None = None


class ExtractionSectionOut(ApiModel):
    index: int
    title: str = ""
    #: 这一段的页面图(相对解析目录,经 files/ 取);没有是 None。
    image: str | None = None
    markdown: str = ""


class ExtractionSectionsOut(ApiModel):
    total: int
    unit: str
    sections: list[ExtractionSectionOut] = Field(default_factory=list)


class DocumentNoteOut(ApiModel):
    note_id: str
    title: str


class DocumentPagesRequest(ApiModel):
    #: 看哪几页(按「原版」那一栏数,1 起),一次最多 6 页。
    pages: list[int] = Field(min_length=1, max_length=20)
    question: str = Field(default="", max_length=4000)
    profile_id: str | None = None


class DocumentTextOut(ApiModel):
    """画板上文档格要的全文。`status`:ready 读得到 / parsing 还在解析 / failed 解析失败(`error` 说原因)。"""

    asset_id: str
    title: str
    markdown: str = ""
    status: str
    error: str = ""
