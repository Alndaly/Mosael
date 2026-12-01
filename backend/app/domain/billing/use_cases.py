"""计价规则的用例:谁能看哪一份(见 CONVENTIONS「一次用例一个事务,授权在领域里」)。"""

from __future__ import annotations

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db.models import ProviderPricingRule, ProviderProfile, User
from app.domain.permissions import ensure_deployment_admin, ensure_workspace_access
from app.domain.providers import cloud_vendor
from app.domain.providers import models as provider_models


def list_pricing_rules(db: Session, user: User, workspace_id: str | None = None) -> list[ProviderPricingRule]:
    """这个工作区的计价规则。不给 workspace_id 就是看全库 —— 这台机器的运维视图,只给部署管理员。"""
    if workspace_id:
        ensure_workspace_access(db, user, workspace_id)
    else:
        ensure_deployment_admin(db, user)
    stmt = select(ProviderPricingRule).order_by(
        ProviderPricingRule.capability.asc(),
        ProviderPricingRule.provider.asc(),
        ProviderPricingRule.model.asc(),
        ProviderPricingRule.created_at.asc(),
    )
    if workspace_id:
        # 不属于任何工作区的规则(预填出来的都是这种,挂在连接上)对**每个**工作区都生效
        # (见 usage._best_price_rules),所以它们也得出现在这个工作区的列表里。此前这里只取
        # `workspace_id == 当前工作区`,于是预填报了「新建 12 条」,列表里却一条都看不见。
        stmt = stmt.where(
            or_(ProviderPricingRule.workspace_id == workspace_id, ProviderPricingRule.workspace_id.is_(None))
        )
    return list(db.scalars(stmt))


def cloud_profile_ids(db: Session, rules: list[ProviderPricingRule]) -> set[str]:
    """这些规则里,连接本身是 MosaelCloud 的那些 profile id。"""
    profile_ids = {rule.provider_profile_id for rule in rules if rule.provider_profile_id}
    return {
        profile.id
        for profile_id in profile_ids
        if (profile := db.get(ProviderProfile, profile_id)) is not None
        and cloud_vendor.is_cloud(profile.vendor)
    }


def pricing_rule_locked(
    db: Session, rule: ProviderPricingRule, cloud_profiles: set[str] | None = None
) -> bool:
    """MosaelCloud 的价由云端目录同步,本地只读。按 provider、source 和连接本身三种写法都认。"""
    if rule.source == cloud_vendor.VENDOR or cloud_vendor.is_cloud(rule.provider):
        return True
    if not rule.provider_profile_id:
        return False
    if cloud_profiles is not None:
        return rule.provider_profile_id in cloud_profiles
    profile = db.get(ProviderProfile, rule.provider_profile_id)
    return profile is not None and cloud_vendor.is_cloud(profile.vendor)


def cloud_pricing_locked(
    db: Session, *, provider: str, provider_profile_id: str | None
) -> bool:
    """这次写入落在 MosaelCloud 连接上吗。官方积分单价没有本地覆盖这一种状态。"""
    vendor = provider
    if provider_profile_id:
        profile = db.get(ProviderProfile, provider_profile_id)
        if profile is not None:
            vendor = profile.vendor
    return cloud_vendor.is_cloud(vendor)


def model_display_names(
    db: Session, rules: list[ProviderPricingRule]
) -> dict[tuple[str, str], str]:
    """(连接 id, 模型 id) → 目录里的显示名。读一次,列表里每条规则共用。"""
    names: dict[tuple[str, str], str] = {}
    for profile_id in {rule.provider_profile_id for rule in rules if rule.provider_profile_id}:
        for model in provider_models.list_models(db, profile_id):
            names[(profile_id, model.model_id)] = model.display_name or ""
    return names


def model_display_name(db: Session, rule: ProviderPricingRule) -> str:
    if not rule.provider_profile_id:
        return ""
    model = provider_models.get_model(db, rule.provider_profile_id, rule.model)
    return (model.display_name if model is not None else "") or ""
