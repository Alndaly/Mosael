"""AI 供应商:连接、凭据、模型、能力默认、配额与计价的出入参。"""

from __future__ import annotations

from datetime import datetime
from pydantic import Field, field_validator
from app.api.schemas.base import ApiModel, OrmModel
from app.api.schemas.plugins import EntryGroupOut
from app.domain.providers.prompt_cache import PromptCache
from app.domain.providers.thinking import ThinkingLevel

class ProviderCatalogStatusOut(ApiModel):
    """一条连接的模型目录取没取到。`problem` 为空就是取到了(或这条连接不靠现取目录)。

    添加模型的下拉只剩几项时,用户要知道是**目录没取到**(密钥被拒、地址不对……),而不是端点只有这几个模型。
    """

    problem: str | None = None
    #: 端点回的 HTTP 状态码(只有 401 / 403 / 404 / 其余非 2xx 时有)。
    status: int | None = None
    #: 按读的人的语言写好的一句话,直接摆在下拉上面。
    message: str | None = None


class ProviderModelOut(ApiModel):
    """一条连接下的一个模型 —— **已配置的行与供应商目录合并后的样子**。

    两个来源缺一不可:目录说"这个端点有什么"(会变),模型行说"我对它做过什么"(不该被目录
    冲掉)。所以这里同时带 `configured`(有没有行)和 `in_catalog`(目录里还在不在):
    目录有而没行 = 可一键加入;有行而目录没了 = 标出来但不删,别名与私有部署仍要能用。

    元数据取不到就留空:contextWindow 之类硬编一个默认值(曾经是 128000)会让配了小上下文的
    本地模型在真正请求时才被服务端拒绝。
    """

    id: str
    display_name: str = ""
    #: 用户在这一行上**写下的**能力。为空 = 没写,按 provider_models.evidenced_capabilities 认。
    capability_ids: list[str] = Field(default_factory=list)
    #: 生效能力(没写时是证据规则认出来的那份)。界面显示这个,而 capability_ids 是"用户填了什么"。
    effective_capability_ids: list[str] = Field(default_factory=list)
    enabled: bool = True
    configured: bool = False
    in_catalog: bool = False
    source: str = "catalog"
    #: 用户填过的 / 目录给的窗口。为空 = 两边都没有,运行时按 effective_context_window 走。
    context_window: int | None = None
    context_window_source: str = "fallback"
    max_output_tokens: int | None = None
    max_output_tokens_source: str = "fallback"
    #: **运行时真正会用的那两个数**,包含回退。界面显示它们,而不是自己再算一份回退 ——
    #: 弹窗此前写死了 32000,而远程端点运行时用的是 128000:用户看到的数和请求带的数不是一个。
    effective_context_window: int = 0
    effective_max_output_tokens: int = 0
    reasoning: bool | None = None
    vision: bool | None = None
    reasoning_effort: bool | None = None
    developer_role: bool | None = None
    #: 这个端点能不能把 JSON Schema 当成**生成时的硬约束**(见 domain/providers/structured_output)。
    structured_output: bool | None = None
    #: 提示缓存留多久。null = 自动(跟运行时的缺省)。
    prompt_cache: PromptCache | None = None
    #: 查证过的结论:True/False = 已知,None = 没查证过(维持现状:照发,被拒了再降级)。
    #: 和上面那一格是两回事 —— 那是"用户填了什么",这是"我们知道什么"。
    known_structured_output: bool | None = None
    #: 「看图」没填时运行时用的值(模型参考表，见 app/ai/model_reference);None = 参考表也说不上来，按不看图。
    known_vision: bool | None = None
    #: 这个模型**真正发得出去**的思考档位(见 domain/providers/thinking)。空 = 一档都发不出。
    #: 设置页据此在「推理模型」旁边说清楚:开着这个开关也不会有档位可选,那不是配错了。
    thinking_levels: list[str] = Field(default_factory=list)
    #: 生成参数按什么来 —— `model:<provider>/<model>` 或 `profile:<id>`,留空 = 跟随目录。
    generation_capability_ref: str | None = None
    #: 按生成类型分别声明。双能力模型不能让 image 与 video 共用一个引用。
    generation_capability_refs: dict[str, str] = Field(default_factory=dict)
    #: 这个模型的生成参数是**认出来的**还是落到兜底。界面据此分开"确实没有参数"和
    #: "我们不认识这个模型" —— 合成一个的话,后者会静默地什么都不显示。
    generation_capabilities_known: bool = True
    generation_capabilities_known_by_kind: dict[str, bool] = Field(default_factory=dict)


