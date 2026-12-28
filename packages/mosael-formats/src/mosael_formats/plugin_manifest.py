"""插件清单(`mosael.plugin.json`)的解析与校验:文件里写的形状 → 代码里用的形状。

**桌面后端和社区服务过的是这同一份**(ADR 0026):用户点「从文件安装」时的清单校验,和社区收到一个
插件包时的上架校验,是同一个 `parse`。社区上能上架的,装得上;装不上的,上不了架。
桌面后端的 `app.domain.plugins.manifest` 只是把这里的名字接过去,再加上跟它的数据库有关的那一点。

以前 manifest 的字段是被各处直接 `.get()` 出来的,于是同一个 `tools` 字段在三个地方有三种
语义(进程插件的完整声明 / MCP 插件的白名单 / MCP 插件的覆盖层),读的人得先知道 `kind`
才能理解它。这里把"文件长什么样"收成一个函数,别处只认下面这几个规整过的结构。

**这里只认当前形状**。老写法由升级链(plugin_manifest_upgrade)改写成新写法 —— 桌面端扫描时就地写回、
装包时先升再解析,兼容负担只在升级那一刻付一次。读取路径里的
`if 老写法 elif 新写法` 是永久的税 —— 每加一个字段都要想"另一种形状下它在哪",而两条分支里
总有一条平时没人走、坏了也没人发现。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from collections.abc import Callable
from typing import Any

from mosael_formats.effects import EFFECTS
from mosael_formats.i18n import FormatError, pick_text
from mosael_formats.plugin_env import PACKAGE_SOURCE_ENV, is_reserved

#: 清单的规范文件名。一个插件目录一份清单,一个名字。
MANIFEST_FILENAME = "mosael.plugin.json"

#: 配置项 / 凭据项的键。同时是 `${...}` 占位符的名字,也是进程插件的环境变量名(大写化)。
KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

#: 插件 id。它同时是**插件目录名**(`<插件目录>/<id>`,见 registry.install_archive)、持久目录名、
#: 节点类型的一段(`plugin.<id>.<工具>`)和生成连接 vendor 的一段(`plugin:<id>`)。
#:
#: 此前只要求「非空字符串」。而 id 来自压缩包里的清单 —— 写成 `"../../Documents"` 的包装的时候会被
#: 搬到插件目录**之外**,「更新」时还会先把那个目录整个 rmtree 掉。首字符必须是字母或数字(挡住
#: `.` / `..`),其后只收字母、数字和 `._-`(没有路径分隔符);长度和库里那一列(String(160))一致。
PLUGIN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,159}$")

#: 工具名。它要进节点类型 `plugin.<包>.<工具>`(按**最后一个**点切,所以不能有点)和智能体的函数名
#: (各家只收 `[A-Za-z0-9_-]`)。清单里声明的和运行时报出的(dynamic_tools)是同一条规矩。
TOOL_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")

#: 配置项的类型。`json` / `code` 是**一段代码**:界面给代码编辑器(不是一个多行文本框),`json` 保存前
#: 必须能解析(错在第几行第几列当场说)。值照旧存成字符串 —— 插件拿到的就是它粘进去的那一段原文,
#: 自己解析;存成解析后的对象会让「原文里的注释、键的顺序、缩进」在一次保存之后悄悄变样。
FIELD_TYPES = ("string", "enum", "number", "boolean", "json", "code")
#: 代码类的配置项。
CODE_FIELD_TYPES = ("json", "code")

#: 插件能替宿主做成的事里,**只给宿主调**的那几项(见 docs/adr/0020)。
#:
#: `public_url` 不在里面:对象存储的上传工具本身就是个正经工具,智能体和工作流也该调得到。
#: `generation` 在:认领它的那个工具说的是一套流式协议(进度、回执、取消),不是一次普通调用 ——
#: 让智能体直接调它,等于留一条绕开生成任务、用量台账和回执的后门(和 `internal: true` 同一个理由,
#: 这里由能力本身决定,作者不必再写一遍)。
GENERATION = "generation"
#: `tools`:**运行时报出工具清单**(见 domain/plugins/dynamic_tools)。认领它的那个工具只回答「我这个连接此刻
#: 有哪些工具」,本身不是给智能体调的。
TOOLS = "tools"
#: `document_parse`:**把一份文档解析成 Markdown**(ADR 0031)。认领它的工具由宿主在解析任务里调(收一份文件、
#: 边跑边报进度、交回 Markdown 和图片),智能体读文档走宿主的 read_document,不直接调它 —— 和生成同一个理由。
DOCUMENT_PARSE = "document_parse"
#: `subject_detect`:在一份图片 / 视频素材里定位主体(框、中心、置信度)。认领的工具收一份素材、交回归一化半画幅坐标;
#: 宿主走 `locate_subjects` 调它,模型文件由模型库或插件自己的工具管理。
SUBJECT_DETECT = "subject_detect"
#: `audio_denoise` / `audio_separation`:给一段音频降噪 / 拆成人声和背景音(ADR 0032 第二步)。认领的工具收一份音频文件、
#: 交回处理好的文件,宿主负责抽音轨、放回视频、登记成新素材 —— 工作流节点、画板、智能体都能点名这一家,但经宿主调。
AUDIO_DENOISE = "audio_denoise"
AUDIO_SEPARATION = "audio_separation"
#: `transcription`:把一段语音转成带时间的逐字稿(ADR 0032 第三步)。认领的工具收一份 16k 单声道 wav,交回分段
#: (起止时间、文字,可带说话人和词级时间);宿主负责抽音轨、落成逐字稿、听写时拼成一句话。
TRANSCRIPTION = "transcription"
#: `translation`:把一批文字译成目标语言(ADR 0032 第三步)。认领的工具收一批句子、交回同样条数的译文;字幕轨的
#: 分批、边翻边写回、记账都是宿主的事。
TRANSLATION = "translation"
#: 网页检索：收查询词和结果条数，返回标题、外链和摘要。
WEB_SEARCH = "web_search"
#: `speech`:用一个音色把一段文字念出来(ADR 0032 第四步)。认领的工具按 `op` 回答两件事:有哪些音色、念一句;
#: 登记成素材、贴到时间线、字幕逐句配音的对齐都是宿主的事。
SPEECH = "speech"
#: `model_library`:**这个连接上有哪些模型文件**(ADR 0034)。认领它的工具按 `op` 回答:列出全部模型文件(`library`)、
#: 一个文件的完整元数据(`detail`)、一个链接指的是什么(`resolve`)、把它下到那台服务器上(`download`,流式)。
#: 列表、预览图、下载任务都在宿主的「模型库」里,不是给智能体调的。
MODEL_LIBRARY = "model_library"
#: `workflow_library`:**这个连接上存着哪些工作流**(ADR 0035)。认领它的工具按 `op` 回答:列出全部工作流(`workflows`,
#: 连同画缩略图的图摘要、识别出的输入 / 参数 / 输出、缺的节点和模型)、一张的原文(`workflow`),并替宿主改那台机器上的
#: 工作流文件(`copy_workflow` / `rename_workflow` / `trash_workflow` / `restore_workflow`,不覆盖、删除进回收目录)。
#: 都在宿主的「工作流库」里,不是给智能体调的。
WORKFLOW_LIBRARY = "workflow_library"
#: `reference_library`:**只读的外部参考图集**(ADR 0091 §3)。认领它的工具按 `op` 回答目录、搜索、条目详情,
#: 并在用户点「用这一张」时把原图交到暂存目录。浏览只拉缩略图,取用是单条、由人发起。
REFERENCE_LIBRARY = "reference_library"
#: **目录类能力**(ADR 0033 §1):认领它们的工具回答「这个连接有哪些模型 / 哪些工具 / 哪些模型文件 / 哪些工作流」,本身不是
#: 一次能交给人的调用 —— 模型、工具、模型库、工作流库各自出现在该出现的地方。只有它们的工具不进工具表。
CATALOG_CAPABILITIES = frozenset({GENERATION, TOOLS, MODEL_LIBRARY, WORKFLOW_LIBRARY, REFERENCE_LIBRARY})
#: **调用类能力**:认领它们的工具是一个普通工具,智能体、工作流、画板照样点得到;能力只是加在它上面的一份契约
#: (`CALL_CONTRACTS`),宿主自己的入口(文档「重新解析」、降噪按钮……)调的也是它。
CALL_CAPABILITIES = frozenset({DOCUMENT_PARSE, SUBJECT_DETECT, AUDIO_DENOISE, AUDIO_SEPARATION, TRANSCRIPTION, TRANSLATION, SPEECH, WEB_SEARCH})
#: 由某一个工具认领的能力(两类合起来):只能是进程插件、恰好一个工具认领。
CLAIMED_CAPABILITIES = CATALOG_CAPABILITIES | CALL_CAPABILITIES

#: 本机服务的 key(ADR 0041):宿主按它找清单里的那一条、记在连接的本机服务上。小写字母开头,只用小写字母、数字和 `_` `-`。
SERVICE_KEY_RE = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")
#: 本机服务的地址写进连接配置的**这一格**(ADR 0041 §1):插件、工作台、模型库、工作流库读的都是它,一行都不用改 ——
#: 所以声明了服务的插件,`instance.config` 里必须有一格叫这个名字的文本配置。
SERVICE_ADDRESS_FIELD = "server_url"

#: 清单 `summary`(一句话说清这个插件是干嘛的)最长多少字。它排在卡片和详情页头上、名字下面,两行放得下;
#: 写成一段介绍的话卡片只剩省略号,详情页头被撑成一大块 —— 长的介绍归第一条工具集的 `description`。
SUMMARY_MAX_CHARS = 140

#: 清单 `generation_noun`(替宿主做生成的插件交出来的那一类东西叫什么)最长多少字。它进标题、按钮、搜索框
#: (「刷新工作流」「搜 28 个工作流」),是一个词,不是一句话。
GENERATION_NOUN_MAX_CHARS = 16

#: 素材入参的 `format`(宿主把素材换成暂存目录里的一份副本交给插件,见 backend 的 plugins/inputs)。
ASSET_FORMAT = "asset"
#: 素材入参上可选的 `x-audio`:宿主先把声音抽成 wav 再给 —— `original` 保留原采样率和声道(要进成片的:降噪、分离),
#: `speech` 是 16k 单声道(识别模型的输入)。
AUDIO_PREPARES = frozenset({"original", "speech"})

#: 调用类能力的契约:认领它的工具**必须**有的入参。`asset` 的还要标 `format: asset` 与 `x-media`(至少含这几种);
#: 有 `x-audio` 的要写成这一种。其余入参随插件,出参见 docs/PLUGIN_MANIFEST.md 的「能力」一节。
CALL_CONTRACTS: dict[str, dict[str, dict[str, Any]]] = {
    DOCUMENT_PARSE: {"file": {"asset": ("document",)}},
    SUBJECT_DETECT: {"file": {"asset": ("image", "video")}},
    AUDIO_DENOISE: {"file": {"asset": ("audio", "video"), "audio": "original"}},
    AUDIO_SEPARATION: {"file": {"asset": ("audio", "video"), "audio": "original"}},
    TRANSCRIPTION: {"file": {"asset": ("audio", "video"), "audio": "speech"}},
    WEB_SEARCH: {"query": {"type": "string"}, "count": {"type": "integer"}},
    TRANSLATION: {"texts": {"type": "array"}, "target": {"type": "string"}},
    SPEECH: {"op": {"type": "string"}},
}


def text_of(value: Any, locale: str | None = None, *, author_locale: str = "") -> str:
    """清单里一段**给人看的文字**。既可以是普通字符串,也可以是按语言分的对象:

        "label": "起始目录"
        "label": { "zh": "起始目录", "en": "Start directory" }

    **翻译贴着它翻译的那个东西写**,不放在清单顶上的一张 `{"config.X.label": …}` 表里 ——
    那种表的键要和别处对得上,而对不上时不会报错,只会让那一条永远显示原文。这个项目在
    「手抄一张表」上栽过好几次。

    挑法见 `mosael_formats.i18n.pick_text`(内置模板的节点名走同一个:两边都是"数据自带的文案")。
    """
    return pick_text(value, locale, author_locale=author_locale)


def _humanized_tool_name(name: str) -> str:
    """最后一道展示兜底(`fetch_one_video` → `Fetch one video`);稳定的调用名仍原样留在 ``name``。"""
    words = " ".join(name.replace("-", "_").split("_")).strip()
    return words[:1].upper() + words[1:] if words else name


def tool_label(tool: dict[str, Any], override_label: str = "") -> str:
    """插件工具**叫什么** —— 插件页、智能体、工作流节点、画板「添加」读的都是这一个。

    依次:清单 `overrides` 里改的名字 → 工具自己的 `title` / `label`(可以按语言分)→ `node` 块的
    `label` → 按调用名人性化。**从不拿说明顶替名字。** 此前没写名字的工具会退到「说明的第一行」,
    于是画板菜单上有一行叫「把桶里的一个对象拉回素材库。**交回的是地…」—— 连着 markdown 记号,
    底下的说明行又把同一句念一遍。说明是说明,名字没写就老老实实用调用名,缺名字由清单的棘轮挡住
    (tests/test_plugin_tool_labels.py)。
    """
    node = tool.get("node") if isinstance(tool.get("node"), dict) else {}
    return (
        override_label.strip()
        or text_of(tool.get("title")).strip()
        or text_of(tool.get("label")).strip()
        or text_of(node.get("label")).strip()
        or _humanized_tool_name(str(tool.get("name") or ""))
    )


@dataclass(frozen=True)
class Field:
    """一个配置项或凭据项。凭据只是「secret=True 的配置」—— 差别在控件和回显,不在语义。"""

    key: str
    label: str
    type: str = "string"
    help: str = ""
    required: bool = True
    secret: bool = False
    options: list[dict[str, str]] = field(default_factory=list)
    default: str = ""
    #: 多行文本。只对 `string` 有意义:单行框装一份几百行的东西,用户看到的只是它的第一行。
    #: 一段 JSON、一段脚本不要用它 —— 用 `type: "json"` / `type: "code"`,那两种有代码编辑器和校验。
    multiline: bool = False
    #: `code` 的语言(`python` / `yaml` / …),决定编辑器按什么高亮;`json` 固定是 json。
    language: str = ""

    def option_label(self, value: str) -> str:
        for option in self.options:
            if option["value"] == value:
                return option["label"]
        return value


@dataclass(frozen=True)
class Runtime:
    kind: str = "process"  # "process" | "mcp"
    entry: str = ""
    transport: str = "stdio"
    command: str = ""
    args: list[str] = field(default_factory=list)
    url: str = ""
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class OAuthSpec:
    """插件自己去走一次 OAuth,而不是让用户手抄 refresh_token。

    **这些字段是插件作者声明的,不是我们猜的。** 每家的授权端点、参数名、返回体都不一样,
    而我们既不认识百度网盘也不认识下一个 —— 作者知道,所以由清单说。

    `client_id_field` / `client_secret_field` 指向**已有的凭据键**:AppKey 和 SecretKey 本来
    就要用户去开放平台注册,那一步替代不了。能替代的是后面那一段 —— 拼授权链接、拿 code
    换 token、把 token 存回哪几个键,这些是纯机械的,却正是最容易抄错的部分。

    `stores` 把令牌响应里的字段映射到凭据键(`{"refresh_token": "REFRESH_TOKEN"}`):
    响应里叫什么由对方定,存进哪个键由插件定,两边都不该由我们写死。
    """

    authorize_url: str = ""
    token_url: str = ""
    client_id_field: str = ""
    client_secret_field: str = ""
    scope: str = ""
    #: 重定向地址。`oob` = 对方把授权码显示出来让人贴回来(百度网盘等支持)。
    redirect_uri: str = "oob"
    #: 令牌响应字段 → 凭据键。
    stores: dict[str, str] = field(default_factory=dict)

    @property
    def usable(self) -> bool:
        return bool(self.authorize_url and self.token_url and self.client_id_field and self.stores)


@dataclass(frozen=True)
class ToolOverride:
    label: str = ""
    description: str = ""
    read_only: bool = False
    #: 覆盖这个工具的后果(见 domain/effects)。空 = 不覆盖。MCP 插件只能在这里写 —— 它的清单是从服务拉的。
    effects: str = ""
    node: dict[str, Any] | None = None
    #: 只给宿主自己的适配层调(比如 3D 场景与 Blender 的互通),**不暴露给智能体和工作流**。
    #: 用在「插件自带一个不经确认的原始入口、而 Mosael 已经有带确认卡的同一能力」时 ——
    #: 两条路并存,不经确认的那条就是绕开确认的后门。
    internal: bool = False


@dataclass(frozen=True)
class Service:
    """插件声明的一种**本机服务**(ADR 0041):一个要一直开着的进程,由宿主替它起停、看健康、收日志。

    宿主不认识它是什么:怎么认出一个装好的目录、命令行怎么写、健康检查问哪条路径,都由 `tool` 那个工具按
    `service_*` 操作回答(见 docs/PLUGIN_MANIFEST.md「本机服务」)。和能力一样,一种服务只归一个工具。
    """

    key: str
    #: 给人看的名字(可以按语言分),界面上「本机 {title}」「正在启动本机 {title}」。
    title: str
    tool: str


@dataclass(frozen=True)
class Author:
    """谁做的、去哪儿找他。名字可以按语言分(和清单里别的文案一样),主页只认 http(s)。"""

    name: str = ""
    url: str = ""


@dataclass(frozen=True)
class Manifest:
    id: str
    name: str
    version: str
    path: str
    runtime: Runtime
    permissions: list[str] = field(default_factory=list)
    #: 给**别的智能体**看的「这个插件的工具是干嘛的」目录(进 `/api/agent/toolsets`)。清单版本 7 之前叫 `skills`,
    #: 改名是因为「技能」现在指智能体按需读的做法(SKILL.md,ADR 0040)。
    toolsets: list[dict[str, Any]] = field(default_factory=list)
    config: list[Field] = field(default_factory=list)
    credentials: list[Field] = field(default_factory=list)
    #: 允许建多个实例(同一个包接多个端点 / 多套凭据)。
    multiple: bool = False
    #: 实例显示名模板,`{key}` 取配置值,`{key:label}` 取枚举的显示文案。
    name_template: str = ""
    #: "selected"(默认,逐个勾选)| "all"(工具本来就少的包)。
    expose: str = "selected"
    recommended: list[str] = field(default_factory=list)
    overrides: dict[str, ToolOverride] = field(default_factory=dict)
    #: 这个包里**没声明后果**的工具按什么算(`tools.default_effects`,见 domain/effects)。空 = 按
    #: 宿主的缺省(external)。给 MCP 插件用:TikHub 那样几十个端点、每个都按次计费的,不必逐个写覆盖。
    default_effects: str = ""
    #: 进程类插件在 manifest 里声明的工具(MCP 插件此项为空,清单从服务拉)。
    declared_tools: list[dict[str, Any]] = field(default_factory=list)
    #: 插件**自己的**文档/主页。界面上给一个「文档」链接 —— 一个插件带来几十个工具、一串权限
    #: 和一套要去某个后台申请的凭据,而这些怎么用只有作者说得清;我们能做的是把人送到那儿。
    homepage: str = ""
    #: 作者。插件是别人的代码,装之前、用的时候都该看得见是谁写的、去哪儿找他。
    author: Author = field(default_factory=Author)
    #: **这个插件在 Mosael 里怎么用**的文档。和 homepage 不是一回事:homepage 常常是它背后那家
    #: 服务的站点(百度网盘的开放平台文档),而「在这里怎么配、工具各干什么」只有插件自己的文档讲。
    #: 可以按语言分(`{"zh": …, "en": …}`),界面挑看的人那种语言的。
    docs: str = ""
    #: 声明了就能在设置页点「去授权」,不必手抄令牌(见 domain/plugins/oauth)。
    oauth: OAuthSpec | None = None
    #: 这个插件**能替宿主做成哪几件事**。今天只有一项:`public_url` —— 「把一份本地素材变成
    #: 一条公网可下载的地址」。
    #:
    #: **声明,不是猜。** 宿主需要这个能力时(比如某家生成模型的参考视频只收链接),得找得到
    #: 一个能做这件事的插件;靠工具名后缀 `_upload` 去猜的话,任何一个叫这个名字的工具都会被
    #: 当成对象存储,而猜错的表现是把用户的素材传去了别的地方。
    provides: list[str] = field(default_factory=list)
    #: 清单里那些**裸字符串**是用哪种语言写的。挑不到要的语言时先退到它,再退到部署缺省 ——
    #: 不写就退到作者写的第一条。它同时是告诉插件进程「这次要说哪种语言」的兜底(见 runtime)。
    default_locale: str = ""
    #: 这个插件装东西要从哪几个包生态拉(`pypi`、`npm`)。声明了,宿主就按这个连接的「下载源」把镜像地址
    #: 注入进程(变量名见 plugin_env.PACKAGE_SOURCE_ENV),连接设置里多一行可以覆盖的下拉。
    package_sources: list[str] = field(default_factory=list)
    #: **一句话说清这个插件是干嘛的**(可以按语言分)。市场卡片、详情页头、安装确认都先摆它;长的介绍是
    #: `description`(第一条工具集的说明),在详情里折起来,点开才看全。不写就是空串,界面只摆介绍。
    summary: str = ""
    #: 这个插件能起哪几种**本机服务**(清单版本 8,ADR 0041)。没声明就是没有 —— 它的连接只能连一台已经在跑的服务器。
    services: list[Service] = field(default_factory=list)
    #: 替宿主做生成的插件(`provides` 里有 `generation`)交出来的那一类东西**叫什么**(可以按语言分;英文写复数小写)。
    #: 插件页上它那一行、那张清单的标题、搜索框、刷新按钮都用这个词:ComfyUI 交的是工作流和表单,叫「模型」会让人去找
    #: checkpoint。不写就是空串,宿主说「模型」。
    generation_noun: str = ""

    @property
    def description(self) -> str:
        """给人看的完整介绍:第一条工具集的说明。市场索引、插件页和官网取的是同一个来源。

        它该是清单顶层的一个字段(ADR 0040 §8,清单版本 8 再改):现在给人看的介绍和给智能体看的工具目录绑在一起。"""
        return str(self.toolsets[0].get("description") or "") if self.toolsets else ""

    def tool_providing(self, capability: str) -> str:
        """清单里**声明自己负责** `capability` 的那个工具名(工具声明上的 `provides`);没有就是空串。

        能力声明在包上(`provides`)说的是「这个插件能做这件事」,而做这件事的是哪一个工具,
        要由工具自己说 —— 此前宿主按 `_upload` 后缀去猜,和上面「声明,不是猜」自相矛盾。
        """
        for tool in self.declared_tools:
            provides = tool.get("provides")
            if isinstance(provides, list) and capability in provides:
                return str(tool.get("name") or "")
        return ""

    def service(self, key: str) -> Service | None:
        """清单里 key 是 `key` 的那种本机服务;没有就是 None。"""
        return next((one for one in self.services if one.key == key), None)

    def text(self, value: Any, locale: str | None = None) -> str:
        """按这份清单的语言习惯挑一段文字(见 text_of)。清单在手时一律走它。"""
        return text_of(value, locale, author_locale=self.default_locale)

    @property
    def is_mcp(self) -> bool:
        return self.runtime.kind == "mcp"

    def field_for(self, key: str) -> Field | None:
        for item in (*self.config, *self.credentials):
            if item.key == key:
                return item
        return None


class ManifestError(FormatError):
    """清单不合法。带文案 key(`pluginErr_manifest*`,见 mosael_formats.i18n)。"""


def _humanized(entry: dict[str, Any], *keys: str, pick: Callable[[Any], str] = text_of) -> dict[str, Any]:
    """把一个原样透传的字典里那几个给人看的键就地定下语言 —— 其余原封不动。

    技能、工具声明这些是整个字典往下传的(它们的形状由插件作者定,我们不该逐字段抄一遍),
    所以只挑名字确定的那几个键翻,别的一个字不动。
    """
    picked = {k: pick(entry[k]) for k in keys if k in entry}
    return {**entry, **picked} if picked else entry


def localized_tool(tool: dict[str, Any]) -> dict[str, Any]:
    """一个**运行时报出的**工具声明,按此刻的语言定下给人看的字(名字、说明、入参的 title / description)。

    清单里声明的工具在解析清单时就定了;运行时报出的那些原样存着(刷新发生在后台,那一刻的语言不是
    看的人的语言),每次读的时候走这里。
    """
    return _humanized_schema(_humanized(tool, "label", "description"))


#: JSON Schema 里给人看的键。**这两个会显示在界面上**,别的(type、format、enum…)是数据。
_SCHEMA_TEXT_KEYS = ("description", "title")


#: 这些键下面是「名字 → 子 schema」的表:键是**字段名**,不是关键字。一个参数就叫 `title` 或
#: `description`(发布类插件里再常见不过)时,不能把它当成说明文字去翻 —— 那会把整个字段的
#: schema 换成一个字符串(Remotion 插件的 `title` 参数就这样丢了类型和说明)。
_SCHEMA_NAME_MAPS = frozenset({"properties", "patternProperties", "$defs", "definitions", "dependentSchemas"})


def _named_schemas(value: Any, pick: Callable[[Any], str]) -> Any:
    """名字 → 子 schema:名字原样保留,每个子 schema 照常走一遍。"""
    if isinstance(value, dict):
        return {name: _humanized_schema(item, pick) for name, item in value.items()}
    return _humanized_schema(value, pick)


def _humanized_schema(value: Any, pick: Callable[[Any], str] = text_of) -> Any:
    """把 `input_schema` 里的 description / title 也定下语言。

    工具自己的 description 一直是翻的,而**参数的那一份不是** —— 于是试运行面板里每个
    参数标签后面跟着一句 `[object Object]`,因为界面直接把 `{"zh": …, "en": …}` 这个对象
    渲染了出来。作者按清单里到处都能用的写法写了双语,而这一处偏偏不认。

    整棵树走一遍而不是只看 `properties`:JSON Schema 里说明文字可以出现在 items、
    oneOf、$defs 的任何一层,只认一层等于换个写法就又漏了。
    """
    if isinstance(value, dict):
        out = {
            key: _named_schemas(item, pick) if key in _SCHEMA_NAME_MAPS else _humanized_schema(item, pick)
            for key, item in value.items()
        }
        for key in _SCHEMA_TEXT_KEYS:
            # 只有本来就是「语言对象」的才动。普通字符串经过 text_of 也原样返回,
            # 但显式判断能让"这里为什么不会误伤别的结构"一眼看得出来。
            if isinstance(value.get(key), dict):
                out[key] = pick(value[key])
        return out
    if isinstance(value, list):
        return [_humanized_schema(item, pick) for item in value]
    return value


def _fields(raw: Any, *, secret: bool, pick: Callable[[Any], str] = text_of) -> list[Field]:
    if not isinstance(raw, list):
        return []
    out: list[Field] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("key") or "").strip()
        # 键名不合法的直接丢:它注入不进环境、也当不了占位符名,留着只是一个填了没用的框。
        if not KEY_RE.match(key):
            continue
        raw_options = entry.get("options")
        options: list[dict[str, str]] = []
        if isinstance(raw_options, list):
            for option in raw_options:
                if isinstance(option, dict) and option.get("value") is not None:
                    options.append({"value": str(option["value"]), "label": pick(option.get("label")) or str(option["value"])})
                elif isinstance(option, str):
                    options.append({"value": option, "label": option})
        declared_type = str(entry.get("type") or ("string" if not options else "enum"))
        field_type = declared_type if declared_type in FIELD_TYPES else "string"
        out.append(
            Field(
                key=key,
                label=pick(entry.get("label")) or key,
                type=field_type,
                help=pick(entry.get("help")),
                #: 开关只有开 / 关两种,「关」就是一个填好了的值 —— 布尔项从不算必填,写不写 `required` 都一样。
                required=field_type != "boolean" and entry.get("required") is not False,
                # 凭据默认按密文对待,漏标不该导致明文回显;配置默认明文。
                secret=bool(entry.get("secret", secret)),
                options=options,
                default=_default_text(entry.get("default")),
                multiline=entry.get("multiline") is True and declared_type in ("string", ""),
                language=_language(declared_type, entry.get("language")),
            )
        )
    return out


def _language(declared_type: str, raw: Any) -> str:
    """代码类配置项的语言:`json` 就是 json;`code` 取声明的(只收小写字母数字,那是给编辑器挑高亮的名字)。"""
    if declared_type == "json":
        return "json"
    if declared_type != "code":
        return ""
    language = str(raw or "").strip().lower()
    return language if re.fullmatch(r"[a-z0-9+#-]{1,20}", language) else "text"


def runtime_of(raw: dict[str, Any]) -> Runtime:
    """原始清单 → 怎么跑。**执行器也走这里** —— 它只要跑法,不该顺带要求 id、version 齐全。"""
    block = raw.get("runtime") if isinstance(raw.get("runtime"), dict) else {}
    kind = str(block.get("kind") or "process").strip().lower()
    return Runtime(
        kind="mcp" if kind == "mcp" else "process",
        entry=str(block.get("entry") or "").strip(),
        transport=str(block.get("transport") or "stdio").strip().lower(),
        command=str(block.get("command") or "").strip(),
        args=[str(a) for a in (block.get("args") or []) if str(a).strip()],
        url=str(block.get("url") or "").strip(),
        headers={str(k): str(v) for k, v in (block.get("headers") or {}).items()},
    )


@dataclass(frozen=True)
class _ToolsPolicy:
    expose: str
    recommended: list[str]
    overrides: dict[str, ToolOverride]
    #: 进程插件声明的工具。
    declared: list[dict[str, Any]]
    default_effects: str


def _checked_effects(value: Any, *, path: str, tool: str) -> str:
    """工具上写的 `effects`:没写是空串;写了就必须是词表里的一个。

    **写错在装的那一刻就说**,不是跑的时候悄悄按 external 算:作者写 `"efects": "none"` 或
    `"effects": "readonly"` 的本意是「这个不用问人」,静默改成「要问人」他不会知道为什么。

    `read_only` 与 `effects` 不再互相约束:只读说的是「不写」,后果说的是「会不会出门」。一份
    只读却会往外发请求的工具,此前会被判成清单错误(于是作者只能把它标成非只读),现在允许
    `read_only: true` + `effects: external` —— 那才是它真实的样子。
    """
    if value is None:
        return ""
    if value not in EFFECTS:
        raise ManifestError(
            "pluginErr_manifestBadEffects", path=path, tool=tool, value=str(value), allowed=" / ".join(EFFECTS)
        )
    return str(value)


def _tools_policy(raw: dict[str, Any], path: str, pick: Callable[[Any], str] = text_of) -> _ToolsPolicy:
    """`tools` 策略对象 → 规整过的形状。

    `declare` 是进程插件的工具声明,`recommended` 是首次启用默认勾上的那些,`overrides` 按名字覆盖
    (目前只认 read_only、effects、node 和 internal),`default_effects` 是没声明后果的工具按什么算。
    几个名字各说各的 —— 此前它是个数组,同时承担三种语义,读的人得先知道 kind 才能理解那个字段。
    """
    tools = raw.get("tools")
    if not isinstance(tools, dict):
        return _ToolsPolicy("all", [], {}, [], "")
    expose = str(tools.get("expose") or "selected").strip().lower()
    overrides: dict[str, ToolOverride] = {}
    for name, spec in (tools.get("overrides") or {}).items():
        if not isinstance(spec, dict):
            continue
        read_only = spec.get("read_only") is True
        overrides[str(name)] = ToolOverride(
            label=pick(spec.get("label")),
            description=pick(spec.get("description")),
            read_only=read_only,
            effects=_checked_effects(spec.get("effects"), path=path, tool=str(name)),
            node=spec.get("node") if isinstance(spec.get("node"), dict) else None,
            internal=spec.get("internal") is True,
        )
    declared = [
        _humanized_schema(_humanized(t, "label", "description"))
        for t in (tools.get("declare") or [])
        if isinstance(t, dict) and isinstance(t.get("name"), str)
    ]
    seen: set[str] = set()
    for tool in declared:
        name = tool["name"]
        # 名字写错在装的那一刻就说:带点的工具名会让节点类型切错包和工具,带空格的进不了智能体的函数表。
        if not TOOL_NAME_RE.match(name):
            raise ManifestError("pluginErr_manifestBadToolName", path=path, tool=name[:80])
        # 同名两个:按名字找工具的每一处(执行、开关、节点)都只会拿到第一个,另一个静默消失。
        if name in seen:
            raise ManifestError("pluginErr_manifestDuplicateTool", path=path, tool=name)
        seen.add(name)
        _checked_effects(tool.get("effects"), path=path, tool=name)
    default_effects = _checked_effects(tools.get("default_effects"), path=path, tool="tools.default_effects")
    recommended = [str(n) for n in (tools.get("recommended") or [])]
    return _ToolsPolicy(("all" if expose == "all" else "selected"), recommended, overrides, declared, default_effects)


def web_url(raw: Any) -> str:
    """清单里给的一条链接,**只认 http(s)**。

    不认的一律当没写:界面上那个「文档」按钮点下去就是打开它,而 `javascript:` / `file:`
    是一条从第三方清单直通用户浏览器的路。这里不是在防御格式,是在防御来源。
    """
    url = str(raw or "").strip()
    return url if url.lower().startswith(("http://", "https://")) else ""


def parse(raw: dict[str, Any], path: str) -> Manifest:
    for key in ("id", "version"):
        if not isinstance(raw.get(key), str) or not raw[key].strip():
            raise ManifestError("pluginErr_manifestMissingField", path=path, field=key)
    if not PLUGIN_ID_RE.match(raw["id"].strip()):
        raise ManifestError("pluginErr_manifestBadId", path=path, id=raw["id"].strip()[:80])
    author_locale = str(raw.get("default_locale") or "").strip()

    def pick(value: Any) -> str:
        return text_of(value, author_locale=author_locale)

    #: 名字是给人看的,可以按语言写;但空的仍然是缺字段。
    name = pick(raw.get("name")).strip()
    if not name:
        raise ManifestError("pluginErr_manifestMissingField", path=path, field="name")
    instance = raw.get("instance") if isinstance(raw.get("instance"), dict) else {}
    policy = _tools_policy(raw, path, pick)
    declared = policy.declared
    # 工具上声明的能力必须是包声明过的 —— 包上没说「我能换公网地址」,某个工具却自称负责它,
    # 两处说的不是一回事,宿主不该替作者选一个信。
    package_provides = {str(one) for one in (raw.get("provides") or []) if isinstance(one, str)}
    for tool in declared:
        extra = set(tool.get("provides") or []) - package_provides if isinstance(tool.get("provides"), list) else set()
        if extra:
            raise ManifestError(
                "pluginErr_manifestToolExtraCapability", path=path, tool=tool.get("name"), capabilities=", ".join(sorted(extra))
            )
    _check_claimed(package_provides, declared, runtime_of(raw), path)
    _check_audio_prepares(declared, path)
    _check_node_config_assets(declared, policy.overrides, path)
    config = _fields(instance.get("config"), secret=False, pick=pick)
    credentials = _fields(instance.get("credentials"), secret=True, pick=pick)
    _check_field_keys([*config, *credentials], path)
    return Manifest(
        id=raw["id"].strip(),
        name=name,
        version=raw["version"].strip(),
        path=path,
        runtime=runtime_of(raw),
        permissions=[p for p in (raw.get("permissions") or []) if isinstance(p, str) and p.strip()],
        toolsets=[_humanized(s, "name", "description", pick=pick) for s in (raw.get("toolsets") or []) if isinstance(s, dict)],
        config=config,
        credentials=credentials,
        multiple=instance.get("multiple") is True,
        name_template=pick(instance.get("name_template")),
        expose=policy.expose,
        recommended=policy.recommended,
        overrides=policy.overrides,
        declared_tools=declared,
        default_effects=policy.default_effects,
        homepage=web_url(raw.get("homepage")),
        author=_author(raw.get("author"), pick),
        docs=web_url(pick(raw.get("docs"))),
        provides=[str(one) for one in (raw.get("provides") or []) if isinstance(one, str)],
        default_locale=author_locale,
        # **读 instance 里那一层。** oauth 块引用的 client_id_field / stores 全是
        # instance.credentials 里的键,放在顶层的话作者会把它写在它引用的东西旁边(合理),
        # 然后得到一个静默消失的授权按钮 —— 这个坑第一个踩进去的就是写解析器的人。
        oauth=oauth_spec(instance.get("oauth")),
        package_sources=_package_sources(raw.get("package_sources"), path),
        summary=_summary(raw.get("summary"), path, pick),
        services=_services(raw.get("services"), declared, runtime_of(raw), config, path, pick),
        generation_noun=_generation_noun(raw.get("generation_noun"), raw.get("provides"), path, pick),
    )


def _generation_noun(raw: Any, provides: Any, path: str, pick: Callable[[Any], str]) -> str:
    """`generation_noun`:一个词,每种语言都不超过 GENERATION_NOUN_MAX_CHARS 个字、不是空的;只有认领了 `generation` 的插件能写
    (别的插件没有那一行、那张清单,写了是白写 —— 装的时候就说)。"""
    if raw is None:
        return ""
    variants = list(raw.values()) if isinstance(raw, dict) else [raw]
    good = bool(variants) and all(isinstance(one, str) and 0 < len(one.strip()) <= GENERATION_NOUN_MAX_CHARS for one in variants)
    if not good or GENERATION not in [one for one in (provides or []) if isinstance(one, str)]:
        raise ManifestError("pluginErr_manifestGenerationNoun", path=path, max=GENERATION_NOUN_MAX_CHARS)
    return pick(raw).strip()


def _services(
    raw: Any, declared: list[dict[str, Any]], runtime: Runtime, config: list[Field], path: str, pick: Callable[[Any], str]
) -> list[Service]:
    """`services`:每一条 `{key, title, tool}`。**写错在装的那一刻就说**:宿主按 key 记连接上的本机服务、按 tool 找回答
    `service_*` 的那个工具 —— 一条认不出的声明,界面上会长出一个点了必然失败的「用我自己装的」。

    - 只有进程插件能声明(和认领能力同一条:MCP 是别人的协议,我们不往里加操作);
    - `tool` 必须是清单里声明过的工具;
    - 声明了服务就得有 `server_url` 那一格配置:宿主把算出来的地址写进去(SERVICE_ADDRESS_FIELD)。
    """
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ManifestError("pluginErr_manifestServicesShape", path=path)
    tools = {str(tool.get("name")) for tool in declared}
    services: list[Service] = []
    for entry in raw:
        if not isinstance(entry, dict):
            raise ManifestError("pluginErr_manifestServicesShape", path=path)
        key = entry.get("key")
        if not isinstance(key, str) or not SERVICE_KEY_RE.match(key):
            raise ManifestError("pluginErr_manifestServiceBadKey", path=path, service=str(key)[:40])
        if any(one.key == key for one in services):
            raise ManifestError("pluginErr_manifestServiceDuplicate", path=path, service=key)
        if runtime.kind != "process":
            raise ManifestError("pluginErr_manifestServiceNeedsProcess", path=path, service=key)
        title = pick(entry.get("title")).strip()
        if not title:
            raise ManifestError("pluginErr_manifestMissingField", path=path, field=f"services[{key}].title")
        tool = entry.get("tool")
        if not isinstance(tool, str) or tool not in tools:
            raise ManifestError("pluginErr_manifestServiceUnknownTool", path=path, service=key, tool=str(tool)[:80])
        services.append(Service(key=key, title=title, tool=tool))
    address = next((one for one in config if one.key == SERVICE_ADDRESS_FIELD), None)
    if services and (address is None or address.type != "string"):
        raise ManifestError("pluginErr_manifestServiceNeedsAddress", path=path, field=SERVICE_ADDRESS_FIELD)
    return services


def _summary(raw: Any, path: str, pick: Callable[[Any], str]) -> str:
    """`summary`:一句话,**每种语言都不超过** SUMMARY_MAX_CHARS 个字。只查挑出来的那一种的话,另一种写成一大段
    也装得上 —— 换个界面语言才露馅。"""
    variants = list(raw.values()) if isinstance(raw, dict) else [raw]
    for one in variants:
        if len(str(one or "").strip()) > SUMMARY_MAX_CHARS:
            raise ManifestError("pluginErr_manifestSummaryTooLong", path=path, max=SUMMARY_MAX_CHARS)
    return pick(raw).strip()


def _package_sources(raw: Any, path: str) -> list[str]:
    """认得的包生态才收:写错一个(`pip`)就是一个永远不会被注入的镜像,插件装依赖时照样走官方源慢到超时。"""
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(one, str) for one in raw):
        raise ManifestError("pluginErr_manifestPackageSources", path=path, value=str(raw)[:80],
                            known=", ".join(PACKAGE_SOURCE_ENV))
    unknown = [one for one in raw if one not in PACKAGE_SOURCE_ENV]
    if unknown:
        raise ManifestError("pluginErr_manifestPackageSources", path=path, value=", ".join(unknown),
                            known=", ".join(PACKAGE_SOURCE_ENV))
    return list(dict.fromkeys(raw))


def _default_text(value: Any) -> str:
    """配置的缺省值 → 字符串(配置注入插件进程时都是环境变量)。布尔写成 `true` / `false`:`str(False)` 是 `"False"`、
    `False or ""` 是空串,界面上的开关和插件都认不准。"""
    if isinstance(value, bool):
        return "true" if value else "false"
    return "" if value is None else str(value)


def _check_field_keys(fields: list[Field], path: str) -> None:
    """配置项和凭据项的键都会**大写之后**注入插件进程的环境(见 instances.process_env)。

    · 盖掉宿主给的变量的不收:一个叫 `path` 的配置项会把 PATH 换成用户填的路径,插件连解释器都
      找不到;`MOSAEL_*` 是宿主和插件之间的约定(产出目录、取消文件……),让插件自己声明一个同名的,
      宿主告诉它的那个就被用户填的值顶掉了。
    · 大写后撞名的不收(`token` 和 `TOKEN`、配置和凭据各一个):两个框填的值进同一个环境变量,
      谁盖掉谁取决于字典的合并顺序 —— 用户在界面上看到两个框,插件只看得到一个。
    """
    seen: dict[str, str] = {}
    for spec in fields:
        if is_reserved(spec.key):
            raise ManifestError("pluginErr_manifestReservedKey", path=path, field=spec.key)
        upper = spec.key.upper()
        if upper in seen:
            raise ManifestError("pluginErr_manifestDuplicateKey", path=path, field=spec.key, other=seen[upper])
        seen[upper] = spec.key


def _check_claimed(
    package_provides: set[str], declared: list[dict[str, Any]], runtime: Runtime, path: str
) -> None:
    """由某个工具认领的能力比 `public_url` 多几条硬规矩,**装的那一刻就说清楚**:进程插件、恰好一个工具认领;
    调用类的还要按契约写入参(`CALL_CONTRACTS`)。

    `public_url` 那边「包上声明了、没有工具认领」是一个老版本,生成时再让用户去更新;这里不留那个口子:
    一个认领不清的生成插件会在选择器里长出一排点了必然失败的模型。
    """
    for capability in sorted(package_provides & CLAIMED_CAPABILITIES):
        # MCP 是别人的协议,我们不往里加字段(和 artifact / state 同一条)。
        if runtime.kind != "process":
            raise ManifestError("pluginErr_manifestCapabilityNeedsProcess", path=path, capability=capability)
        owners = [
            tool for tool in declared
            if isinstance(tool.get("provides"), list) and capability in tool["provides"]
        ]
        if not owners:
            raise ManifestError("pluginErr_manifestCapabilityUnclaimed", path=path, capability=capability)
        if len(owners) > 1:
            raise ManifestError(
                "pluginErr_manifestCapabilityClaimedTwice", path=path, capability=capability,
                tools=", ".join(str(tool.get("name")) for tool in owners),
            )
        _check_contract(capability, owners[0], path)


def _check_contract(capability: str, tool: dict[str, Any], path: str) -> None:
    """认领调用类能力的工具,入参要按契约写 —— 宿主的入口和智能体、工作流调的是同一个工具,形状只有一种。"""
    schema = tool.get("input_schema")
    properties = schema.get("properties") if isinstance(schema, dict) else None
    properties = properties if isinstance(properties, dict) else {}
    for key, rule in CALL_CONTRACTS.get(capability, {}).items():
        spec = properties.get(key)
        spec = spec if isinstance(spec, dict) else None
        wrong = spec is None
        if not wrong and "asset" in rule:
            media = spec.get("x-media")
            media = [media] if isinstance(media, str) else media if isinstance(media, list) else []
            wrong = spec.get("format") != ASSET_FORMAT or not set(rule["asset"]) <= set(media)
            if not wrong and "audio" in rule:
                wrong = spec.get("x-audio") != rule["audio"]
        if not wrong and "type" in rule:
            wrong = spec.get("type") != rule["type"]
        if wrong:
            raise ManifestError(
                "pluginErr_manifestCapabilityContract", path=path, capability=capability, tool=str(tool.get("name")),
                field=key, expected=_describe_rule(rule),
            )


def _check_audio_prepares(declared: list[dict[str, Any]], path: str) -> None:
    """素材入参的 `x-audio` 只认 original / speech。任何工具都能用它(不只是认领了能力的),所以每个工具都查。"""
    for tool in declared:
        schema = tool.get("input_schema")
        properties = schema.get("properties") if isinstance(schema, dict) else None
        for key, spec in (properties.items() if isinstance(properties, dict) else ()):
            prepare = spec.get("x-audio") if isinstance(spec, dict) else None
            if prepare is not None and prepare not in AUDIO_PREPARES:
                raise ManifestError("pluginErr_manifestBadAudioPrepare", path=path, tool=str(tool.get("name")), field=key,
                                    value=str(prepare)[:40])


def _check_node_config_assets(declared: list[dict[str, Any]], overrides: dict[str, ToolOverride], path: str) -> None:
    """自己写了 `node.config` 的工具:那里标成素材(`format: asset`)的一格,input_schema 里也得是素材。

    「这一格是素材」只有 input_schema 说了算:运行时按它把素材 id 换成本地路径。node.config 另标一份而 schema 没标,
    表单给了素材选择器,插件收到的却是一串素材 id —— 两边各说各的,装的那一刻就该说出来。

    `tools.overrides` 里给声明过的工具换的 `node` 块是同一件事(它整块顶替工具自己的 node),一并查。MCP 插件的
    覆盖层查不了 —— 工具的 input_schema 要连上服务才拉得到;那边的表单本来就只听 schema(宿主的 node_meta)。
    """
    schemas = {str(tool.get("name")): tool.get("input_schema") for tool in declared}
    nodes = [(str(tool.get("name")), tool.get("node")) for tool in declared]
    nodes += [(name, override.node) for name, override in overrides.items() if name in schemas and override.node]
    for name, node in nodes:
        config = node.get("config") if isinstance(node, dict) else None
        if not isinstance(config, dict):
            continue
        unbacked = unbacked_asset_fields(config, schemas[name])
        if unbacked:
            raise ManifestError("pluginErr_manifestNodeAssetNotInSchema", path=path, tool=name, field=unbacked[0])


def unbacked_asset_fields(config: dict[str, Any], schema: Any) -> list[str]:
    """`node.config` 里标成素材、input_schema 里却不是素材(也不是素材数组)的那几格。清单规则和清单升级链共用。"""
    properties = schema.get("properties") if isinstance(schema, dict) else None
    properties = properties if isinstance(properties, dict) else {}
    found = []
    for key, entry in config.items():
        if not (isinstance(entry, dict) and entry.get("format") == ASSET_FORMAT):
            continue
        spec = properties.get(key)
        spec = spec if isinstance(spec, dict) else {}
        items = spec.get("items") if isinstance(spec.get("items"), dict) else {}
        if spec.get("format") != ASSET_FORMAT and items.get("format") != ASSET_FORMAT:
            found.append(str(key))
    return found


def _describe_rule(rule: dict[str, Any]) -> str:
    """契约里的一格写成清单里的样子,报错时照抄就能改对。"""
    if "asset" in rule:
        media = rule["asset"]
        shown = f'"{media[0]}"' if len(media) == 1 else "[" + ", ".join(f'"{one}"' for one in media) + "]"
        audio = f', "x-audio": "{rule["audio"]}"' if "audio" in rule else ""
        return f'{{"type": "string", "format": "asset", "x-media": {shown}{audio}}}'
    return f'{{"type": "{rule["type"]}"}}'


def _author(raw: object, pick: Callable[[Any], str] = text_of) -> Author:
    """`{"name": …, "url": …}`。只有这一种写法 —— 两种写法并存,读的人就得记两种。"""
    if not isinstance(raw, dict):
        return Author()
    return Author(name=pick(raw.get("name")).strip(), url=web_url(raw.get("url")))


def oauth_spec(raw: object) -> OAuthSpec | None:
    """解析 oauth 块。**声明不全就当没声明** —— 半个声明会让界面长出一个点了必然失败的按钮。"""
    if not isinstance(raw, dict):
        return None
    spec = OAuthSpec(
        authorize_url=web_url(raw.get("authorize_url")),
        token_url=web_url(raw.get("token_url")),
        client_id_field=text_of(raw.get("client_id_field")).strip(),
        client_secret_field=text_of(raw.get("client_secret_field")).strip(),
        scope=text_of(raw.get("scope")).strip(),
        redirect_uri=text_of(raw.get("redirect_uri")).strip() or "oob",
        stores={
            str(key): str(value)
            for key, value in (raw.get("stores") or {}).items()
            if isinstance(key, str) and isinstance(value, str) and key and value
        },
    )
    return spec if spec.usable else None


_PLACEHOLDER = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def expand(text: str, values: dict[str, str]) -> str:
    """把 `${key}` 展开成配置 / 凭据的值。未填的展开成空串,而不是把 `${key}` 原样发出去。"""
    return _PLACEHOLDER.sub(lambda m: values.get(m.group(1), ""), text)


_NAME_FIELD = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)(:label)?\}")


def render_name(manifest: Manifest, config: dict[str, Any]) -> str:
    """实例显示名。`{platform}` 取配置值,`{platform:label}` 取枚举的显示文案。

    **名字必须由配置生成**:此前包名是常量而平台是配置,于是用户配了 bilibili、面板上仍然
    写着「TikHub 抖音数据」。名字跟不上身份,比没有名字更坏。
    """
    template = manifest.name_template or manifest.name
    if template == manifest.name and not manifest.name_template:
        return manifest.name

    def _sub(match: re.Match[str]) -> str:
        key, wants_label = match.group(1), bool(match.group(2))
        value = str(config.get(key, ""))
        spec = manifest.field_for(key)
        return spec.option_label(value) if (wants_label and spec) else value

    return _NAME_FIELD.sub(_sub, template).strip() or manifest.name


__all__ = [
    "Author",
    "CODE_FIELD_TYPES",
    "FIELD_TYPES",
    "Field",
    "AUDIO_DENOISE",
    "AUDIO_SEPARATION",
    "DOCUMENT_PARSE",
    "SUBJECT_DETECT",
    "GENERATION",
    "ASSET_FORMAT",
    "AUDIO_PREPARES",
    "CALL_CAPABILITIES",
    "CALL_CONTRACTS",
    "CATALOG_CAPABILITIES",
    "REFERENCE_LIBRARY",
    "MODEL_LIBRARY",
    "WORKFLOW_LIBRARY",
    "CLAIMED_CAPABILITIES",
    "KEY_RE",
    "TRANSCRIPTION",
    "TRANSLATION",
    "WEB_SEARCH",
    "SPEECH",
    "MANIFEST_FILENAME",
    "Manifest",
    "ManifestError",
    "OAuthSpec",
    "PLUGIN_ID_RE",
    "Runtime",
    "SERVICE_ADDRESS_FIELD",
    "SERVICE_KEY_RE",
    "Service",
    "TOOLS",
    "TOOL_NAME_RE",
    "ToolOverride",
    "expand",
    "localized_tool",
    "oauth_spec",
    "parse",
    "render_name",
    "runtime_of",
    "text_of",
    "tool_label",
    "web_url",
]
