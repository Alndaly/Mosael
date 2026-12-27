from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Response

from app.ai import model_reference
from app.ai.providers import speech_models
from app.core.i18n import tr
from app.api.deps import CurrentUser, DbSession
from app.api.schemas import ProviderCatalogStatusOut, ProviderModelOut, ProviderModelUpdate
from app.domain.providers import (
    model_limits,
    credentials as provider_credentials,
    models as provider_models,
    structured_output,
    thinking,
)
from app.domain.providers.credentials import ResolvedConnection
from app.domain.providers.presets import catalog_protocol, normalize_capability_ids

from app.domain.permissions import require_own_profile
from app.domain.generation.resolution import (
    KINDS,
    declaration_refs_for_model,
    resolve_row,
    set_declaration_refs,
)
from app.domain.generation_catalog import GENERATION_KINDS, builtin_models_for


router = APIRouter(tags=["settings"])
logger = logging.getLogger(__name__)

def _catalog_entries(connection: ResolvedConnection) -> dict[str, dict]:
    """按模型 id 取窗口信息，补上通用模型目录不一定列出的语音模型。"""
    entries = {
        model.id: {"context_window": model.context_window, "max_output_tokens": model.max_output_tokens}
        for model in provider_models.catalog(connection)
    }
    # ElevenLabs 按账户明确声明哪些模型能合成。成功取到的空清单也应尊重，仅在查询出错时回退。
    if catalog_protocol(connection.vendor) == "elevenlabs" and (entries or provider_models.catalog_problem(connection) is None):
        return entries
    for model_id in speech_models(connection.vendor):
        entries.setdefault(model_id, {})
    return entries


def _is_known_model(vendor: str, model_id: str, catalog: dict[str, dict]) -> bool:
    """这个模型是不是"我们认得的"。

    「目录中已不存在」这个提示的本意是**预警**:曾经能用的模型从供应商目录里消失了(下架、
    改名),再点下去就会失败。判据原本只有一条 —— 在不在实时目录里。

    可实时目录读的是 OpenAI 兼容的 `/models`,而有些能力走供应商的原生端点、**从来就不在
    那份清单里**:百炼的万相视频就是这样。于是每一个从内置目录加进来的模型都挂着"已不存在",
    而它明明刚验证过能用(真机截图)。一个永远为真的警告等于没有警告 —— 更糟的是它会让用户
    去删一个好模型。

    所以内置目录也算数:它是**验证过的事实**,不是"端点当下报了什么"。
    """
    if model_id in catalog:
        return True


    return any(model_id in builtin_models_for(vendor, kind) for kind in GENERATION_KINDS)


def _known_fields(
    *, base_url: str, vendor: str, model_id: str, entry: dict, model=None
) -> dict:
    """关于这个模型我们**知道什么**:两个上限、它们各自的来源、运行时真会用的那两个数,
    以及发得出去的思考档位。**三个出口共用这一处**。

    界面显示的必须是运行时会用的数,而不是界面自己再算一份回退 —— 弹窗此前写死
    `FALLBACK_CONTEXT_WINDOW = 32000`,而远程端点运行时用的是 128000(32000 只给本机/
    局域网):用户看到的数和请求真正带的数不是一个,于是「为什么只有 16,384 输出额度」
    这种问题从界面上根本推不出来。合并规则在 domain/providers/model_limits 一处。
    """
    resolved = model_limits.resolve(
        model_id=model_id,
        base_url=base_url,
        vendor=vendor,
        override_window=getattr(model, "context_window", None),
        override_output=getattr(model, "max_output_tokens", None),
        catalog_window=entry.get("context_window"),
        catalog_output=entry.get("max_output_tokens"),
        # 设置页显示的这行字写着「运行时真正会用的数」—— 那就得和运行时用同一组入参,
        # 包括用户自己勾的「推理模型」。
        reasoning=getattr(model, "reasoning", None),
    )
    return {
        "context_window": resolved.context_window,
        "context_window_source": resolved.context_window_source,
        "max_output_tokens": resolved.max_output_tokens,
        "max_output_tokens_source": resolved.max_output_tokens_source,
        "effective_context_window": resolved.effective_context_window,
        "effective_max_output_tokens": resolved.effective_max_output_tokens,
        # 和会话里的模型选择器同一条判据(provider_defaults 那边也查这张表):档位由
        # domain/providers/thinking 说了算,查不到的模型一档都发不出去 —— 设置页要说出来,否则
        # 用户只会看到「推理模型」开着、会话里却一个档位都没有,以为是自己漏配了什么。
        "thinking_levels": thinking.profile_for(vendor, model_id).levels(),
        # 查证过的结论。和模型行上那一格分开给 —— 界面要能说出「你没填,而我们知道这个端点不支持」。
        "known_structured_output": structured_output.known_support(vendor),
        # 「看图」没填时运行时按什么来(参考表,见 app/ai/model_reference)。开关据此显示默认是开是关。
        "known_vision": model_reference.reference_vision(model_id),
    }