class ProviderModelUpdate(ApiModel):
    """模型行的增改。传 null 的运行时项表示**清除**、回到跟随目录/保守默认。"""

    model_id: str | None = Field(default=None, min_length=1, max_length=160)
    display_name: str | None = None
    capability_ids: list[str] | None = None
    enabled: bool | None = None
    context_window: int | None = None
    max_output_tokens: int | None = None
    reasoning: bool | None = None
    vision: bool | None = None
    reasoning_effort: bool | None = None
    developer_role: bool | None = None
    structured_output: bool | None = None
    prompt_cache: PromptCache | None = None
    generation_capability_ref: str | None = None
    generation_capability_refs: dict[str, str | None] | None = None


class OAuthPromptOut(ApiModel):
    """登录流程中需要用户作答的一步(输入授权码、选账号……)。"""

    prompt_id: str
    prompt_type: str = "text"
    message: str = ""
    placeholder: str = ""
    options: list[dict] = Field(default_factory=list)


class OAuthLoginOut(ApiModel):
    """一次登录的当前状态。前端轮询它,拿到什么就展示什么。"""

    login_id: str
    status: str  # running | done | error | cancelled
    #: pi 的 AuthEvent 原样透传(auth_url / device_code / progress / info)。
    #: 刻意不翻译成自定义结构:上游加一种事件时,前端至少还能拿到原文而不是空白。
    events: list[dict] = Field(default_factory=list)
    prompt: OAuthPromptOut | None = None
    error: str = ""
    models: list[ProviderModelOut] = Field(default_factory=list)


class ProviderHealthOut(ApiModel):
    """一次探活的结果。`supported=False` 表示这类档案没法探(订阅计划没有我们持有的端点),
    界面据此整列不显示,而不是显示一个假的"离线"。"""

    supported: bool
    online: bool = False
    latency_ms: int | None = None
    detail: str = ""


class ProviderQuotaMetricOut(ApiModel):
    """一条额度指标。

    各家的额度类型和周期对不齐,所以不压成单一数字:每条指标自带 kind(百分比 / 余额)、
    周期长度与重置时间,怎么展示交给前端。硬归一要么丢信息,要么得为它编一个不存在的分母。
    """

    key: str
    kind: str  # percent | balance
    used_percent: float | None = None
    used: float | None = None
    limit: float | None = None
    unit: str | None = None
    window_seconds: int | None = None
    resets_at: str | None = None
    unlimited: bool = False


class ProviderQuotaOut(ApiModel):
    """一次额度查询的结果。

    `supported=False` 与 `error` 是两回事:前者是这家压根没有可查的端点(界面该说"不支持"),
    后者是这次没查成(界面该说原因并允许重试)。混成一个会让"查不了"和"查失败"长一样。
    """

    supported: bool
    plan: str | None = None
    metrics: list[ProviderQuotaMetricOut] = Field(default_factory=list)
    fetched_at: float | None = None
    error: str = ""


class PricingPrefillOut(ApiModel):
    """一键预填计价规则的结果。几个数分开报,是为了让「建了几条、还差什么」可解释:
    是端点目录报的价还是官方价目表补的,是本来就配齐了还是确实查不到价。"""

    #: 本次新建的规则条数 = 下面两项之和。
    created: int
    #: 其中按端点模型目录的报价建的。
    created_from_catalog: int
    #: 其中按官方价目表(domain/billing/price_reference)建的。
    created_from_reference: int
    #: 新建的规则里带分时段价格的条数(如 DeepSeek 的高峰 / 空闲价)—— 界面单独说一句,
    #: 免得用户以为记的只是一个固定价。
    created_with_time_prices: int
    #: 这条连接上的模型总数(目录 ∪ 已配置的模型行)。
    models_seen: int
    #: 其中找得到价的模型数(目录报了,或价目表里有)。
    models_with_price: int
    #: 预填之后仍没有任何规则能计价的模型 —— 剩下要手填的就是这几个。
    unpriced_models: list[str]


