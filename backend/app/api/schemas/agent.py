"""智能体:会话与分组、消息、记忆、计划、上下文水位,以及提问卡与确认卡。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from pydantic import Field, StrictBool, computed_field, field_serializer, field_validator, model_validator
from app.api.schemas.base import ApiModel, OrmModel
from app.domain.resources import Resource
from app.api.schemas.failures import FailureReadout
from app.core.i18n import get_current_locale, render_message
from app.domain.agent.confirmable.registry import tool_spec
from app.domain.agent.confirmations import card_parts
from app.domain.agent.sessions import session_cursor
from app.domain.failure_summary import detail_of, hint_of, summarize

class AgentContextPart(ApiModel):
    """堆叠条里的一段。kind ∈ messages|tools|system|free。"""

    kind: str
    tokens: int


class AgentContextOut(ApiModel):
    """窗口被**什么**占满了,不只是占了多少。

    一个百分比回答不了任何该做的决定:满了要清什么?清对话有用吗?而这个应用里最大的一块
    往往**不是对话** —— 工具定义每轮重发一遍,一条消息没有时它也在。分项由后端算:它需要
    系统提示的实际内容和工具清单,那两样都在服务端,前端猜出来的分项比没有分项更糟。
    """

    #: 供应商上次实际看到的量(锚点用量 + 之后新增的估算)。水位条读 `used`,这个留给明细。
    tokens: int
    window: int
    #: 各分项之和 = window。堆叠条按它画。
    used: int
    parts: list[AgentContextPart] = []


class AgentCompactOut(ApiModel):
    """一次手动压缩的结果。

    `compaction` 为 None 表示没有可压缩的内容(对话还太短)—— 界面据此说"暂时不需要整理",
    而不是显示一个"压缩了 0 条"的空结果。
    """

    context: AgentContextOut | None = None
    compaction: dict | None = None


class AgentHomesMove(ApiModel):
    """家跟着挪(ADR 0044 §9):ComfyUI 那张工作流第一次存盘、改名、挪文件夹。只收 `comfyui`。"""

    workspace_id: str
    kind: PlaceKind
    from_id: str = Field(min_length=1, max_length=700)
    to_id: str = Field(min_length=1, max_length=700)


class AgentHomesMoved(ApiModel):
    #: 挪了几段(只挪他自己的)。
    moved: int


class AgentQuestionOption(ApiModel):
    label: str
    description: str = ""


class AgentQuestionItem(ApiModel):
    header: str = ""
    question: str
    multi_select: bool = False
    options: list[AgentQuestionOption] = Field(default_factory=list)


class AgentQuestionCreate(ApiModel):
    #: 问题落在哪次对话里。工作区跟着对话走,不另报(见 routes/agent.ask_question)。
    session_id: str
    #: 形状由 domain/agent/questions.normalize 校 —— 校验和展示用同一份规则,
    #: 在这里再写一遍 pydantic 约束会变成第二个答案。
    questions: list[dict] = Field(default_factory=list)


class AgentQuestionAnswer(ApiModel):
    #: {问题正文: [选中的 label]}。单选也是列表(长度 1)—— 两种形状分开的话消费端要解析两遍。
    answers: dict[str, list[str]] = Field(default_factory=dict)


class AgentQuestionOut(OrmModel):
    id: str
    workspace_id: str
    session_id: str
    questions: list[AgentQuestionItem] = Field(default_factory=list)
    answers: dict[str, list[str]] = Field(default_factory=dict)
    status: str
    created_at: datetime
    answered_at: datetime | None = None


#: 地方的种类(ADR 0044,见 domain/agent/places)。
PlaceKind = Literal["studio", "project", "note", "board", "workflow", "scene", "comfyui"]


class PlaceIn(ApiModel):
    """一处地方:一个种类加那样东西的 id。会话的家、每条消息在哪说的,都是这个形状。

    `studio` 的 id 是空串;ComfyUI 的是 `<连接 id>/<路径>`(存过的)、`<连接 id>#<标签页 key>`(没存过的)、`<连接 id>`。
    这里只管长度,写法由 domain/agent/places.checked 校。
    """

    kind: PlaceKind
    id: str = Field(default="", max_length=700)


#: 会话工作上下文里的面板。只列会影响操作语境的页面;设置/管理这类系统页不是工作对象。
WorkingSurface = Literal[
    "ai",
    "projects",
    "editor",
    "media",
    "entities",
    "notes",
    "scenes",
    "boards",
    "workflows",
    "publish",
    "scheduler",
    "plugins",
]


class AgentWorkingSet(ApiModel):
    """这段对话当前关注的项目 + 面板。**不是授权,也不是项目绑定** —— Agent 仍可跨项目操作。"""

    project_id: str = Field(default="", max_length=64)
    surface: WorkingSurface = "ai"
    #: 当前选中的上下文(时间线片段、素材等)。没有就是空对象;Agent 仍应自己查现状。
    selection: dict[str, Any] = Field(default_factory=dict)


class AgentSessionCreate(ApiModel):
    workspace_id: str
    #: 在哪开的(ADR 0044)。**必填**:没有「缺省当 AI Studio」这条路 —— 界面上每一处都说得出自己在哪。
    home: PlaceIn
    title: str = Field(default="新对话", max_length=200)
    adapter: str | None = Field(default=None, pattern="^pi$")
    provider_profile_id: str | None = None
    model: str | None = Field(default=None, max_length=120)
    #: 草稿上先选好的会话设置(维护者 2026-10-07:打开智能体时是一段还没建出来的新对话,第一句话发出去才建 ——
    #: 草稿上选的思考档位、权限模式、分析方式跟着这一次一起带上,不为了记一个选择先建一段空对话)。
    #: 校验和 PATCH 同一套(见 routes/agent._apply_settings)。
    thinking_level: str | None = None
    permission_mode: str | None = None
    analysis_video_mode: str | None = None
    working_set: AgentWorkingSet | None = None


class SessionGroupCreate(ApiModel):
    workspace_id: str
    #: 挂在哪一种会话上。两边各自一套,见 db/model_slices/agent.SESSION_GROUP_KINDS。
    kind: str = Field(default="agent", pattern="^(agent|generation)$")
    name: str = Field(min_length=1, max_length=80)


class SessionGroupUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    sort_order: int | None = None


class SessionGroupOut(OrmModel):
    id: str
    workspace_id: str
    kind: str
    owner_user_id: str | None = None
    name: str
    sort_order: int = 0
    created_at: datetime
    updated_at: datetime


class SessionAllowance(ApiModel):
    """「本会话始终允许」的一条:这个工具,不高于这一档的卡不再问(见 domain/agent/autopilot.SESSION_ALLOWABLE)。"""

    tool: str = Field(min_length=1, max_length=200)
    permission: str = Field(min_length=1, max_length=40)


class CommandAllowanceOut(OrmModel):
    """「本会话允许 `<前缀>` 在 `<信任目录>` 里运行」的一条(ADR 0125 决定 6,见 domain/agent/command_allowances)。"""

    id: str
    tool: str
    prefix: list[str]
    root: str


class AgentSessionUpdate(ApiModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    provider_profile_id: str | None = None
    model: str | None = Field(default=None, max_length=120)
    #: 视频分析方式偏好:auto / native / frames。
    analysis_video_mode: str | None = None
    thinking_level: str | None = None
    #: 权限模式:manual / auto / bypass。切到 bypass 另需 admin(见路由)。
    permission_mode: str | None = None
    #: 这次对话现在对着的项目与面板。整份替换。
    working_set: AgentWorkingSet | None = None
    #: 「本会话始终允许」的清单,每条是 (工具, 档位)。整份替换 —— 它就是用户在卡上点出来的那份清单。
    auto_allow_tools: list[SessionAllowance] | None = Field(default=None, max_length=40)
    #: 收进哪个分组。**空串 = 移出分组**(与 provider_profile_id 同一套约定):这套 schema 用
    #: None 表示"这次没改",所以"改成没有"必须另有说法。
    group_id: str | None = Field(default=None, max_length=64)


class AgentSessionOut(OrmModel):
    id: str
    workspace_id: str
    # 归属(见 domain/sharing):对话默认只有自己看得见,主人可以把某一次拿出来给同事看。
    owner_user_id: str | None = None
    is_mine: bool = True
    shared: bool = False
    #: 在哪开的(ADR 0044)。`home_name` 现查、**按看的人**查:那样东西删了是 `deleted`、他看不见是 `hidden`,
    #: 这两种 `home_name` 和 `home_id` 都是空串 —— 响应里不出现看的人看不见的标题(ComfyUI 的 id 里就是文件路径)。
    home_kind: PlaceKind
    home_id: str = Field(validation_alias="home_id_shown")
    home_name: str
    home_state: Literal["ok", "deleted", "hidden"]
    group_id: str | None = None
    title: str
    origin: str
    adapter: str
    permission_mode: str = "manual"
    mode_set_by: str | None = None
    auto_allow_tools: list[SessionAllowance] = []
    #: 命令前缀授权。只能在卡上勾出来、在这里一条条撤 —— 没有「整份替换」的入口(PATCH 不收它)。
    command_allowances: list[CommandAllowanceOut] = []
    provider_profile_id: str | None = None
    model: str | None = None
    analysis_video_mode: str = "auto"
    working_set: AgentWorkingSet = Field(default_factory=AgentWorkingSet)
    thinking_level: str = "off"
    status: str
    #: 当前上下文水位。**每次请求现算**,而不是等某一轮回报 —— 打开旧会话、刚换过模型、
    #: 上一轮失败了,这些时候都没有新的一轮可以带回这个数,而"还能聊多久"这个问题恰恰在
    #: 开口之前就要有答案。窗口取当前模型的,换模型即变。
    context: AgentContextOut | None = None
    #: 当前任务计划 `[{"step","status"}]`;还没有计划时为 None(界面据此整块不显示)。
    plan: list[dict] | None = None
    created_at: datetime
    updated_at: datetime

    @computed_field
    @property
    def cursor(self) -> str:
        """这一段在列表里的位置:翻下一页时把这一页最后一段的它当 `before` 传回来(`GET /agent/sessions`)。"""
        return session_cursor(self.updated_at, self.id)


class AgentPlanUpdate(ApiModel):
    steps: list = Field(default_factory=list)


class AgentMemoryOut(OrmModel):
    id: str
    workspace_id: str
    project_id: str | None = None
    content: str
    #: agent = 智能体自己记的;user = 用户在设置里写的。
    source: str = "agent"
    created_at: datetime
    updated_at: datetime


class AgentMemoryCreate(ApiModel):
    workspace_id: str
    project_id: str | None = None
    content: str = Field(min_length=1, max_length=500)
    source: str = "user"


class AgentMemoryUpdate(ApiModel):
    content: str = Field(min_length=1, max_length=500)


class AgentReferenceIn(ApiModel):
    """正文里 `@` 出来的一个对象。

    **正文只写名字,id 走这里。** 名字会重、会改、会带空格,拿它当标识迟早出事;而把 32 位
    十六进制塞进句子会把真正的话挤没。两件事分开:模型读到的是「把 @运镜练习 改长一点」,
    要动手时从这份清单里拿 id。
    """

    kind: Literal["asset", "note", "board", "workflow"]
    id: str = Field(min_length=1, max_length=64)
    name: str = Field(default="", max_length=200)


class AgentMessageQuoteIn(ApiModel):
    """消息带着的一段笔记摘录(笔记页的选区)。**只给界面画**:气泡下面一行可点的摘录,点了回到那篇笔记、
    定位到那段。模型读到的选区走 `context`,不靠这里。"""

    kind: Literal["note"] = "note"
    note_id: str = Field(min_length=1, max_length=64)
    title: str = Field(default="", max_length=240)
    #: 选中的正文原文(笔记 Markdown 里的那一段)。定位时拿它在编辑器里找回那一段。
    text: str = Field(min_length=1, max_length=2000)
    #: 在正文 Markdown 里的起始下标;-1 = 不知道(选区只对得上纯文字时)。同一段字出现多次时拿它挑最近的那处。
    start: int = Field(default=-1, ge=-1)


class AgentMessageCreate(ApiModel):
    content: str = Field(min_length=1, max_length=8000)
    context: str | None = Field(default=None, max_length=4000)
    #: 正文里引用到的对象。落库进 payload(气泡照它把胶囊画回来),同时拼成一段给模型的清单。
    references: list[AgentReferenceIn] = Field(default_factory=list, max_length=32)
    #: 编辑器原样的文档。**气泡靠它把引用渲染成胶囊**,而不是把 `@名字` 当成一串普通的字。
    #: 没有它的话,发送这个动作本身会把用户刚放进去的结构抹平。
    body_document: dict | None = None
    #: 发起方是另一个智能体会话时带上它的 id(notify_agent_session)。结构化而不是靠文案前缀:
    #: 标题自动命名要跳过它,前端要给它画来源徽章 —— 两件事都不该建立在字符串匹配上。
    origin_session_id: str | None = Field(default=None, max_length=64)
    #: 笔记页发出的消息带着的选区摘录(见 AgentMessageQuoteIn)。落库进 payload["quote"]。
    quote: AgentMessageQuoteIn | None = None
    #: 输入框里用「/」点名的技能(ADR 0040 §4),写模型看到的名字(插件的带 `插件 id:`)。全文挂到这一轮;
    #: 落库进 payload["skills"],气泡照它画胶囊。最多 3 个 —— 每个都是整份正文。
    skills: list[str] = Field(default_factory=list, max_length=3)
    #: 这条消息去掉技能胶囊之后的那段话:填进点名技能正文里的 `$ARGUMENTS`(ADR 0126 决定 4)。
    #: 由输入框算(它知道哪一段是胶囊),后端不从 `content` 里反推。没点名技能时不用。
    skill_arguments: str = Field(default="", max_length=8000)
    #: 这一句是在界面上哪一处说的(ADR 0044)。落进 payload["place"],只决定这一轮发哪些工具 —— 不替任何东西开权限,
    #: 所以只校验形状。飞书、另一段对话的通知没有。
    place: PlaceIn | None = None

    @field_validator("skills")
    @classmethod
    def _skill_refs_are_short(cls, value: list[str]) -> list[str]:
        if any(len(one) > 240 for one in value):
            raise ValueError("skill name too long")
        return list(dict.fromkeys(one.strip() for one in value if one.strip()))


class AgentMessageOut(OrmModel):
    id: str
    session_id: str
    role: str
    content: str
    payload: dict
    error: str | None
    created_at: datetime

    @field_serializer("payload")
    def _receipt_failure_readable(self, payload: dict) -> dict:
        """任务回执的失败原因**在出口翻**,不在落库时冻住语言(和 TaskEventOut 同一个做法)。

        回执 payload 里存的是 `error_key` / `error_params`(以及没有 key 时的第三方原话 `error`);
        这里按请求方的语言补上 `error_summary` / `error_detail` / `error_hint` —— 界面直接读这三样,
        切语言后重新取一次消息就是新语言。`content` 是给模型读的那一句,原样留着。
        """
        if self.role != "job_receipt" or not isinstance(payload, dict):
            return payload
        key = str(payload.get("error_key") or "")
        error = str(payload.get("error") or "")
        if not key and not error:
            return payload

        locale = get_current_locale()
        params = payload.get("error_params") if isinstance(payload.get("error_params"), dict) else {}
        return {**payload, "error_summary": summarize(error, key, params, locale) or None,
                "error_detail": detail_of(error, key, params, locale), "error_hint": hint_of(params, locale)}


class ConfirmationCreate(ApiModel):
    workspace_id: str
    tool: str = Field(min_length=1, max_length=80)
    payload: dict = Field(default_factory=dict)
    requested_by: str = Field(default="external-agent", max_length=120)


class ConfirmationApproval(ApiModel):
    """批准时带上的东西:卡上那几个开关拨成了什么(只认工具声明过的,见 ConfirmableTool.choices)。"""

    #: 严格的布尔:"yes"、1 之类不悄悄当成「是」—— 这是授权界面上的开关。
    choices: dict[str, StrictBool] = Field(default_factory=dict)


class ConfirmationImage(ApiModel):
    """卡的结果里记着的一张截图，读成模型的视觉输入(见 domain/agent/result_images)。"""

    view: str
    mime_type: str
    #: base64 编码的图片。
    data: str


class ConfirmationImagesOut(ApiModel):
    images: list[ConfirmationImage]


class ConfirmationOut(FailureReadout, OrmModel):
    id: str
    workspace_id: str
    session_id: str | None
    #: 那次对话里开这张卡的工具调用 —— 对话界面把卡摆回那一步、决定之后收成那一行的状态。
    tool_call_id: str | None = None
    tool: str
    permission: str
    summary: str
    summary_key: str = ""
    summary_params: dict = {}
    payload: dict
    status: str
    result: dict
    error: str | None
    requested_by: str
    decision_mode: str = "manual"
    decided_by: str | None = None
    created_at: datetime
    resolved_at: datetime | None

    #: 应用里那张卡的标题:同一句摘要,去掉卡上另有位置摆的两段(后果提示、参数一行摘要)。
    #: 老卡没有 key 时就是 `summary` 本身。见 domain/agent/confirmations.card_parts。
    headline: str = ""
    #: 卡上单独成行的后果提示(「会在你的电脑上运行代码」);没有就是空串。
    warning: str = ""
    #: 这种卡**每一次都要人点头**(见 ConfirmableTool.always_asks):界面上不给「本会话始终允许」。
    always_asks: bool = False
    #: 卡上批的人能拨的开关,和它们现在的值(「建好就启用」);没有就是空的。批准时把拨好的带回来。
    choices: dict[str, bool] = {}
    #: 批准执行之后这张卡改了哪几种数据(ConfirmableTool.writes,ADR 0053)。界面按它刷新缓存(api/resourceKeys)。
    #: 认不出的工具(老卡、插件被卸掉)是空的 —— 界面照样刷新卡本身。
    writes: list[Resource] = []

    @model_validator(mode="after")
    def _split_for_the_card(self) -> ConfirmationOut:
        """同一句话,按**读的人**的语言拆成卡上那几格。

        确认卡是授权界面:一个英文用户读不懂的授权提示,等于没有提示。而 `summary` 这一列
        落库、活得比一次请求久,写入时翻就把语言冻死在那一刻(见 domain/agent/confirmations.
        request_confirmation),所以翻的时机只能是出口、只能是这里。

        **翻译为什么在这儿、而不是 `summary` 的字段校验器里**:那个校验器只能是 `mode="before"`,
        而 `info.data` 里**只有先于本字段验证过的项** —— `summary_key` 恰好声明在 `summary`
        后面,于是它读到的 key 恒为空,一路走「老卡,原样返回」那条分支,把领域层按默认语言落库的
        那句话原样端出去。这是个**静默**的错:不报错、不抛异常,只是语言错了。界面上也看不出来
        (前端读 `headline`,它一直是对的),真正受影响的是飞书卡片、MCP / sidecar 那些**只有一行
        字、直接读 `summary`** 的出口 —— 那里一个英文用户拿到的是中文。

        换句话说,坏掉的是「两个字段谁先声明」这种看不见的东西,而修法如果只是把它俩换个位置,
        同一个坑还在(`JobSummaryOut` 的 `message_key` 就靠一句注释守着同样的顺序)。放到
        `mode="after"` 里,顺序就不再是任何东西的前提,以后谁重排字段都不会把语言弄丢。
        """

        locale = get_current_locale()
        #: 标题先算:老卡没有 key 时它回落到 `summary`,那正是下面还没翻的**原话**(有 key 才有
        #: headline,没 key 才回落到 summary —— 两条互斥,所以这个先后不改变任何结果)。
        headline, warning = card_parts(self.summary_key, self.summary_params, locale)
        self.headline = headline or self.summary
        self.warning = warning
        #: 卡上那句话本身。没有 key 的是存量卡 —— 它的 `summary` 就是当时那句话,原样留着不动
        #: (和 JobOut 对老任务的处理一字不差)。有 key 的一律按 key 现渲染;认不出的 key 由 `_text`
        #: 原样返回它自己 —— 难看,但**和 headline 一致**(那是既有行为),而且看得见:棘轮(23 个
        #: `_summarize_*` 的返回值都必须落在 MESSAGES 里)保证它进不了主干。
        if self.summary_key:
            self.summary = render_message(self.summary_key, locale, self.summary_params)
        spec = tool_spec(self.tool)
        self.always_asks = bool(spec is not None and spec.asks_every_time(self.payload or {}))
        self.choices = {name: bool((self.payload or {}).get(name)) for name in (spec.choices if spec is not None else ())}
        self.writes = list(spec.writes) if spec is not None else []
        return self


class AgentToolsetOut(ApiModel):
    """一组工具是干嘛的(见 domain/agent/toolsets)。不是智能体的技能(SKILL.md,ADR 0040)。"""

    id: str
    name: str
    description: str
    source: str
    tools: list = Field(default_factory=list)
    permissions: list = Field(default_factory=list)


class AgentManifestOut(ApiModel):
    app: str
    version: str
    openapi_url: str
    toolsets: list[AgentToolsetOut]


class AgentStreamEvent(ApiModel):
    """SSE 上一帧:这一轮**到此刻为止**的全量快照(不是增量)。

    它此前没有 schema —— 形状由路由现场拼一个 dict,前端两个消费者各写一份 `as {...}` 断言,
    而 `as` 绕过类型检查:少写一个字段不报错,多写一个也不报错。实测两份断言**已经不一样**
    (画布那份没有 `done`)。给它一个 schema,前端就从生成类型取,不再手抄。

    挂在流式路由的 `response_model` 上纯粹是为了让它进 openapi:路由返回的是
    `StreamingResponse`,FastAPI 对直接返回的 Response 不做序列化,所以这条声明不影响流本身。
    """

    #: 这一轮到此刻的正文。全量,不是增量 —— 客户端直接赋值即可。
    text: str = ""
    #: 当前 assistant 段号。steer 被模型消费时递增；前端据此立即取回刚冻结的上一段和插话。
    segment: int = 0
    #: 这一轮结束了。**后端发完它就 break。** 客户端读它来收尾,而不是靠"流关了"去推断:
    #: 那个推断在中间设备拖着连接不关的时候会一直等下去。
    done: bool = False
    #: 执行轨迹(工具调用、子智能体、确认卡),同样是全量快照。
    timeline: list[dict[str, Any]] = Field(default_factory=list)
    #: 这一轮从什么时候开始跑(UTC)。界面上「已用 …」从它算 —— 不从「看到 running 的那一刻」算:
    #: 刷新页面、或者一轮紧接一轮(回执、答完问题)会话一直是 running,那样算出来的是几轮加起来的时长。
    started_at: datetime | None = None
