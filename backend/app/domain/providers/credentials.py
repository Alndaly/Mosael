"""把用户的 Provider 连接与该连接的秘密状态装配成一次可执行连接。

`ProviderProfile` 保存稳定的端点与非密配置；`ProviderCredential` 保存 API Key、OAuth 令牌和动态目录。
两者归同一用户但生命周期不同。本 Module 只返回 `ResolvedConnection`，避免业务代码自行拼接。
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import ProviderCredential, ProviderProfile
from app.domain.providers.presets import provider_definition
from app.domain import cloud_binding
from app.domain.authority import ensure_vouched_to_spend
from app.domain.providers import cloud_vendor
from app.domain.studio_models import library as studio_library
from app.domain.studio_models import runtime as studio_runtime



@dataclass(frozen=True)
class ResolvedConnection:
    """一条连接 + 这次该用谁的钥匙。

    读取方拿到的是这个,而不是 `ProviderProfile` —— 后者身上**已经没有** `api_key` 了。
    这不是风格问题:密钥列留在档案行上,就等于留着一条不经过本模块、读到别人钥匙的路;
    搬走之后漏改的读取点会当场 AttributeError,而不是悄悄读到不该读的东西。
    """

    id: str
    name: str
    vendor: str
    base_url: str
    auth_type: str
    enabled: bool
    api_key: str = ""
    oauth_credential: dict | None = None
    model_catalog: list | None = None
    credential_version: int = 0
    #: 连接自身的非密配置,叠上这把钥匙带的密字段(火山 ak/sk 之类)。
    extra: dict[str, Any] = field(default_factory=dict)
    #: 这把钥匙是谁的。
    owner_user_id: str | None = None


def get(db: Session, profile_id: str, user_id: str) -> ProviderCredential | None:
    return db.get(ProviderCredential, {"profile_id": profile_id, "owner_user_id": user_id})


def pick(db: Session, profile_id: str, user_id: str | None) -> ProviderCredential | None:
    """**他自己那把**,没有就没有。

    这里没有回退。曾经有过「部署管理员共享的那一把」作为兜底,删掉了:它没有界面,而且回退到
    别人的钥匙正是这张表要消灭的东西 —— 「我以为花的是自己的额度,其实花的是别人的钱」。
    """
    if not user_id:
        return None
    mine = get(db, profile_id, user_id)
    return mine if mine is not None and _has_secret(mine) else None


def _has_secret(credential: ProviderCredential) -> bool:
    """一行空凭据不算「我配过了」—— 空行只是"曾经填过又清掉",不该被当成配置过。"""
    return bool((credential.api_key or "").strip() or credential.oauth_credential or credential.secrets)


def resolve_connection(
    db: Session,
    profile: ProviderProfile | None,
    user_id: str | None,
) -> ResolvedConnection | None:
    """这条连接 + 这个人该用的钥匙。没有可用的钥匙就回 None(调用方报「请先配置」)。

    **插件连接例外**(ADR 0020):它的凭据在插件实例上,由插件运行时只注入给那个插件自己;
    "有没有一份带秘密的凭据"这个判据对它永远为假 —— 照判的话那条连接一次都用不了。
    """
    if profile is None or not profile.enabled:
        return None
    # 连接本身也归人；不能只靠“找不到这个人的凭据”间接隔离。插件连接没有
    # ProviderCredential 行，少了这道判断就会让任何用户使用别人的本地端点。
    if user_id is not None and profile.owner_user_id != user_id:
        return None
    # 在一次工作流运行里:用这条连接就是花主人的钥匙和额度,被执行的每一版图都要有主人担保(ADR 0047)。
    # 这是兜底 —— 开跑前已经按同一条判过(workflows.engine.start_workflow_job);运行中途才定下来的连接在这里拦。
    ensure_vouched_to_spend(db, profile.owner_user_id, connection=profile.name)
    if model := (profile.extra or {}).get("studio_model"):
        # Never reuse a port or a token after a model switch, shutdown or restart.
        engine = profile.extra.get("studio_engine")
        if engine not in studio_library.ENGINES or profile.vendor != "vllm":
            return None
        state = studio_runtime.status(engine)
        if not state["running"] or state["model_id"] != model or not state["api_key"]:
            return None
        return replace(_without_key(profile), base_url=state["base_url"], api_key=state["api_key"])
    if cloud_vendor.is_cloud(profile.vendor):
        return _cloud_connection(db, profile)
    credential = pick(db, profile.id, user_id)
    # **插件连接的钥匙在插件实例上**(ADR 0020):这条连接只是生成领域指向那个实例的把手,
    # 凭据、端点都由插件运行时只注入给那个插件自己。在这里要一把连接上的钥匙,等于要一把
    # 永远不会有的钥匙。
    if credential is None:
        if profile.plugin_instance_id:
            return _without_key(profile)
        # 仅在预设明确允许且连接归本人所有时，允许本地服务不带密钥运行。
        # 仍由请求层执行出站检查，不能凭一个回环地址放宽其他供应商的鉴权。
        definition = provider_definition(profile.vendor)
        key = definition.field("api_key") if definition else None
        if (user_id and profile.owner_user_id == user_id and profile.auth_type == "api_key"
                and key is not None and not key.required and profile.base_url):
            return _without_key(profile)
        return None
    extra = dict(profile.extra or {})
    extra.update(credential.secrets or {})
    return ResolvedConnection(
        id=profile.id,
        name=profile.name,
        vendor=profile.vendor,
        base_url=profile.base_url or "",
        auth_type=profile.auth_type,
        enabled=profile.enabled,
        api_key=credential.api_key or "",
        oauth_credential=credential.oauth_credential,
        model_catalog=credential.model_catalog,
        credential_version=credential.credential_version or 0,
        extra=extra,
        owner_user_id=credential.owner_user_id,
    )


def _cloud_connection(db: Session, profile: ProviderProfile) -> ResolvedConnection | None:
    """**MosaelCloud 那条连接的钥匙在云端登录上**(ADR 0088):设备令牌存在 `cloud_login`,端点是网关。没登录就是没有钥匙。

    钥匙只有一份 —— 不再抄一份进凭据表,登出、被吊销时也就不会留下一把还以为能用的。
    """
    login = cloud_binding.load_login(db, profile.owner_user_id)
    if login is None:
        return None
    return replace(
        _without_key(profile),
        base_url=cloud_vendor.gateway_base_url(),
        api_key=cloud_binding.device_token_of(login) or "",
    )


def resolve_or_keyless(db: Session, profile: ProviderProfile, user_id: str) -> ResolvedConnection:
    """这条连接 + 我的钥匙;没有钥匙时给一个不带钥匙的 —— 读模型目录、探活用的。

    目录取不到就是空列表,而「还没填密钥」不该让整个模型页 500。我自己那一行即使还没有密钥也要
    用上:订阅登录会先把模型目录存进这一行,而**目录不是钥匙** —— 按"有没有密钥"把它跳过去,
    会让刚登录完的人看到一个空的模型选择器。
    """
    resolved = resolve_connection(db, profile, user_id)
    if resolved is not None:
        return resolved
    mine = get(db, profile.id, user_id)
    return replace(_without_key(profile), model_catalog=mine.model_catalog if mine is not None else None)


def _without_key(profile: ProviderProfile) -> ResolvedConnection:
    """不带钥匙的解析结果:插件连接(钥匙在插件实例上,见 resolve_connection),或我还没配钥匙。"""
    return ResolvedConnection(
        id=profile.id,
        name=profile.name,
        vendor=profile.vendor,
        #: MosaelCloud 那条不存端点(跟着部署配置走),没登录时也要说得出它在哪 —— 探活、界面都读它。
        base_url=cloud_vendor.gateway_base_url() if cloud_vendor.is_cloud(profile.vendor) else profile.base_url or "",
        auth_type=profile.auth_type,
        enabled=profile.enabled,
        extra=dict(profile.extra or {}),
        owner_user_id=profile.owner_user_id,
    )


def upsert(
    db: Session,
    profile_id: str,
    user_id: str,
    *,
    api_key: str | None = None,
    secrets: dict | None = None,
) -> ProviderCredential:
    """写我自己的那把。"""
    credential = get(db, profile_id, user_id)
    if credential is None:
        credential = ProviderCredential(profile_id=profile_id, owner_user_id=user_id)
        db.add(credential)
    if api_key is not None:
        credential.api_key = api_key
    if secrets is not None:
        credential.secrets = {**(credential.secrets or {}), **secrets}
    return credential


def forget(db: Session, profile_id: str, user_id: str) -> None:
    """撤回我自己的钥匙。**连接不动** —— 它不是我的。"""
    credential = get(db, profile_id, user_id)
    if credential is not None:
        db.delete(credential)


def key_hint(credential: ProviderCredential | None) -> str:
    """给界面看的尾四位。只对**自己的**那把生成 —— 别人的钥匙连尾数都不该露。"""
    if credential is None:
        return ""
    if credential.api_key:
        return f"…{credential.api_key[-4:]}"
    return "已登录" if credential.oauth_credential else ""
