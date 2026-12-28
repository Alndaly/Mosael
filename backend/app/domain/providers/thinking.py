"""**这个模型能不能被要求思考、能不能被要求别思考、档位怎么叫。**

## 为什么需要这张表

用户报过:会话里选了「关闭」,Kimi k3 照样在思考。查下来比那更糟 —— 默认配置下,
四个档位发出去的请求逐字节相同,一个思考参数都没有。

链路末端的原因是我们给 pi 造的是一个**合成模型**(provider 是我们自己的 id,不带
thinkingFormat),于是 pi 里那些按供应商匹配的分支一条都不命中,全落到通用的
`reasoning_effort` 上;而那条要求模型带着 `thinkingLevelMap`,我们从来没给过。

## 为什么不能只补一个 `off: "none"`

因为各家根本不是同一套词,而且**有些模型压根关不掉**(2026-09 查证):

- **Kimi k3** —— 一直思考。`reasoning_effort` 只收 `low` / `high` / `max`,默认 `max`;
  没有关闭这一说。我们的界面此前还给它「中」,那是个发出去会被拒的值。
- Kimi k2.6 —— `thinking: {type: "enabled"|"disabled"}`;k2.7-code 只收 `enabled`。
- **OpenAI GPT-5.x** —— `reasoning_effort` 收 `none`(即关闭)…`xhigh`,按模型不同。
  GPT-6 Astra 一直思考,给 `none`/`minimal` 会报错。
- **DeepSeek** —— `thinking: {type: "enabled"}` 开,`reasoning_effort` 定强度。
- **Qwen(DashScope)** —— `enable_thinking: true/false`。
- **智谱 GLM** —— `thinking: {type:"enabled"|"disabled"}`;GLM-5.3 只能开,强度走
  `reasoning_effort`。

一个全局的 `"none"` 会被其中大多数拒掉 —— 而被拒的后果是**整轮对话 400**,不是少一个增强。

## 判据是「有没有把握」,不是「猜一个」

查不到的模型走 `UNKNOWN`:不声明任何档位,界面据此说"这条连接发不出思考档位"。
少一个能用的开关,比一个点了会让对话失败的开关好。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


#: 我们对用户说的档位。pi 的 `thinkingLevelMap` 用的也是这套键。
LEVELS = ("off", "low", "medium", "high")
#: 同一组档位的类型 —— 接口上收的、库里存的都是这四个词。
ThinkingLevel = Literal["off", "low", "medium", "high"]


@dataclass(frozen=True)
class ThinkingProfile:
    """一个模型的思考能力。

    `level_map` 直接喂给 pi 的 `model.thinkingLevelMap`:值是**供应商接受的字符串**,
    `None` 表示这一档这个模型不支持(pi 的 getSupportedThinkingLevels 据此把它从清单里去掉)。
    """

    #: 能不能把思考关掉。False = 这个模型一直思考(Kimi k3、GPT-6 Astra、GLM-5.3)。
    can_disable: bool
    #: 档位 → 供应商接受的值。None = 不支持这一档。
    level_map: dict[str, str | None] = field(default_factory=dict)

    def levels(self) -> list[str]:
        """界面上该出现哪几档。"""
        return [level for level in LEVELS if self.level_map.get(level, "") is not None]


#: 查不到的:不声明,界面据此说"发不出档位"。**默认保守**是这张表的立身之本。
UNKNOWN = ThinkingProfile(can_disable=False, level_map={level: None for level in LEVELS})

#: OpenAI 风格:`reasoning_effort` 收 none/low/medium/high。
_OPENAI = ThinkingProfile(
    can_disable=True,
    level_map={"off": "none", "low": "low", "medium": "medium", "high": "high"},
)

#: Kimi k3:一直思考,而且只有 low / high / max —— **没有 medium**。
#: 界面上那个「中」映到 high:少一档比发一个会被拒的值好。
_KIMI_K3 = ThinkingProfile(
    can_disable=False,
    level_map={"off": None, "low": "low", "medium": None, "high": "high"},
)

#: DeepSeek V4(2026-09 查证官方文档):`reasoning_effort` 收 low / high / max,默认 high。
#: **关不掉** —— 不是模型关不掉,是**我们发不出关**:关闭要发 `thinking: {"type": "disabled"}`,
#: 而合成模型这条路只控制得了 reasoning_effort 的值(见模块头)。给 off 的话等于不发参数,
#: 而不发参数 DeepSeek 就按默认 high 思考 —— 那正是上一次 Kimi 那个 bug 的形状。
#: 没有「中」:文档写明 medium 会被它自己折成 high,摆一个和「高」等价的档只是骗人。
_DEEPSEEK = ThinkingProfile(
    can_disable=False,
    level_map={"off": None, "low": "low", "medium": None, "high": "high"},
)

#: xAI Grok 4.x(2026-09 查证官方文档):`reasoning_effort` 收 low / medium / high,
#: 而且文档明写 "Reasoning cannot be disabled"。4.5/4.6 是文档直接列出的;4.3 官方页没列,
#: 但第三方文档与官方对 4.x 的共同说法都含这三档,取交集给这三档。
_GROK = ThinkingProfile(
    can_disable=False,
    level_map={"off": None, "low": "low", "medium": "medium", "high": "high"},
)


#: ── Google Gemini(2026-10 查证 https://ai.google.dev/gemini-api/docs/generate-content/thinking)──
#:
#: 这几家的值不是发给供应商的原词,而是 **pi 的原生 Gemini Provider** 认的档位名:pi 再按模型翻成 Gemini 3 的
#: `thinkingLevel`(LOW / MEDIUM / HIGH),或 2.5 的 `thinkingBudget`(token 数)。值只能是 minimal / low / medium / high。
#:
#: **Gemini 3 一律关不掉**(没有 off 这一档,`minimal` 也写明「不保证不思考」),2.5 Pro 也关不掉(预算下限 128)。
#: 关不掉的模型,「关」在界面上是「模型默认」,sidecar 据 `off: None` 不发任何思考配置,由模型自己定
#: (见 agent-sidecar 的 leaveThinkingToModel)—— 而不是像 pi 默认那样把 2.5 Pro 发成 `thinkingBudget: 0`,那是一个 400。

#: Gemini 3 的 Pro / Flash(3.1 Pro、3.5–3.8 Flash、3 / 3.1 / 3.5 Flash-Lite):`thinkingLevel` 收 low / medium / high。
_GEMINI_3 = ThinkingProfile(
    can_disable=False,
    level_map={"off": None, "low": "low", "medium": "medium", "high": "high"},
)

#: Gemini 3 Pro Preview:只有 low / high,没有 medium(思考文档的模型表)。
_GEMINI_3_PRO = ThinkingProfile(
    can_disable=False,
    level_map={"off": None, "low": "low", "medium": None, "high": "high"},
)

#: Gemini 2.5 Pro:`thinkingBudget` 128–32768,「Cannot disable thinking」。pi 按档位给 2048 / 8192 / 32768。
_GEMINI_25_PRO = ThinkingProfile(
    can_disable=False,
    level_map={"off": None, "low": "low", "medium": "medium", "high": "high"},
)

#: Gemini 2.5 Flash / Flash-Lite:`thinkingBudget = 0` 就是关(Flash-Lite 默认本来就不思考)。
#: off 的值不会发出去 —— pi 走的是它的关思考分支(预算 0),这里只要不是 None。
_GEMINI_25_FLASH = ThinkingProfile(
    can_disable=True,
    level_map={"off": "off", "low": "low", "medium": "medium", "high": "high"},
)


def _gemini(name: str) -> ThinkingProfile:
    """Gemini 按家族给。认不出的(2.0 及更老的、以后的新家族)走 UNKNOWN —— 不发任何思考配置,而不是猜一个。"""
    name = name.removeprefix("models/")
    if name.startswith("gemini-2.5-pro"):
        return _GEMINI_25_PRO
    if name.startswith("gemini-2.5-flash"):
        return _GEMINI_25_FLASH
    if name.startswith("gemini-3-pro"):
        return _GEMINI_3_PRO
    if name.startswith("gemini-3") or name in {"gemini-flash-latest", "gemini-flash-lite-latest", "gemini-pro-latest"}:
        return _GEMINI_3
    return UNKNOWN


def _by_model_name(name: str) -> ThinkingProfile:
    """只看模型名判家族。**给中转端点用的。**

    第三方中转(OpenAI 兼容端点)的 vendor 一律是 `openai-compatible`,而它后面挂的可能是
    gpt-5、deepseek、grok 里的任何一个 —— 按 vendor 查表在这里必然落空,于是**凡是走中转配的
    模型都拿不到档位**。用户实测反馈的正是这一条:"很多应该支持的模型都没有档位选择"。

    这不违背"只写查证过的":判的仍然是那几个查证过的家族,只是改从模型名认。代价是中转商可能
    不转发 `reasoning_effort`,那一档会被它拒掉 —— 但那是一档的事,而"一个档位都没有"是整个
    功能的事。
    """
    if name.startswith("gpt-5") or name.startswith("o1") or name.startswith("o3") or name.startswith("o4"):
        return _OPENAI
    if name.startswith("deepseek-v4"):
        return _DEEPSEEK
    if name.startswith("grok-4"):
        return _GROK
    if "k3" in name and "kimi" in name:
        return _KIMI_K3
    return UNKNOWN


#: 查证过「会思考、而且思考吃输出额度」的那几家 —— 我们发不发得出档位是另一回事。
#:
#: 这两件事此前共用一个数据结构,于是 `model_limits.resolve` 拿 `level_map` 全是 None 推出
#: 「这个模型不思考」,给了 4096 的非推理额度。**发不出去 ≠ 不思考**:模块头列的六家里,
#: qwen 和 GLM 就是"会思考但我们这条路发不出档位",而 `profile_for` 的文档明写了它们不在表里
#: 「不是漏了」。把控制能力当成行为描述,是这一类表最容易踩的坑。
_THINKS_BY_NAME = ("qwen3", "qwq", "deepseek-r1", "glm-4.5", "glm-4.6", "glm-5")


def burns_output_budget(vendor: str, model_id: str) -> bool | None:
    """这个模型的推理**会不会吃掉输出额度**。

    和 `profile_for` 回答的是**两个不同的问题**:那一个问「我们能怎么控制它」(发不发得出
    `reasoning_effort`、关不关得掉),这一个问「它的行为是什么」。两个答案在 qwen / GLM /
    未知推理模型上是相反的。

    `None` = 不知道 —— 由模型行上用户勾的「推理模型」决定;都没有才保守取 False。
    **不返回 False 表示"查不到"**:那正是原先那个 bug 的形状。
    """
    if profile_for(vendor, model_id) is not UNKNOWN:
        # 声明得出档位,说明它就是个推理模型。
        return True
    name = (model_id or "").lower()
    if any(family in name for family in _THINKS_BY_NAME):
        # 发不出档位,但确实在思考(qwen 用 enable_thinking、GLM 用 thinking.type)。
        return True
    return None


def profile_for(vendor: str, model_id: str) -> ThinkingProfile:
    """按 vendor + 模型名给出思考能力。**只写查证过的**,其余走 UNKNOWN。

    **没有 qwen 和 GLM 不是漏了。** 模块头列的六家里,它们两家用的不是 `reasoning_effort`
    (qwen 是 `enable_thinking: true/false`,GLM 是 `thinking: {"type": ...}`),而合成模型这条路
    只发得出 `reasoning_effort` —— 声明了也传不过去,界面上就会多出一个点了没反应的开关。
    等哪天给 pi 补上这两家的 thinkingFormat,再回来加。
    """
    name = (model_id or "").lower()
    if vendor == "moonshot" or vendor == "kimi-coding":
        # k3 一直思考;k2 系列这里还没查证到位,先不声明。
        return _KIMI_K3 if "k3" in name else UNKNOWN
    if vendor in {"openai", "openai-codex", "github-copilot"}:
        # gpt-5 系列收 reasoning_effort;更老的模型不思考,由模型行上的 reasoning 决定。
        return _OPENAI if name.startswith("gpt-5") or name.startswith("o") else UNKNOWN
    if vendor == "deepseek":
        return _DEEPSEEK if name.startswith("deepseek-v4") else UNKNOWN
    if vendor == "xai":
        return _GROK if name.startswith("grok-4") else UNKNOWN
    if vendor in {"google", "google-vertex"}:
        return _gemini(name)
    if vendor == "openai-compatible":
        return _by_model_name(name)
    return UNKNOWN