class OAuthAnswerIn(ApiModel):
    prompt_id: str
    answer: str


class ProviderCredentialIn(ApiModel):
    """我在某条连接上的钥匙。"""

    api_key: str | None = None
    #: ProviderDefinition 里标了 secret 而不落 api_key 的那几个(火山 ak/sk、快手 secret_key)。
    secrets: dict[str, str] = Field(default_factory=dict)


class ProviderCredentialOut(ApiModel):
    profile_id: str
    key_hint: str = ""
    is_mine: bool = True


class ProviderProfileCreate(ApiModel):
    name: str = Field(min_length=1, max_length=120)
    vendor: str = Field(min_length=1, max_length=60)
    #: Adapter-specific form values, keyed by VendorFieldOut.key.
    config: dict[str, str] = Field(default_factory=dict)
    #: 服务端从既有档案复制 secret 字段(如同一把方舟 Key 配到另一能力的独立档案),
    #: 密钥全程不出后端、不下发前端。仅在本档案未显式提供该字段时生效。
    copy_credentials_from: str | None = None
    #: 鉴权方式("oauth" / "api_key");不传则取该 vendor 的默认(见 default_auth_type)。
    #: 非该 vendor 支持的值会被收敛掉,而不是报错——UI 只会给出支持的选项。
    auth_type: str | None = None


class ProviderProfileUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    #: Adapter-specific form values, keyed by VendorFieldOut.key.
    config: dict[str, str] | None = None
    enabled: bool | None = None
    auth_type: str | None = None


class VendorFieldOut(ApiModel):
    """One adapter-specific setting the form should collect."""

    key: str
    label: str
    storage: str = "extra"
    secret: bool = False
    required: bool = False
    default: str = ""
    hint: str = ""


class ProviderProfileOut(OrmModel):
    id: str
    name: str
    vendor: str
    capability_ids: list[str] = Field(default_factory=list)
    base_url: str
    enabled: bool
    created_at: datetime
    #: **我自己**那把钥匙的尾四位(订阅计划是「已登录」)。别人的钥匙这里一律为空 ——
    #: 连尾数都不该露(见 domain/providers/credentials)。
    key_hint: str = ""
    #: 我在这条连接上配过自己的钥匙吗。没配 → 这条连接对我不可用,界面直说。
    is_mine: bool = False
    #: 这条连接上存过钥匙,但**解不开**(主密钥换了/丢了)。读出来的密钥字段会是空的 —— 界面要说清
    #: 原因,否则用户只会以为自己的密钥消失了,然后一遍遍重填。
    config_unreadable: bool = False
    #: 这条连接**是一个插件实例**(提供生成能力的插件,见 ADR 0020)。有值时它由插件管理:
    #: 名字、地址、模型都跟着插件实例走,钥匙在插件实例上;设置页只读、点过去是插件页。
    plugin_instance_id: str | None = None
    #: 那个插件实例属于哪个包 —— 界面「去插件页」据此直接选中它。
    plugin_package_id: str | None = None
    #: Non-secret extras come back verbatim; secret ones only as "…abcd", never in full —
    #: same rule as api_key/key_hint.
    extra: dict[str, str] = Field(default_factory=dict)
    #: Masked, adapter-shaped config for the settings form; secret fields are hints only.
    config: dict[str, str] = Field(default_factory=dict)
    auth_type: str = "api_key"
    #: OAuth 档案是否已登录。**只回布尔**,令牌本身任何接口都不下发。
    oauth_linked: bool = False
    #: 这家有没有可查的额度接口。前端据此决定要不要摆「查询额度」——不给这个字段的话,
    #: 按钮会对着 Kimi/xAI 这类没有端点的供应商也亮着,点下去只能回一句"不支持",
    #: 等于摆了个做不到的操作。
    quota_supported: bool = False
    #: access token 是否已过期。`oauth_linked` 只说"存过凭据",不说"现在有效" —— 两者分开,
    #: 卡片才能把「已授权但令牌过期」如实说出来,而不是让用户看着"已授权"却处处碰壁。
    #: 过期不等于要重新授权:下次对话时 pi 会自动刷新(见 domain/providers/quota 的注释)。
    oauth_expired: bool = False

    #: ORM 列 capability_ids 可为 None(=沿用 vendor 默认);model_validate 时先归一成 []。
    #: 路由 _profile_out 随后会覆写成实际生效能力(effective_capability_ids)。
    @field_validator("capability_ids", mode="before")
    @classmethod
    def _caps_none_to_list(cls, value: object) -> object:
        return value if value is not None else []