def _model_out(db, model, catalog: dict[str, dict], vendor: str = "") -> ProviderModelOut:
    vendor = vendor or (model.profile.vendor if model.profile else "")
    known = _known_fields(
        base_url=(model.profile.base_url if model.profile else "") or "",
        vendor=vendor,
        model_id=model.model_id,
        entry=catalog.get(model.model_id) or {},
        model=model,
    )

    refs = declaration_refs_for_model(db, model)
    known_by_kind = {
        kind: resolve_row(db, model, kind).capabilities_known
        for kind in KINDS
        if kind in provider_models.effective_capabilities(model)
    }
    return ProviderModelOut(
        id=model.model_id,
        display_name=model.display_name or "",
        capability_ids=list(model.capability_ids or []),
        effective_capability_ids=provider_models.effective_capabilities(model),
        enabled=model.enabled,
        configured=True,
        in_catalog=_is_known_model(vendor, model.model_id, catalog),
        source=model.source,
        structured_output=model.structured_output,
        **known,
        reasoning=model.reasoning,
        vision=model.vision,
        reasoning_effort=model.reasoning_effort,
        developer_role=model.developer_role,
        prompt_cache=model.prompt_cache,
        generation_capability_ref=model.generation_capability_ref,
        generation_capability_refs=refs,
        #: 只有这一行真能生成时才谈得上"认不认得出参数" —— 纯对话模型永远是 True,
        #: 免得设置页对着一排 gpt-4 挂出一串"参数还没认出来"。
        generation_capabilities_known=all(known_by_kind.values()),
        generation_capabilities_known_by_kind=known_by_kind,
    )


@router.get("/settings/providers/{profile_id}/models", response_model=list[ProviderModelOut])
def list_provider_models(profile_id: str, db: DbSession, user: CurrentUser) -> list[ProviderModelOut]:
    """这条连接下的模型:**已配置的行 + 实时目录 + 内置目录**。

    三者合并而不是二选一 —— 实时目录说端点现在有什么(会变),模型行说用户做过什么(不该被
    目录冲掉),内置目录补上**实时目录看不见的那些**。

    第三份不是可有可无的:实时目录读的是 OpenAI 兼容的 `/models`,而有些能力走供应商的原生
    端点、根本不在那份清单里 —— 百炼的万相视频就是这样(真机实测:那个接口对百炼只返回两个
    wan **图像**模型,一个视频模型都没有)。少了这一份,用户在设置里看不到、加不进来,于是
    生成页的下拉里那一家整个是空的,而他并不知道为什么。

    已配置的排在前面:那是用户实际在用的;其余可一键加入。
    """
    # 只读:任何登录用户都看得到这条连接下有哪些模型 —— 他要据此选自己的默认。
    profile = require_own_profile(db, user, profile_id)
    catalog = _catalog_entries(provider_credentials.resolve_or_keyless(db, profile, user.id))
    configured = provider_models.list_models(db, profile_id)
    rows = [_model_out(db, model, catalog, profile.vendor) for model in configured]
    known = {row.id for row in rows}
    for model_id, entry in catalog.items():
        if model_id in known:
            continue
        rows.append(
            ProviderModelOut(
                id=model_id,
                configured=False,
                in_catalog=True,
                enabled=False,  # 没配置过 = 还没启用,加入后才进选择器
                **_known_fields(
                    base_url=profile.base_url or "", vendor=profile.vendor, model_id=model_id, entry=entry
                ),
                # 和落库后 effective_capabilities 走同一条判据 —— 否则列表里显示的能力
                # 和加进去之后的能力对不上,而用户是照着列表做的决定。
                effective_capability_ids=provider_models.evidenced_capabilities(profile.vendor, model_id),
            )
        )
        known.add(model_id)

    # 内置目录:走原生端点、不在 /models 里的那些。能力**按 kind 给准**,而不是套用 vendor
    # 的全集 —— 一个万相视频模型不该被声明成"对话 + 图像 + 视频 + 语音"。

    for kind in GENERATION_KINDS:
        for model_id in builtin_models_for(profile.vendor, kind):
            if model_id in known:
                continue
            known.add(model_id)
            rows.append(
                ProviderModelOut(
                    id=model_id,
                    configured=False,
                    # 对界面来说它和目录项是一回事:没配过、可一键加入。区别只在"这份清单
                    # 是静态的",而那是实现细节,不是用户要分辨的东西。
                    in_catalog=True,
                    enabled=False,
                    **_known_fields(
                        base_url=profile.base_url or "", vendor=profile.vendor, model_id=model_id, entry={}
                    ),
                    effective_capability_ids=[kind],
                )
            )
    return rows


