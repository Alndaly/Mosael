"""**官方价目表:各家在自己价目页上挂出来的单价,以及每一个数是从哪一页抄来的。**

## 为什么需要这张表

「按目录预填」原本只有一个价源:供应商的 `/models` 目录(或订阅登录时带回的那份)。而**多数
端点根本不在目录里报价** —— DeepSeek、百炼、方舟、Kimi、MiniMax 的官方端点都只列 id。于是
用户点下去,得到的几乎总是「没有新建规则」,几十个模型只能一条条手抄。生图、生视频、语音合成
更是从来没被预填过:目录只可能给对话的 token 价。

这张表补的就是这一块。它和 `domain/providers/model_limits` 是同一性质:**查证过的事实**,不是猜。

## 五条约定

1. **只写查证过的。**每一条都要能在它记的那一页上找到原数;查不到、页面打不开、写得有歧义的
   一律不收(列在下面的「未收录」里)。不从同门型号外推,不用第三方汇总站当来源。
2. **按厂商原样记。**币种照抄(人民币就是 CNY,不换算成美元);厂商按「元/万字符」报的,
   `per=10_000` 记在条目上,而不是自己先除好 —— 这样对着价目页一眼能核。
3. **按输出分辨率分档的价,每档一条;别的分档只记基础档。**规则有分辨率这一格(见
   ProviderPricingRule.resolution):基础档记成不限分辨率的那条(`resolution` 为空,没单列的分辨率
   按它估),价目页列出的其余档各记一条(`resolution="1080p"` 这样,小写)。每一档的备注都写清自己是
   哪一档。千问按输入长度分档、Seedance 分「含不含视频输入」—— 这些规则匹配不了,只记最常用的那一档
   (输入最短 / 不含视频输入),备注里把其余档位写出来,用户用的是别的档一眼就知道要改。
   拿不准哪档算"基础"的,宁可不收。
4. **分时段的价按厂商的时段原样记。**高峰 / 空闲这种按钟点变的价是**同一条规则**的价目
   (见 `domain/billing/price_schedule`):条目的 `amount` 是厂商说的「其余时段」那个价,`time_prices`
   是它明确列出钟点的时段,`time_zone` 是它公布时段用的时区 —— 不替厂商换算成 UTC。
   厂商只说了「其余时段」的,「其余」就是基础价(DeepSeek:列出的是高峰,其余全是空闲)。
5. **中转站只按 id 精确匹配,而且只在 id 唯一属于某一家时。**中转(OpenAI 兼容端点、Evolink、
   OpenRouter)后面挂的可能是任何一家,它们自己的收费也可能和原厂不同 —— 所以只在「这个 id
   只有一家在卖」时才借用原厂价,并在规则备注里说明那是原厂价。
   中转**自己的**条目(`vendor` 就是这家中转)先查:中转自己挂出来的价(Evolink 的价目页),或者中转
   自己起的型号名(147ai 的 gpt-image-2-client)—— 后者没有公开价时按对应原厂型号记参考价,备注写明。
   借原厂价只从原厂的条目里借,不从别家中转的条目里借。

## 来源(2026-09 查证)

每一条都带自己的 `source`(价目页 URL)与 `checked`(查证年月),规则备注里会原样带上。
`tests/test_price_reference.py` 盯着这张表的形状:有来源、有日期、金额为正、单位与能力都是
系统认识的、换算成 micros 不丢精度、同一格不重复。

改一条就更新那一条的 `checked`;价目页改版了就整家重查,不要只改一个数。

## 未收录(2026-09 这一轮)

- **价目页上已经没有的**:deepseek-chat / deepseek-reasoner、moonshot-v1-* / kimi-latest、MiniMax-M1 /
  Text-01、Veo 全系、方舟在国内已关停的 Seedance 1.5 pro / 1.0 lite、Seedream 3.0、SeedEdit 3.0。
- **只给比例、不给数字的**:百炼的缓存命中价(「标准输入价的 20% / 10%」);qwen3.8-max / flash 的缓存价
  只在控制台里有。
- **拿不准基础档的**:wan2.2-t2v-plus(没有 720P 档)、wan2.6-i2v-flash(有声 / 无声两价,适配器不指定)、
  qwen-image-3.0-pro(1K / 2K 两价)、Seedream 5.0 pro(按像素两档)、MiniMax-H3-Max(480P / 768P)。
- **计量对不上的**:qwen-tts-flash、gpt-realtime-2.1-mini 按 token 计价,而语音合成记的是字符数。
- **对应关系要靠推断的**:火山 seed-tts-1.0(价目页不用这个名字)。
- **应用里的连接做不了的**:方舟的豆包对话模型、MiniMax 语音与生图、Gemini 生图(Nano Banana)与 Imagen —— 价查到了,
  等对应的适配器接入、预设声明了能力再收(测试盯着「能力必须是这家连接提供的」)。
- **可灵(Kling)**:按「单位 / 积分」计价,国内 1 积分 = 1 元、国际 1 单位 = $0.14,一家两币;而应用
  判断不出这条连接开的是哪边的账户,又分有声 / 无声、带不带视频输入 —— 不收。
- **数字人(ADR 0028)没收的**:火山即梦 OmniHuman 1.5 与 HeyGen(Avatar IV、对口型)的官方价目页要登录或靠脚本渲染,
  取不到原文,只找到第三方汇总;Hedra Character-3 按积分计价;可灵数字人 / 对口型和可灵视频同一个一家两币的问题。
- **中转站自己的价**:目录报了价就用目录的。中转自己的价目页查得到、用户在用的才收(约定 5);
  Evolink 上的 Suno(产品页写「8 积分 ≈ $0.118 / 两首」)只给了积分折算、不是按次挂牌价,不收。
- **音频生成(ADR 0022)没收的**:可灵文生音效 / 视频生音效(每次 0.25 单位 / 积分,和可灵视频同一个一家两币的问题);
  百炼 qwen-audio-3.1-tts-next(按 token 计价,而文档说计费按生成时长,换算关系没写);火山音乐的预付费
  资源包(包价,不是按次价);Lyria RealTime(价目页没有列)。

## 分时段计价(2026-09 查证)

- **DeepSeek**(api-docs.deepseek.com):北京时间周一至周五(不含法定节假日)9:00–12:00、
  14:00–18:00 为高峰,其余(含周末、节假日全天)为空闲,空闲价是高峰价的一半 —— 已按时段收录。
  规则分不出法定节假日,节假日的工作日白天会按高峰价估(偏高,不会少算)。
- **火山方舟**:deepseek-v4.1-flash 同样分高峰 / 空闲(北京时间工作日 09:00–12:00、14:00–18:00);
  应用里的方舟连接只做生图/生视频,对话模型本来就不收。
- **百炼国际站**:DeepSeek 系列分忙 / 闲时(UTC+8 22:00–08:00 为闲时),部分千问模型在香港、
  法兰克福、弗吉尼亚、东京地域有夜间价;表里记的是新加坡地域的千问,那里不分时段 —— 不收。
- **没有分时段价的**:百炼国内、Kimi(国内 / 国际)、MiniMax(国内 / 国际)、OpenAI、Anthropic。
  OpenAI 的 Batch / Flex、Anthropic 的 Batch 是**调用方式**的折扣,不是时段,不按时段建模。
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from urllib.parse import urlparse

#: 这一轮查证的年月。条目默认取它;单独重查过的条目写自己的。
CHECKED = "2026-09"

#: 价格适用的地区。中国内地和国际站对同一个模型常常是两个价、两种币。
REGIONS = ("cn", "intl", "global")


@dataclass(frozen=True)
class TimePrice:
    """一个时段的挂牌价。钟点是条目 `time_zone` 里的,`weekdays` 为 ISO 星期、空 = 每天
    (语义与 domain/billing/price_schedule 相同);`amount` 与条目的 `amount` 同单位、同 `per`。"""

    start: str
    end: str
    amount: str
    weekdays: tuple[int, ...] = ()

#: 这几家的"官方端点"本身就是中转:后面挂的是任意厂商的模型,只能按 id 借原厂价(见约定 5)。
RELAY_VENDORS = frozenset({"openai-compatible", "evolink", "openrouter", "fal", "replicate"})

#: 国际站的域名。连接的 Endpoint 落在这里 → 只认 `intl` / `global` 的条目。
#: 没列出来的厂商(或 Endpoint 不在这里)按 `cn` 算 —— 表里国内厂商记的都是国内价。
_INTL_HOSTS: dict[str, tuple[str, ...]] = {
    "alibaba": ("dashscope-intl.aliyuncs.com",),
    "moonshot": ("api.moonshot.ai",),
    "minimax": ("api.minimax.io",),
    "bytedance": ("bytepluses.com", "ark.ap-southeast"),
}

#: 这几家有自己的官方 Endpoint;连接的 Endpoint 改到了别处,就是拿它的协议接了中转。
_OFFICIAL_HOSTS: dict[str, tuple[str, ...]] = {
    "bfl": ("api.bfl.ai", "api.us.bfl.ai", "api.eu.bfl.ai"),
    "openai": ("api.openai.com",),
    "google": ("generativelanguage.googleapis.com",),
}


@dataclass(frozen=True)
class ListPrice:
    """一个模型在一个计价单位上的挂牌价。

    `amount` 用字符串:0.8 写成浮点再乘一百万,出来的是 799999.9999;这里的数要能和价目页逐字对上。
    `per` 是厂商按多少个 `billing_unit` 报一个价 —— 「元/万字符」就是 `character` + `per=10_000`。
    `million_*` 单位本身已经是「每百万」,`per` 保持 1。
    """

    vendor: str
    model: str
    capability: str
    billing_unit: str
    amount: str
    currency: str
    source: str
    per: int = 1
    region: str = "global"
    #: 档位、条件之类要让用户知道的话,(中文, 英文) 各一句 —— 它会进规则备注,按点预填时的界面
    #: 语言取一句。分档的价、`per` 不为 1 的价必须写(约定 2、3),测试盯着。
    remark: tuple[str, str] = ("", "")
    #: True = 按前缀匹配(如带日期后缀的一族);默认精确匹配。
    prefix: bool = False
    checked: str = CHECKED
    #: 分时段价(约定 4)。`amount` 是其余时段的价;这里是厂商列出钟点的那几段。
    time_prices: tuple[TimePrice, ...] = ()
    #: 上面那些钟点的时区(IANA 名)。有时段就必须有(测试盯着)。
    time_zone: str = ""
    #: 这一档只对哪个输出分辨率(小写);空 = 基础档,不限分辨率(约定 3)。
    resolution: str = ""

    @property
    def unit_amount_micros(self) -> int:
        """换算成规则里存的「每个计价单位多少 micros」。表里的数保证能整除(测试盯着)。"""
        return int(Decimal(self.amount) * 1_000_000 / self.per)

    @property
    def time_prices_micros(self) -> tuple[dict[str, object], ...]:
        """换算成规则上存的时段形状(见 domain/billing/price_schedule)。"""
        return tuple(
            {
                "start": window.start,
                "end": window.end,
                "weekdays": list(window.weekdays),
                "unit_amount_micros": int(Decimal(window.amount) * 1_000_000 / self.per),
            }
            for window in self.time_prices
        )

    def remark_for(self, locale: str) -> str:
        zh, en = self.remark
        return en if locale == "en" else zh

    def matches(self, model_id: str) -> bool:
        name = model_id.strip().lower()
        key = self.model.lower()
        return name.startswith(key) if self.prefix else name == key


def _p(
    vendor: str,
    model: str,
    capability: str,
    billing_unit: str,
    amount: str,
    currency: str,
    source: str,
    **extra: object,
) -> ListPrice:
    return ListPrice(vendor, model, capability, billing_unit, amount, currency, source, **extra)  # type: ignore[arg-type]


def _chat(
    vendor: str,
    model: str,
    currency: str,
    source: str,
    *,
    input: str,
    output: str,
    cache_read: str = "",
    cache_write: str = "",
    **extra: object,
) -> list[ListPrice]:
    """对话模型的一组 token 价(每百万)。缓存价只在价目页**写出数字**时才填 —— 只给了「输入价的
    两成」这类比例的(百炼)不填:那是我们自己算的数,不是挂牌价。"""
    units = (
        ("million_input_token", input),
        ("million_output_token", output),
        ("million_cache_read_token", cache_read),
        ("million_cache_write_token", cache_write),
    )
    return [_p(vendor, model, "chat", unit, amount, currency, source, **extra) for unit, amount in units if amount]


# ---------------------------------------------------------------------------------------------
# 表本体。每家一段,段首写价目页;条目顺序照价目页。
# ---------------------------------------------------------------------------------------------

# —— DeepSeek ——
# 只有 deepseek-flash 与 deepseek-v4-pro 两个在售;deepseek-chat / deepseek-reasoner 两页都已不列,
# deepseek-v4-flash 等旧名页脚写着「对应模型已下线」—— 都不收。
# 分时段计价(2026-09 查证):「北京时间周一至周五(不含中国法定节假日)9:00 - 12:00、14:00 - 18:00
# 为高峰时段;其余时段,包括周末及中国法定节假日全天均为空闲时段」,空闲价是高峰价的一半。
# 页面列出钟点的是高峰,空闲是「其余」—— 所以基础价记空闲价,高峰作为工作日的两个时段(约定 4)。
_DEEPSEEK = "https://api-docs.deepseek.com/zh-cn/quick_start/pricing"
_DEEPSEEK_REMARK = (
    "基础价为空闲时段价;北京时间工作日 9:00–12:00、14:00–18:00 按高峰价(两倍)计。法定节假日官方按空闲价,"
    "规则分不出节假日,会按高峰价估",
    "Base price is the off-peak rate; weekdays 9:00–12:00 and 14:00–18:00 Beijing time use the peak rate (double). "
    "Public holidays are off-peak officially, but rules can't tell holidays apart and estimate them at peak",
)
_BEIJING = "Asia/Shanghai"
_WORKDAYS = (1, 2, 3, 4, 5)


def _deepseek(model: str, **units: tuple[str, str]) -> list[ListPrice]:
    """DeepSeek 的一个模型:每个计价单位给 (空闲价, 高峰价)。高峰是工作日的两段,其余是空闲。"""
    names = {"input": "million_input_token", "output": "million_output_token", "cache_read": "million_cache_read_token"}
    return [
        _p(
            "deepseek", model, "chat", names[unit], off_peak, "CNY", _DEEPSEEK,
            region="cn", remark=_DEEPSEEK_REMARK, time_zone=_BEIJING,
            time_prices=(
                TimePrice("09:00", "12:00", peak, _WORKDAYS),
                TimePrice("14:00", "18:00", peak, _WORKDAYS),
            ),
        )
        for unit, (off_peak, peak) in units.items()
    ]


_DEEPSEEK_PRICES = [
    *_deepseek("deepseek-flash", input=("1", "2"), output=("4", "8"), cache_read=("0.02", "0.04")),
    *_deepseek("deepseek-v4-pro", input=("4.5", "9"), output=("13.5", "27"), cache_read=("0.15", "0.3")),
]

# —— Kimi / Moonshot ——(platform.moonshot.cn / .ai 已分别跳到 platform.kimi.com / .ai)
# 只列 kimi-k3、kimi-k2.7-code(-highspeed)、kimi-k2.6;moonshot-v1-* 与 kimi-latest 已不在对话价目页上。
# 只有 K3 收缓存写入费:TTL 5 分钟那档是默认,记它;1 小时那档翻倍,写在备注里。
_KIMI_CN = "https://platform.kimi.com/docs/pricing/chat"
_KIMI_INTL = "https://platform.kimi.ai/docs/pricing/chat"
_KIMI_K3_CN_REMARK = (
    "缓存写入按默认的 5 分钟 TTL 计;1 小时 TTL 为 40 元/百万",
    "Cache write at the default 5-minute TTL; the 1-hour TTL is 40 CNY per 1M",
)
_KIMI_K3_INTL_REMARK = (
    "缓存写入按默认的 5 分钟 TTL 计;1 小时 TTL 为 $6/百万",
    "Cache write at the default 5-minute TTL; the 1-hour TTL is $6 per 1M",
)
_MOONSHOT_PRICES = [
    *_chat("moonshot", "kimi-k3", "CNY", _KIMI_CN, input="20", output="100", cache_read="2", cache_write="20", region="cn", remark=_KIMI_K3_CN_REMARK),
    *_chat("moonshot", "kimi-k2.7-code", "CNY", _KIMI_CN, input="6.5", output="27", cache_read="1.3", region="cn"),
    *_chat("moonshot", "kimi-k2.7-code-highspeed", "CNY", _KIMI_CN, input="13", output="54", cache_read="2.6", region="cn"),
    *_chat("moonshot", "kimi-k2.6", "CNY", _KIMI_CN, input="6.5", output="27", cache_read="1.1", region="cn"),
    *_chat("moonshot", "kimi-k3", "USD", _KIMI_INTL, input="3", output="15", cache_read="0.3", cache_write="3", region="intl", remark=_KIMI_K3_INTL_REMARK),
    *_chat("moonshot", "kimi-k2.7-code", "USD", _KIMI_INTL, input="0.95", output="4", cache_read="0.19", region="intl"),
    *_chat("moonshot", "kimi-k2.7-code-highspeed", "USD", _KIMI_INTL, input="1.9", output="8", cache_read="0.38", region="intl"),
    *_chat("moonshot", "kimi-k2.6", "USD", _KIMI_INTL, input="0.95", output="4", cache_read="0.16", region="intl"),
]

# —— xAI Grok ——
# 提示词达到 200K 的请求**整单**按翻倍价计;记的是 200K 以下那档。US 专属端点再贵 10%,不收。
_XAI = "https://docs.x.ai/developers/models"
_XAI_REMARK = (
    "提示词不足 200K 的价;达到 200K 的请求整单按两倍计",
    "Price below 200K prompt tokens; requests at or above 200K are billed at double for every token",
)
#: (模型, 输入, 输出, 缓存命中输入)
_XAI_ROWS = (
    ("grok-4.7", "2", "6", "0.5"),
    ("grok-4.6", "2", "6", "0.5"),
    ("grok-4.5", "2", "6", "0.3"),
    ("grok-4.3", "1.25", "2.5", "0.2"),
    ("grok-4.20-0309-reasoning", "1.25", "2.5", "0.2"),
    ("grok-4.20-0309-non-reasoning", "1.25", "2.5", "0.2"),
    ("grok-4.20-multi-agent-0309", "1.25", "2.5", "0.2"),
    ("grok-build-0.1", "1", "2", "0.2"),
)
_XAI_PRICES = [
    entry
    for model, i, o, r in _XAI_ROWS
    for entry in _chat("xai", model, "USD", _XAI, input=i, output=o, cache_read=r, remark=_XAI_REMARK)
]

# —— Anthropic Claude ——(模型 id 取自同站 models/overview 与 model-deprecations)
# 缓存写入按 5 分钟那档(1 小时那档是输入价的两倍);4.6 起 1M 窗口不加价;inference_geo=us 另加一成。
# 已退役的 Opus 4 / 4.1、Sonnet 4、Haiku 3.5 与限量开放的 Mythos 不收。
_ANTHROPIC = "https://platform.claude.com/docs/en/about-claude/pricing"
_ANTHROPIC_REMARK = (
    "缓存写入按 5 分钟那档;1 小时缓存写入为输入价的 2 倍",
    "Cache write at the 5-minute tier; 1-hour cache writes cost 2x the input price",
)
#: (模型, 输入, 输出, 缓存命中, 缓存写入 5 分钟)
_ANTHROPIC_ROWS = (
    ("claude-fable-5-1", "10", "50", "0.25", "12.5"),
    ("claude-fable-5", "10", "50", "1", "12.5"),
    ("claude-opus-5-5", "4", "20", "0.2", "5"),
    ("claude-opus-5", "5", "25", "0.5", "6.25"),
    ("claude-opus-4-8", "5", "25", "0.5", "6.25"),
    ("claude-opus-4-7", "5", "25", "0.5", "6.25"),
    ("claude-opus-4-6", "5", "25", "0.5", "6.25"),
    ("claude-opus-4-5-20251101", "5", "25", "0.5", "6.25"),
    ("claude-sonnet-5", "2", "10", "0.2", "2.5"),
    ("claude-sonnet-4-6", "3", "15", "0.3", "3.75"),
    ("claude-sonnet-4-5-20250929", "3", "15", "0.3", "3.75"),
    ("claude-haiku-4-5-20251001", "1", "5", "0.1", "1.25"),
    ("claude-haiku-4-5", "1", "5", "0.1", "1.25"),
)
_ANTHROPIC_PRICES = [
    entry
    for model, i, o, r, w in _ANTHROPIC_ROWS
    for entry in _chat(
        "anthropic", model, "USD", _ANTHROPIC, input=i, output=o, cache_read=r, cache_write=w, remark=_ANTHROPIC_REMARK
    )
]

# —— 阿里云百炼 ——(页面由脚本渲染,读的是帮助中心同域的 JSON 接口,内容与页面一致)
# 国内(北京)记人民币、国际(新加坡)记美元,各以本地价目页为准。
# 千问按**单次请求的输入长度**分档,整单按所在档计价:记最短那档,备注写出其余档。
# 缓存命中价页面只给「标准输入价的 20%(隐式)/ 10%(显式)」这样的比例,没有挂牌数字 —— 不填。
# 万相按输出分辨率分档:720P 是基础档,480P / 1080P 各一条(万相 2.7 在应用里默认 1080P)。
_BAILIAN_CN = "https://help.aliyun.com/zh/model-studio/model-pricing"
_BAILIAN_INTL = "https://www.alibabacloud.com/help/en/model-studio/model-pricing"


def _tiers(zh: str, en: str) -> tuple[str, str]:
    return (f"输入长度最短一档的价;{zh}", f"Shortest input-length tier; {en}")


def _non_thinking(zh: str, en: str) -> tuple[str, str]:
    return (f"非思考模式的输出价;{zh}", f"Non-thinking output price; {en}")


def _wan(model: str, tier_zh: str, tier_en: str) -> tuple[str, str]:
    zh, en = _WAN_INPUT.get(model, ("", ""))
    return (f"{tier_zh}{zh}", f"{tier_en}{en}")


#: 万相按输出分辨率分档:720P 是基础档(没单列的分辨率按它估),480P / 1080P 各一条。(国内, 国际)
_WAN_TIERS = {"": ("0.6", "0.1"), "480p": ("0.3", "0.05"), "1080p": ("1", "0.15")}


#: 这两个模型**输入视频也按秒计费**,而计量只记输出时长 —— 按规则算出来会偏低,备注里说清。
_WAN_INPUT = {
    "wan2.7-r2v": (";另按输入视频时长(最多 5 秒)计费", "; input video seconds (up to 5) are billed too"),
    "wan2.7-videoedit": (";输入视频时长同样计费", "; input video seconds are billed too"),
}

_ALIBABA_CHAT = [
    # 国内(北京)
    *_chat("alibaba", "qwen-max", "CNY", _BAILIAN_CN, input="2.4", output="9.6", region="cn"),
    *_chat("alibaba", "qwen3-max", "CNY", _BAILIAN_CN, input="2.5", output="10", region="cn",
           remark=_tiers("32K-128K 为 4/16 元,128K-256K 为 7/28 元", "32K-128K is 4/16 CNY, 128K-256K is 7/28 CNY")),
    *_chat("alibaba", "qwen3.8-max", "CNY", _BAILIAN_CN, input="12", output="36", region="cn"),
    *_chat("alibaba", "qwen3.8-max-prime", "CNY", _BAILIAN_CN, input="24", output="72", region="cn"),
    *_chat("alibaba", "qwen3.7-max", "CNY", _BAILIAN_CN, input="12", output="36", region="cn"),
    *_chat("alibaba", "qwen3.6-max-preview", "CNY", _BAILIAN_CN, input="9", output="54", region="cn",
           remark=_tiers("128K-256K 为 15/90 元", "128K-256K is 15/90 CNY")),
    *_chat("alibaba", "qwen-plus", "CNY", _BAILIAN_CN, input="0.8", output="2", region="cn",
           remark=_tiers(
               "非思考模式输出价,思考模式输出 8 元;128K-256K 为 2.4/20(思考 24)元,256K-1M 为 4.8/48(思考 64)元",
               "non-thinking output, thinking output is 8 CNY; 128K-256K is 2.4/20 (thinking 24) CNY, 256K-1M is 4.8/48 (thinking 64) CNY",
           )),
    *_chat("alibaba", "qwen-turbo", "CNY", _BAILIAN_CN, input="0.3", output="0.6", region="cn",
           remark=_non_thinking("思考模式输出 3 元", "thinking output is 3 CNY")),
    *_chat("alibaba", "qwen-flash", "CNY", _BAILIAN_CN, input="0.15", output="1.5", region="cn",
           remark=_tiers("128K-256K 为 0.6/6 元,256K-1M 为 1.2/12 元", "128K-256K is 0.6/6 CNY, 256K-1M is 1.2/12 CNY")),
    *_chat("alibaba", "qwen3.8-flash", "CNY", _BAILIAN_CN, input="0.8", output="2.7", region="cn"),
    *_chat("alibaba", "qwen-long", "CNY", _BAILIAN_CN, input="0.5", output="2", region="cn"),
    *_chat("alibaba", "qwen3-coder-plus", "CNY", _BAILIAN_CN, input="4", output="16", region="cn",
           remark=_tiers("32K-128K 为 6/24 元,128K-256K 为 10/40 元,256K-1M 为 20/200 元",
                         "32K-128K is 6/24 CNY, 128K-256K is 10/40 CNY, 256K-1M is 20/200 CNY")),
    *_chat("alibaba", "qwen3-coder-flash", "CNY", _BAILIAN_CN, input="1", output="4", region="cn",
           remark=_tiers("32K-128K 为 1.5/6 元,128K-256K 为 2.5/10 元,256K-1M 为 5/25 元",
                         "32K-128K is 1.5/6 CNY, 128K-256K is 2.5/10 CNY, 256K-1M is 5/25 CNY")),
    # 国际(新加坡)
    *_chat("alibaba", "qwen-max", "USD", _BAILIAN_INTL, input="1.6", output="6.4", region="intl"),
    *_chat("alibaba", "qwen3-max", "USD", _BAILIAN_INTL, input="1.2", output="6", region="intl",
           remark=_tiers("32K-128K 为 $2.4/$12,128K-256K 为 $3/$15", "32K-128K is $2.4/$12, 128K-256K is $3/$15")),
    *_chat("alibaba", "qwen3.8-max", "USD", _BAILIAN_INTL, input="2", output="6", region="intl"),
    *_chat("alibaba", "qwen-plus", "USD", _BAILIAN_INTL, input="0.4", output="1.2", region="intl",
           remark=_tiers("非思考模式输出价,思考模式输出 $4;256K-1M 为 $1.2/$3.6(思考 $12)",
                         "non-thinking output, thinking output is $4; 256K-1M is $1.2/$3.6 (thinking $12)")),
    *_chat("alibaba", "qwen-turbo", "USD", _BAILIAN_INTL, input="0.05", output="0.2", region="intl",
           remark=_non_thinking("思考模式输出 $0.5", "thinking output is $0.5")),
    *_chat("alibaba", "qwen-flash", "USD", _BAILIAN_INTL, input="0.05", output="0.4", region="intl",
           remark=_tiers("256K-1M 为 $0.25/$2", "256K-1M is $0.25/$2")),
    *_chat("alibaba", "qwen3.8-flash", "USD", _BAILIAN_INTL, input="0.15", output="0.47", region="intl"),
    *_chat("alibaba", "qwen3-coder-plus", "USD", _BAILIAN_INTL, input="1", output="5", region="intl",
           remark=_tiers("32K-128K 为 $1.8/$9,128K-256K 为 $3/$15,256K-1M 为 $6/$60",
                         "32K-128K is $1.8/$9, 128K-256K is $3/$15, 256K-1M is $6/$60")),
    *_chat("alibaba", "qwen3-coder-flash", "USD", _BAILIAN_INTL, input="0.3", output="1.5", region="intl",
           remark=_tiers("32K-128K 为 $0.5/$2.5,128K-256K 为 $0.8/$4,256K-1M 为 $1.6/$9.6",
                         "32K-128K is $0.5/$2.5, 128K-256K is $0.8/$4, 256K-1M is $1.6/$9.6")),
]

# 生图(每张)。第一代 qwen-image / -plus / -max、qwen-image-edit / -plus 已下线,不收;
# qwen-image-3.0-pro 按 1K/2K 分两档价,拿不准基础档,不收。
_ALIBABA_IMAGE = [
    *[
        _p("alibaba", model, "image", "image", amount, currency, source, region=region)
        for model, cn, intl in (
            ("qwen-image-2.0-pro", "0.5", "0.075"),
            ("qwen-image-2.0", "0.2", "0.035"),
            ("qwen-image-edit-max", "0.5", "0.075"),
        )
        for amount, currency, source, region in ((cn, "CNY", _BAILIAN_CN, "cn"), (intl, "USD", _BAILIAN_INTL, "intl"))
    ],
    _p("alibaba", "qwen-image-3.0", "image", "image", "0.18", "CNY", _BAILIAN_CN, region="cn",
       remark=("输出图 1K、2K 同价;带参考图时每张输入图另收 0.02 元", "Same price for 1K and 2K output; each input image adds 0.02 CNY")),
]

# 生视频(每秒,按输出分辨率分档)。wan2.2-t2v-plus 没有 720P 档、wan2.6-i2v-flash 分有声/无声两价
# 而适配器不指定是哪种 —— 拿不准基础档,不收。
_WAN_WITH_480P = ("wan2.5-t2v-preview", "wan2.5-i2v-preview")
_WAN_TIER_REMARK = {
    "": ("720P 的价(基础档,没单列的分辨率按它估)", "720P price (base tier; unlisted resolutions use it)"),
    "480p": ("480P 的价", "480P price"),
    "1080p": ("1080P 的价", "1080P price"),
}
_ALIBABA_VIDEO = [
    _p("alibaba", model, "video", "video_second", amount, currency, source, region=region, resolution=tier,
       remark=_wan(model, *_WAN_TIER_REMARK[tier]))
    for model in (
        "wan2.5-t2v-preview",
        "wan2.6-t2v",
        "wan2.7-t2v",
        "wan2.5-i2v-preview",
        "wan2.6-i2v",
        "wan2.7-i2v",
        "wan2.7-r2v",
        "wan2.7-videoedit",
    )
    for tier, (cn, intl) in _WAN_TIERS.items()
    if tier != "480p" or model in _WAN_WITH_480P
    for amount, currency, source, region in ((cn, "CNY", _BAILIAN_CN, "cn"), (intl, "USD", _BAILIAN_INTL, "intl"))
]

# 数字人(每秒,按成功生成的视频时长;ADR 0028)。价目表总页里没有这两个,单价写在各自的模型文档页上。
# 成片时长跟着驱动音频走,计量记的是产出的真实时长(runner._record_generation_usage)。
_BAILIAN_S2V = "https://help.aliyun.com/zh/model-studio/wan-s2v-api"
_BAILIAN_S2V_DETECT = "https://help.aliyun.com/zh/model-studio/wan-s2v-detect-api"
_BAILIAN_RETALK = "https://help.aliyun.com/zh/model-studio/videoretalk/"
_ALIBABA_DIGITAL_HUMAN = [
    # 说话照片提交之前,适配器先拿这张人像调一次 wan2.2-s2v-detect(见 adapters/alibaba/dashscope/digital_human.check_portrait)。
    # 文档页原话「wan2.2-s2v-detect 0.004元/张」「无论检测是否通过,只要请求成功就计费」,仅北京地域。
    _p("alibaba", "wan2.2-s2v-detect", "video", "image", "0.004", "CNY", _BAILIAN_S2V_DETECT, region="cn",
       remark=("说话照片之前的人像预检,按张计;检测不通过也计费;另有免费额度",
               "The portrait pre-check before a talking photo, per image; billed even when the check fails; free quota available")),
    _p("alibaba", "wan2.2-s2v", "video", "video_second", "0.5", "CNY", _BAILIAN_S2V, region="cn",
       remark=("480P 的价(应用默认,基础档);另有 100 秒免费额度", "480P price (the app default, base tier); 100 free seconds")),
    _p("alibaba", "wan2.2-s2v", "video", "video_second", "0.9", "CNY", _BAILIAN_S2V, region="cn", resolution="720p",
       remark=("720P 的价;另有 100 秒免费额度", "720P price; 100 free seconds")),
    _p("alibaba", "videoretalk", "video", "video_second", "0.08", "CNY", _BAILIAN_RETALK, region="cn",
       remark=("按生成视频的时长计;另有 1800 秒免费额度", "Billed by the generated video's length; 1,800 free seconds")),
]

# 语音合成(每万字符)。qwen-tts-flash / -latest 按 token 计价,而语音合成的计量是字符数,
# 对不上,不收;裸的 `qwen-tts` 这个 id 价目页上没有。
# 百炼一个汉字按 2 个字符计,而计量记的是 len(text) —— 中文会少算一半,备注里写明。
_ALIBABA_TTS = [
    _p("alibaba", model, "tts", "character", amount, currency, source, per=10_000, region=region,
       remark=(f"官方价 {listed}/万字符;一个汉字按 2 个字符计", f"Listed at {listed} per 10,000 characters; one Chinese character counts as 2"))
    for model, cn, intl in (
        ("qwen3-tts-flash", "0.8", "0.1"),
        ("cosyvoice-v2", "2", ""),
        ("cosyvoice-v3-flash", "1", "0.13"),
        ("cosyvoice-v3-plus", "2", "0.26"),
        ("cosyvoice-v3.5-flash", "0.8", ""),
        ("cosyvoice-v3.5-plus", "1.5", ""),
    )
    for amount, currency, source, region, listed in (
        (cn, "CNY", _BAILIAN_CN, "cn", f"{cn} 元" if cn else ""),
        (intl, "USD", _BAILIAN_INTL, "intl", f"${intl}" if intl else ""),
    )
    if amount
]

# —— 火山方舟(bytedance)——
# 价目页按**模型族**写(doubao-seedream-4-0),带版本号的 id 取自同站模型列表。
# Seedance 按 token 计价(元/百万 token),计费 token 数是任务回包的 usage.completion_tokens ——
# 适配器把它记成 output_tokens(见 adapters/bytedance/ark/video.seedance_usage),所以单位是
# million_output_token。分「输入含不含视频」两价(只记不含视频那档)、按输出分辨率分档:720P 是基础档,
# 1080P 另一条;480P 价目页没单列,按基础档估。
# 国内已关停的(Seedance 1.x、Seedream 3.0 / 4.x / 5.0 与 5.0-lite、SeedEdit 3.0)不收;
# Seedream 5.0 pro 按像素分两档价,拿不准基础档,不收。
# 豆包对话模型也在这页上,但应用里的方舟连接只做生图/生视频,记了也用不上 —— 不收。
_ARK_CN = "https://docs.volcengine.com/docs/82379/1544106"
_ARK_INTL = "https://docs.byteplus.com/en/docs/ModelArk/1544106"


def _seedance(model: str, amount: str, currency: str, source: str, region: str, zh: str, en: str, resolution: str = "") -> ListPrice:
    return _p("bytedance", model, "video", "million_output_token", amount, currency, source, region=region,
              remark=(zh, en), resolution=resolution)


_BYTEDANCE_PRICES = [
    # 生视频 · 国内
    _seedance("doubao-seedance-2-5-260628", "70", "CNY", _ARK_CN, "cn",
              "720P、输入不含视频的价(基础档);输入含视频为 42 元",
              "720P price without video input (base tier); with video input it is 42 CNY"),
    _seedance("doubao-seedance-2-5-260628", "77", "CNY", _ARK_CN, "cn",
              "1080P、输入不含视频的价;输入含视频为 46 元",
              "1080P price without video input; with video input it is 46 CNY", resolution="1080p"),
    _seedance("doubao-seedance-2-0-260128", "46", "CNY", _ARK_CN, "cn",
              "720P、输入不含视频的价(基础档);输入含视频为 28 元",
              "720P price without video input (base tier); with video input it is 28 CNY"),
    _seedance("doubao-seedance-2-0-260128", "51", "CNY", _ARK_CN, "cn",
              "1080P、输入不含视频的价;输入含视频为 31 元",
              "1080P price without video input; with video input it is 31 CNY", resolution="1080p"),
    _seedance("doubao-seedance-2-0-fast-260128", "37", "CNY", _ARK_CN, "cn",
              "原价,输入不含视频;输入含视频为 22 元;企业用户限时 7.5 折",
              "List price without video input; with video input it is 22 CNY; enterprise accounts get a time-limited 25% off"),
    _seedance("doubao-seedance-2-0-mini-260615", "23", "CNY", _ARK_CN, "cn",
              "原价,输入不含视频;输入含视频为 14 元;企业用户限时 4 折",
              "List price without video input; with video input it is 14 CNY; enterprise accounts get a time-limited 60% off"),
    # 生视频 · 国际(BytePlus ModelArk,id 前缀与国内不同)
    _seedance("dreamina-seedance-2-5-260628", "10.7", "USD", _ARK_INTL, "intl",
              "720P、输入不含视频的价(基础档);输入含视频为 $6.4",
              "720P price without video input (base tier); with video input it is $6.4"),
    _seedance("dreamina-seedance-2-5-260628", "11.7", "USD", _ARK_INTL, "intl",
              "1080P、输入不含视频的价;输入含视频为 $7.0",
              "1080P price without video input; with video input it is $7.0", resolution="1080p"),
    _seedance("dreamina-seedance-2-0-260128", "7", "USD", _ARK_INTL, "intl",
              "720P、输入不含视频的价(基础档);输入含视频为 $4.3",
              "720P price without video input (base tier); with video input it is $4.3"),
    _seedance("dreamina-seedance-2-0-260128", "7.7", "USD", _ARK_INTL, "intl",
              "1080P、输入不含视频的价;输入含视频为 $4.7",
              "1080P price without video input; with video input it is $4.7", resolution="1080p"),
    _seedance("dreamina-seedance-2-0-fast-260128", "5.6", "USD", _ARK_INTL, "intl",
              "原价,输入不含视频;输入含视频为 $3.3;限时 75 折", "List price without video input; with video input it is $3.3; time-limited 25% off"),
    _seedance("dreamina-seedance-2-0-mini-260615", "3.5", "USD", _ARK_INTL, "intl",
              "原价,输入不含视频;输入含视频为 $2.1;限时 4 折", "List price without video input; with video input it is $2.1; time-limited 60% off"),
    _seedance("seedance-1-0-pro-250528", "2.5", "USD", _ARK_INTL, "intl",
              "在线推理价;离线推理 $1.25", "Online inference price; offline is $1.25"),
    _seedance("seedance-1-0-pro-fast-251015", "1", "USD", _ARK_INTL, "intl",
              "在线推理价;离线推理 $0.5", "Online inference price; offline is $0.5"),
    # 生图(每张;参考图免费)
    *[
        _p("bytedance", model, "image", "image", amount, "CNY", _ARK_CN, region="cn")
        for model, amount in (
            ("doubao-seedream-5-0-flash-260915", "0.12"),
        )
    ],
    *[
        _p("bytedance", model, "image", "image", amount, "USD", _ARK_INTL, region="intl")
        for model, amount in (
            ("dola-seedream-5-0-flash-260915", "0.018"),
            ("seedream-5-0-lite-260128", "0.035"),
            ("seedream-4-5-251128", "0.04"),
            ("seedream-4-0-250828", "0.03"),
            ("seededit-3-0-i2i-250628", "0.03"),
        )
    ],
]

# —— 火山引擎豆包语音(volcano)——
# 只收直接写着对应名字的那一档:「豆包语音合成模型2.0」= seed-tts-2.0。seed-tts-1.0 对应哪个计费项
# 要靠推断(价目页不用这个名字),不收。
_VOLCANO_TTS = "https://www.volcengine.com/docs/6561/1359370"
_VOLCANO_PRICES = [
    _p("volcano", "seed-tts-2.0", "tts", "character", "3", "CNY", _VOLCANO_TTS, per=10_000, region="cn",
       remark=("官方价 3 元/万字符(按量后付费);预付费资源包更便宜", "Listed at 3 CNY per 10,000 characters (pay-as-you-go); prepaid packages cost less")),
]

# —— MiniMax ——(platform.minimaxi.com 的价目页已跳到 platform.minimax.cn;按量计费在 pricing-paygo 子页)
# 国内记人民币、国际站(api.minimax.io)记美元。M1 / Text-01 已不在价目页上,不收。
# 海螺 2.3 / 02 在「历史模型」一栏,仍在计价,照收;它们**按条**计价(768P 6 秒一档),记这一档。
# MiniMax-H3 按 768P / 2K 分档:768P 是基础档,2K(应用默认)另一条。
# MiniMax-H3-Max 按 480P / 768P 两档计价,拿不准基础档,不收。语音与生图的价查到了,但应用里的
# MiniMax 连接还不做这两样(见 provider_presets),记了也用不上 —— 不收。
_MINIMAX_CN = "https://platform.minimax.cn/docs/guides/pricing-paygo"
_MINIMAX_INTL = "https://platform.minimax.io/docs/guides/pricing-paygo"
_M3_CN = ("输入不超过 512K 的价(已是官方永久五折后的价);超过 512K 为 4.2/16.8 元,缓存读 0.84 元",
          "Price for inputs up to 512K (already at the permanent 50% discount); above 512K it is 4.2/16.8 CNY, cache read 0.84")
_M3_INTL = ("输入不超过 512K 的价(已是官方永久五折后的价);超过 512K 为 $0.6/$2.4,缓存读 $0.12",
            "Price for inputs up to 512K (already at the permanent 50% discount); above 512K it is $0.6/$2.4, cache read $0.12")


def _hailuo(zh: str, en: str) -> tuple[str, str]:
    return (f"按条计价,记的是 768P 6 秒一条;{zh}", f"Priced per video; this is the 768P 6-second price; {en}")


_MINIMAX_PRICES = [
    # 对话 · 国内
    *_chat("minimax", "MiniMax-M3", "CNY", _MINIMAX_CN, input="2.1", output="8.4", cache_read="0.42", region="cn", remark=_M3_CN),
    *_chat("minimax", "MiniMax-M2.7", "CNY", _MINIMAX_CN, input="2.1", output="8.4", cache_read="0.42", cache_write="2.625", region="cn"),
    *_chat("minimax", "MiniMax-M2.7-highspeed", "CNY", _MINIMAX_CN, input="4.2", output="16.8", cache_read="0.42", cache_write="2.625", region="cn"),
    *[
        entry
        for model in ("MiniMax-M2.5", "MiniMax-M2.1", "MiniMax-M2")
        for entry in _chat("minimax", model, "CNY", _MINIMAX_CN, input="2.1", output="8.4", cache_read="0.21", cache_write="2.625", region="cn")
    ],
    # 对话 · 国际
    *_chat("minimax", "MiniMax-M3", "USD", _MINIMAX_INTL, input="0.3", output="1.2", cache_read="0.06", region="intl", remark=_M3_INTL),
    *_chat("minimax", "MiniMax-M2.7", "USD", _MINIMAX_INTL, input="0.3", output="1.2", cache_read="0.06", cache_write="0.375", region="intl"),
    *_chat("minimax", "MiniMax-M2.7-highspeed", "USD", _MINIMAX_INTL, input="0.6", output="2.4", cache_read="0.06", cache_write="0.375", region="intl"),
    *[
        entry
        for model in ("MiniMax-M2.5", "MiniMax-M2.1", "MiniMax-M2")
        for entry in _chat("minimax", model, "USD", _MINIMAX_INTL, input="0.3", output="1.2", cache_read="0.03", cache_write="0.375", region="intl")
    ],
    # 生视频
    _p("minimax", "MiniMax-H3", "video", "video_second", "0.5", "CNY", _MINIMAX_CN, region="cn",
       remark=("768P 的价(基础档);参考图前 5 张免费,之后每张 0.2 元;输入视频另按秒计费",
               "768P price (base tier); the first 5 reference images are free, then 0.2 CNY each; input video is billed per second too")),
    _p("minimax", "MiniMax-H3", "video", "video_second", "0.8", "CNY", _MINIMAX_CN, region="cn", resolution="2k",
       remark=("2K 的价(应用默认);参考图前 5 张免费,之后每张 0.2 元;输入视频另按秒计费",
               "2K price (the app default); the first 5 reference images are free, then 0.2 CNY each; input video is billed per second too")),
    _p("minimax", "MiniMax-H3", "video", "video_second", "0.08", "USD", _MINIMAX_INTL, region="intl",
       remark=("768P 的价(基础档);超出的参考图每张 $0.04", "768P price (base tier); extra reference images are $0.04 each")),
    _p("minimax", "MiniMax-H3", "video", "video_second", "0.13", "USD", _MINIMAX_INTL, region="intl", resolution="2k",
       remark=("2K 的价(应用默认);超出的参考图每张 $0.04", "2K price (the app default); extra reference images are $0.04 each")),
    _p("minimax", "MiniMax-Hailuo-2.3", "video", "video", "2", "CNY", _MINIMAX_CN, region="cn",
       remark=_hailuo("768P 10 秒为 4 元,1080P 6 秒为 3.5 元", "768P 10 s is 4 CNY, 1080P 6 s is 3.5 CNY")),
    _p("minimax", "MiniMax-Hailuo-2.3-Fast", "video", "video", "1.35", "CNY", _MINIMAX_CN, region="cn",
       remark=_hailuo("768P 10 秒为 2.25 元,1080P 6 秒为 2.31 元", "768P 10 s is 2.25 CNY, 1080P 6 s is 2.31 CNY")),
    _p("minimax", "MiniMax-Hailuo-02", "video", "video", "2", "CNY", _MINIMAX_CN, region="cn",
       remark=_hailuo("768P 10 秒为 4 元,1080P 6 秒为 3.5 元,512P 6 秒为 0.6 元", "768P 10 s is 4 CNY, 1080P 6 s is 3.5 CNY, 512P 6 s is 0.6 CNY")),
    _p("minimax", "MiniMax-Hailuo-2.3", "video", "video", "0.28", "USD", _MINIMAX_INTL, region="intl",
       remark=_hailuo("768P 10 秒为 $0.56,1080P 6 秒为 $0.49", "768P 10 s is $0.56, 1080P 6 s is $0.49")),
    _p("minimax", "MiniMax-Hailuo-2.3-Fast", "video", "video", "0.19", "USD", _MINIMAX_INTL, region="intl",
       remark=_hailuo("768P 10 秒为 $0.32,1080P 6 秒为 $0.33", "768P 10 s is $0.32, 1080P 6 s is $0.33")),
    _p("minimax", "MiniMax-Hailuo-02", "video", "video", "0.28", "USD", _MINIMAX_INTL, region="intl",
       remark=_hailuo("768P 10 秒为 $0.56,1080P 6 秒为 $0.49,512P 6 秒为 $0.10", "768P 10 s is $0.56, 1080P 6 s is $0.49, 512P 6 s is $0.10")),
]

# —— OpenAI ——(读的是 developers.openai.com 的价目页,Standard 档)
# GPT-6 / 5.6 / 5.5 / 5.4 输入超过 272K 的请求整单按输入与缓存 2 倍、输出 1.5 倍计;记 272K 以下那档。
# GPT Image 按 token 计价,三种 token 三个价:文字输入、参考图(图像)输入、图像输出。适配器从回包
# usage 里分三格取数(见 adapters/openai/image.image_usage);没回 usage 的兼容端点只剩按提示词估的
# token,估出来的数不计价(见 domain/billing/usage.price_usage),账上照实是未定价,不会「只算了输入」。
# 念字的 gpt-realtime-2.1-mini 按音频 token 计价,而语音合成的计量是字符数,不收;tts-1 / tts-1-hd / gpt-4o-mini-tts
# 2027-01-06 停服,不再收。
_OPENAI = "https://developers.openai.com/api/docs/pricing"
_OPENAI_LONG = ("输入不超过 272K 的价;超过的请求整单按输入与缓存 2 倍、输出 1.5 倍计",
                "Price for prompts up to 272K; longer requests are billed at 2x input/cache and 1.5x output for the whole request")
#: (模型, 输入, 缓存命中, 缓存写入, 输出, 是否有 272K 长上下文档)
_OPENAI_CHAT_ROWS = (
    ("gpt-6-astra", "10", "1", "12.5", "50", True),
    ("gpt-6-sol", "2", "0.2", "2.5", "10", True),
    ("gpt-6-luna", "0.1", "0.01", "0.125", "0.5", True),
    ("gpt-5.6-terra", "2", "0.2", "2.5", "12", True),
    ("gpt-5.6-luna", "0.2", "0.02", "0.25", "1.2", True),
    ("gpt-5.5", "5", "0.5", "", "30", True),
    ("gpt-5.5-pro", "30", "", "", "180", True),
    ("gpt-5.4", "2.5", "0.25", "", "15", True),
    ("gpt-5.4-pro", "30", "", "", "180", True),
    ("gpt-5.4-mini", "0.75", "0.075", "", "4.5", False),
    ("gpt-5.4-nano", "0.2", "0.02", "", "1.25", False),
    ("gpt-5.2", "1.75", "0.175", "", "14", False),
    ("gpt-5.2-pro", "21", "", "", "168", False),
    ("gpt-5.1", "1.25", "0.125", "", "10", False),
    ("gpt-5", "1.25", "0.125", "", "10", False),
    ("gpt-5-pro", "15", "", "", "120", False),
    ("gpt-5-mini", "0.25", "0.025", "", "2", False),
    ("gpt-5-nano", "0.05", "0.005", "", "0.4", False),
    ("gpt-4.1", "2", "0.5", "", "8", False),
    ("gpt-4.1-mini", "0.4", "0.1", "", "1.6", False),
    ("gpt-4.1-nano", "0.1", "0.025", "", "0.4", False),
    ("gpt-4o", "2.5", "1.25", "", "10", False),
    ("gpt-4o-mini", "0.15", "0.075", "", "0.6", False),
    ("o3", "2", "0.5", "", "8", False),
    ("o3-pro", "20", "", "", "80", False),
    ("o4-mini", "1.1", "0.275", "", "4.4", False),
)
#: 147ai 自己起的型号名:后面就是 gpt-image-2(模型行的生成能力也指向它),147ai 没公开它的价。
_GPT_IMAGE_2_CLIENT_REMARK = (
    "147ai 自己的型号名,实价未公开:按 OpenAI gpt-image-2 官方价参考,和 147ai 账单对不上就改这条",
    "147ai's own model name with no published price: priced at OpenAI's gpt-image-2 list price for reference; edit this rule if it disagrees with your 147ai bill",
)
_GPT_IMAGE_UNITS = (
    ("million_input_token", "文字输入 token 的价", "Text input token price"),
    ("million_image_input_token", "参考图(图像)输入 token 的价", "Reference-image (image) input token price"),
    ("million_output_token", "图像输出 token 的价", "Image output token price"),
)
_OPENAI_PRICES = [
    *[
        entry
        for model, i, r, w, o, long in _OPENAI_CHAT_ROWS
        for entry in _chat("openai", model, "USD", _OPENAI, input=i, output=o, cache_read=r, cache_write=w,
                           **({"remark": _OPENAI_LONG} if long else {}))
    ],
    *_chat("openai", "gpt-5.6-sol", "USD", _OPENAI, input="4", output="20", cache_read="0.4", cache_write="5",
           remark=("官方标注的优惠价(至少持续到 2026-11-21);输入超过 272K 的请求整单按输入与缓存 2 倍、输出 1.5 倍计",
                   "Promotional price (through at least 2026-11-21); prompts over 272K are billed at 2x input/cache and 1.5x output")),
    *[
        _p("openai", model, "image", unit, amount, "USD", _OPENAI, remark=(zh, en))
        for model, prices in (
            ("gpt-image-2.5-sunburst", ("5", "8", "30")),
            ("gpt-image-2.5-flare", ("5", "8", "30")),
            ("gpt-image-2", ("5", "8", "30")),
            ("gpt-image-1.5", ("5", "8", "32")),
            ("gpt-image-1", ("5", "10", "40")),
            ("gpt-image-1-mini", ("2", "2.5", "8")),
        )
        for (unit, zh, en), amount in zip(_GPT_IMAGE_UNITS, prices)
    ],
    *[
        _p("openai-compatible", "gpt-image-2-client", "image", unit, amount, "USD", _OPENAI, checked="2026-10",
           remark=(f"{zh};{_GPT_IMAGE_2_CLIENT_REMARK[0]}", f"{en}; {_GPT_IMAGE_2_CLIENT_REMARK[1]}"))
        for (unit, zh, en), amount in zip(_GPT_IMAGE_UNITS, ("5", "8", "30"))
    ],
]

# —— Google(Gemini 对话、Gemini Omni 视频)——(Gemini 生图 / Imagen 的价查到了,应用里的 Google 连接还不做,不收)
# Gemini Omni 1.2 Flash 按**输出 token**计价(视频 $12 / 百万 token),价目页给了每档分辨率每秒折合多少 token:
# 360p 1,931、720p 5,792、1080p(放大)8,688、4K(放大)17,376。这里折成每秒的价，按分辨率分档,720P 是基础档。
# Veo 3.1 全系 2026-10-22 停服，价目页不再列，不收。
_GOOGLE = "https://ai.google.dev/gemini-api/docs/pricing"
_VOLCANO_MUSIC = "https://www.volcengine.com/docs/84992/1404661"
def _omni(amount: str, tokens_per_second: str, resolution: str = "") -> ListPrice:
    return _p("google", "gemini-omni-1.2-flash", "video", "video_second", amount, "USD", _GOOGLE, resolution=resolution,
              remark=(f"按输出 token 计价($12/百万),每秒 {tokens_per_second} token",
                      f"Billed by output tokens ($12 per 1M), {tokens_per_second} tokens per second"))


_GOOGLE_PRICES = [
    _omni("0.069504", "5,792"),
    _omni("0.023172", "1,931", "360p"),
    _omni("0.104256", "8,688", "1080p"),
    _omni("0.208512", "17,376", "4k"),
]

# Gemini 对话(2026-10 查证,同一页):记的是 Standard 档(Batch / Flex / Priority 是**调用方式**,应用不用),
# 每百万 token。缓存命中价是「Context caching price」那一格的 token 价;显式缓存另按存储时长收费(每百万 token 每小时),
# 那不是 token 价,不收。三种分档都只记一档、其余写进备注(约定 3):
#   - 2.5 Pro、3.1 Pro 按**提示词长度**分档:记 ≤200K 那档,>200K 的价写在备注里(提示词超过 200K 的请求整单按那一档计);
#   - 3.6 / 3.7 / 3.8 Flash 写明「through December 31, 2026」,2027-01-01 起翻倍:记现价,新价写在备注里;
#   - 部分型号音频输入另价:记文字 / 图片 / 视频的价(对话只发这几种),音频价写在备注里。
# 没收的:gemini-flash-latest 这类别名(价目页不列,背后的型号会变)、3.1 Flash-Lite Preview(价目页已不列)、
# Live / TTS / 转写 / Omni / Robotics(应用里不做这些)。


def _gemini(model: str, i: str, o: str, r: str, remark: tuple[str, str] = ("", "")) -> list[ListPrice]:
    return _chat("google", model, "USD", _GOOGLE, input=i, output=o, cache_read=r, checked="2026-10", remark=remark)


def _long_prompt(i: str, o: str, r: str) -> tuple[str, str]:
    return (
        f"提示词不超过 200K 的价;超过 200K 的请求整单按 ${i} / ${o} / 缓存命中 ${r} 计",
        f"Price for prompts up to 200K tokens; requests above 200K are billed at ${i} / ${o} / cached ${r} for every token",
    )


_GEMINI_2027 = (
    "2026-12-31 前的价;2027-01-01 起为 $1.50 / $7.50 / 缓存命中 $0.15",
    "Price through 2026-12-31; from 2027-01-01 it is $1.50 / $7.50 / cached $0.15",
)


def _audio_input(i: str, r: str) -> tuple[str, str]:
    return (
        f"文字 / 图片 / 视频输入的价;音频输入为 ${i}、音频缓存命中为 ${r}",
        f"Text / image / video input price; audio input is ${i} and cached audio ${r}",
    )


_GEMINI_PRICES = [
    *_gemini("gemini-3.8-flash", "0.75", "3.75", "0.075", _GEMINI_2027),
    *_gemini("gemini-3.7-flash", "0.75", "3.75", "0.075", _GEMINI_2027),
    *_gemini("gemini-3.6-flash", "0.75", "3.75", "0.075", _GEMINI_2027),
    *_gemini("gemini-3.5-flash", "1.5", "9", "0.15"),
    *_gemini("gemini-3.5-flash-lite", "0.3", "2.5", "0.03"),
    *_gemini("gemini-3.1-flash-lite", "0.25", "1.5", "0.025", _audio_input("0.50", "0.05")),
    *_gemini("gemini-3.1-pro-preview", "2", "12", "0.2", _long_prompt("4", "18", "0.40")),
    *_gemini("gemini-3.1-pro-preview-customtools", "2", "12", "0.2", _long_prompt("4", "18", "0.40")),
    *_gemini("gemini-3-flash-preview", "0.5", "3", "0.05", _audio_input("1.00", "0.10")),
    *_gemini("gemini-2.5-pro", "1.25", "10", "0.125", _long_prompt("2.50", "15", "0.25")),
    *_gemini("gemini-2.5-flash", "0.3", "2.5", "0.03", _audio_input("1.00", "0.10")),
    *_gemini("gemini-2.5-flash-lite", "0.1", "0.4", "0.01", _audio_input("0.30", "0.03")),
]

# —— Evolink(中转,它自己的价目页,约定 5)—— 2026-10 查证。
# 每秒、按输出分辨率分档,音频不另收费;720p 是基础档(适配器的默认分辨率)。各型号页面:
#   evolink.ai/seedance-2-5      2.5:480p / 720p / 1080p,4–30 秒,没有 4K;
#   evolink.ai/seedance-2-0      2.0:另有 4K;4–15 秒;
#   evolink.ai/seedance-2-0-mini 2.0 mini:只有 480p / 720p,页面标的是六折后的价。
# 视频参考(参考视频生视频)、视频编辑、视频续写按「输入 + 输出」秒数计,可计费的输入秒数取输入视频总长与
# 输出时长中较大的那个;计量只记输出秒数,规则按它估会至少少算一半 —— 备注写明。Evolink 每个任务的回包里都有
# 服务商报的实扣(usage.cost),记账以它为准(见 adapters/evolink/generation.reported_charge),这几条价是给
# 运行前估算和回包没报扣费时用的。
# 没收的:seedance-2.0-fast-*(页面只写「标准价七五折、限时到 2026-10-06」,没有数字)、seedance-2.5-draft-to-video
# (草稿转 1080p,和成片不是一回事)。
#
# GPT Image(2026-10-04 查证,evolink.ai/gpt-image-2、evolink.ai/gpt-image-2-5):gpt-image-2 和 2.5(flare / sunburst)同价,
# 按 token —— 图像输出 $0.027 / 千、图像输入 $0.0072 / 千(参考图和蒙版都算)、文字输入 $0.0045 / 千,记成每百万
# $27 / $7.2 / $4.5。价钱主要由画质和分辨率档决定:1K 1:1 低画质约 $0.0053 一张、2.5 的 1K 中画质约 $0.012、
# 2K 高画质约 $0.386。gpt-image-2-beta 固定 $0.015 一张(只出 1K、一次一张、参考图含在价里)。
# gpt-image-1.5 在 Evolink 上的价没核到,不收(连接上会照约定 5 借 OpenAI 的原厂价)。
_EVOLINK_25 = "https://evolink.ai/seedance-2-5"
_EVOLINK_GPT_IMAGE_2 = "https://evolink.ai/gpt-image-2"
_EVOLINK_GPT_IMAGE_25 = "https://evolink.ai/gpt-image-2-5"
_EVOLINK_20 = "https://evolink.ai/seedance-2-0"
_EVOLINK_20_MINI = "https://evolink.ai/seedance-2-0-mini"
_EVOLINK_NOTE = ("音频不另收费;实扣以回包里服务商报的为准", "audio is free; the charge reported in the task payload is what gets booked")


def _evolink_tier(tier: str) -> tuple[str, str]:
    return ("720p 的价(基础档)", "720p price (base tier)") if not tier else (f"{tier} 的价", f"{tier} price")


def _evolink(models: tuple[str, ...], source: str, tiers: dict[str, str], extra: tuple[str, str] = ("", "")) -> list[ListPrice]:
    """一族 Evolink 型号的每秒价:`tiers` 是 {分辨率: 美元/秒},空键是基础档。"""
    return [
        _p("evolink", model, "video", "video_second", amount, "USD", source, resolution=tier, checked="2026-10",
           remark=(
               ";".join(part for part in (_evolink_tier(tier)[0], extra[0], _EVOLINK_NOTE[0]) if part),
               "; ".join(part for part in (_evolink_tier(tier)[1], extra[1], _EVOLINK_NOTE[1]) if part),
           ))
        for model in models
        for tier, amount in tiers.items()
    ]


#: Evolink 上 GPT Image 的三种 token 价(每百万):文字输入、参考图(和蒙版)输入、图像输出。
_EVOLINK_GPT_IMAGE_UNITS = (
    ("million_input_token", "4.5", "文字输入 token 的价", "Text input token price"),
    ("million_image_input_token", "7.2", "图像输入 token 的价(参考图和蒙版都算)", "Image input token price (reference images and masks)"),
    ("million_output_token", "27", "图像输出 token 的价", "Image output token price"),
)


def _evolink_gpt_image(models: tuple[str, ...], source: str) -> list[ListPrice]:
    note = ("价钱主要由画质和分辨率档决定;实扣以回包里服务商报的为准",
            "the price is mostly set by quality and resolution tier; the charge reported in the task payload is what gets booked")
    return [
        _p("evolink", model, "image", unit, amount, "USD", source, checked="2026-10",
           remark=(f"{zh};{note[0]}", f"{en}; {note[1]}"))
        for model in models
        for unit, amount, zh, en in _EVOLINK_GPT_IMAGE_UNITS
    ]


def _video_input_billed(rates: str, rates_en: str) -> tuple[str, str]:
    return (
        f"按输入 + 输出秒数计(可计费的输入秒数取输入视频总长与输出时长中较大的那个),规则只按输出秒数估、至少少算一半{rates}",
        f"billed on input + output seconds (billable input is the longer of the input video and the output), "
        f"while the rule only counts output seconds, so it underestimates by at least half{rates_en}",
    )


def _reference_tier(rates: str, rates_en: str) -> tuple[str, str]:
    return (
        f"参考图 / 参考音频的价;带参考视频时按视频参考档({rates})、按输入 + 输出秒数计",
        f"image / audio reference price; with a reference video it is the video-reference tier ({rates_en}), billed on input + output seconds",
    )


_EVOLINK_PRICES = [
    *_evolink(("seedance-2.5-text-to-video", "seedance-2.5-image-to-video"), _EVOLINK_25,
              {"": "0.296", "480p": "0.138", "1080p": "0.739"}, ("最短 4 秒", "4 seconds minimum")),
    *_evolink(("seedance-2.5-reference-to-video",), _EVOLINK_25, {"": "0.296", "480p": "0.138", "1080p": "0.739"},
              _reference_tier("480p $0.084 / 720p $0.180 / 1080p $0.450 每秒", "480p $0.084 / 720p $0.180 / 1080p $0.450 per second")),
    *_evolink(("seedance-2.5-video-edit", "seedance-2.5-video-extend"), _EVOLINK_25, {"": "0.180", "480p": "0.084", "1080p": "0.450"},
              _video_input_billed("", "")),
    *_evolink(("seedance-2.0-text-to-video", "seedance-2.0-image-to-video"), _EVOLINK_20,
              {"": "0.199", "480p": "0.093", "1080p": "0.497", "4k": "1.013"}, ("最短 4 秒", "4 seconds minimum")),
    *_evolink(("seedance-2.0-reference-to-video",), _EVOLINK_20, {"": "0.199", "480p": "0.093", "1080p": "0.497", "4k": "1.013"},
              _reference_tier("480p $0.057 / 720p $0.121 / 1080p $0.302 / 4K $0.626 每秒",
                              "480p $0.057 / 720p $0.121 / 1080p $0.302 / 4K $0.626 per second")),
    *_evolink(("seedance-2.0-mini-text-to-video", "seedance-2.0-mini-image-to-video"), _EVOLINK_20_MINI,
              {"": "0.040", "480p": "0.019"}, ("页面标的六折后价;最短 4 秒", "the page's 60%-off price; 4 seconds minimum")),
    *_evolink(("seedance-2.0-mini-reference-to-video",), _EVOLINK_20_MINI, {"": "0.040", "480p": "0.019"},
              _reference_tier("480p $0.012 / 720p $0.025 每秒,页面标的六折后价", "480p $0.012 / 720p $0.025 per second, the page's 60%-off price")),
    *_evolink_gpt_image(("gpt-image-2",), _EVOLINK_GPT_IMAGE_2),
    *_evolink_gpt_image(("gpt-image-2.5-flare", "gpt-image-2.5-sunburst"), _EVOLINK_GPT_IMAGE_25),
    _p("evolink", "gpt-image-2-beta", "image", "image", "0.015", "USD", _EVOLINK_GPT_IMAGE_2, checked="2026-10",
       remark=("固定价一张,只出 1K、一次一张,参考图含在价里;实扣以回包里服务商报的为准",
               "Flat price per image, 1K only, one image per call, reference images included; "
               "the charge reported in the task payload is what gets booked")),
]

# —— 音频生成(音乐 / BGM / 音效,ADR 0022)—— 2026-09 查证。
# Lyria 按「首」报价(一次生成交回一首),记在 `audio`(按首)这个单位上。
_AUDIO_PRICES = [
    _p("google", "lyria-3.5", "audio", "audio", "0.08", "USD", _GOOGLE,
       remark=("按首计价,一次生成一首", "Priced per song; one generation returns one song")),
    _p("google", "lyria-3-pro-preview", "audio", "audio", "0.08", "USD", _GOOGLE,
       remark=("按首计价,一次生成一首", "Priced per song; one generation returns one song")),
    _p("google", "lyria-3-clip-preview", "audio", "audio", "0.04", "USD", _GOOGLE,
       remark=("按首计价,每首固定 30 秒", "Priced per song; each clip is 30 seconds")),
    # 百炼 Fun-Music:按生成音频的秒数计(回包 usage.duration 就是计费秒数),输入免费;仅北京地域。
    _p("alibaba", "fun-music-v1", "audio", "audio_second", "0.002", "CNY", _BAILIAN_CN, region="cn",
       remark=("按生成音频的秒数计,输入免费;仅北京地域", "Billed per second of generated audio, input is free; Beijing region only")),
    _p("alibaba", "fun-music-preview", "audio", "audio_second", "0.005", "CNY", _BAILIAN_CN, region="cn",
       remark=("按生成音频的秒数计,输入免费;仅北京地域", "Billed per second of generated audio, input is free; Beijing region only")),
    # 火山 AI 音乐生成:后付费(*ForTime)按成功生成的音频秒数计,人声歌曲与纯音乐同价。
    # 预付费资源包(GenSongV4 / GenBGM)按首折算约 ¥1.5,是一次性买断的包价 —— 不是按次挂牌价,不收。
    _p("volcano-music", "GenSongForTime", "audio", "audio_second", "0.002", "CNY", _VOLCANO_MUSIC, region="cn",
       remark=("后付费,按成功生成的音频秒数计", "Postpaid, billed per second of successfully generated audio")),
    _p("volcano-music", "GenBGMForTime", "audio", "audio_second", "0.002", "CNY", _VOLCANO_MUSIC, region="cn",
       remark=("后付费,按成功生成的音频秒数计", "Postpaid, billed per second of successfully generated audio")),
]

# fal.ai 和 Replicate 只使用各自的挂牌价。Kling 以工作台默认的有声档估算，关闭音频后的价另记在备注里。
# fal.ai 的 FLUX.2 Klein 按百万像素计费，当前账本没有对应单位，不把它当作按张计费。
_FAL = "https://fal.ai/models/fal-ai/"
_REPLICATE = "https://replicate.com/"
_QUEUE_PRICES = [
    # BFL 直连与 Replicate 分别核价。短期折扣不写进长期使用的规则。
    *[
        _p("bfl", "flux-3.1-image", "image", "image", amount, "USD",
           "https://bfl.ai/pricing?category=flux+3.1+image", resolution=resolution, checked="2026-12",
           remark=(f"Quality {tier} 常规价，2026-12-31 前优惠价 ${sale}",
                   f"Quality {tier} list price, promotional price ${sale} through 2026-12-31"))
        for tier, resolution, amount, sale in (
            ("1MP", "", "0.03", "0.0225"), ("2MP", "2mp", "0.042", "0.0315"), ("4MP", "4mp", "0.06", "0.045"),
        )
    ],
    _p("fal", "fal-ai/stable-audio-25/text-to-audio", "audio", "audio", "0.20", "USD",
       _FAL + "stable-audio-25/text-to-audio/api", checked="2026-12"),
    _p("fal", "fal-ai/elevenlabs/sound-effects/v2", "audio", "audio_second", "0.002", "USD",
       _FAL + "elevenlabs/sound-effects/v2/api", checked="2026-12"),
    _p("fal", "fal-ai/kling-video/v3/standard/text-to-video", "video", "video_second", "0.126", "USD",
       _FAL + "kling-video/v3/standard/text-to-video/api", checked="2026-12",
       remark=("标准版有声价，关闭音频为 $0.084/秒", "Standard with audio, $0.084/s with audio off")),
    *[
        _p("fal", f"fal-ai/kling-video/v3/{tier}/image-to-video", "video", "video_second", amount, "USD",
           _FAL + f"kling-video/v3/{tier}/image-to-video/api", checked="2026-12",
           remark=(f"有声价，关闭音频为 ${silent}/秒", f"With audio, ${silent}/s with audio off"))
        for tier, amount, silent in (("standard", "0.126", "0.084"), ("pro", "0.168", "0.112"))
    ],
    _p("replicate", "stability-ai/stable-audio-2.5", "audio", "audio", "0.20", "USD",
       _REPLICATE + "stability-ai/stable-audio-2.5", checked="2026-12"),
    _p("replicate", "kwaivgi/kling-v3-video", "video", "video_second", "0.252", "USD",
       _REPLICATE + "kwaivgi/kling-v3-video", checked="2026-12",
       remark=("720p 标准版有声价，关闭音频为 $0.168/秒", "720p Standard with audio, $0.168/s with audio off")),
    _p("replicate", "kwaivgi/kling-v3-video", "video", "video_second", "0.336", "USD",
       _REPLICATE + "kwaivgi/kling-v3-video", resolution="1080p", checked="2026-12",
       remark=("1080p 专业版有声价，关闭音频为 $0.224/秒", "1080p Pro with audio, $0.224/s with audio off")),
    *[
        _p("replicate", "black-forest-labs/flux-3.1-image", "image", "image", amount, "USD",
           _REPLICATE + "black-forest-labs/flux-3.1-image", resolution=resolution, checked="2026-12",
           remark=(f"Quality 模式 {tier} 文生图", f"Quality mode, {tier} text to image"))
        for tier, resolution, amount in (("1MP", "", "0.03"), ("2MP", "2mp", "0.042"), ("4MP", "4mp", "0.06"))
    ],
]


LIST_PRICES: tuple[ListPrice, ...] = (
    *_DEEPSEEK_PRICES,
    *_MOONSHOT_PRICES,
    *_XAI_PRICES,
    *_ANTHROPIC_PRICES,
    *_ALIBABA_CHAT,
    *_ALIBABA_IMAGE,
    *_ALIBABA_VIDEO,
    *_ALIBABA_DIGITAL_HUMAN,
    *_ALIBABA_TTS,
    *_BYTEDANCE_PRICES,
    *_VOLCANO_PRICES,
    *_MINIMAX_PRICES,
    *_OPENAI_PRICES,
    *_GOOGLE_PRICES,
    *_GEMINI_PRICES,
    *_EVOLINK_PRICES,
    *_QUEUE_PRICES,
    *_AUDIO_PRICES,
)


# ---------------------------------------------------------------------------------------------
# 查表
# ---------------------------------------------------------------------------------------------


def _host(base_url: str) -> str:
    return (urlparse(base_url or "").hostname or "").lower()


def is_relay(vendor: str, base_url: str = "") -> bool:
    """这条连接是不是中转:本身就是中转类 vendor,或者把官方 vendor 的 Endpoint 改到了别处。"""
    if vendor in RELAY_VENDORS:
        return True
    official = _OFFICIAL_HOSTS.get(vendor)
    host = _host(base_url)
    return bool(official and host and not any(host == item or host.endswith(f".{item}") for item in official))


def region_for(vendor: str, base_url: str = "") -> str:
    """这条连接按哪个地区的价:Endpoint 落在国际站就是 `intl`,否则 `cn`。"""
    host = _host(base_url)
    if host and any(marker in host for marker in _INTL_HOSTS.get(vendor, ())):
        return "intl"
    return "cn"


def _best(entries: list[ListPrice], model_id: str) -> list[ListPrice]:
    """精确匹配优先;没有就取最长的那个前缀(它的每个计价单位各一条)。"""
    exact = [entry for entry in entries if not entry.prefix and entry.matches(model_id)]
    if exact:
        return exact
    prefixed = [entry for entry in entries if entry.prefix and entry.matches(model_id)]
    if not prefixed:
        return []
    longest = max(len(entry.model) for entry in prefixed)
    return [entry for entry in prefixed if len(entry.model) == longest]


#: 调这个模型时**顺带**会调另一个按次计费的模型 —— 那一个不出现在连接的模型目录里,用户也不会单独配它(说话照片之前的
#: 人像预检)。给前者预填价格时把后者一起补上,不然那笔顺带的钱一直「未定价」。
BILLED_ALONGSIDE: dict[tuple[str, str], tuple[str, ...]] = {
    ("alibaba", "wan2.2-s2v"): ("wan2.2-s2v-detect",),
}


def billed_alongside(vendor: str, model_ids: list[str]) -> list[str]:
    """这几个型号连同它们顺带会调的那几个(去重,保持顺序)。"""
    out = list(model_ids)
    for model_id in model_ids:
        out.extend(BILLED_ALONGSIDE.get((vendor, model_id), ()))
    return list(dict.fromkeys(out))


def lookup(vendor: str, model_id: str, *, region: str = "cn") -> list[ListPrice]:
    """这家自己的官方连接上,这个模型的挂牌价(每个能力 × 计价单位一条)。"""
    if not model_id.strip():
        return []
    candidates = [
        entry for entry in LIST_PRICES if entry.vendor == vendor and entry.region in (region, "global")
    ]
    return _best(candidates, model_id)


def lookup_for_relay(model_id: str) -> list[ListPrice]:
    """中转连接上的这个 id 借哪家的原厂价。

    **只认精确的 id,而且只在它唯一属于一家时。**前缀在中转上不可靠(同一个前缀可能是两家的
    不同模型);两家都卖同一个 id(百炼也挂 DeepSeek)时不知道中转背后是哪一家,干脆不借。
    同一家有国内、国际两个价时取国内那份 —— 表里国内厂商的主价目就是它。
    """
    if not model_id.strip():
        return []
    # 只从原厂的条目里借:别家中转自己的条目(它起的型号名、它的价目)说的是那家中转,不是原厂。
    exact = [
        entry for entry in LIST_PRICES if not entry.prefix and entry.matches(model_id) and entry.vendor not in RELAY_VENDORS
    ]
    vendors = {entry.vendor for entry in exact}
    if len(vendors) != 1:
        return []
    regions = {entry.region for entry in exact}
    preferred = next((region for region in ("global", "cn", "intl") if region in regions), "")
    return [entry for entry in exact if entry.region == preferred]