class ProviderDefaultOut(ApiModel):
    capability: str
    provider_profile_id: str | None = None
    model: str = ""
    #: 这是我自己设的,还是部署给的起点(见 db.models.ProviderDefault)。界面据此区分,
    #: 否则"我没设过却有值"看着像 bug。
    is_mine: bool = False
    #: 用这一格的模型时思考到哪一档;留空 = 关。只有子智能体那格读它(见 db.models.ProviderDefault)。
    thinking_level: ThinkingLevel | None = None


class CapabilityModelOut(ApiModel):
    """某能力下的一个候选模型(跨连接)。

    界面直接列它 —— 一个模型现在自带能力与连接,"先选供应商再选模型"那两级下拉是模型还不是
    实体时的形状:它逼着用户先知道"这个模型在哪条连接下",而那恰恰是他不关心的。
    """

    provider_profile_id: str
    provider_name: str
    model: str
    display_name: str = ""
    #: 哪样东西的哪个入口(ADR 0045:ComfyUI 一张工作流的完整工作流和表单是同一组)。界面据此写第二行「来自 X · 连接名」、
    #: 同一组的挨着摆;不属于哪一组是 null。
    group: EntryGroupOut | None = None
    #: 这个模型会不会思考。False = 完全不支持,界面上就不该出现思考档位这个控件。
    #: None = 还没探明(端点没报、用户没细分过),按"可能会"处理 —— 少一个档位比多一个更坏。
    reasoning: bool | None = None
    #: 能不能**分档**(low/medium/high)。False/None 而 reasoning 为真 = 只能开/关。
    reasoning_effort: bool | None = None
    #: 这个模型**真正发得出去**的思考档位(见 domain/providers/thinking)。空 = 一档都发不出,
    #: 界面据此说"这条连接发不出思考档位",而不是摆四个做同一件事的选项。
    #: 这和上面两个字段是两回事:那两个说"这个模型会不会思考、能不能分档",
    #: 这个说"**我们**能不能把话传过去"。Kimi k3 会思考、也分档,但关不掉。
    thinking_levels: list[str] = []


class ProviderDefaultUpdate(ApiModel):
    """整格覆盖:模型(两样都空 = 清除)和思考档一起写。"""

    provider_profile_id: str | None = None
    model: str = Field(default="", max_length=160)
    thinking_level: ThinkingLevel | None = None


class PricingTimeWindow(ApiModel):
    """分时段价格里的一个时段(见 domain/billing/price_schedule)。

    这里只管形状;钟点格式、是否重叠、时区对不对由领域层校验 —— 那边的报错带界面语言,
    这里用 pattern 拦下来只会得到一句英文的 Pydantic 报错。
    """

    #: 规则时区里的钟点,`HH:MM`,左闭右开;`end` 早于 `start` 即跨午夜。
    start: str = Field(max_length=5)
    end: str = Field(max_length=5)
    #: ISO 星期(1 = 周一 … 7 = 周日),按时段开始的那天算;空 = 每天。
    weekdays: list[int] = Field(default_factory=list, max_length=7)
    #: 这个时段里的单价,币种与计价单位同规则。
    unit_amount_micros: int = Field(ge=0)