@router.get("/settings/providers/{profile_id}/catalog-status", response_model=ProviderCatalogStatusOut)
def provider_catalog_status(profile_id: str, db: DbSession, user: CurrentUser) -> ProviderCatalogStatusOut:
    """这条连接的模型目录取没取到、为什么没取到。

    目录取不到时 `list_provider_models` 照旧只回模型行和内置目录 —— 它不该因为端点不通就 500。可添加模型的
    下拉因此只剩寥寥几项,用户会以为端点就这几个模型。这里把原因单独交出去,弹窗据此写一句话。

    走一次 `catalog`(带缓存,通常命中 list 刚取过的那份),再问上一次的结果。
    """
    profile = require_own_profile(db, user, profile_id)
    connection = provider_credentials.resolve_or_keyless(db, profile, user.id)
    provider_models.catalog(connection)
    problem = provider_models.catalog_problem(connection)
    if problem is None:
        return ProviderCatalogStatusOut()
    return ProviderCatalogStatusOut(
        problem=problem.kind,
        status=problem.status,
        message=tr(f"routeErr_catalog_{problem.kind}", name=profile.name, status=problem.status or ""),
    )


@router.post("/settings/providers/{profile_id}/models", response_model=ProviderModelOut)
def add_provider_model(
    profile_id: str, body: ProviderModelUpdate, db: DbSession, user: CurrentUser
) -> ProviderModelOut:
    """把一个模型加进这条连接。目录里选的和手填的走同一条路 —— 区别只在 source,
    手填是为了私有部署与别名:目录查不到不等于不能用。"""
    profile = require_own_profile(db, user, profile_id, editing=True)
    model_id = (body.model_id or "").strip()
    if not model_id:
        raise HTTPException(status_code=422, detail=tr("routeErr_modelIdRequired"))
    catalog = _catalog_entries(provider_credentials.resolve_or_keyless(db, profile, user.id))
    fields = body.model_dump(
        exclude_unset=True,
        exclude={"model_id", "capability_ids", "generation_capability_refs"},
    )
    model = provider_models.upsert(
        db,
        profile,
        model_id,
        source="catalog" if model_id in catalog else "manual",
        capability_ids=body.capability_ids if body.capability_ids is not None else None,
        **fields,
    )
    if body.generation_capability_refs is not None:

        set_declaration_refs(db, model, body.generation_capability_refs)
    db.commit()
    return _model_out(db, model, catalog, profile.vendor)


@router.patch("/settings/providers/{profile_id}/models/{model_id:path}", response_model=ProviderModelOut)
def update_provider_model(
    profile_id: str, model_id: str, body: ProviderModelUpdate, db: DbSession, user: CurrentUser
) -> ProviderModelOut:
    """改一行。

    **model_id 必须用 :path 转换器**:模型 id 里带斜杠是常态(kimi/kimi-k2.7-code、
    MiniMax/MiniMax-M2.5、ZHIPU/GLM-5),而普通路径参数不跨 `/`,路由直接匹配不上 ——
    表现是删除/修改一律 404,而且只有那些带斜杠的模型才复现。
    运行时项传 null 即清除、回到跟随目录 —— 与"没传"是两回事,后者不动它。"""
    profile = require_own_profile(db, user, profile_id, editing=True)
    model = provider_models.get_model(db, profile_id, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail=tr("routeErr_modelNotInConnection"))
    patch = body.model_dump(exclude_unset=True)
    for field in provider_models.RUNTIME_FIELDS:
        if field in patch:
            setattr(model, field, patch[field])
    if "enabled" in patch and body.enabled is not None:
        model.enabled = body.enabled
    if "display_name" in patch:
        model.display_name = body.display_name or ""
    if "capability_ids" in patch:
        model.capability_ids = normalize_capability_ids(body.capability_ids) or []
    if body.generation_capability_refs is not None:

        set_declaration_refs(db, model, body.generation_capability_refs)
    db.commit()
    return _model_out(db, model, _catalog_entries(provider_credentials.resolve_or_keyless(db, profile, user.id)), profile.vendor)


@router.delete("/settings/providers/{profile_id}/models/{model_id:path}", status_code=204)
def delete_provider_model(profile_id: str, model_id: str, db: DbSession, user: CurrentUser) -> Response:
    """移除一行。目录里仍有的模型移除后会回到"未配置"状态(还能再加回来),
    手填的则彻底消失 —— 它本来就只存在于这一行里。"""
    require_own_profile(db, user, profile_id, editing=True)  # 归属判定,和这条连接上其余操作同一道门
    provider_models.remove_model(db, profile_id, model_id)
    db.commit()
    return Response(status_code=204)
