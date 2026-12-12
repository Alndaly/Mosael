"""确认卡工具的登记表。加一个工具 = 加一条 `ConfirmableTool`。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy.orm import Session

from app.domain.resources import RESOURCES, Resource
from app.core.i18n import fragment
from app.domain.capabilities import Use

#: 权限档次(plan §17.4)。"edit" 最坏也撤得回;"render-cost"/"ai-cost" 花的是时间或钱;
#: "external" 的后果在这个应用之外 —— 发出去的帖子、别人服务器上的改动、本机跑过的代码。
#:
#: "destroy" 是**在这个应用之内、但撤不回**的那一档:删素材会把文件从盘上清掉,删项目会连着
#: 它的序列一起没。挂 "edit" 是说谎(那一档的定义就是"最坏也撤得回"),挂 "external" 也不对
#: (后果就在这个应用里)。自成一档之后,自动放行里它和 external 走同一条路 —— 没有可枚举的
#: 放行判据,一律回到人。
#: 一条卡上的话:**(文案 key, 参数)**。参数里可以再嵌 `fragment(...)`(见 core/i18n)——
#: 摘要是拼出来的,拼进去的每一段自己也是文案,当场翻的话内层还是冻成了写它那天的语言。
Summary = tuple[str, dict[str, Any]]

PERMISSIONS = ("edit", "destroy", "render-cost", "ai-cost", "external")


class CardRequest(BaseModel):
    """一种确认卡**收什么**:开卡的人交来的载荷(智能体工具、`POST /api/confirmations`、插件工具通道,都走同一道)。

    此前载荷是隐式约定:工具那侧在 app/agent_tools 里拼一个 dict,卡这侧在 validate / summarize / execute 里
    `payload.get(...)` 反解 —— 拼错一个键、改了一个参数名,不会在任何地方报错,只会让卡上那一行、批准后的那一下
    默默用上缺省值。现在每种卡一个模型:多一个键、少一个必填、类型不对,开卡时就拒,模型据这句话改了重发;
    工具那侧拼的键与这里一致由 tests/test_card_requests 静态比对。

    只校验,不改写:卡存的仍是交来的那份(validate 可以往里补摘要要用的事实,见 ConfirmableTool.validate)。
    """

    model_config = ConfigDict(extra="forbid")


def check_request(spec: "ConfirmableTool", payload: dict[str, Any]) -> str | None:
    """载荷说不通时回一句给模型看的原因(哪个键、为什么);说得通回 None。"""
    try:
        spec.request.model_validate(payload)
    except ValidationError as exc:
        return "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or '(payload)'}: {error['msg']}" for error in exc.errors()[:5]
        )
    return None
COSTS = ("none", "render", "ai")


@dataclass(frozen=True)
class ConfirmableTool:
    """一个会改东西的工具:开卡前怎么校验、卡上怎么说、批准之后做什么。

    - `validate(db, workspace_id, payload, actor)` —— 说不通的请求**在开卡之前**就拒(一张注定执行不了
      的卡没有让用户去点的道理)。可以顺手把摘要要用的事实写回 payload。`actor` 是**开卡的人**
      (发起这次调用的凭据是谁的):有些事实因人而异 —— 画板上一个插件工具在不在,取决于他接没接
      那个插件(见 boards.producers)。批准之后替谁干是另一回事,见 execute 的 actor。
    - `summarize(db, payload)` —— 卡上那句话,返回 **(文案 key, 参数)**。说的必须是待会儿真要
      做的事。

      **返回 key 而不是句子**,是因为这一行会**落库**,而卡活得比一次请求久:写入时就翻会把
      语言冻死在那一刻,英文用户读到的授权提示永远是中文。`Job.message` 为这件事付过账并立了
      规矩(见 domain/jobs.say 那段注释:「**而那正是这次要修的毛病**」),确认卡是同一层、
      同样落库、同样给人看的另一份文案,当时没跟着改。

      **确认卡尤其不能含糊**:它是授权界面 —— 用户点「批准」之前唯一会读的就是这一行。
      一个英文用户读不懂的授权提示,等于没有提示。
    - `execute(db, confirmation, actor)` —— 批准之后干活,返回写进卡里的结果。
    - `writes` —— `execute` **自己**改了哪几种数据(ADR 0053)。界面批完一张卡按它刷新缓存,不再靠前端一份手写清单
      (那份清单漏过项目、发布任务)。没有缺省值:新加一个工具不写它,这个模块一导入就报错。
    """

    name: str
    permission: str
    cost: str
    summarize: Callable[[Session, dict[str, Any]], tuple[str, dict[str, Any]]]
    execute: Callable[[Session, Any, str | None], dict[str, Any]]
    #: 批准执行之后**这一下**改了哪几种数据(词见 domain/resources)。只算 execute 当场写的:起的后台任务做完由任务那一侧
    #: 按 `JobKind.affects` 刷新,这里不重复;后果在应用之外的(发请求、跑代码、改 Blender / ComfyUI 画布、开浏览器)写 `()`。
    writes: tuple[Resource, ...]
    #: 这种卡**收什么**(见 CardRequest)。没有缺省值:新加一种卡不写它,这个模块一导入就报错。
    request: type[CardRequest]
    validate: Callable[[Session, str, dict[str, Any], str | None], None] | None = None
    #: 这一次调用**要不要问人**。None = 总要问(绝大多数工具)。返回 False 的调用照样开一张卡
    #: (留痕、同一条等待协议),但不等人点 —— 判定见 autopilot.decide 的第一条。
    #:
    #: 为画板上的能力而设(ADR 0021 决定 2):智能体替人跑一个只读的工具,和它读一份素材没有区别,
    #: 弹卡只会让「帮我把这几张便签拼一下」变成三次点击;花钱的、对外的才要人看一眼。判据落在
    #: validate 写回 payload 的事实上,所以说的是开卡这一刻那个工具的真实后果。
    needs_card: Callable[[Session, dict[str, Any]], bool] | None = None
    #: 自动放行里的哪一档(`domain/agent/rules`)。空 = 这类操作没有可枚举的判据,一律回到人。
    #: **由工具自己声明**,而不是让权限领域去列一张工具名单 —— 它不该认识 Blender 是什么。
    gate: str = ""
    #: 这一档在放行理由里怎么称呼("Blender 建模")。声明了 gate 就要给。
    gate_label: str = ""
    #: 这次调用实际属于哪一档 —— 返回更高的那一档,或 None 表示就按声明的来。
    #: 静态表说不清后果:同一个 edit_workflow,加一个文本节点和加一个 code 节点不是一回事。
    escalate: Callable[[Session, str, dict[str, Any]], str | None] | None = None
    #: 这个工具点名用哪项宿主能力(ADR 0032 §4):插件页、设置页据此列出「智能体的 ×× 工具用它」。
    capability: str = ""
    #: **每一张都要人点头**,没有任何自动放行:不进「本会话始终允许」、放行准则和判断者不管它、bypass 也不放
    #: (判定见 autopilot.decide 的第一条)。为会长期改变智能体以后行为的那类操作而设 —— 改技能(ADR 0043):
    #: 一次放行不该让它以后随便改自己的做法。所以它和 `gate`、`needs_card` 互斥(那两样都是「可以不问」的口子)。
    #:
    #: `True` = 这种卡每一张都问;给一个函数 = **按这一次的载荷**判(Computer Use 里智能体标了「撤不回」的那一步、
    #: 读剪贴板的那一步,ADR 0123)。后者仍可进「本会话始终允许」—— 只有判为真的那几张跳过它。读法统一走 `asks_every_time`。
    always_asks: bool | Callable[[dict[str, Any]], bool] = False
    #: 此前**人批过的一张**是否仍覆盖这一次(ADR 0123 P2:「这件事做完之前，允许继续操作『某应用』」)。
    #: `grant(db, confirmation, user_id)` 回放行依据(进 decision_detail),不覆盖回 None。判定见 autopilot.decide。
    #: 授权就落在那张被批过的卡上(开关写进它的 payload),不另起表:撤回 = 这一轮结束。
    grant: Callable[[Session, Any, str], dict[str, Any] | None] | None = None
    #: 批的人在卡上能改的几个**开关**(布尔),名字就是 payload 里的键,缺省值是开卡时 payload 里的那个。
    #: 「建好就启用」就是一个:看过全文的人可以当场决定。批准时只认这里声明过的键(见 confirmations.approve_confirmation)。
    choices: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.permission not in PERMISSIONS or self.cost not in COSTS:
            raise ValueError(f"{self.name}: unknown permission/cost tier")
        unknown = [kind for kind in self.writes if kind not in RESOURCES]
        if not isinstance(self.writes, tuple) or unknown:
            raise ValueError(f"{self.name}: writes must be a tuple of domain/resources words, got {self.writes!r}")
        if bool(self.gate) != bool(self.gate_label):
            raise ValueError(f"{self.name}: a gate needs a gate_label (and vice versa)")
        if self.always_asks is True and (self.gate or self.needs_card is not None or self.grant is not None):
            raise ValueError(f"{self.name}: a tool that always asks can't declare a gate, needs_card or grant")

    def asks_every_time(self, payload: dict[str, Any]) -> bool:
        """这一张要不要每次都问人(见 `always_asks`)。"""
        return self.always_asks(payload) if callable(self.always_asks) else self.always_asks


_TOOLS: dict[str, ConfirmableTool] = {}

#: **一族**名字共用一份声明:前缀 → 给定具体名字造出那一条的函数。
#:
#: 为插件工具而设。插件工具在智能体眼里是一个个一等公民(`plugin__<连接>__<工具>`,见
#: agent.tools.manifest),名字在运行时才知道,不能逐个登记;而卡又必须**按这个具体名字**开 ——
#: 「本会话始终允许」按工具名记(见 autopilot.decide),批准一次 Manim 渲染不该顺带放开往云盘传文件。
#: 所以登记的是一族,查的时候按具体名字造出那一条(名字就是卡上的 `tool`,validate 由它认出是哪个工具)。
_FAMILIES: dict[str, Callable[[str], ConfirmableTool]] = {}


def confirmable_tool(tool: ConfirmableTool) -> ConfirmableTool:
    if tool.name in _TOOLS:
        raise ValueError(f"confirmable tool registered twice: {tool.name}")
    _TOOLS[tool.name] = tool
    return tool


def confirmable_family(prefix: str, bind: Callable[[str], ConfirmableTool]) -> None:
    """登记一族:名字以 `prefix` 开头的卡都由 `bind(具体名字)` 造出声明。"""
    if prefix in _FAMILIES or any(name.startswith(prefix) for name in _TOOLS):
        raise ValueError(f"confirmable family overlaps an existing registration: {prefix}")
    _FAMILIES[prefix] = bind


def tool_spec(name: str) -> ConfirmableTool | None:
    spec = _TOOLS.get(name)
    if spec is not None:
        return spec
    for prefix, bind in _FAMILIES.items():
        if name.startswith(prefix) and len(name) > len(prefix):
            return bind(name)
    return None


def tool_specs() -> dict[str, ConfirmableTool]:
    """**逐个登记**的那些(和工具登记里 effect="confirms" 的那些一一对应,见 domain/agent/tools/catalog)。一族的见 tool_families。"""
    return dict(_TOOLS)


def tool_families() -> tuple[str, ...]:
    return tuple(_FAMILIES)


def capability_uses() -> list:
    """智能体哪些工具点名用某项宿主能力(工具上的 `capability`)。现扫注册表,新工具声明了就出现。"""

    return [Use(tool.capability, "agent", fragment("capUse_agentTool", tool=tool.name))
            for tool in _TOOLS.values() if tool.capability]