class ProviderPricingRuleCreate(ApiModel):
    workspace_id: str | None = None
    provider_profile_id: str | None = None
    provider: str = Field(default="", max_length=80)
    capability: str = Field(min_length=1, max_length=40)
    model: str = Field(default="", max_length=160)
    #: 这条价只对哪个输出分辨率(720p、1080p、2k……)生效;空 = 不限分辨率。存成小写。
    resolution: str = Field(default="", max_length=16)
    billing_unit: str = Field(min_length=1, max_length=40)
    unit_amount_micros: int = Field(ge=0)
    time_prices: list[PricingTimeWindow] = Field(default_factory=list, max_length=24)
    time_zone: str = Field(default="", max_length=64)
    currency: str = Field(default="USD", min_length=1, max_length=8)
    source: str = Field(default="manual", max_length=40)
    notes: str = Field(default="", max_length=2000)
    effective_from: datetime | None = None
    effective_to: datetime | None = None


class ProviderPricingRuleUpdate(ApiModel):
    workspace_id: str | None = None
    provider_profile_id: str | None = None
    provider: str | None = Field(default=None, max_length=80)
    capability: str | None = Field(default=None, min_length=1, max_length=40)
    model: str | None = Field(default=None, max_length=160)
    resolution: str | None = Field(default=None, max_length=16)
    billing_unit: str | None = Field(default=None, min_length=1, max_length=40)
    unit_amount_micros: int | None = Field(default=None, ge=0)
    time_prices: list[PricingTimeWindow] | None = Field(default=None, max_length=24)
    time_zone: str | None = Field(default=None, max_length=64)
    currency: str | None = Field(default=None, min_length=1, max_length=8)
    source: str | None = Field(default=None, max_length=40)
    notes: str | None = Field(default=None, max_length=2000)
    effective_from: datetime | None = None
    effective_to: datetime | None = None


class ProviderPricingRuleOut(OrmModel):
    id: str
    workspace_id: str | None = None
    provider_profile_id: str | None = None
    provider: str
    capability: str
    model: str
    #: 这条连接上该模型的显示名(来自 ProviderModel.display_name)。空 = 没有目录名,界面用 model id。
    model_display_name: str = ""
    #: MosaelCloud 的官方积分单价:由网关目录同步,本地不能改、不能删。见 domain/providers/cloud_vendor。
    locked: bool = False
    #: 只对这个输出分辨率生效(小写);空 = 不限分辨率。
    resolution: str = ""
    billing_unit: str
    #: 基础价:不落在任何时段里的时刻按它计。
    unit_amount_micros: int
    time_prices: list[PricingTimeWindow] = Field(default_factory=list)
    time_zone: str = ""
    currency: str
    source: str
    notes: str
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ProviderUsageEventOut(OrmModel):
    id: str
    workspace_id: str
    provider_profile_id: str | None = None
    provider: str
    model: str
    capability: str
    operation: str
    source_type: str
    source_id: str
    job_id: str | None = None
    agent_message_id: str | None = None
    status: str
    duration_seconds: float | None = None
    units: dict
    raw_usage: dict
    cost_micros: int | None = None
    currency: str
    cost_confidence: str
    #: 没能定价的原因(目前只有 `mixed_currency`:对上的规则币种不一致)。见 ProviderUsageEvent。
    unpriced_reason: str | None = None
    pricing_rule_id: str | None = None
    created_at: datetime


class VendorPresetOut(ApiModel):
    vendor: str
    label: str
    capability_ids: list[str] = Field(default_factory=list)
    base_url: str = ""
    default_model: str = ""
    capabilities: str = ""
    #: Adapter-specific configuration inputs. The form renders these, so adding a vendor stays
    #: a one-dict-entry change.
    fields: list[VendorFieldOut] = Field(default_factory=list)
    #: 支持的鉴权方式,顺序即优先级。含 "oauth" 的档案表单渲染「登录」而不是密钥输入框。
    auth: list[str] = Field(default_factory=lambda: ["api_key"])
    #: 这家的对话由 pi 的原生 Provider 承载(订阅授权的几家、Google Gemini):只在智能体、画板、工作流里能用,
    #: 字幕翻译、发布文案、提示词优化这类直连调用不走它。表单据此多说一句,免得人以为配错了。
    native_chat: bool = False
