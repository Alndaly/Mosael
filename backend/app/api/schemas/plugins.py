"""插件:市场、安装、接入实例、工具暴露、权限与凭据、调用。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field
from app.api.schemas.base import ApiModel, OrmModel
from app.api.schemas.capabilities import CapabilityUseOut
from app.api.schemas.jobs import JobOut

class PluginOAuthCode(ApiModel):
    """对方显示出来、由用户贴回来的授权码。"""

    code: str = Field(min_length=1, max_length=2000)


class PluginFieldOut(ApiModel):
    """一个配置项或凭据项。凭据只是 secret=True 的配置 —— 差别在控件和回显,不在语义。"""

    key: str
    label: str
    type: str = "string"  # string | enum | number | boolean | json | code
    help: str = ""
    required: bool = True
    secret: bool = False
    options: list[dict] = Field(default_factory=list)
    default: str = ""
    #: 多行文本。界面给多行框。
    multiline: bool = False
    #: `json` / `code` 的语言(给代码编辑器挑高亮)。其余类型是空串。
    language: str = ""


class PluginCapabilityUseOut(CapabilityUseOut):
    #: 插件工具可以认领几项能力,每条标明是哪一项。
    capability: str


class PluginToolStateOut(ApiModel):
    name: str
    label: str = ""
    description: str = ""
    #: 哪样东西的哪个入口;界面据此把同一组的几项排在一起、第二行写「来自 X」。不属于哪一组是 null。
    group: EntryGroupOut | None = None
    #: 进不进智能体的工具表(插件说 `agent: false` 的不进;工作流节点、画板照常)。
    agent: bool = True
    read_only: bool = False
    #: 后果(none / paid / external / local-code,见 domain/effects)。不是 none 的,智能体调它之前先开确认卡 ——
    #: 插件页据此在工具旁标「需确认」。
    effects: str
    input_schema: dict = Field(default_factory=dict)
    #: 暴不暴露给智能体与工作流。默认关 —— 一个 MCP 端点可能报几十个工具。
    exposed: bool = False
    #: 试跑表单的字段:和这个工具当工作流节点时同一份声明(节点目录的形状,已按语言翻好)。
    form: dict = Field(default_factory=dict)
    #: 它认领的调用类能力(`document_parse`、`audio_denoise` ……):它是一个普通工具,能力是加在它上面的一份契约
    #: (ADR 0033)。插件页据此标一枚能力徽标。
    provides: list[str] = Field(default_factory=list)
    #: 这些能力在 Mosael 里还用在哪 —— 能力表现算的(ADR 0032 §4)。宿主的这些入口调的也是这个工具。
    used_by: list[PluginCapabilityUseOut] = Field(default_factory=list)


class PluginCapabilityStatusOut(ApiModel):
    """一项宿主能力上一次对齐的结果。生成能力:刷出了几个模型、什么时候、没刷出来的话为什么。"""

    #: 上一次刷新成功时插件列了几个能用的模型。从没成功过就是 None。
    models: int | None = None
    #: 运行时报出的工具那一项:上一次报了几个工具。
    tools: int | None = None
    refreshed_at: str | None = None
    #: 上一次失败的原因(已按看的人的语言翻好)。成功过后清空。
    error: str = ""


class PluginProvidedInputOut(ApiModel):
    role: str
    max: int = 1
    required: bool = False


class PluginProvidedParameterOut(ApiModel):
    key: str
    title: str = ""
    type: str = ""
    advanced: bool = False


class EntryGroupOut(ApiModel):
    """一个模型、一个工具是哪样东西的哪个入口(ADR 0045,见 domain/plugins/groups):ComfyUI 一张工作流的完整工作流(`full`)和它上面的
    表单(`form`)`id` 相同;`label` 是那样东西自己的名字(按看的人的语言挑好)。"""

    id: str
    label: str
    entry: str
    #: 在这一组里排第几(插件给的顺序:完整工作流 0,表单按作者排的从 1 起)
    order: int = 0


class PluginProvidedModelOut(ApiModel):
    """一个替宿主做生成的实例**提供的一个模型**(模型行上缓存的那一份),给插件页列出来。"""

    id: str
    label: str
    #: 哪样东西的哪个入口(ADR 0045);界面把同一组的排在一起、第二行写「来自 X」。不属于哪一组是 null。
    group: EntryGroupOut | None = None
    kind: str
    enabled: bool = True
    modes: list[str] = Field(default_factory=list)
    inputs: list[PluginProvidedInputOut] = Field(default_factory=list)
    #: 这个模型自己的参数(参数表里的那些)。
    parameters: list[PluginProvidedParameterOut] = Field(default_factory=list)


class PackageSourcePresetOut(ApiModel):
    """一个预设镜像:key、名字、地址(官方源的地址是空串)。"""

    value: str
    label: str
    url: str = ""


class PluginPackageSourceOut(ApiModel):
    """这个连接装包从哪个镜像拉,一个生态一行(见 domain/plugins/package_sources)。只列清单里声明了的生态。"""

    #: `pypi` / `npm`。
    source: str
    label: str
    #: 连接自己的覆盖:预设 key 或自定义地址;空 = 跟随「管理 → 下载源」。
    value: str = ""
    #: 跟随时实际是哪一个(管理页定的那个的名字),下拉里「跟随 Mosael(…)」照它写。
    host_label: str = ""
    presets: list[PackageSourcePresetOut] = Field(default_factory=list)


class PluginNetworkOut(ApiModel):
    """这个连接往外连走哪条路(见 domain/plugins/egress)。"""

    #: follow = 跟随 Mosael 的出站代理;direct = 直连;proxy = 走下面这个地址。
    mode: Literal["follow", "direct", "proxy"] = "follow"
    #: 只有 `proxy` 模式下有值。
    proxy_url: str = ""


class PluginInstanceOut(ApiModel):
    id: str
    package_id: str
    name: str
    enabled: bool
    config: dict = Field(default_factory=dict)
    #: 为什么还不能用(未启用 / 缺配置 / 缺凭据 / 未授权)。空串 = 可用。
    blocked_reason: str = ""
    #: 必填而还没有值的配置项的键(按清单里的先后;规则见 instances.missing_config_fields)。界面据此定位「去填哪一格」,
    #: 不在前端另判一遍。
    missing_config: list[str] = Field(default_factory=list)
    #: 清单声明了、还没授予的权限(按清单里的先后)。界面据此在连接上摆一条「授予这几项」。
    pending_permissions: list[str] = Field(default_factory=list)
    #: 还缺的权限是插件更新后多要的(这个连接之前授予过别的):界面说「插件多要了权限」,不是「还没授权」。
    permissions_added: bool = False
    #: 声明了 `instance.oauth` 的连接授权到哪一步:没授权过 / 授权过 / 插件上一次说对方不认了。
    #: 没声明 oauth 的是空串。只按授权写的那几格**填没填**算,令牌不出后端。
    authorization: Literal["", "unauthorized", "authorized", "rejected"] = ""
    tools: list[PluginToolStateOut] = Field(default_factory=list)
    #: 它替宿主做的那些事上一次做得怎么样,按能力分(今天只有 generation)。
    capability_status: dict[str, PluginCapabilityStatusOut] = Field(default_factory=dict)
    network: PluginNetworkOut = Field(default_factory=PluginNetworkOut)
    package_sources: list[PluginPackageSourceOut] = Field(default_factory=list)


class PluginOAuthOut(ApiModel):
    """插件声明的 OAuth,界面要知道的那一部分。端点、client_id 这些是后端拼链接用的,不往外给。"""

    #: 授权会写的那几格凭据的键(清单 `stores` 指向的,按清单里的先后)。界面把它们收进
    #: 「手动填写」,不和 AppKey 一样摆成主输入。
    fills: list[str] = Field(default_factory=list)


class PluginMarketTool(ApiModel):
    """市场里一个插件声明的工具。只有「它是什么」,没有入参 —— 怎么调是装上之后的事。"""

    name: str
    label: str = ""
    #: 作者写的说明,**可能带 markdown**(`**公网直链**`)—— 界面负责渲染,不在这里剥。
    description: str = ""
    #: 后果(见 domain/effects),由清单算出来。老索引里没有这一项就是空串 —— 不猜,界面不标。
    effects: str = ""


class PluginServiceOut(ApiModel):
    """插件声明的一种本机服务:key 和给人看的名字(「本机 ComfyUI」)。"""

    key: str
    title: str


class PluginPackageOut(ApiModel):
    id: str
    name: str
    version: str
    #: 一句话说清它是干嘛的(清单的 `summary`,已按看的人的语言挑好)。空 = 作者没写。
    summary: str = ""
    #: 完整介绍(第一条技能的说明,可能带行内 markdown)。插件页「关于」里折起来摆。
    description: str = ""
    #: 清单里声明的工具(名字、显示名、说明、后果),和市场条目同一个形状。MCP 插件的工具由服务报,这里是空的。
    tools: list[PluginMarketTool] = Field(default_factory=list)
    kind: str = "process"  # process | mcp
    multiple: bool = False
    permissions: list[str] = Field(default_factory=list)
    #: 插件自己的文档/主页。空 = 作者没写,界面就不画那个链接。
    homepage: str = ""
    author_name: str = ""
    author_url: str = ""
    #: 这个插件在 Mosael 里怎么用的文档(已按看的人的语言挑好)。空 = 没写。
    docs: str = ""
    config_fields: list[PluginFieldOut] = Field(default_factory=list)
    #: 收起的连接那一行摆哪一项配置的键(名字模板里引用的第一个配置项,没有就第一个必填的文本项);空串 = 不摆。
    summary_field: str = ""
    credential_fields: list[PluginFieldOut] = Field(default_factory=list)
    #: 这个插件能自己走 OAuth 的话是它的声明,否则 None。界面据此决定要不要给「去授权」。
    oauth: PluginOAuthOut | None = None
    #: 它能替宿主做成哪些事(`public_url` / `generation`)。
    provides: list[str] = Field(default_factory=list)
    #: 替宿主做生成的插件交出来的那一类东西叫什么(清单的 `generation_noun`,已按看的人的语言挑好;英文是复数小写)。
    #: 空 = 没写,界面说「模型」。ComfyUI 是「工作流」。
    generation_noun: str = ""
    #: 能起哪几种本机服务(清单版本 8 的 `services`,ADR 0041)。有的话连接页上多一张「本机服务」卡。
    services: list[PluginServiceOut] = Field(default_factory=list)
    #: 随应用一起发的(见 domain/plugins/bundled)。卸不掉,界面不给「卸载」。
    bundled: bool = False
    instances: list[PluginInstanceOut] = Field(default_factory=list)


class PluginMarketEntry(ApiModel):
    """市场里的一条。索引给什么就是什么 —— 不做补全,免得看起来比实际更可信。"""

    id: str
    name: str = ""
    #: 一句话说清它是干嘛的(索引里的 `summary`)。老索引没有这一项就是空串,界面只摆 description。
    summary: str = ""
    description: str = ""
    version: str = ""
    author: str = ""
    author_url: str = ""
    homepage: str = ""
    docs: str = ""
    download: str = ""
    #: 包的 sha256(发版索引里有;内置插件、老索引没有)。从市场装时原样交回,后端下载后核对。
    sha256: str = ""
    permissions: list[str] = Field(default_factory=list)
    #: process = 本机脚本,工具就是 `tools` 那几个;mcp = 接一个 MCP server,工具由它自己报,装上才知道。
    runtime: str = "process"
    #: 它能替 Mosael 做的几类事(public_url …)。
    provides: list[str] = Field(default_factory=list)
    tools: list[PluginMarketTool] = Field(default_factory=list)
    #: 这台机器上装没装过同 id 的包。装过的话界面给的是「更新」而不是「安装」。
    installed: bool = False
    installed_version: str = ""
    #: 索引许的版本**比装着的新**(按语义化版本比先后,见 mosael_formats.versions),而且没被证实
    #: 「还没发布」。界面据此给「更新」—— 不自己拿两个字符串比不相等。
    update_available: bool = False
    #: 索引许的版本比装着的新,但点「更新」下下来的包并不比装着的新:新版本还没发布。
    #: 界面据此不给「更新」、说清为什么(见 domain/plugins/updates)。
    update_unreleased: bool = False
    #: 随应用一起发的(`plugins/bundled/`,见 domain/plugins/bundled)。它不从市场装、也不从市场
    #: 更新 —— 新版跟着应用来,所以界面不给装 / 更新 / 卸载,只标「内置」。
    bundled: bool = False


class PluginMarketOut(ApiModel):
    """市场这一屏:条目 + 远端索引这一次拉没拉到。

    **随应用内置的插件不依赖远端索引** —— 它就在这台机器上。所以索引拉不到时照样列出它们,
    同时把拉不到的原因交给界面说出来:只给一个空列表,人会以为市场里就这么几个。
    """

    plugins: list[PluginMarketEntry]
    #: 远端索引拉不到的原因(已按看的人的语言译好);拉到了就是空串。
    index_error: str = ""


class PluginInstallRequest(ApiModel):
    url: str = Field(min_length=1, max_length=1000)
    #: 覆盖已装的同 id 包。要单独同意 —— 那个目录里可能已经有用户填过的东西,
    #: 而且新版本可能声明了完全不同的权限。
    overwrite: bool = False
    #: 从市场点的:索引里给这一条写的版本。有它才是「从市场更新」—— 下下来的包不比装着的新时,
    #: 不装、不报「已更新」,而是说「新版本还没发布」。从链接装时为空(同一版重装是有意的)。
    advertised_version: str = Field(default="", max_length=40)
    #: 从市场点的:索引给这个包写的 sha256。下下来的包对不上就不装(地址被换、CDN 给错了文件)。
    sha256: str = Field(default="", pattern="^([0-9a-fA-F]{64})?$")


class PluginInstallPreview(ApiModel):
    """装之前先看清楚:它是谁、要什么权限。"""

    id: str
    name: str = ""
    version: str = ""
    summary: str = ""
    description: str = ""
    permissions: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    homepage: str = ""
    author_name: str = ""
    author_url: str = ""
    docs: str = ""
    installed: bool = False
    installed_version: str = ""
    #: 从市场点「更新」,而包里实际那一版(上面的 `version`)不比装着的新:新版本还没发布。
    #: 界面据此不给确认卡、说清为什么,市场里这一条也不再说「有新版」。
    update_unreleased: bool = False


class PluginInstanceLocalServiceCreate(ApiModel):
    """新建连接时一起定下它在本机哪种方式跑(插件声明了本机服务,ADR 0041)。地址由宿主选端口、写进 `server_url`,不用客户端给。"""

    #: 用我自己装的(选一个目录)/ 让 Mosael 装(装在宿主分的目录里;这里只建,装之前人要先看安装计划)。
    mode: Literal["directory", "managed"]
    directory: str = Field(default="", max_length=2000)
    python: str = Field(default="", max_length=2000)
    #: 「用我自己装的」要带 true:界面问过人(会在这台机器上运行这个目录里的代码)。
    confirm_run_code: bool = False


class PluginInstanceCreate(ApiModel):
    name: str = ""
    config: dict = Field(default_factory=dict)
    #: 建好时一起授予的权限(界面列给人看过的那几项;必须是清单里声明的)。没给的照旧等人在连接上授予。
    grant_permissions: list[str] = Field(default_factory=list, max_length=100)
    #: 给了就一开始用本机服务(要部署管理员);连接、本机服务那一行、端口、地址同一个事务里建好。
    local_service: PluginInstanceLocalServiceCreate | None = None


class PluginNetworkUpdate(ApiModel):
    mode: Literal["follow", "direct", "proxy"]
    #: `proxy` 模式必填;别的模式下忽略(存成空串)。
    proxy_url: str = Field(default="", max_length=300)


class PluginInstanceUpdate(ApiModel):
    name: str | None = None
    config: dict | None = None
    enabled: bool | None = None
    network: PluginNetworkUpdate | None = None
    #: 生态 → 预设 key 或自定义地址;空串 = 改回跟随。只动给了的那几个生态。
    package_sources: dict[str, str] | None = None


class PluginCapabilityUpdate(ApiModel):
    #: 工具名 → 暴不暴露。
    tools: dict[str, bool] = Field(default_factory=dict)


class PluginPermissionGrantOut(OrmModel):
    instance_id: str
    permission: str
    granted: bool
    created_at: datetime
    updated_at: datetime


class PluginPermissionGrantUpdate(ApiModel):
    grants: dict[str, bool] = Field(default_factory=dict)


class PluginCredentialOut(ApiModel):
    """插件声明的一项凭据 + 当前状态。secret 项的 value 是掩码,不是原值。"""

    key: str
    label: str
    help: str = ""
    secret: bool = True
    required: bool = True
    filled: bool = False
    value: str = ""


class PluginCredentialUpdate(ApiModel):
    #: 键 → 值。掩码原样回传表示"这项没改";空串表示清空。
    values: dict[str, str] = Field(default_factory=dict)


class PluginToolOut(ApiModel):
    """一个**已暴露**的工具。智能体工具表与工作流节点面板读的就是这个。"""

    instance_id: str
    instance_name: str
    package_id: str
    name: str
    label: str = ""
    description: str = ""
    read_only: bool = False
    #: 后果(见 domain/effects)。不是 none 的,智能体调它之前先开确认卡。
    effects: str
    input_schema: dict = Field(default_factory=dict)


class PluginInvokeRequest(ApiModel):
    input: dict = Field(default_factory=dict)
    workspace_id: str | None = Field(default=None, min_length=1)


class PluginInvocationOut(OrmModel):
    id: str
    instance_id: str
    tool_name: str
    status: str
    input: dict
    output: dict
    error: str | None
    created_at: datetime


# --- 模型库(ADR 0034) ----------------------------------------------------

class ModelLibraryRefOut(ApiModel):
    """一张工作流:id 和给人看的名字。"""

    id: str
    label: str


class ModelLibraryFolderOut(ApiModel):
    name: str
    count: int = 0


class ModelNsfwReasonOut(ApiModel):
    """一条自动的 NSFW 依据(ADR 0038 §9)。`source`:`civitai`(Civitai 上这个模型 / 这张示例图的标记)、`local`(本机识别
    预览图)、`metadata`(训练标签、文件名和标题)。`nsfw` 是这一条说的是不是;元数据只在说「是」时才有。"""

    source: str
    nsfw: bool
    #: `metadata`:训练标签里占到一成以上的成人标签、文件名和标题里的词
    tags: list[str] = Field(default_factory=list)
    words: list[str] = Field(default_factory=list)
    #: `civitai`:当预览图的那张示例图在 Civitai 上的分级(1 PG、2 PG-13、4 R、8 X、16 XXX);说的是模型的标记时没有
    level: int | None = None
    #: `local`:识别模型说「是 NSFW」的可能(0–1)
    score: float | None = None


class ModelNsfwOut(ApiModel):
    """这个模型的预览图算不算 NSFW、凭什么。`flagged` 为真时界面按「NSFW 预览」那组设置处理。`manual` 是手动标的
    (压过自动的,没标是 None);`reasons` 是每一条自动依据。"""

    flagged: bool = False
    manual: bool | None = None
    reasons: list[ModelNsfwReasonOut] = Field(default_factory=list)


class ModelNsfwMarkRequest(ApiModel):
    folder: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=1000)
    #: true / false:手动标成是 / 不是;null:去掉手动标记,回到自动判断
    nsfw: bool | None = None


class ModelSourceOut(ApiModel):
    """一个模型文件的出处:原站上的那一页。`how`:`download`(经 Mosael 下载时记下的)、`sha256`(按文件哈希在 Civitai 上
    对上的)、`filename`(按 Civitai 记的原始文件名和大小对上的,存回之前要确认)、`metadata`(文件自带的)。"""

    page: str
    site: str = ""
    how: str = ""


class ModelPreviewToolsOut(ApiModel):
    """这台服务器上找预览图、写回预览图的路。`lookup`:`sha256` 能按哈希找、`filename` 只能按文件名和大小找、空串是
    找不了;`save`:能不能把预览图写回那台服务器,不能时 `save_note` 说缺什么。"""

    lookup: str = ""
    save: bool = False
    save_note: str = ""


class ModelLookupFile(ApiModel):
    folder: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=1000)


class ModelLookupRequest(ApiModel):
    """在 Civitai 上找(`files`;不给是「这台服务器上没有预览图的全部」),`save` 时找到的顺手存成预览图。"""

    workspace_id: str
    files: list[ModelLookupFile] | None = Field(default=None, max_length=5000)
    save: bool = False
    #: 别处的示例图挑哪一张:`safest`(分级最低的)/ `cover`(作者排在最前的)
    pick: str = Field(default="safest", max_length=20)
    #: 查过的也重查(用户点了「在 Civitai 上找」)
    refresh: bool = False


class ModelLookupFoundOut(ApiModel):
    """「在 Civitai 上找」这一趟对上的一个文件,在模型库里**现在**该是什么样:界面拿它当场改那一条(原链接、预览图从哪来、
    NSFW),不等整份重列 —— 一台几百个模型的服务器重列要好几秒。`match`:`sha256` / `filename` / `download`。"""

    folder: str
    name: str
    match: str = ""
    source: ModelSourceOut | None = None
    has_preview: bool = False
    preview_origin: str = ""
    preview_kind: str = "image"
    nsfw: ModelNsfwOut = Field(default_factory=ModelNsfwOut)


class ModelLookupResultOut(ApiModel):
    """找、补预览图任务做完交回的里面,模型库界面要的那一份:对上的那几条现在的样子(`found`)。找了几个、对上几个、存回
    几张由任务完成时的那句话说(任务中心显示),这里不重发。"""

    found: list[ModelLookupFoundOut] = Field(default_factory=list)


class ModelLookupJobOut(ApiModel):
    """一个找、补预览图任务现在怎样:任务本身,做完了再带上它交回的(`result`,没做完是 None)。"""

    job: JobOut
    result: ModelLookupResultOut | None = None


class ModelSavePreviewRequest(ApiModel):
    folder: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=1000)
    pick: str = Field(default="safest", max_length=20)
    #: 按文件名对上的:用户确认过是同一个文件
    confirmed: bool = False


class ModelSavePreviewOut(ApiModel):
    folder: str
    name: str
    #: 写到那台服务器上的那个文件(目录/文件名)
    saved: str = ""


class ModelLocalNsfwOut(ApiModel):
    """本机识别 NSFW 预览图(ADR 0038 §9):权重下了没有、下的进度,和识别的进度。"""

    #: installed / missing / installing / failed
    status: str
    #: 正在下、下失败时那句话(已经按读的人的语言翻好、填好参数)
    message: str = ""
    #: 权重文件多大(没下时告诉用户要下多少)
    size_bytes: int = 0
    #: 排着队等识别的缩略图
    pending: int = 0
    #: 识别过的(按图的内容记)
    scored: int = 0


class ModelEncoderOut(ApiModel):
    """一个文本编码器是哪一种、常配哪几种底模(ADR 0034 §2 的 2026-10-07 补记)。一个编码器给好几种底模用,所以它不贴底模
    (`family` 空着、`family_source` 是 `not_applicable`),而是说这些。"""

    #: 哪一种(插件起的短名,`t5_xxl`、`qwen3vl_4b`……;工作台按它判合不合节点的 type)。认不出是空串,仍是文本编码器。
    kind: str = ""
    #: 给人看的名字(T5-XXL、Qwen3-VL 4B……)
    label: str = ""
    #: `weights`(从权重的结构认出)或 `filename`(按文件名猜的,不一定准)
    source: str = ""
    #: 常配哪几种底模(底模家族名,和 `family` 同一套;按底模筛时据此一起列出、标「常配」)
    pairs: list[str] = Field(default_factory=list)


class ModelFileOut(ApiModel):
    """那台服务器上的一个模型文件。预览图走宿主的地址(`/model-library/preview`),那一头的地址不出现在这里。"""

    folder: str
    #: 目录内的相对路径(可带子目录;Windows 上的分隔符是反斜杠)。
    name: str
    size: int | None = None
    modified: float | None = None
    #: 推断的底模家族(SDXL、Illustrious、Flux……;认不出是空串)与凭的是什么:`metadata`(文件头里的元数据)、`weights`
    #: (权重的结构:层的名字和尺寸)、`filename`(文件名里的关键词,不一定准)。`not_applicable`:这类文件不讲底模
    #: (文本编码器、放大模型、检测模型……),`family` 是空串,界面写「不适用」而不是「认不出」。
    family: str = ""
    family_source: str = ""
    #: 文本编码器目录里的文件:是哪一种、常配哪几种底模(别的文件没有这一格)。
    encoder: ModelEncoderOut | None = None
    triggers: list[str] = Field(default_factory=list)
    #: `metadata`(作者写的触发词)或 `tags`(训练标签里出现最多的几个,不一定是触发词)。
    triggers_source: str = ""
    title: str = ""
    has_preview: bool = False
    #: 显示的预览图是哪儿的:`server`(那台服务器上的)、`civitai`(别处的示例图,那台服务器上没有)、空串(还没取过)
    preview_origin: str = ""
    #: 显示的那一份是图(`image`)还是视频(`video`:卡片上是第一帧,悬停时静音循环播)
    preview_kind: str = "image"
    used_by: list[ModelLibraryRefOut] = Field(default_factory=list)
    nsfw: ModelNsfwOut = Field(default_factory=ModelNsfwOut)
    source: ModelSourceOut | None = None
    #: 这个文件的文件头那台 ComfyUI 自己也读不了(0 字节、没下完、截断)时是 true:界面在这一项上说「可能没下完或已损坏」,
    #: 别的文件照常列(一个坏文件不拖垮整个模型库)。读得了的是 null。
    broken: bool | None = None


class MissingModelOut(ApiModel):
    """工作流声明了下载地址、这台服务器上又没有的模型。

    `folder` 可能是空串:声明里没写目录、也没能从用它的节点补出来 —— 界面据此说「不知道放哪个目录」,
    不能把这条声明丢掉。`hash` / `hash_type` 是工作流自己声明的哈希(有才带):一键下载时交给插件,下完核对。"""

    folder: str
    name: str
    url: str
    hash: str = ""
    hash_type: str = ""
    workflows: list[ModelLibraryRefOut] = Field(default_factory=list)


class ModelDownloadRouteOut(ApiModel):
    """这台服务器下载走哪条路:`manager` / `local` / `none`,外加一句给人看的说明。"""

    route: str = "none"
    note: str = ""


class ModelLibraryOut(ApiModel):
    folders: list[ModelLibraryFolderOut] = Field(default_factory=list)
    models: list[ModelFileOut] = Field(default_factory=list)
    missing: list[MissingModelOut] = Field(default_factory=list)
    download: ModelDownloadRouteOut = Field(default_factory=ModelDownloadRouteOut)
    #: 这个连接最近的下载任务(在跑的总在里面)。
    downloads: list[JobOut] = Field(default_factory=list)
    preview_tools: ModelPreviewToolsOut = Field(default_factory=ModelPreviewToolsOut)


class ModelTagOut(ApiModel):
    tag: str
    count: int = 0


class ModelDetailOut(ApiModel):
    folder: str
    name: str
    metadata: dict[str, str] = Field(default_factory=dict)
    tags: list[ModelTagOut] = Field(default_factory=list)


class ModelResolveRequest(ApiModel):
    url: str = Field(min_length=1, max_length=4000)


class ModelResolveOut(ApiModel):
    """一个链接指的是什么。`exists`:这个名字在建议的目录里已经有了(不覆盖,界面要求换名)。"""

    source: str = ""
    url: str
    page: str = ""
    filename: str = ""
    size: int | None = None
    folder: str = ""
    family: str = ""
    triggers: list[str] = Field(default_factory=list)
    title: str = ""
    exists: bool = False
    note: str = ""
    #: 下载时会带上那个站的令牌(连接上填了 HuggingFace / Civitai / ModelScope 令牌)。经 ComfyUI-Manager 下载 Civitai 时,
    #: 令牌只能拼进下载地址、留在那台机器的任务记录里;HuggingFace / ModelScope 的带不过去 —— 界面据此在下载框里提醒。
    uses_token: bool = False


class ModelSearchRequest(ApiModel):
    """按文件名找下载地址。`folder`:要放进的模型目录(给了的话,放在这个目录下的候选排在前面)。

    `hash` / `hash_type`:工作流自己声明的哈希(见 `WorkflowMissingModelOut`),有这个就可能把候选认到
    `confirmed`;没有的话插件让那台机器算 SHA256(要 ComfyUI-Custom-Scripts)。"""

    filename: str = Field(min_length=1, max_length=300)
    folder: str = Field(default="", max_length=200)
    hash: str = Field(default="", max_length=200)
    hash_type: str = Field(default="", max_length=40)


class ModelSearchCandidateOut(ApiModel):
    """一个候选文件。`url` 交给 `/model-library/resolve` 正好解析到它;`exact`:文件名和要找的一样(不分大小写),
    别的是近似的(同名不同扩展名、别的精度、名字里含着)。`repo`:HuggingFace / ModelScope 的仓库,Civitai 的模型名。

    `confidence` 是三档:`confirmed`(哈希对上)/ `exact`(文件名一字不差)/ `likely`(去后缀一致 / 名字里含着);
    **`direct` 只有 `confirmed` 才是真** —— 界面据此决定给不给「直接下载」(见 ADR 0038 §9)。"""

    source: str = ""
    repo: str = ""
    title: str = ""
    filename: str
    url: str
    page: str = ""
    size: int | None = None
    base_model: str = ""
    exact: bool = False
    confidence: str = ""
    direct: bool = False
    #: 确认它的那个 SHA256(只有 `confirmed` 才有)。
    sha256: str = ""


class ModelSearchHashOut(ApiModel):
    """这一轮哈希是怎么来的(或为什么没有)。`state`:`matched`(对上了)/ `none`(算出了但没有候选对得上)/
    `unavailable`(没得算,见 `reason`:`no_tools` 没装 ComfyUI-Custom-Scripts、`no_file` 文件还不在那台机器上、
    `no_connection` 没连上那台 ComfyUI)。`note` 是给人看的一句 —— **算不出哈希时必须说清「所以只是同名」**。"""

    state: str = ""
    reason: str = ""
    sha256: str = ""
    note: str = ""


class ModelSearchFailureOut(ApiModel):
    """一个搜不了的站(超时、限流、拒绝):别的站照常交回。"""

    source: str = ""
    message: str


class ModelSearchOut(ApiModel):
    filename: str
    #: 哈希确认过的在前,最多 20 个。
    candidates: list[ModelSearchCandidateOut] = Field(default_factory=list)
    failed: list[ModelSearchFailureOut] = Field(default_factory=list)
    hash: ModelSearchHashOut = Field(default_factory=ModelSearchHashOut)


class ModelDownloadRequest(ApiModel):
    workspace_id: str
    url: str = Field(min_length=1, max_length=4000)
    folder: str = Field(min_length=1, max_length=200)
    filename: str = Field(max_length=300)
    #: 要核对的 SHA256(只有「确认是同一个文件」的来源才带):下完插件再算一遍,对不上就删掉。
    sha256: str = Field(default="", max_length=64)


class ModelPartialRequest(ApiModel):
    """一个模型文件没下完的那一半:问还有多少(续传从多少开始),或者删掉它。

    `url` / `sha256` 是**这一次**要下的那份文件和核对值:插件拿它们和 sidecar 里记的核对,给出 `resumable` ——
    地址或文件变了就不该续。`delete: true` 才真的删(界面上「删除没下完的部分」)。"""

    workspace_id: str
    folder: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=1000)
    url: str = Field(default="", max_length=4000)
    sha256: str = Field(default="", max_length=64)
    delete: bool = False


class ModelPartialOut(ApiModel):
    """没下完的那一半。`downloaded_bytes` / `total_bytes` 未知是 null,不是 0。`resumable` 为真时界面才给
    「继续下载」;`removed` 是这次删除动作是否真的删掉了什么。"""

    folder: str
    name: str
    partial: bool = False
    resumable: bool = False
    downloaded_bytes: int | None = None
    total_bytes: int | None = None
    updated_at: float | None = None
    removed: bool = False


class ModelNodeFolderIn(ApiModel):
    """画布上选中的节点的一格:节点类型 + 输入名。**不带节点上现在选的值** —— 答案只看这两样,在节点上填一个模型、换一个
    type 都不用再问(界面按这两样缓存)。"""

    class_type: str = Field(max_length=200)
    input: str = Field(max_length=200)


class ModelNodeFoldersRequest(ApiModel):
    """工作台的「模型库」面板(ADR 0038 §6):这几格各选的是哪个模型目录的文件。"""

    nodes: list[ModelNodeFolderIn] = Field(max_length=64)


class ModelEncoderRecipeOut(ApiModel):
    """一种 type 配哪几种文本编码器。"""

    #: 在这个 type 的配方里的几种(`ModelEncoderOut.kind`)
    fits: list[str] = Field(default_factory=list)
    #: ComfyUI 认出是这几种之后不看 type、建出来都一样:不算不合
    any_type: list[str] = Field(default_factory=list)


class ModelNodeEncodersOut(ApiModel):
    """选文本编码器的那一格:这种节点**每一种** type 配哪几种编码器。界面照节点上 `type_widget` 那一格现在的值自己挑 ——
    换模型、换 type 都不用再问。"""

    #: 节点上选 type 的那一格;三个、四个文件的加载节点没有 type 可选(ComfyUI 一律建 SD 3 / HiDream 那一路),是 null,
    #: 这时 `by_type` 只有那一项
    type_widget: str | None = None
    #: type → 它的配方。不在里面的 type(更新的 ComfyUI 加的):不排、不标
    by_type: dict[str, ModelEncoderRecipeOut] = Field(default_factory=dict)


class ModelNodeFoldersOut(ApiModel):
    #: 和 `nodes` 一一对应;不是选模型文件的格子是空串
    folders: list[str] = Field(default_factory=list)
    #: 和 `nodes` 一一对应;不是选文本编码器的格子(或插件不说)是 null
    encoders: list[ModelNodeEncodersOut | None] = Field(default_factory=list)


# --- 工作流库(ADR 0035) ---------------------------------------------------

class WorkflowGraphNodeOut(ApiModel):
    """缩略图上的一个节点:位置、大小(工作流里的坐标)、种类(着色用)、是否旁路 / 静音、标题。"""

    x: float
    y: float
    w: float
    h: float
    #: input / model / sampler / text / output / note / missing / other
    role: str = "other"
    muted: bool = False
    title: str = ""


class WorkflowGraphGroupOut(ApiModel):
    x: float
    y: float
    w: float
    h: float
    title: str = ""
    color: str = ""


class WorkflowGraphOut(ApiModel):
    """画缩略图用的图摘要。`links` 是节点下标对;`auto_layout`:图里没有位置(API 格式),位置是插件按依赖自动排的。"""

    nodes: list[WorkflowGraphNodeOut] = Field(default_factory=list)
    links: list[list[int]] = Field(default_factory=list)
    groups: list[WorkflowGraphGroupOut] = Field(default_factory=list)
    auto_layout: bool = False
    #: 节点太多,只画了前一部分
    truncated: bool = False


class WorkflowInputOut(ApiModel):
    """读素材的一格:哪个节点、读什么(image / video / audio)、在生成里当什么用(参考图、首帧……)。"""

    node: str = ""
    title: str = ""
    media: str = ""
    role: str = ""


class WorkflowParameterOut(ApiModel):
    key: str = ""
    title: str = ""
    type: str = ""


class WorkflowOutputOut(ApiModel):
    node: str = ""
    title: str = ""
    media: str = ""


class WorkflowModelRefOut(ApiModel):
    """它用到的一个模型文件,在不在这台服务器上。"""

    folder: str
    name: str
    present: bool = False


class WorkflowNodePackOut(ApiModel):
    """一个节点类型可能出自的节点包:图上自己写着的那条出处(`cnr_id` / `aux_id` / `ver`)优先,Manager 的映射
    只补图上没写的那种。`state` 是 `installed` / `not_installed` / `unknown`(没有 Manager,不知道装没装)。"""

    id: str
    title: str = ""
    installed: bool = False
    #: 装了但被禁用(Manager 的 `enabled`):界面说「去 Manager 启用」,不叫人再装。
    enabled: bool = False
    #: 图上写着 `cnr_id` 还是 `aux_id` 得出的:`registry` / `git`。
    source: str = ""
    page: str = ""
    repository: str = ""
    #: 图上要的那一版(原样);`wanted_is_commit` 为真时它是 git commit,不是版本号(不比较)。
    wanted_version: str = ""
    wanted_is_commit: bool = False
    installed_version: str = ""
    state: str = ""


class WorkflowNodeSpotOut(ApiModel):
    """画布上的一个节点:根图上的(`subgraph` 是空的),或某张子图里的。"""

    node: str
    subgraph: str | None = None
    subgraph_name: str = ""


class WorkflowMissingNodeOut(ApiModel):
    type: str
    #: 图里有几个这种节点
    count: int = 1
    #: 图上写着 `comfy-core`:这是 ComfyUI 的核心节点,缺它 = 这台 ComfyUI 太老,不是要装的节点包。
    core: bool = False
    packs: list[WorkflowNodePackOut] = Field(default_factory=list)
    #: 在画布上的哪几处(「定位」用)。只在看单独一张图(inspect)时有,工作流库的列表里是空的
    spots: list[WorkflowNodeSpotOut] = Field(default_factory=list)


class WorkflowMissingModelOut(ApiModel):
    """缺的、工作流声明了下载地址的模型。`hash` / `hash_type` 是工作流自己声明的哈希(schema 允许、很少写):
    交给「找下载地址」的那一次请求,对上的候选才算 `confirmed`。`folder` 可能是空串:声明里没写目录、
    也没能从用它的节点补出来 —— 界面据此说「不知道放哪个目录」,不能把这条声明丢掉。"""

    folder: str
    name: str
    url: str = ""
    hash: str = ""
    hash_type: str = ""
    #: 画布上哪几个节点填着它,同 WorkflowMissingNodeOut.spots
    spots: list[WorkflowNodeSpotOut] = Field(default_factory=list)


class WorkflowGenerationRefOut(ApiModel):
    """这张工作流在 Mosael 里是哪个生成模型(用它生成要它)。"""

    provider_profile_id: str
    kind: str
    model: str


class WorkflowRecentOutputOut(ApiModel):
    """这张工作流在这个工作区里的一份产出(用它生成的、当工具跑的,一批出的每一张都算)。`nsfw` 和模型预览图同一套判断:
    手动标的压过本机识别;`flagged` 为真时界面按「NSFW 预览」那组设置处理。"""

    asset_id: str
    #: 素材种类:image / video / audio(别的照样交出,界面当文件)
    kind: str = ""
    created_at: datetime
    nsfw: ModelNsfwOut = Field(default_factory=ModelNsfwOut)


class WorkflowRecentOutputsOut(ApiModel):
    """详情里那一组:新的在前,最多 server_workflows.RECENT_OUTPUTS 份;`more` 是更早的还有(在素材库里)。"""

    outputs: list[WorkflowRecentOutputOut] = Field(default_factory=list)
    more: bool = False


class WorkflowOutputNsfwRequest(ApiModel):
    workspace_id: str = Field(min_length=1, max_length=64)
    asset_id: str = Field(min_length=1, max_length=64)
    #: true / false:手动标成是 / 不是;null:去掉手动标记,回到本机识别
    nsfw: bool | None = None


class WorkflowUseOut(ApiModel):
    """Mosael 里选了它的一处:工作流(节点)或画板(格子)。"""

    kind: Literal["workflow", "board"]
    id: str
    name: str


class WorkflowAppItemOut(ApiModel):
    """工作流文件里一张表单的一项(ADR 0038 §2):节点上的一格,或图级的种子 / 尺寸 / 跑几遍(`node` 是空串)。"""

    #: `<节点 id>.<输入名>`,图级的项就是它的名字(seed / size / runs)
    key: str
    node: str = ""
    input: str
    #: 作者起的名字;空串 = 用这一项自己的名字
    label: str = ""
    #: 它在表单上叫什么(作者起的,没起就是这一项自己的名字,按看的人的语言);对不上的项没有
    title: str = ""
    #: 文字项写成宿主的提示词 / 反向提示词
    main: bool = False
    #: 只许从这几项里挑;没收窄是 None
    choices: list[str] | None = None
    #: 对不上的原因(节点不在会跑的那部分图里了、被拉成了连线、可选值不在下拉里了……);空串 = 有效
    problem: str = ""


class WorkflowFormOut(ApiModel):
    """工作流文件里的一张表单(ADR 0045:表单是工作流的一个入口)。"""

    #: 表单 id(1–8 位小写字母和数字,只在这张工作流里唯一;上一版改写过来的那张是 `app`)
    id: str
    #: 标题;空串 = 没起(界面写「未命名表单」)
    title: str = ""
    description: str = ""
    items: list[WorkflowAppItemOut] = Field(default_factory=list)
    #: 有效的有几项
    fields: int = 0
    #: 对不上的有几项
    invalid: int = 0
    #: 这张表单的模型 id(`<路径>#<表单 id>`)和工具名:删之前数「Mosael 里有几处在用它」用;说不出来是空串
    model: str = ""
    tool: str = ""


class WorkflowAppSummaryOut(ApiModel):
    """一张工作流的表单:有没有标记、版本认不认(能不能升级)、每张表单、标成结果的节点。"""

    #: none(没有 Mosael 的标记)/ ok / unsupported(版本不是这一版插件认的,按「没有表单」处理)
    status: Literal["none", "ok", "unsupported"] = "none"
    #: unsupported 时文件里写的版本
    version: str = ""
    #: 是上一版的标记、能改写过来(工作流库里「查看并升级」);更新的版本只能升级插件
    upgradable: bool = False
    #: 每张表单,按要列出来的顺序
    forms: list[WorkflowFormOut] = Field(default_factory=list)
    #: 标成结果的输出节点(「以后只要这张」,按工作流记,不按表单)
    results: list[str] = Field(default_factory=list)
    #: 对不上的有几项(各张表单的,加上标成结果、却不再交出东西的节点)
    invalid: int = 0
    #: 对不上任何一张表单的标记有几处(节点上指着不在的表单、重复或不合规的表单 id;下次保存时清掉)
    stray: int = 0
    #: 「在画板上用」(ADR 0109):标了的,它的入口在创意画板上(有表单的是每张表单,没有表单的是完整工作流)
    board: bool = False


class WorkflowFileOut(ApiModel):
    """那台服务器上存着的一张工作流。"""

    #: 相对 workflows/ 的路径(可带子目录,`/` 分隔)
    path: str
    label: str
    #: 子目录;在 workflows/ 根上是空串
    folder: str = ""
    size: int | None = None
    #: 秒
    modified: float | None = None
    #: image / video / audio;认不出(转不过来、只交出文字)是空串
    kind: str = ""
    #: 转不过来的原因;空串 = 没问题
    problem: str = ""
    node_count: int = 0
    graph: WorkflowGraphOut = Field(default_factory=WorkflowGraphOut)
    inputs: list[WorkflowInputOut] = Field(default_factory=list)
    parameters: list[WorkflowParameterOut] = Field(default_factory=list)
    outputs: list[WorkflowOutputOut] = Field(default_factory=list)
    models: list[WorkflowModelRefOut] = Field(default_factory=list)
    missing_nodes: list[WorkflowMissingNodeOut] = Field(default_factory=list)
    missing_models: list[WorkflowMissingModelOut] = Field(default_factory=list)
    generation: WorkflowGenerationRefOut | None = None
    #: 这个工作区里最近一次用它生成的产出
    #: 最近的那一份产出(大卡片上那一张)
    last_output: WorkflowRecentOutputOut | None = None
    #: 这个工作区里选了它的工作流节点、画板格子
    used_by: list[WorkflowUseOut] = Field(default_factory=list)
    #: 它的表单(ADR 0038、0045);插件没说(转不过来的那几张)是 None。上面的 inputs / parameters 说的是完整工作流
    app: WorkflowAppSummaryOut | None = None


class WorkflowFillableOut(ApiModel):
    """一张工作流**能填的一项**(ADR 0038 §1,插件的 `items`):应用表单编辑器从这里挑。"""

    key: str
    #: 节点 id;图级的项(seed / size / runs)是空串
    node: str = ""
    input: str
    #: text / media / model / number / choice / toggle / seed / size / runs
    kind: Literal["text", "media", "model", "number", "choice", "toggle", "seed", "size", "runs"]
    #: 人话名字:插件交回一对语言,宿主**按看的人的语言挑好的一句**(见 app/domain/server_workflows._picked)。
    #: 名字在边界上就是一句 —— 「带着语言表透到前端去挑」那一套维护者撤掉了(「为了 ComfyUI 和 Mosael 的语言不匹配
    #: 问题特地兼容做一套方案是不合理的」),搜索、撞名、显示都读这一句
    title: str = ""
    #: 用户给节点起的名字;没起是空串
    node_title: str = ""
    #: 节点给人看的名字(用户起的标题,没起就是 ComfyUI 给这类节点的名字,按看的人的语言);图级的项没有节点,是空串
    node_label: str = ""
    #: ComfyUI 给这一格的说明(按看的人的语言);没有是空串
    hint: str = ""
    #: 节点类名:只给排错的悬停说明用,界面上不当名字
    class_type: str = ""
    #: 常用的(缺省表单里摆在第一屏的)
    common: bool = False
    #: 文字项:prompt / negative(认出来的提示词格);素材项:素材角色(reference_image、first_frame……)
    role: str = ""
    #: 素材项:image / mask / video / audio
    media: str = ""
    #: 选模型文件的项:模型目录(checkpoints、loras……)
    folder: str = ""
    #: 这一项在「蒙版属性」那一组里排第几位(1 起数,按沿 MASK 这条线的先后:来源 → 蒙版运算 → 送给采样器);
    #: 0 / 不带 = 不在这条路上(ADR 0056 第一步)。给的是位置不是一个是非:能填的项本身的顺序是常用程度,
    #: 不是这条线的先后,而那一组要按沿线摆。
    mask_property: int | None = None
    #: 能不能放进应用表单:根图上的节点和子图里面的节点(写法 `105:9`)都能;插件说不能的(那份子图在这张图里用了不止
    #: 一处,里面的节点指不明是哪一处)在这里是 False
    exposable: bool = True
    #: 放不进表单时的那句悬停说明(为什么、该怎么办,按看的人的语言挑好);能填的是空串
    unexposable_reason: str = ""
    #: 它进参数表时的 JSON Schema 片段(和生成目录同一套规整);读素材的项没有
    spec: dict[str, Any] | None = None


class WorkflowAppOutputOut(ApiModel):
    """交回结果的一个输出节点(标「以后只要这张」用)。"""

    node: str = ""
    title: str = ""
    #: 给人看的节点名(用户起的标题,没起就是 ComfyUI 给这类节点的名字,按看的人的语言)
    label: str = ""
    class_type: str = ""
    media: str = ""


class WorkflowAppOut(ApiModel):
    """一张工作流的应用表单,给编辑器:全部能填的项、交回结果的输出节点、文件里的标记、读到时的改动时间。"""

    path: str
    #: 读到它时的改动时间(秒):存的时候带回来,那台机器上在这之间被改过就不写
    modified: float | None = None
    kind: str = ""
    #: API 格式的文件放不了标记
    editable: bool = False
    items: list[WorkflowFillableOut] = Field(default_factory=list)
    outputs: list[WorkflowAppOutputOut] = Field(default_factory=list)
    #: 节点号 → 给人看的节点名(和表单项、「结果取自」同一种叫法):工作台「运行与结果」说正在跑哪个、产出来自哪个
    names: dict[str, str] = Field(default_factory=dict)
    app: WorkflowAppSummaryOut = Field(default_factory=WorkflowAppSummaryOut)


class WorkflowAppItemIn(ApiModel):
    """要写进去的一项:顺序就是表单上的顺序。"""

    #: 根图上的节点 id;图级的项(seed / size / runs)不给
    node: str = Field(default="", max_length=20)
    input: str = Field(min_length=1, max_length=200)
    label: str = Field(default="", max_length=120)
    main: bool = False
    choices: list[str] | None = Field(default=None, max_length=1000)


class WorkflowFormIn(ApiModel):
    """要写进去的一张表单。"""

    #: 已有的表单带着它的 id;新表单不给(插件起 id)
    id: str = Field(default="", max_length=8)
    title: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=1000)
    items: list[WorkflowAppItemIn] = Field(default_factory=list, max_length=200)


class WorkflowAnnotateRequest(ApiModel):
    """改一张工作流的表单和结果标记(只改 `mosael` 那几处,覆盖写)。"""

    path: str = Field(min_length=1, max_length=500)
    #: 读到它时的改动时间(`GET …/workflow-library/app` 给的):对不上就不写,回 409
    modified: float
    #: **全部**表单,按要列出来的顺序(编辑器每次交全部);空列表 = 一张都不要
    forms: list[WorkflowFormIn] = Field(default_factory=list, max_length=20)
    #: 标成结果的输出节点
    results: list[str] = Field(default_factory=list, max_length=64)
    #: 「在画板上用」(ADR 0109):这张工作流的入口要不要上创意画板。没给就照文件原来的
    board: bool | None = None


class WorkflowAnnotateOut(ApiModel):
    path: str
    #: 写完之后的改动时间:接着改用它
    modified: float | None = None


class WorkflowCanvasRequest(ApiModel):
    """工作台画布上现在这张(界面格式,含没存的改动;主进程的桥从内嵌的 ComfyUI 里导出来)。"""

    content: dict[str, Any]
    #: 画布开的是哪张(相对 workflows/ 的路径;新建还没存的是空串):插件据此说出每张表单的模型 id 和工具名
    path: str = Field(default="", max_length=500)


class WorkflowCanvasMarksRequest(ApiModel):
    """表单和结果标记写进画布要改成的样子(工作台的「表单」页签、「以后只要这张」;不写文件)。"""

    content: dict[str, Any]
    #: **全部**表单(没给 id 的是新表单);空列表 = 一张都不要
    forms: list[WorkflowFormIn] = Field(default_factory=list, max_length=20)
    results: list[str] = Field(default_factory=list, max_length=64)


class WorkflowUpgradeItemIn(ApiModel):
    """要升级的一张:路径和列表里读到的改动时间(那台机器上在这之后改过就跳过)。"""

    path: str = Field(min_length=1, max_length=500)
    modified: float | None = None


class WorkflowUpgradeMarksRequest(ApiModel):
    """把上一版格式的表单标记改写成这一版(ADR 0045 §7「查看并升级」):只改每张里的 `mosael` 标记。"""

    paths: list[WorkflowUpgradeItemIn] = Field(min_length=1, max_length=1000)


class WorkflowUpgradeFailureOut(ApiModel):
    path: str
    reason: str = ""


class WorkflowUpgradeMarksOut(ApiModel):
    upgraded: list[str] = Field(default_factory=list)
    #: 在 ComfyUI 里刚改过的:没动,重新打开工作流库再升级
    stale: list[str] = Field(default_factory=list)
    #: 已经不是上一版的:不用改
    skipped: list[str] = Field(default_factory=list)
    #: 已经不在了的
    gone: list[str] = Field(default_factory=list)
    failed: list[WorkflowUpgradeFailureOut] = Field(default_factory=list)


class WorkflowFormUseOut(ApiModel):
    """一张表单在这个工作区里的一处用法(删之前说给作者听)。"""

    #: board / workflow / session(AI Studio 的生成会话)/ task(定时任务)/ default(问的这个人设置里的默认模型;id、name
    #: 是那种能力:image / video / audio……)
    kind: Literal["board", "workflow", "session", "task", "default"]
    id: str
    name: str = ""
    #: 那一处里有几格 / 几个节点用着它
    count: int = 1


class WorkflowFormUsagesOut(ApiModel):
    uses: list[WorkflowFormUseOut] = Field(default_factory=list)


class WorkflowCanvasMarksOut(ApiModel):
    """画布上每个带标记的根图节点要有的 `properties.mosael`(别的节点上的去掉),和图上的 `extra.mosael`(null = 去掉)。"""

    nodes: dict[str, dict[str, Any]] = Field(default_factory=dict)
    extra: dict[str, Any] | None = None


class WorkflowCanvasRunRequest(ApiModel):
    """工作台的「运行」(ADR 0038 §6):跑画布上现在这张。模型是 `path` 那张工作流,图放在任务的载荷里。"""

    workspace_id: str
    project_id: str | None = None
    path: str = Field(min_length=1, max_length=500)
    #: 前端 `graphToPrompt` 的 `output`(API 格式)
    prompt: dict[str, Any]
    #: 前端 `graphToPrompt` 的 `workflow`(界面格式):带进产出的元数据,拖回 ComfyUI 有布局
    workflow: dict[str, Any] | None = None
    #: 前端的 clientId:画布上照常亮起正在跑的节点
    client_id: str = Field(default="", max_length=100)


class WorkflowOtherFileOut(ApiModel):
    """workflows/ 里不是工作流的文件(拷进去的压缩包),和它为什么用不了。"""

    path: str
    reason: str = ""


class WorkflowTrashedOut(ApiModel):
    """回收目录里的一张(ADR 0035 §3)。"""

    path: str
    #: 原来在 workflows/ 里的相对路径
    original: str
    label: str
    deleted_at: float | None = None


class WorkflowManagerOut(ApiModel):
    #: ComfyUI-Manager 的版本;没装是空串
    version: str = ""


class WorkflowEditorOut(ApiModel):
    """「在编辑器里打开」开哪里:`kind` 决定界面怎么打开那一张(`comfyui`:桌面版在内嵌浏览器里经前端打开),`url` 是
    那台服务器的网页界面(只会是 http(s))。"""

    kind: str
    url: str


class WorkflowLibraryOut(ApiModel):
    workflows: list[WorkflowFileOut] = Field(default_factory=list)
    #: workflows/ 里的子目录(相对 workflows/,按名字排,各级上级都在):左边那一列的文件夹树;空的也在
    folders: list[str] = Field(default_factory=list)
    others: list[WorkflowOtherFileOut] = Field(default_factory=list)
    trash: list[WorkflowTrashedOut] = Field(default_factory=list)
    manager: WorkflowManagerOut = Field(default_factory=WorkflowManagerOut)
    #: 插件没报编辑器、或者报的不像样就没有 —— 界面不出「在编辑器里打开」
    editor: WorkflowEditorOut | None = None
    #: 这个连接最近的几次装节点包(在跑的总在里面)
    installs: list[JobOut] = Field(default_factory=list)


class WorkflowLibraryImportRequest(ApiModel):
    """要导入的东西,只给一样:一段文字(JSON 原文或一个链接)、一个文件(base64,带上文件名)、一个链接。"""

    text: str = ""
    data: str = ""
    filename: str = ""
    url: str = ""


class WorkflowLibraryImportOut(ApiModel):
    """导入前的预览:换成界面格式的那张图,和列出来的每一张同一套描述。"""

    #: 原来是界面格式还是 API 格式(API 格式没有布局,位置是自动排的)
    format: Literal["ui", "api"]
    #: 从哪儿认出来的:JSON 原文、PNG / WebP 里嵌的、压缩包里的、链接取回的
    source: Literal["json", "png", "webp", "zip", "url"]
    #: 要存进去的那张(界面格式,新的图 id)
    workflow: dict[str, Any]
    #: 插件建议的路径(不撞名);空 = 界面自己给一个
    suggested_path: str = ""
    #: 要告诉人的话(自动排的位置、压缩包里另外几张)
    notes: list[str] = Field(default_factory=list)
    kind: str = ""
    problem: str = ""
    node_count: int = 0
    graph: WorkflowGraphOut = Field(default_factory=WorkflowGraphOut)
    inputs: list[WorkflowInputOut] = Field(default_factory=list)
    parameters: list[WorkflowParameterOut] = Field(default_factory=list)
    outputs: list[WorkflowOutputOut] = Field(default_factory=list)
    models: list[WorkflowModelRefOut] = Field(default_factory=list)
    missing_nodes: list[WorkflowMissingNodeOut] = Field(default_factory=list)
    missing_models: list[WorkflowMissingModelOut] = Field(default_factory=list)


class WorkflowBundleInstallRequest(ApiModel):
    #: 只写用户选中的这几张;插件按清单里的 file 名校验，别的一律不碰。
    files: list[str] = Field(min_length=1)
    #: 写进 workflows/ 下的哪个文件夹;空 = 清单里的默认目录。
    folder: str = Field(default="", max_length=400)
    #: 用插件里的新版覆盖选中的已有文件。界面上必须先确认：会盖掉用户在那台 ComfyUI 里改过的内容。
    overwrite: bool = False


class WorkflowLibrarySaveRequest(ApiModel):
    path: str
    #: 界面格式的工作流
    content: dict[str, Any]


class WorkflowInstallNodesRequest(ApiModel):
    workspace_id: str
    #: 节点包:Manager 映射里的那个 id(registry 的包名,或只在 git 上的仓库地址)
    packs: list[str]
    #: 图上写着要哪一版(semver):包 id → 版本,装的时候交给 Manager,不再一律 `latest`。没有的不传。
    versions: dict[str, str] = Field(default_factory=dict)


class WorkflowRebootOut(ApiModel):
    #: 等到它重新起来了
    back: bool


class WorkflowContentOut(ApiModel):
    path: str
    content: dict


class WorkflowCopyRequest(ApiModel):
    path: str = Field(min_length=1, max_length=500)
    new_path: str = Field(min_length=1, max_length=500)


class WorkflowRenameRequest(ApiModel):
    path: str = Field(min_length=1, max_length=500)
    new_path: str = Field(min_length=1, max_length=500)


class WorkflowTrashRequest(ApiModel):
    path: str = Field(min_length=1, max_length=500)


class WorkflowRestoreRequest(ApiModel):
    path: str = Field(min_length=1, max_length=600)
    #: 原处被占了时换的名字;不给就回原处
    new_path: str = Field(default="", max_length=500)


class WorkflowFolderRequest(ApiModel):
    #: 相对 workflows/ 的文件夹路径(可以带上级:`人像/草稿`)
    path: str = Field(min_length=1, max_length=400)


class WorkflowFolderRenameRequest(ApiModel):
    path: str = Field(min_length=1, max_length=400)
    #: 新的路径:换了最后一段是改名,换了上级是挪到别的文件夹里
    new_path: str = Field(min_length=1, max_length=400)


class WorkflowPathOut(ApiModel):
    """改完之后它在哪(复制、改名、恢复是 workflows/ 里的路径,删除是回收目录里的路径)。"""

    path: str


class PluginReachabilityOut(ApiModel):
    """这个连接背后的服务现在通不通(见 domain/plugins/reachability)。`address` 是探的那个地址,没写地址时为空串。"""

    reachable: bool
    address: str
