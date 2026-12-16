"""模型作为一等实体:解析、能力、以及发给运行时的那份参数。

这个模块是 `ProviderModel` 的拥有方(见 domain/ownership.py)。它回答三个问题:

  1. **这条连接下有哪些模型** —— 已配置的行,与供应商目录合并由上层做;
  2. **某个能力该用哪个模型** —— ProviderDefault 指向的那一行;
  3. **发给运行时的参数是什么** —— 上下文窗口、推理/视觉/兼容开关,取模型行上的显式设置,
     没设就留空由下游回落。

**能力在模型上而不是连接上**:同一个端点既可能有对话模型也可能有生图模型,挂在连接上就只能
二选一 —— 这正是此前用户被迫"拿模型名当档案名"建一堆档案的原因。模型行的 capability_ids
为空时按 `evidenced_capabilities` 那一条规则认 —— **生成能力要有正面证据**,供应商预设只替
对话作保(见那个函数的说明)。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field as dataclass_field
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from app.ai import gemini_models, model_catalog, model_reference
from app.ai.model_catalog import CatalogModel, CatalogProblem, fetch_models
from app.core.i18n import tr
from app.db.models import GenerationCapabilityDeclaration, ProviderModel, ProviderProfile
from app.domain.generation_catalog import GENERATION_KINDS, builtin_models_for
from app.domain.providers import thinking, credentials as provider_credentials
from app.domain.providers.credentials import ResolvedConnection
from app.domain.providers.presets import (
    capability_ids_for_vendor,
    catalog_protocol,
    normalize_capability_ids,
    served_by_pi,
)
from app.domain.providers.defaults import get_row, model_capability_of

#: 模型行上可被用户覆盖的运行时参数。留空表示跟随目录/保守默认 —— 与 False 是两回事。
RUNTIME_FIELDS = (
    "context_window",
    "max_output_tokens",
    "reasoning",
    "vision",
    "reasoning_effort",
    "developer_role",
    "structured_output",
    "prompt_cache",
    #: 生成参数按什么来。和上面几格同一个约定 —— 留空 = 跟随目录。
    "generation_capability_ref",
)


#: 从模型名推能力的线索,按 vendor 给。**只写有把握的**:推错比不推更糟。
#: 顺序有意义 —— 先匹配到的赢(`wan2.7-i2v` 要判成视频,不能被 `image` 那条抢走)。
_CAPABILITY_HINTS: dict[str, tuple[tuple[tuple[str, ...], str], ...]] = {
    "alibaba": (
        (("-i2v", "-t2v", "i2v-", "t2v-"), "video"),
        (("cosyvoice", "-tts", "tts-"), "tts"),
        (("-image", "image-", "wanx"), "image"),
    ),
    #: OpenAI 自家的命名是定死的:`gpt-realtime-*` 念字(经 Realtime 接口,见 adapters/openai/speech),
    #: `gpt-image-*` / `dall-e-*` 出图。生成能力不再由预设兜底之后,认不出它们就等于把 OpenAI 的配音和生图模型当成对话模型。
    "openai": (
        (("realtime",), "tts"),
        (("gpt-image", "dall-e"), "image"),
    ),
    #: 中转上的 OpenAI 图像模型叫同一个名字,走同一个 `/images/generations`;`nano-banana` 是
    #: 147ai / 兼容图像通道上的 Gemini 图像模型,同走 Images API。别的名字(gemini-*-image …)
    #: 各家接法不一,仍由用户在模型行上标。
    "openai-compatible": (
        (("gpt-image", "dall-e", "nano-banana"), "image"),
    ),
}

#: 没有正面证据时,**多能力**供应商的预设只替这几种能力作保。
#:
#: 只有对话。理由是两种错的代价不对称:聚合端点(OpenAI 兼容、OpenRouter 一类)挂的几十上百个模型
#: 绝大多数是对话模型,把一个认不出的模型当对话模型,错的时候是少数、而且它本来就在对话下拉里
#: 被人挑来挑去;把它当成生成模型,它会出现在**每一个**生图 / 视频 / 音乐 / 配音入口里,选了
#: 必然失败 —— `claude-opus` 出现在画板的出图下拉里就是这么来的。
#:
#: 语音合成(tts)**不在这里**,和图像、视频、音频一样要证据:它的消费方(`model_id_for` 替引擎挑
#: 模型)会把"这条连接下第一个带 tts 的模型"直接发去念字,预设兜底的话那就是一个对话模型。
#: 播客只有单能力的连接在做,由下面「预设只有一种能力」那条覆盖。
PRESET_FALLBACK_CAPABILITIES: tuple[str, ...] = ("chat",)

#: 预设替对话作保之前,先问这一家「这个名字是不是对话模型」。
#:
#: 只给**清单里混着大批非对话模型、而且命名定死**的那几家:Google 同一把 Key 下 `GET /v1beta/models` 列着 Imagen、
#: Veo、向量、语音、实时音频(见 ai/gemini_models)。预设说「这家能对话」不等于每个名字都能对话 —— 不问的话,
#: 手动加进来的 `imagen-4.0-generate-001` 会被认成对话模型,出现在智能体的模型下拉里。
_CHAT_MODEL_RULES: dict[str, Callable[[str], bool]] = {
    "google": gemini_models.is_chat_model,
}


def chat_by_name(vendor: str, model_id: str) -> bool:
    """这个名字在这一家能不能由预设兜底成对话模型。没有规则的那几家一律能(见 `_CHAT_MODEL_RULES`)。"""
    rule = _CHAT_MODEL_RULES.get(vendor)
    return rule is None or rule(model_id)


def infer_capabilities(vendor: str, model_id: str) -> list[str]:
    """从模型名推它提供哪种能力;推不出来回空。

    存在的理由:`effective_capabilities` 曾经在行上没写能力时回落**整个 vendor 的能力集**。
    那在一家只有一两种能力时无害,而百炼有四种(对话/图像/视频/语音)—— 于是从目录里加一个
    qwen-tts 模型会被声明成"也能做视频",它随即出现在视频生成的下拉里,选了必然失败。
    界面替供应商撒谎,而用户只会以为是自己配错了。

    先查内置目录(那是**验证过的事实**:哪个模型属于哪种生成能力),再按名字线索,都不中就回空。
    """
    name = (model_id or "").strip().lower()
    if not name:
        return []

    for kind in GENERATION_KINDS:
        if any(name == known.lower() for known in builtin_models_for(vendor, kind)):
            return [kind]
    for needles, capability in _CAPABILITY_HINTS.get(vendor, ()):
        if any(needle in name for needle in needles):
            return [capability]
    return []


def evidenced_capabilities(
    vendor: str,
    model_id: str,
    *,
    declared_kinds: Iterable[str] | Callable[[], Iterable[str]] = (),
) -> list[str]:
    """模型行**没写能力**时,它凭什么被认成能做什么。**这一条规则只在这里。**

    生成能力(图像 / 视频 / 音频)和语音合成要**正面证据**,依次认:

      1. 内置目录认得这个模型(`infer_capabilities`:目录里登记过的,或该家定死的命名);
      2. 连接自己声明过(插件目录刷新时写下的 `declared_capabilities`),或者用户给这一行写过
         某种生成的参数契约(`GenerationCapabilityDeclaration`)—— `declared_kinds` 就是这两者的并集
         (可以给一个无参函数:目录认得的时候就不必去查库);
      3. 供应商预设**只有一种能力**(火山语音、火山播客、火山音乐……):连接本身就是证据。

    都没有时,多能力预设只替 `PRESET_FALLBACK_CAPABILITIES` 作保(今天只有对话),而且名字要过这一家的对话模型
    规则(`_CHAT_MODEL_RULES`,今天只有 Google:`imagen-*`、`gemini-*-tts` 不是对话模型)。认不出的模型于是
    **不出现在任何生成入口里**;要用它出图,在设置里给这一行标上能力 —— 那一格写的就是模型行的
    `capability_ids`,它排在这整条规则之前。

    此前兜底的是**整个预设**:OpenAI 兼容端点的预设是「对话 + 图像」,于是 147ai / Ollama 上的
    每一个对话模型都是生图模型;Evolink 的预设是「图像 + 视频 + 音频」,于是它上面一个认不出的
    视频模型同时出现在三个生成下拉里。界面替供应商撒谎,而用户只会以为是自己配错了。
    """
    inferred = infer_capabilities(vendor, model_id)
    if inferred:
        return inferred

    named = set(declared_kinds() if callable(declared_kinds) else declared_kinds)
    declared = [kind for kind in GENERATION_KINDS if kind in named]
    if declared:
        return declared
    preset = capability_ids_for_vendor(vendor)
    if len(preset) == 1:
        return preset
    return [
        capability
        for capability in preset
        if capability in PRESET_FALLBACK_CAPABILITIES and (capability != "chat" or chat_by_name(vendor, model_id))
    ]


def _declared_kinds(model: ProviderModel) -> list[str]:
    """这一行上**别人替它说过**的生成种类:连接的声明 + 用户写下的参数契约。"""
    kinds = [str(kind) for kind in (model.declared_capabilities or {})]
    session = object_session(model)
    if session is not None and model.id:
        kinds += session.scalars(
            select(GenerationCapabilityDeclaration.kind).where(
                GenerationCapabilityDeclaration.provider_model_id == model.id
            )
        ).all()
    return kinds


def effective_capabilities(model: ProviderModel) -> list[str]:
    """模型实际生效的能力:行上写了的,否则按 `evidenced_capabilities`。

    所有消费方(生成选择器、默认模型、工作流模板、智能体、价格预填)都读这里 —— 不要在别处再拼
    一遍「行上的 → 推出来的 → 预设」。
    """
    own = normalize_capability_ids(model.capability_ids or [])
    if own:
        return own
    profile = model.profile
    if profile is None:
        return []
    return evidenced_capabilities(
        profile.vendor, model.model_id, declared_kinds=lambda: _declared_kinds(model)
    )


def list_models(db: Session, profile_id: str, *, enabled_only: bool = False) -> list[ProviderModel]:
    stmt = select(ProviderModel).where(ProviderModel.provider_profile_id == profile_id)
    if enabled_only:
        stmt = stmt.where(ProviderModel.enabled.is_(True))
    return list(db.scalars(stmt.order_by(ProviderModel.model_id)))


def model_row(db: Session, model_row_id: str | None) -> ProviderModel | None:
    """按行 id 取一行模型(默认、定价这些地方存的是行 id)。"""
    return db.get(ProviderModel, model_row_id) if model_row_id else None


def remove_model(db: Session, profile_id: str, model_id: str) -> None:
    """移除这条连接上的一行模型。目录里仍有的模型移除后回到「未配置」(还能再加回来),手填的则彻底消失。不提交。"""
    model = get_model(db, profile_id, model_id)
    if model is not None:
        db.delete(model)
        db.flush()


def get_model(db: Session, profile_id: str, model_id: str) -> ProviderModel | None:
    """这条连接下这个模型的配置行;没配置过就是 None(仍可使用,只是没有任何覆盖)。"""
    if not profile_id or not model_id:
        return None
    return db.scalars(
        select(ProviderModel).where(
            ProviderModel.provider_profile_id == profile_id, ProviderModel.model_id == model_id
        )
    ).first()


ExecutionSurface = Literal["all", "agent", "direct", "gateway", "automation"]


def models_for_capability(
    db: Session,
    capability: str,
    user_id: str | None = None,
    *,
    surface: ExecutionSurface = "all",
) -> list[ProviderModel]:
    """**他自己的**连接下,启用且声明了该能力的模型。

    选择器据此列项 —— 此前列的是"档案",于是同一个端点的对话模型和生图模型没法分别出现。

    `user_id` 是必要的:连接归人(见 db.models.ProviderProfile),不过滤的话选择器会列出别人
    连接下的模型 —— 选中一个之后调用必然失败,因为那条连接他根本看不到、也没有钥匙。

    **删掉的连接也不列**(见 connections.delete_connection):它的模型行已经跟着清掉了,
    这一句是给"行还留着的"兜底 —— 选择器里摆一条用不了的连接,选中必然失败。
    """
    stmt = select(ProviderModel).join(ProviderProfile).where(
        ProviderModel.enabled.is_(True), ProviderProfile.enabled.is_(True),
        ProviderProfile.deleted_at.is_(None),
    )
    if user_id is not None:
        stmt = stmt.where(ProviderProfile.owner_user_id == user_id)
    rows = db.scalars(stmt).all()
    if surface in {"direct", "gateway", "automation"}:
        # 由 pi 承载的连接(OAuth 订阅,以及 Google Gemini 这类预设点名了 pi Provider 的 API Key 连接)只走
        # pi 的 Adapter:后端直连那条只会说 OpenAI 兼容协议。能力同为 chat 只说明模型会对话，不代表两条执行
        # 通道可以互换。

        def direct(model: ProviderModel) -> bool:
            return (
                model.profile is not None
                and not served_by_pi(model.profile.vendor)
                and bool((model.profile.base_url or "").strip())
            )

        def gateway(model: ProviderModel) -> bool:
            return (
                user_id is not None
                and model.profile is not None
                and served_by_pi(model.profile.vendor)
                and provider_credentials.resolve_connection(db, model.profile, user_id) is not None
            )
        if surface == "direct":
            rows = [model for model in rows if direct(model)]
        elif surface == "gateway":
            rows = [model for model in rows if gateway(model)]
        else:
            rows = [model for model in rows if direct(model) or gateway(model)]
    return [model for model in rows if capability in effective_capabilities(model)]


def resolve_default(db: Session, capability: str, user_id: str | None = None) -> ProviderModel | None:
    """**这个人**在某能力下的默认模型行。

    顺序:**他自己设的 → 没有**。就这两档。

    两层兜底先后删掉了,理由是同一条。先是"该能力下第一个可用模型":它的失败方式跑出来过 ——
    界面显示 DeepSeek、回答却是「我是 Kimi」,那个"第一个"碰巧是订阅计划连接,而订阅走它自己的
    provider 定义(自带身份、自带思考)。后是"部署默认":温和得多,只在你没设过时生效,但造成
    的是同一种误解 —— 你没选过任何模型,回答却来自某个你不知道的模型,花你的额度、用你的钥匙。

    **任何"替他挑一个"都在没有答案时编一个,而编出来的那个看起来像答案。**

    `user_id` 给 None(后台里确实没有人的那些路径)时直接回 None:没有人,就没有他的默认。
    """

    row = get_row(db, capability, user_id)
    if row is not None and row.provider_model_id:
        model = db.get(ProviderModel, row.provider_model_id)
        # 指着的那一行**得真能做这件事**:用户后来把它的这项能力摘掉了,它就不再是这项能力的默认
        # —— 回 None,调用方照「没设默认」说清楚,而不是把一个对话模型发去出图。
        if (
            model is not None
            and model.enabled
            and model.profile is not None
            and model.profile.enabled
            and model_capability_of(capability) in effective_capabilities(model)
        ):
            return model
    return None


def runtime_limits(model: ProviderModel | None) -> dict[str, Any]:
    """发给运行时的那份参数。**只带用户显式设过的键** —— 带上 None 会让下游分不清
    "没设过"和"显式设成了空",而这两者的默认行为完全不同。"""
    if model is None:
        return {}
    values: dict[str, Any] = {}
    for field in RUNTIME_FIELDS:
        value = getattr(model, field, None)
        if value is not None:
            values[field] = value
    # 看图：用户没设时按参考表(端点的 /models 多半不报模态)。参考表也说不上来就不带,运行时按保守值。
    if "vision" not in values:
        reference = model_reference.reference_vision(model.model_id)
        if reference is not None:
            values["vision"] = reference
    # 各家的思考参数不是同一套词,而**猜错一个值就是整轮 400**。查证过的按 vendor 给,
    # 其余不声明(见 domain/providers/thinking)。pi 拿 thinkingLevelMap 决定某一档发什么、发不发。
    profile = thinking.profile_for(model.profile.vendor if model.profile else "", model.model_id)
    if any(mapped is not None for mapped in profile.level_map.values()):
        values["thinking_level_map"] = profile.level_map
    return values


def upsert(
    db: Session,
    profile: ProviderProfile,
    model_id: str,
    *,
    source: str = "manual",
    capability_ids: list[str] | None = None,
    **fields: Any,
) -> ProviderModel:
    """新增或更新一行。建 ProviderModel 只在这个模块里(数据归属棘轮会盯着):逐行的走这里,
    连接自己声明的整份目录走 replace_declared_catalog。"""
    model_id = (model_id or "").strip()
    if not model_id:
        raise ValueError(tr("providerErr_modelIdRequired"))
    model = get_model(db, profile.id, model_id)
    if model is None:
        model = ProviderModel(
            provider_profile_id=profile.id,
            model_id=model_id,
            source=source,
            capability_ids=normalize_capability_ids(capability_ids or []) or [],
        )
        db.add(model)
    elif capability_ids is not None:
        model.capability_ids = normalize_capability_ids(capability_ids) or []
    for key, value in fields.items():
        if key in RUNTIME_FIELDS or key in ("enabled", "display_name"):
            setattr(model, key, value)
    db.flush()
    return model


@dataclass(frozen=True)
class DeclaredModel:
    """连接**自己说**它有的一个模型(插件连接,ADR 0020;MosaelCloud 那条,ADR 0088)。

    `capabilities` 按 kind 分的生成参数描述符,和内置目录同形(parameter_keys / sizes / …);
    它会存进模型行的 `declared_capabilities`,解析时排在用户声明之后、内置目录之前。
    """

    model_id: str
    display_name: str
    capability_ids: list[str]
    capabilities: dict[str, dict[str, Any]] = dataclass_field(default_factory=dict)
    #: 这个模型是哪样东西的哪个入口(`{id, label, entry}`,ADR 0045,见 plugins.groups);存进 `declared_group`。
    group: dict[str, Any] | None = None


def replace_declared_catalog(
    db: Session, profile: ProviderProfile, entries: list[DeclaredModel], *, source: str
) -> int:
    """连接自己声明的模型清单 → 这条连接下的模型行。**清单就是答案**:在的对齐,不在的删掉。

    会自己声明清单的连接:插件连接(`source="plugin"`,ADR 0020)和 MosaelCloud 那条(`source="mosael-cloud"`,ADR 0088)。

    和供应商目录那条路不一样(那边「目录里没了也不删」,因为别名和私有部署仍要能用):这里的清单
    是连接自己的权威说法 —— ComfyUI 服务器上那张工作流删掉了,留着的那一行只会在选中时失败。
    删掉的行上若挂着默认模型,外键把默认置空,那一格回到「没设」,而不是指着一个跑不了的东西。

    `enabled` 在已有的行上不动(那是用户的选择),新行默认启用。返回清单里的模型数。
    """
    existing = {row.model_id: row for row in list_models(db, profile.id)}
    kept: set[str] = set()
    for entry in entries:
        model_id = (entry.model_id or "").strip()
        if not model_id or model_id in kept:
            continue
        row = existing.get(model_id)
        if row is None:
            row = ProviderModel(provider_profile_id=profile.id, model_id=model_id, enabled=True)
            db.add(row)
        row.source = source
        row.display_name = (entry.display_name or "")[:160]
        row.capability_ids = normalize_capability_ids(entry.capability_ids) or []
        row.declared_capabilities = dict(entry.capabilities)
        row.declared_group = dict(entry.group) if entry.group else None
        kept.add(model_id)
    for model_id, row in existing.items():
        if model_id not in kept:
            db.delete(row)
    db.flush()
    return len(kept)


def rename_declared_models(db: Session, profile: ProviderProfile, renames: dict[str, str]) -> list[str]:
    """连接说它的模型改了名(插件的一次性改名,见 domain/plugins/moves):模型行**原地**改名 —— 行 id 不变,挂在它上面的默认
    模型、停用、用户改过的设置跟着新名字走。新名字已经有一行的不动(那一行是目录刷新出来的,它才是新名字现在的样子)。
    返回改了的旧名字。不提交。"""
    rows = {row.model_id: row for row in list_models(db, profile.id)}
    changed: list[str] = []
    for source, target in renames.items():
        row = rows.get(source)
        if row is None or target in rows:
            continue
        row.model_id = target
        rows[target] = rows.pop(source)
        changed.append(source)
    db.flush()
    return changed


def model_id_for(
    db: Session, profile: ProviderProfile | None, capability: str, user_id: str | None = None
) -> str:
    """这条连接在某能力下该用的模型 id。取不到返回空串。

    取代了此前散在二十来处的 `profile.default_model` —— 那个字段是"一档案一模型"时代的写法,
    同一条连接有多个模型时它给不出答案,而它给出的那一个还可能根本不提供所问的能力
    (对话档案的 default_model 被拿去当生图模型用过)。

    顺序:全局默认若正好指在这条连接上,用它;否则用这条连接下第一个提供该能力的启用模型。
    """
    if profile is None:
        return ""
    chosen = resolve_default(db, capability, user_id)
    if chosen is not None and chosen.provider_profile_id == profile.id:
        return chosen.model_id
    for model in list_models(db, profile.id, enabled_only=True):
        if capability in effective_capabilities(model):
            return model.model_id
    return ""


def first_model_of_family(
    db: Session, profile: ProviderProfile | None, capability: str, prefixes: tuple[str, ...],
) -> str:
    """这条连接下**某一族**里第一个提供该能力的启用模型;没有就是空串。

    一条连接下可以挂好几个同能力的模型,而有些引擎只吃其中一族:百炼的语音就是两套 API
    (qwen-tts 家族 / CosyVoice),共用一把 Key、共用一条连接,却各自只认自己那一族。
    不筛的话,配了 qwen-tts 的人切到 CosyVoice 引擎会把 qwen 的模型名发去 CosyVoice 的端点,
    得到一句看不懂的 `url error`。

    **不问默认**:唯一的调用方是念字引擎(tts),而念字的模型由音色选择自己带着(`VoiceRef.model`,ADR 0087),
    tts 没有「默认模型」那一格。
    """
    if profile is None:
        return ""
    for model in list_models(db, profile.id, enabled_only=True):
        if capability in effective_capabilities(model) and model.model_id.strip().lower().startswith(prefixes):
            return model.model_id
    return ""


def profile_capabilities(db: Session, profile: ProviderProfile) -> list[str]:
    """这条连接出现在哪几个能力分区 = 它下面启用模型的能力 ∪ 供应商预设说它能做的。

    模型的能力排在前面(那是实际在用的)。预设要并进来,是因为生成能力不再由预设兜底
    (见 evidenced_capabilities):一条 OpenAI 兼容连接上的模型全认成了对话模型之后,只按模型
    求并集的话它会从「AI 绘图」分区里消失 —— 而用户正是要去那里给其中能出图的那个标上能力。
    刚建好、还没有模型行的连接也因此照常出现在对应分区里。
    """
    seen: list[str] = []
    for model in list_models(db, profile.id, enabled_only=True):
        for capability in effective_capabilities(model):
            if capability not in seen:
                seen.append(capability)
    for capability in capability_ids_for_vendor(profile.vendor):
        if capability not in seen:
            seen.append(capability)
    return seen


def catalog(connection: ResolvedConnection) -> list[CatalogModel]:
    """这条连接的**目录**:供应商说它有什么模型,各自的窗口和单价(每百万 token,币种见 `CatalogModel.currency`)。

    两种来源:订阅计划的目录只有登录才知道(Copilot 随档位变、OpenRouter 有几百个),登录时由 pi
    带回、存在他自己那把钥匙上;API Key 连接现打 /models(带 TTL 缓存)。此前模型页和计价页各自
    分一次这个支、各取一半字段。参数是**解析过的**连接(连接 + 这个人的钥匙)。

    API Key 连接的目录按预设说的那种话问(`catalog_protocol`):Google 的是 Gemini 原生目录,只列对话模型。
    """
    if connection.auth_type != "oauth":
        return fetch_models(
            connection.base_url or "", connection.api_key or "", protocol=catalog_protocol(connection.vendor)
        )
    models = []
    for item in connection.model_catalog or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        # pi 的目录:cost 是 {input, output, cacheRead, cacheWrite},单位已是每百万 token。
        cost = item.get("cost") if isinstance(item.get("cost"), dict) else {}
        models.append(
            CatalogModel(
                id=str(item["id"]),
                context_window=item.get("contextWindow"),
                max_output_tokens=item.get("maxTokens"),
                input_cost=cost.get("input"),
                output_cost=cost.get("output"),
                cache_read_cost=cost.get("cacheRead"),
                cache_write_cost=cost.get("cacheWrite"),
            )
        )
    return models


def catalog_problem(connection: ResolvedConnection) -> CatalogProblem | None:
    """这条连接的目录**为什么没取到**(见 ai/model_catalog.CatalogProblem);取到了、或这条连接的目录不靠现打 /models
    (订阅登录带回来的那种)都是 None。只看上一次取的结果,调用方先走过 `catalog` 一次。"""
    if connection.auth_type == "oauth":
        return None
    return model_catalog.catalog_problem(
        connection.base_url or "", connection.api_key or "", protocol=catalog_protocol(connection.vendor)
    )


def catalog_entry(connection: ResolvedConnection, model_id: str) -> CatalogModel | None:
    """目录里这一个模型(只看缓存,缺了在后台去取 —— 见 ai/model_catalog.cached_models)。

    智能体启动一轮和直连对话算输出上限时都要它。此前两处各自 `cached_model(base_url, api_key, model)`,按 OpenAI
    兼容的说法去问 —— Gemini 的目录这样问永远是空的,窗口和输出上限只能落到内置表或回退值上。
    """
    return model_catalog.cached_model(
        connection.base_url or "",
        connection.api_key or "",
        model_id,
        protocol=catalog_protocol(connection.vendor),
    )
