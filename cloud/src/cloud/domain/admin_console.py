"""管理端读模型与写动作。响应只包含显式白名单字段,绝不带密码哈希或上游 Key。"""

from __future__ import annotations

import json
import math
import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta

import httpx2

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from cloud.config import CloudConfig
from cloud.domain import account_kinds, catalog, credits
from cloud.domain.broadcasts import groups_for_user
from cloud.domain.identity import set_identity
from cloud.domain import roles as role_admin
from cloud.domain import orders as order_domain
from cloud.domain.channel_keys import unseal
from cloud.gateway import upstream
from cloud.generation import adapters as generation_adapters
from cloud.generation import comfyui
from cloud.generation.adapters import AdapterConfigError
from cloud.errors import CloudError
from cloud.security import hash_password, new_token
from cloud.models import (
    CloudAdminAudit,
    CloudDeviceToken,
    CloudGatewayCall,
    CloudGatewayModel,
    CloudIdentity,
    CloudIpBan,
    CloudModelPrice,
    CloudOrder,
    CloudSession,
    CloudPlan,
    CloudSubscription,
    CloudUpstreamChannel,
    CloudUpstreamProvider,
    CloudModelPriceComponent,
    CloudGenerationJob,
    CloudUser,
    new_id,
    now,
)


def overview(db: Session) -> dict[str, int]:
    def count(statement) -> int:
        return int(db.scalar(statement) or 0)

    return {
        "users": count(select(func.count()).select_from(CloudUser)),
        "admins": count(select(func.count()).select_from(CloudUser).where(CloudUser.role == role_admin.ROLE_ADMIN)),
        "subscriptions": count(
            select(func.count()).select_from(CloudSubscription).where(CloudSubscription.status == "active")
        ),
        "models": count(select(func.count()).select_from(CloudGatewayModel)),
        "providers": count(select(func.count()).select_from(CloudUpstreamProvider)),
        "channels": count(select(func.count()).select_from(CloudUpstreamChannel)),
        "orders": count(select(func.count()).select_from(CloudOrder)),
    }


def analytics(db: Session, *, days: int = 30) -> dict[str, object]:
    """概览图表用的按天序列。**每一天都有一行**,没有数据的那天补 0。

    这里只做聚合,不返回订单 / 用户明细,和 `/admin/usage` 的运营明细是两份不同的读模型。
    """
    days = max(1, min(days, 90))
    end = now().date()
    start = end - timedelta(days=days - 1)
    since = datetime.combine(start, datetime.min.time())
    dates = [(start + timedelta(days=offset)).isoformat() for offset in range(days)]

    call_rows = db.execute(
        select(
            func.date(CloudGatewayCall.created_at),
            func.count(),
            func.coalesce(func.sum(CloudGatewayCall.charged), 0),
        )
        .where(CloudGatewayCall.created_at >= since)
        .group_by(func.date(CloudGatewayCall.created_at))
    ).all()
    signup_rows = db.execute(
        select(func.date(CloudUser.created_at), func.count())
        .where(CloudUser.created_at >= since)
        .group_by(func.date(CloudUser.created_at))
    ).all()
    spent_at = func.coalesce(CloudOrder.paid_at, CloudOrder.created_at)
    revenue_rows = db.execute(
        select(
            func.date(spent_at),
            func.count(),
            func.coalesce(func.sum(CloudOrder.amount_cents - func.coalesce(CloudOrder.refund_cents, 0)), 0),
        )
        .where(CloudOrder.status == "paid", spent_at >= since)
        .group_by(func.date(spent_at))
    ).all()
    model_rows = db.execute(
        select(
            CloudGatewayCall.model_id,
            func.count(),
            func.coalesce(func.sum(CloudGatewayCall.charged), 0),
        )
        .where(CloudGatewayCall.created_at >= since)
        .group_by(CloudGatewayCall.model_id)
        .order_by(func.coalesce(func.sum(CloudGatewayCall.charged), 0).desc())
        .limit(12)
    ).all()

    calls_by_day = {str(key): (int(total), int(charged)) for key, total, charged in call_rows}
    signups_by_day = {str(key): int(total) for key, total in signup_rows}
    revenue_by_day = {str(key): (int(total), int(amount)) for key, total, amount in revenue_rows}
    labels = _model_labels(db)
    calls = [
        {"date": day, "calls": calls_by_day.get(day, (0, 0))[0], "charged": calls_by_day.get(day, (0, 0))[1]}
        for day in dates
    ]
    signups = [{"date": day, "count": signups_by_day.get(day, 0)} for day in dates]
    revenue = [
        {
            "date": day,
            "orders": revenue_by_day.get(day, (0, 0))[0],
            "amount_cents": revenue_by_day.get(day, (0, 0))[1],
        }
        for day in dates
    ]
    return {
        "days": days,
        "from": start.isoformat(),
        "to": end.isoformat(),
        "totals": {
            "calls": sum(item["calls"] for item in calls),
            "charged": sum(item["charged"] for item in calls),
            "signups": sum(item["count"] for item in signups),
            "orders": sum(item["orders"] for item in revenue),
            "revenue_cents": sum(item["amount_cents"] for item in revenue),
        },
        "calls": calls,
        "signups": signups,
        "revenue": revenue,
        "models": [
            {
                "model_id": model_id,
                "label": labels.get(model_id, model_id),
                "calls": int(total),
                "charged": int(charged),
            }
            for model_id, total, charged in model_rows
        ],
    }


def _user_view(db: Session, user: CloudUser, at: datetime) -> dict[str, object]:
    balance = credits.balance(db, user.id, at=at)
    subscription = db.scalars(
        select(CloudSubscription)
        .where(CloudSubscription.user_id == user.id, CloudSubscription.status == "active")
        .order_by(CloudSubscription.started_at.desc())
    ).first()
    plan = db.get(CloudPlan, subscription.plan_id) if subscription else None
    return {
        "id": user.id,
        "email": user.email,
        "phone": user.phone,
        "handle": user.handle,
        "display_name": user.display_name,
        "role": user.role,
        "official": user.official,
        "account_kind": user.account_kind,
        "banned": user.banned_at is not None,
        "ban_reason": user.ban_reason,
        "has_password": bool(user.password_hash),
        "mfa_enabled": bool(user.mfa_enabled_at and user.mfa_totp_secret_encrypted),
        "created_at": user.created_at.isoformat(),
        "email_verified_at": user.email_verified_at.isoformat() if user.email_verified_at else None,
        "phone_verified_at": user.phone_verified_at.isoformat() if user.phone_verified_at else None,
        "credits": balance.total,
        "subscription": {
            "plan": plan.slug if plan else None,
            "name": plan.name if plan else None,
            "period": plan.period if plan else None,
            "ends_at": subscription.ends_at.isoformat() if subscription else None,
            "next_grant_at": subscription.next_grant_at.isoformat() if subscription else None,
        }
        if subscription and plan
        else None,
    }


def list_users(
    db: Session,
    *,
    query: str = "",
    page: int = 1,
    page_size: int = 50,
    role: str = "",
    account_kind: str = "",
    official: bool | None = None,
    banned: bool | None = None,
) -> dict[str, object]:
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    conditions = []
    term = query.strip().lower()
    if term:
        like = f"%{term}%"
        conditions.append(or_(
            func.lower(func.coalesce(CloudUser.email, "")).like(like),
            func.lower(func.coalesce(CloudUser.phone, "")).like(like),
            func.lower(func.coalesce(CloudUser.display_name, "")).like(like),
            func.lower(func.coalesce(CloudUser.handle, "")).like(like),
        ))
    if role:
        conditions.append(CloudUser.role == role)
    if account_kind:
        conditions.append(CloudUser.account_kind == account_kind)
    if official is not None:
        conditions.append(CloudUser.official.is_(official))
    if banned is not None:
        conditions.append(CloudUser.banned_at.is_not(None) if banned else CloudUser.banned_at.is_(None))
    base = select(CloudUser).where(*conditions) if conditions else select(CloudUser)
    total = int(db.scalar(select(func.count()).select_from(base.subquery())) or 0)
    statement = base.order_by(CloudUser.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    at = now()
    page_users = list(db.scalars(statement).all())
    ids = [user.id for user in page_users]
    sessions: dict[str, tuple[int, datetime | None]] = {}
    devices: dict[str, int] = {}
    if ids:
        for user_id, count, last in db.execute(
            select(
                CloudSession.user_id,
                func.count(),
                func.max(CloudSession.created_at),
            )
            .where(CloudSession.user_id.in_(ids), CloudSession.expires_at > at)
            .group_by(CloudSession.user_id)
        ).all():
            sessions[user_id] = (int(count), last)
        for user_id, count in db.execute(
            select(CloudDeviceToken.user_id, func.count())
            .where(CloudDeviceToken.user_id.in_(ids))
            .group_by(CloudDeviceToken.user_id)
        ).all():
            devices[user_id] = int(count)
    users = []
    for user in page_users:
        view = _user_view(db, user, at)
        active, last = sessions.get(user.id, (0, None))
        view["active_sessions"] = active
        view["last_login_at"] = last.isoformat() if last else None
        view["devices"] = devices.get(user.id, 0)
        users.append(view)
    return {
        "users": users,
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def user_detail(db: Session, user_id: str) -> dict[str, object]:
    user = db.get(CloudUser, user_id)
    if user is None:
        raise CloudError(404, "user_not_found")
    at = now()
    view = _user_view(db, user, at)
    balance = credits.balance(db, user.id, at=at)
    view["groups"] = groups_for_user(db, user.id)
    view["credit_batches"] = [
        {"remaining": one.remaining, "source": one.source, "expires_at": one.expires_at.isoformat()}
        for one in balance.batches
    ]
    view["subscriptions"] = [
        {
            "id": one.id,
            "plan": (db.get(CloudPlan, one.plan_id).slug if db.get(CloudPlan, one.plan_id) else None),
            "status": one.status,
            "started_at": one.started_at.isoformat(),
            "ends_at": one.ends_at.isoformat(),
        }
        for one in db.scalars(
            select(CloudSubscription)
            .where(CloudSubscription.user_id == user.id)
            .order_by(CloudSubscription.started_at.desc())
        ).all()
    ]
    view["orders"] = [
        order_domain.order_view(db, one)
        for one in db.scalars(
            select(CloudOrder).where(CloudOrder.user_id == user.id).order_by(CloudOrder.created_at.desc()).limit(20)
        ).all()
    ]
    view["last_login_at"] = db.scalar(select(func.max(CloudSession.created_at)).where(CloudSession.user_id == user.id))
    if view["last_login_at"] is not None:
        view["last_login_at"] = view["last_login_at"].isoformat()
    view["active_sessions"] = int(
        db.scalar(
            select(func.count())
            .select_from(CloudSession)
            .where(CloudSession.user_id == user.id, CloudSession.expires_at > at)
        )
        or 0
    )
    view["devices"] = int(
        db.scalar(select(func.count()).select_from(CloudDeviceToken).where(CloudDeviceToken.user_id == user.id)) or 0
    )
    paid = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(CloudOrder.amount_cents - func.coalesce(CloudOrder.refund_cents, 0)), 0),
        ).where(CloudOrder.user_id == user.id, CloudOrder.status == "paid")
    ).one()
    view["orders_paid"] = int(paid[0] or 0)
    view["paid_cents"] = int(paid[1] or 0)
    usage = db.execute(
        select(func.count(), func.coalesce(func.sum(CloudGatewayCall.charged), 0)).where(
            CloudGatewayCall.user_id == user.id, CloudGatewayCall.created_at >= at - timedelta(days=30)
        )
    ).one()
    view["usage_30d"] = {"calls": int(usage[0] or 0), "charged": int(usage[1] or 0)}
    view["identities"] = [
        {"provider": one.provider, "created_at": one.created_at.isoformat()}
        for one in db.scalars(
            select(CloudIdentity)
            .where(CloudIdentity.cloud_user_id == user.id)
            .order_by(CloudIdentity.created_at)
        ).all()
    ]
    view["devices_detail"] = [
        {
            "id": one.id,
            "name": one.name,
            "created_at": one.created_at.isoformat(),
            "last_used_at": one.last_used_at.isoformat() if one.last_used_at else None,
        }
        for one in db.scalars(
            select(CloudDeviceToken)
            .where(CloudDeviceToken.user_id == user.id)
            .order_by(CloudDeviceToken.created_at.desc())
        ).all()
    ]
    view["sessions_detail"] = [
        {
            "created_at": one.created_at.isoformat(),
            "expires_at": one.expires_at.isoformat(),
        }
        for one in db.scalars(
            select(CloudSession)
            .where(CloudSession.user_id == user.id, CloudSession.expires_at > at)
            .order_by(CloudSession.created_at.desc())
        ).all()
    ]
    return view


def revoke_sessions(db: Session, user_id: str) -> None:
    if db.get(CloudUser, user_id) is None:
        raise CloudError(404, "user_not_found")
    db.execute(delete(CloudSession).where(CloudSession.user_id == user_id))


def revoke_devices(db: Session, user_id: str) -> None:
    if db.get(CloudUser, user_id) is None:
        raise CloudError(404, "user_not_found")
    db.execute(delete(CloudDeviceToken).where(CloudDeviceToken.user_id == user_id))


def revoke_device(db: Session, user_id: str, device_id: str) -> None:
    device = db.get(CloudDeviceToken, device_id)
    if device is None or device.user_id != user_id:
        raise CloudError(404, "device_token_not_found")
    db.delete(device)
    db.flush()


def set_role(db: Session, user_id: str, role: str) -> dict[str, object]:
    user = db.get(CloudUser, user_id)
    if user is None:
        raise CloudError(404, "user_not_found")
    if role == role_admin.ROLE_ADMIN:
        role_admin.grant(db, user)
    else:
        try:
            role_admin.revoke(db, user)
        except role_admin.RoleError as exc:
            raise CloudError(409, "last_admin") from exc
    return _user_view(db, user, now())


def set_account_kind(db: Session, user_id: str, kind: account_kinds.AccountKind) -> dict[str, object]:
    user = db.get(CloudUser, user_id)
    if user is None:
        raise CloudError(404, "user_not_found")
    account_kinds.set_kind(user, kind)
    return _user_view(db, user, now())


def update_user(
    db: Session, user_id: str, *, display_name: str | None, handle: str | None
) -> dict[str, object]:
    user = db.get(CloudUser, user_id)
    if user is None:
        raise CloudError(404, "user_not_found")
    user = set_identity(db, user, display_name=display_name, handle=handle)
    return _user_view(db, user, now())


def set_ban(
    db: Session, user_id: str, *, banned: bool, reason: str, acting_user_id: str
) -> dict[str, object]:
    user = db.get(CloudUser, user_id)
    if user is None:
        raise CloudError(404, "user_not_found")
    if banned:
        if user.id == acting_user_id:
            raise CloudError(400, "cannot_ban_self")
        if user.official:
            raise CloudError(409, "cannot_ban_official")
        if user.role == role_admin.ROLE_ADMIN:
            admins = int(db.scalar(
                select(func.count()).select_from(CloudUser).where(
                    CloudUser.role == role_admin.ROLE_ADMIN,
                    CloudUser.banned_at.is_(None),
                )
            ) or 0)
            if admins <= 1:
                raise CloudError(409, "last_admin")
        user.banned_at = now()
        user.ban_reason = reason.strip()[:200]
        # 封禁立即生效:已有浏览器会话和桌面设备令牌都撤掉。
        db.execute(delete(CloudSession).where(CloudSession.user_id == user.id))
        db.execute(delete(CloudDeviceToken).where(CloudDeviceToken.user_id == user.id))
    else:
        user.banned_at = None
        user.ban_reason = ""
    db.flush()
    return _user_view(db, user, now())


def delete_user(db: Session, user_id: str, *, acting_user_id: str) -> None:
    user = db.get(CloudUser, user_id)
    if user is None:
        raise CloudError(404, "user_not_found")
    if user.id == acting_user_id:
        raise CloudError(400, "cannot_delete_self")
    if user.official:
        raise CloudError(409, "official_account")
    if user.role == role_admin.ROLE_ADMIN:
        admins = int(db.scalar(
            select(func.count()).select_from(CloudUser).where(CloudUser.role == role_admin.ROLE_ADMIN)
        ) or 0)
        if admins <= 1:
            raise CloudError(409, "last_admin")
    db.delete(user)
    db.flush()


def gift(db: Session, user_id: str, *, amount: int, days: int, note: str) -> dict[str, object]:
    user = db.get(CloudUser, user_id)
    if user is None:
        raise CloudError(404, "user_not_found")
    credits.gift(db, user, amount=amount, days=days, note=note, at=now())
    return _user_view(db, user, now())


def adjust_credits(
    db: Session, user_id: str, *, delta: int, days: int, note: str
) -> dict[str, object]:
    user = db.get(CloudUser, user_id)
    if user is None:
        raise CloudError(404, "user_not_found")
    credits.adjust(db, user, delta=delta, days=days, note=note, at=now())
    return _user_view(db, user, now())


def cancel_subscription(db: Session, user_id: str) -> dict[str, object]:
    """结束用户的当前套餐订阅。已发的积分不追回,只是不再发下一批。"""
    user = db.get(CloudUser, user_id)
    if user is None:
        raise CloudError(404, "user_not_found")
    at = now()
    active = db.scalars(
        select(CloudSubscription).where(
            CloudSubscription.user_id == user.id,
            CloudSubscription.status == "active",
        )
    ).all()
    if not active:
        raise CloudError(409, "no_subscription")
    for subscription in active:
        subscription.status = "ended"
        subscription.ends_at = min(subscription.ends_at, at)
    db.flush()
    return _user_view(db, user, at)


def subscribe(db: Session, user_id: str, *, plan_slug: str) -> dict[str, object]:
    user = db.get(CloudUser, user_id)
    plan = db.scalar(select(CloudPlan).where(CloudPlan.slug == plan_slug, CloudPlan.deleted_at.is_(None)))
    if user is None:
        raise CloudError(404, "user_not_found")
    if plan is None:
        raise CloudError(404, "plan_not_found")
    credits.subscribe(db, user, plan, at=now())
    return _user_view(db, user, now())


def reset_password(db: Session, user_id: str, *, acting_user_id: str) -> str:
    user = db.get(CloudUser, user_id)
    if user is None:
        raise CloudError(404, "user_not_found")
    if user.id == acting_user_id:
        raise CloudError(400, "cannot_reset_self")
    temporary = new_token(12)
    user.password_hash = hash_password(temporary)
    #: 密码变了,旧会话和桌面令牌都必须失效;管理员把临时密码交给本人后由本人改密码。
    db.execute(delete(CloudSession).where(CloudSession.user_id == user.id))
    db.execute(delete(CloudDeviceToken).where(CloudDeviceToken.user_id == user.id))
    db.flush()
    return temporary


def _model_labels(db: Session) -> dict[str, str]:
    return catalog.display_labels(db.scalars(select(CloudGatewayModel)).all())


def _model_view(db: Session, model: CloudGatewayModel, at: datetime, display_label: str) -> dict[str, object]:
    price = catalog.current_price(db, model.id, at=at)
    channels = db.execute(
        select(CloudUpstreamChannel, CloudUpstreamProvider)
        .join(CloudUpstreamProvider, CloudUpstreamProvider.id == CloudUpstreamChannel.provider_id)
        .where(CloudUpstreamChannel.model_id == model.id)
    ).all()
    active = [one for one in channels if one[0].enabled and one[1].enabled]
    reasons = []
    if not model.enabled:
        reasons.append("disabled")
    if price is None:
        reasons.append("missing_price")
    if not active:
        reasons.append("missing_channel")
    return {
        "id": model.id,
        "label": model.label,
        "display_label": display_label,
        "interaction": model.interaction,
        "capability": model.capability,
        "max_output_tokens": catalog.max_output_tokens(model),
        "enabled": model.enabled,
        "sort_order": model.sort_order,
        "current_price": (
            {
                "components": catalog.price_components(db, price.id),
                "effective_from": price.effective_from.isoformat(),
            }
            if price
            else None
        ),
        "channel_count": len(channels),
        "active_channel_count": len(active),
        "listed": not reasons,
        "not_listed_reasons": reasons,
    }


def list_models(db: Session) -> list[dict[str, object]]:
    at = now()
    labels = _model_labels(db)
    return [
        _model_view(db, one, at, labels[one.id])
        for one in db.scalars(
            select(CloudGatewayModel).order_by(
                CloudGatewayModel.sort_order, CloudGatewayModel.label, CloudGatewayModel.created_at, CloudGatewayModel.id
            )
        ).all()
    ]


def _model_capability(interaction: str, capability: dict[str, object], max_output_tokens: int | None) -> dict[str, object]:
    if interaction == "stream":
        if not max_output_tokens:
            raise CloudError(422, "gateway_capability_invalid")
        return {**capability, "max_output_tokens": max_output_tokens}
    if interaction == "job":
        reservation = capability.get("reservation")
        if not isinstance(reservation, dict) or not reservation:
            raise CloudError(422, "gateway_capability_invalid")
        kind = capability.get("kind")
        if kind not in {"image", "video", "audio"}:
            # 老模型可能没有显式 kind；从计量项能认出来的补上，认不出的必须由管理台选择。
            if "image" in reservation:
                kind = "image"
            elif "second" in reservation:
                kind = "video"
            else:
                raise CloudError(422, "gateway_capability_invalid")
        return {**capability, "kind": kind}
    raise CloudError(422, "gateway_capability_invalid")


def create_model(db: Session, *, label: str, interaction: str, capability: dict[str, object], max_output_tokens: int | None, sort_order: int, enabled: bool) -> dict[str, object]:
    resolved = _model_capability(interaction, capability, max_output_tokens)
    model = catalog.upsert_model(
        db,
        model_id=new_id(),
        label=label,
        interaction=interaction,
        capability=resolved,
        enabled=enabled,
        sort_order=sort_order,
    )
    labels = _model_labels(db)
    return _model_view(db, model, now(), labels[model.id])


def update_model(db: Session, model_id: str, *, label: str, interaction: str, capability: dict[str, object], max_output_tokens: int | None, sort_order: int, enabled: bool) -> dict[str, object]:
    model = db.get(CloudGatewayModel, model_id)
    if model is None:
        raise CloudError(404, "model_not_found")
    resolved = _model_capability(interaction, capability, max_output_tokens)
    catalog.upsert_model(
        db,
        model_id=model_id,
        label=label,
        interaction=interaction,
        capability=resolved,
        enabled=enabled,
        sort_order=sort_order,
    )
    labels = _model_labels(db)
    return _model_view(db, model, now(), labels[model.id])


def delete_model(db: Session, model_id: str) -> None:
    """删除一个还没被使用过的模型;通道和生成记录会阻止删除。

    生成任务保留用户实际跑过的结果与计费链路,模型配置行不能连带把它们删掉。
    有通道时先删通道,有历史任务时只能停用 —— 删除入口不替用户做这个决定。
    """
    model = db.get(CloudGatewayModel, model_id)
    if model is None:
        raise CloudError(404, "model_not_found")
    channels = int(
        db.scalar(
            select(func.count()).select_from(CloudUpstreamChannel).where(CloudUpstreamChannel.model_id == model_id)
        )
        or 0
    )
    jobs = int(
        db.scalar(
            select(func.count()).select_from(CloudGenerationJob).where(CloudGenerationJob.model_id == model_id)
        )
        or 0
    )
    if channels or jobs:
        raise CloudError(
            409,
            "model_in_use",
            details={"channels": channels, "jobs": jobs},
            channels=channels,
            jobs=jobs,
        )
    price_ids = select(CloudModelPrice.id).where(CloudModelPrice.model_id == model_id)
    db.execute(delete(CloudModelPriceComponent).where(CloudModelPriceComponent.price_id.in_(price_ids)))
    db.execute(delete(CloudModelPrice).where(CloudModelPrice.model_id == model_id))
    db.delete(model)
    db.flush()


def _utc_naive(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


def add_price(db: Session, model_id: str, *, components: dict[str, int], effective_from: datetime | None) -> dict[str, object]:
    model = db.get(CloudGatewayModel, model_id)
    if model is None:
        raise CloudError(404, "model_not_found")
    if not components or any(value < 0 for value in components.values()):
        raise CloudError(422, "gateway_capability_invalid")
    if model.interaction == "job":
        reservation = model.capability.get("reservation")
        if not isinstance(reservation, dict) or not reservation:
            raise CloudError(422, "gateway_capability_invalid")
        missing = [unit for unit in reservation if unit not in components]
        if missing:
            raise CloudError(422, "gateway_model_price_incomplete", units=", ".join(missing))
    price = catalog.add_price_components(
        db,
        model_id=model_id,
        components={unit: int(value) for unit, value in components.items()},
        effective_from=_utc_naive(effective_from) if effective_from else now(),
    )
    return {
        "components": catalog.price_components(db, price.id),
        "effective_from": price.effective_from.isoformat(),
    }


def list_prices(db: Session, model_id: str) -> list[dict[str, object]]:
    if db.get(CloudGatewayModel, model_id) is None:
        raise CloudError(404, "model_not_found")
    return [
        {
            "components": catalog.price_components(db, one.id),
            "effective_from": one.effective_from.isoformat(),
        }
        for one in db.scalars(
            select(CloudModelPrice)
            .where(CloudModelPrice.model_id == model_id)
            .order_by(CloudModelPrice.effective_from.desc())
        ).all()
    ]


def _provider_view(provider: CloudUpstreamProvider) -> dict[str, object]:
    return {
        "id": provider.id,
        "name": provider.name,
        "adapter": provider.adapter,
        "config": provider.config,
        "base_url": provider.base_url,
        "enabled": provider.enabled,
        "note": provider.note,
        "has_api_key": bool(provider.api_key_encrypted),
    }


def list_providers(db: Session) -> list[dict[str, object]]:
    return [
        _provider_view(one)
        for one in db.scalars(
            select(CloudUpstreamProvider).order_by(CloudUpstreamProvider.name, CloudUpstreamProvider.id)
        ).all()
    ]


def _validate_adapter_config(adapter: str, adapter_config: dict[str, object] | None) -> None:
    """配置合不合这个适配器,由适配器自己说(`JobAdapter.check_config`);对话类供应商不在任务适配器里,没有要查的。"""
    job_adapter = generation_adapters.get(adapter)
    if job_adapter is None:
        return
    try:
        job_adapter.check_config(dict(adapter_config or {}))
    except AdapterConfigError as exc:
        raise CloudError(422, "provider_config_invalid", detail=str(exc)) from exc


def preview_comfyui_workflow(name: str, workflow: dict[str, object]) -> dict[str, object]:
    """后台编辑一张 ComfyUI 工作流时的预览:和保存同一套核对;能存就交回它交出什么、桌面端会看到哪些参数。"""
    try:
        return comfyui.preview_workflow(name, workflow)
    except AdapterConfigError as exc:
        raise CloudError(422, "provider_config_invalid", detail=str(exc)) from exc


def create_provider(
    db: Session, config: CloudConfig, *, name: str, base_url: str, api_key: str, note: str,
    adapter: str = "openai", adapter_config: dict[str, object] | None = None
) -> dict[str, object]:
    _validate_adapter_config(adapter, adapter_config)
    if not base_url.startswith(("https://", "http://")):
        raise CloudError(400, "channel_url_invalid")
    if not config.channel_key:
        raise CloudError(503, "gateway_not_configured")
    provider = catalog.add_provider(
        db, config, name=name, base_url=base_url, api_key=api_key, note=note, adapter=adapter,
        adapter_config=adapter_config,
    )
    return _provider_view(provider)


def update_provider(
    db: Session, config: CloudConfig, provider_id: str, *, name: str, adapter: str, note: str,
    enabled: bool, api_key: str, adapter_config: dict[str, object] | None = None
) -> dict[str, object]:
    provider = db.get(CloudUpstreamProvider, provider_id)
    if provider is None:
        raise CloudError(404, "provider_not_found")
    _validate_adapter_config(adapter, adapter_config)
    provider.name = name
    provider.adapter = adapter
    provider.config = dict(adapter_config or {})
    provider.note = note
    provider.enabled = enabled
    if api_key:
        if not config.channel_key:
            raise CloudError(503, "gateway_not_configured")
        catalog.replace_provider_key(db, config, provider, api_key)
    db.flush()
    return _provider_view(provider)


def delete_provider(db: Session, provider_id: str) -> None:
    """删除供应商前先确认没有通道还挂着它;通道删除是独立的显式动作。"""
    provider = db.get(CloudUpstreamProvider, provider_id)
    if provider is None:
        raise CloudError(404, "provider_not_found")
    channels = int(
        db.scalar(
            select(func.count())
            .select_from(CloudUpstreamChannel)
            .where(CloudUpstreamChannel.provider_id == provider_id)
        )
        or 0
    )
    if channels:
        raise CloudError(409, "provider_in_use", details={"channels": channels}, channels=channels)
    db.delete(provider)
    db.flush()


def list_ip_bans(db: Session) -> list[dict[str, object]]:
    return [
        {"ip": one.ip, "reason": one.reason, "created_at": one.created_at.isoformat()}
        for one in db.scalars(select(CloudIpBan).order_by(CloudIpBan.created_at.desc())).all()
    ]


def ban_ip(db: Session, *, ip: str, reason: str) -> dict[str, object]:
    import ipaddress

    try:
        canonical = str(ipaddress.ip_address(ip.strip()))
    except ValueError as exc:
        raise CloudError(400, "invalid_ip") from exc
    row = db.get(CloudIpBan, canonical)
    if row is None:
        row = CloudIpBan(ip=canonical, reason=reason.strip()[:200], created_at=now())
        db.add(row)
    else:
        row.reason = reason.strip()[:200]
    db.flush()
    return {"ip": row.ip, "reason": row.reason, "created_at": row.created_at.isoformat()}


def unban_ip(db: Session, ip: str) -> None:
    row = db.get(CloudIpBan, ip)
    if row is not None:
        db.delete(row)
        db.flush()


def delete_plan(db: Session, slug: str) -> None:
    """软删除:历史订阅 / 订单还引用这一行。已订阅的人照常用完已发积分,但不再能新买或新开通。"""
    plan = db.scalar(select(CloudPlan).where(CloudPlan.slug == slug, CloudPlan.deleted_at.is_(None)))
    if plan is None:
        raise CloudError(404, "plan_not_found")
    plan.deleted_at = now()
    plan.on_sale = False
    db.flush()


def _channel_view(
    channel: CloudUpstreamChannel, provider: CloudUpstreamProvider, model_label: str
) -> dict[str, object]:
    return {
        "id": channel.id,
        "model_id": channel.model_id,
        "model_label": model_label,
        "provider_id": channel.provider_id,
        "provider_name": provider.name,
        "provider_enabled": provider.enabled,
        "base_url": provider.base_url,
        "upstream_model": channel.upstream_model,
        "priority": channel.priority,
        "enabled": channel.enabled,
        "cooldown_until": channel.cooldown_until.isoformat() if channel.cooldown_until else None,
        "created_at": channel.created_at.isoformat(),
        "note": channel.note,
        "has_api_key": bool(provider.api_key_encrypted),
    }


def list_channels(db: Session) -> list[dict[str, object]]:
    labels = _model_labels(db)
    return [
        _channel_view(channel, provider, labels.get(channel.model_id, channel.model_id))
        for channel, provider in db.execute(
            select(CloudUpstreamChannel, CloudUpstreamProvider)
            .join(CloudUpstreamProvider, CloudUpstreamProvider.id == CloudUpstreamChannel.provider_id)
            .order_by(CloudUpstreamChannel.model_id, CloudUpstreamChannel.priority)
        ).all()
    ]


def create_channel(db: Session, *, model_id: str, provider_id: str, upstream_model: str, priority: int, note: str) -> dict[str, object]:
    if db.get(CloudGatewayModel, model_id) is None:
        raise CloudError(404, "model_not_found")
    provider = db.get(CloudUpstreamProvider, provider_id)
    if provider is None:
        raise CloudError(404, "provider_not_found")
    channel = catalog.add_channel(
        db,
        model_id=model_id,
        provider_id=provider_id,
        upstream_model=upstream_model,
        priority=priority,
        note=note,
    )
    labels = _model_labels(db)
    return _channel_view(channel, provider, labels[model_id])


def update_channel(db: Session, channel_id: str, *, upstream_model: str, priority: int, note: str, enabled: bool) -> dict[str, object]:
    channel = db.get(CloudUpstreamChannel, channel_id)
    if channel is None:
        raise CloudError(404, "channel_not_found")
    provider = db.get(CloudUpstreamProvider, channel.provider_id)
    if provider is None:
        raise CloudError(404, "provider_not_found")
    channel.upstream_model = upstream_model
    channel.priority = priority
    channel.note = note
    channel.enabled = enabled
    db.flush()
    labels = _model_labels(db)
    return _channel_view(channel, provider, labels.get(channel.model_id, channel.model_id))


def delete_channel(db: Session, channel_id: str) -> None:
    """删除一条路由;历史调用记录保留,只把 channel_id 置空。"""
    channel = db.get(CloudUpstreamChannel, channel_id)
    if channel is None:
        raise CloudError(404, "channel_not_found")
    db.execute(update(CloudGatewayCall).where(CloudGatewayCall.channel_id == channel_id).values(channel_id=None))
    db.delete(channel)
    db.flush()


def _plan_view(db: Session, plan: CloudPlan) -> dict[str, object]:
    return {
        "slug": plan.slug,
        "name": plan.name,
        "period": plan.period,
        "monthly_credits": plan.monthly_credits,
        "credit_ttl_days": plan.credit_ttl_days,
        "on_sale": plan.on_sale,
        "price_cents": plan.price_cents,
        "currency": plan.currency,
        "active_subscriptions": int(
            db.scalar(
                select(func.count())
                .select_from(CloudSubscription)
                .where(
                    CloudSubscription.plan_id == plan.id,
                    CloudSubscription.status == "active",
                    CloudSubscription.ends_at > now(),
                )
            )
            or 0
        ),
    }


def list_plans(db: Session) -> list[dict[str, object]]:
    return [
        _plan_view(db, one)
        for one in db.scalars(select(CloudPlan).where(CloudPlan.deleted_at.is_(None)).order_by(CloudPlan.slug)).all()
    ]


def create_plan(db: Session, *, slug: str, name: str, period: str, monthly_credits: int, credit_ttl_days: int, on_sale: bool, price_cents: int | None) -> dict[str, object]:
    if db.scalar(select(CloudPlan).where(CloudPlan.slug == slug)) is not None:
        raise CloudError(409, "plan_exists")
    plan = CloudPlan(
        slug=slug,
        name=name,
        period=period,
        monthly_credits=monthly_credits,
        credit_ttl_days=credit_ttl_days,
        on_sale=on_sale,
        price_cents=price_cents,
    )
    db.add(plan)
    db.flush()
    return _plan_view(db, plan)


def update_plan(db: Session, slug: str, *, name: str, period: str, monthly_credits: int, credit_ttl_days: int, on_sale: bool, price_cents: int | None) -> dict[str, object]:
    plan = db.scalar(select(CloudPlan).where(CloudPlan.slug == slug, CloudPlan.deleted_at.is_(None)))
    if plan is None:
        raise CloudError(404, "plan_not_found")
    plan.name = name
    plan.period = period
    plan.monthly_credits = monthly_credits
    plan.credit_ttl_days = credit_ttl_days
    plan.on_sale = on_sale
    plan.price_cents = price_cents
    db.flush()
    return _plan_view(db, plan)


def list_audit(db: Session, *, limit: int = 100) -> list[dict[str, object]]:
    return [
        {
            "id": one.id,
            "actor_email": one.actor_email,
            "action": one.action,
            "target_type": one.target_type,
            "target_id": one.target_id,
            "detail": one.detail,
            "created_at": one.created_at.isoformat(),
        }
        for one in db.scalars(
            select(CloudAdminAudit).order_by(CloudAdminAudit.created_at.desc()).limit(limit)
        ).all()
    ]


def test_channel(
    db: Session,
    config: CloudConfig,
    channel_id: str,
    *,
    transport: httpx2.BaseTransport | None = None,
) -> dict[str, object]:
    """发一次最小对话请求验证上游。只回状态 / 延迟 / 用量,不回 Key。"""
    channel = db.get(CloudUpstreamChannel, channel_id)
    if channel is None:
        raise CloudError(404, "channel_not_found")
    provider = db.get(CloudUpstreamProvider, channel.provider_id)
    if provider is None:
        raise CloudError(404, "provider_not_found")
    started = time.monotonic()
    api_key = unseal(config, provider.api_key_encrypted)
    if provider.adapter == "comfyui":
        return _test_comfyui(provider, channel, api_key, transport, started)
    body = {
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 1,
        "stream": False,
    }
    try:
        with upstream.new_client(transport) as client:
            response = upstream.open_chat(
                client,
                provider,
                upstream_model=channel.upstream_model,
                api_key=api_key,
                body=body,
            )
            try:
                raw = response.read()
            finally:
                response.close()
    except upstream.UpstreamFailure as failure:
        return {
            "ok": False,
            "status": failure.status,
            "detail": failure.detail,
            "retryable": failure.retryable,
            "latency_ms": int((time.monotonic() - started) * 1000),
        }
    latency = int((time.monotonic() - started) * 1000)
    try:
        payload = json.loads(raw)
    except ValueError:
        payload = None
    usage = upstream.usage_of(payload)
    return {
        "ok": True,
        "status": 200,
        "latency_ms": latency,
        "upstream_model": channel.upstream_model,
        "input_tokens": usage.input_tokens if usage else None,
        "output_tokens": usage.output_tokens if usage else None,
    }


def test_provider(
    db: Session,
    config: CloudConfig,
    provider_id: str,
    *,
    transport: httpx2.BaseTransport | None = None,
) -> dict[str, object]:
    """测供应商本身,不要求先有通道:OpenAI 兼容端点打 `/models`,ComfyUI 打 `/system_stats`。"""
    provider = db.get(CloudUpstreamProvider, provider_id)
    if provider is None:
        raise CloudError(404, "provider_not_found")
    started = time.monotonic()
    api_key = unseal(config, provider.api_key_encrypted)
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    base = provider.base_url.rstrip("/")
    path = "/system_stats" if provider.adapter == "comfyui" else "/models"
    try:
        with httpx2.Client(transport=transport, timeout=10.0) as client:
            response = client.get(base + path, headers=headers)
            status = response.status_code
            text = response.text
    except httpx2.TransportError as exc:
        return {
            "ok": False,
            "status": 502,
            "detail": type(exc).__name__,
            "retryable": True,
            "latency_ms": int((time.monotonic() - started) * 1000),
        }
    detail = "" if status == 200 else " ".join(text.split())[:300]
    models_count: int | None = None
    if status == 200 and provider.adapter != "comfyui":
        try:
            payload = json.loads(text)
            data = payload.get("data") if isinstance(payload, dict) else None
            models_count = len(data) if isinstance(data, list) else None
        except ValueError:
            pass
    return {
        "ok": status == 200,
        "status": status,
        "detail": detail,
        "retryable": status == 429 or status >= 500,
        "latency_ms": int((time.monotonic() - started) * 1000),
        "models_count": models_count,
    }


def _suggested_tokens(per_token: object) -> int:
    """把上游的 USD/token 报价折成零售积分/1k,按 2.8 倍和 ¥7.1/$ 保守取整。"""
    try:
        price = float(per_token or 0)
    except (TypeError, ValueError):
        price = 0.0
    return max(1, math.ceil(price * 1000 * 7.1 / 0.01 * 2.8))


def _positive_int(value: object) -> int | None:
    """目录里的上限只认正整数;字符串数字也收,别把 0 / -1 / 空串当成上限。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        if not text:
            return None
        try:
            value = float(text)
        except ValueError:
            return None
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if parsed > 0 else None


def list_provider_models(
    db: Session,
    config: CloudConfig,
    provider_id: str,
    *,
    transport: httpx2.BaseTransport | None = None,
) -> dict[str, object]:
    """列出上游 `/models`;同时给每个模型一个零售积分建议和“是否已导入”。"""
    provider = db.get(CloudUpstreamProvider, provider_id)
    if provider is None:
        raise CloudError(404, "provider_not_found")
    if provider.adapter != "openai":
        raise CloudError(422, "provider_not_openai")
    api_key = unseal(config, provider.api_key_encrypted)
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        with httpx2.Client(transport=transport, timeout=20.0) as client:
            response = client.get(provider.base_url.rstrip("/") + "/models", headers=headers)
            text = response.text
            status = response.status_code
    except httpx2.TransportError as exc:
        raise CloudError(502, "upstream_unavailable", detail=type(exc).__name__) from exc
    if status >= 400:
        raise CloudError(502, "upstream_rejected", status=status, detail=" ".join(text.split())[:300])
    try:
        payload = json.loads(text)
    except ValueError as exc:
        raise CloudError(502, "upstream_bad_response") from exc
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        raise CloudError(502, "upstream_bad_response")
    channels = db.scalars(
        select(CloudUpstreamChannel).where(CloudUpstreamChannel.provider_id == provider.id)
    ).all()
    channel_by_upstream = {channel.upstream_model: channel for channel in channels}
    model_ids = sorted({channel.model_id for channel in channels})
    at = now()
    latest_prices: dict[str, CloudModelPrice] = {}
    if model_ids:
        for price in db.scalars(
            select(CloudModelPrice)
            .where(CloudModelPrice.model_id.in_(model_ids), CloudModelPrice.effective_from <= at)
            .order_by(CloudModelPrice.model_id, CloudModelPrice.effective_from.desc())
        ).all():
            latest_prices.setdefault(price.model_id, price)
    price_ids = [price.id for price in latest_prices.values()]
    components_by_price: dict[str, dict[str, int]] = {}
    if price_ids:
        for component in db.scalars(
            select(CloudModelPriceComponent).where(CloudModelPriceComponent.price_id.in_(price_ids))
        ).all():
            components_by_price.setdefault(component.price_id, {})[component.unit] = component.credits_per_unit
    components_by_model = {
        model_id: components_by_price.get(price.id, {})
        for model_id, price in latest_prices.items()
    }
    models = []
    for item in data:
        if not isinstance(item, dict):
            continue
        upstream_id = item.get("id")
        if not isinstance(upstream_id, str) or not upstream_id:
            continue
        pricing = item.get("pricing") if isinstance(item.get("pricing"), dict) else {}
        top_provider = item.get("top_provider") if isinstance(item.get("top_provider"), dict) else {}
        limits = item.get("limits") if isinstance(item.get("limits"), dict) else {}
        label = item.get("display_name") or item.get("magpie_label") or item.get("name") or upstream_id
        channel = channel_by_upstream.get(upstream_id)
        model_id = channel.model_id if channel is not None else None
        components = components_by_model.get(model_id, {}) if model_id else {}
        models.append({
            "id": upstream_id,
            "label": str(label)[:80],
            "context_length": _positive_int(
                item.get("context_length")
                or item.get("context_window")
                or item.get("max_model_len")
                or item.get("max_context_length")
                or item.get("inputTokenLimit")
                or top_provider.get("context_length")
                or limits.get("context_window")
            ),
            "max_output_tokens": _positive_int(
                item.get("max_output_tokens")
                or item.get("max_completion_tokens")
                or item.get("max_tokens")
                or item.get("outputTokenLimit")
                or top_provider.get("max_completion_tokens")
                or limits.get("max_output_tokens")
            ),
            "modalities": item.get("modalities"),
            "tool_call": bool(item.get("tool_call")),
            "reasoning": bool(item.get("reasoning")),
            "pricing": {
                "prompt": pricing.get("prompt"),
                "completion": pricing.get("completion"),
            },
            "suggested_input": _suggested_tokens(pricing.get("prompt")),
            "suggested_output": _suggested_tokens(pricing.get("completion")),
            "imported": channel is not None,
            "model_id": model_id,
            "current_input": components.get("token_input"),
            "current_output": components.get("token_output"),
        })
    return {"models": models}


def import_provider_models(
    db: Session,
    provider_id: str,
    models: list[dict[str, object]],
) -> dict[str, int]:
    """把选中的上游模型补成模型、价格和通道。按 upstream id 去重,不覆盖已有价格。"""
    provider = db.get(CloudUpstreamProvider, provider_id)
    if provider is None:
        raise CloudError(404, "provider_not_found")
    if provider.adapter != "openai":
        raise CloudError(422, "provider_not_openai")
    created = reused = channels = skipped = 0
    at = now()
    sort_order = int(db.scalar(select(func.max(CloudGatewayModel.sort_order))) or 0)
    for item in models:
        upstream = str(item.get("id") or "").strip()
        label = str(item.get("label") or upstream).strip()[:80]
        if not upstream or not label:
            skipped += 1
            continue
        exists = db.scalar(
            select(CloudUpstreamChannel).where(
                CloudUpstreamChannel.provider_id == provider.id,
                CloudUpstreamChannel.upstream_model == upstream,
            )
        )
        if exists is not None:
            skipped += 1
            continue
        model = db.scalar(select(CloudGatewayModel).where(CloudGatewayModel.label == label))
        if model is None:
            sort_order += 1
            model = catalog.upsert_model(
                db,
                model_id=new_id(),
                label=label,
                interaction="stream",
                capability={"max_output_tokens": int(item.get("max_output_tokens") or 32768)},
                enabled=True,
                sort_order=sort_order,
            )
            created += 1
            priority = 0
        else:
            reused += 1
            priority = 10
        components = {
            "token_input": max(0, int(item.get("token_input") or 0)),
            "token_output": max(0, int(item.get("token_output") or 0)),
        }
        current = catalog.current_price(db, model.id, at=at)
        if current is None:
            catalog.add_price_components(db, model_id=model.id, components=components, effective_from=at)
        catalog.add_channel(
            db,
            model_id=model.id,
            provider_id=provider.id,
            upstream_model=upstream,
            priority=priority,
            note="从上游 /models 导入",
        )
        channels += 1
    return {"created": created, "reused": reused, "channels": channels, "skipped": skipped}


def update_provider_model_rates(
    db: Session,
    provider_id: str,
    rates: list[dict[str, object]],
) -> dict[str, int]:
    """批量改已导入模型的积分;只动这个供应商真实的通道,每次改价仍留价格历史。"""
    provider = db.get(CloudUpstreamProvider, provider_id)
    if provider is None:
        raise CloudError(404, "provider_not_found")
    updated = unchanged = skipped = 0
    seen: set[str] = set()
    at = now()
    for item in rates:
        model_id = str(item.get("model_id") or "").strip()
        if not model_id or model_id in seen:
            skipped += 1
            continue
        seen.add(model_id)
        channel = db.scalar(
            select(CloudUpstreamChannel).where(
                CloudUpstreamChannel.provider_id == provider.id,
                CloudUpstreamChannel.model_id == model_id,
            )
        )
        model = db.get(CloudGatewayModel, model_id)
        if channel is None or model is None or model.interaction != "stream":
            skipped += 1
            continue
        components = {
            "token_input": max(0, int(item.get("token_input") or 0)),
            "token_output": max(0, int(item.get("token_output") or 0)),
        }
        current = catalog.current_price(db, model_id, at=at)
        if current is not None and catalog.price_components(db, current.id) == components:
            unchanged += 1
            continue
        catalog.add_price_components(db, model_id=model_id, components=components, effective_from=at)
        updated += 1
    return {"updated": updated, "unchanged": unchanged, "skipped": skipped}


def _test_comfyui(
    provider: CloudUpstreamProvider,
    channel: CloudUpstreamChannel,
    api_key: str,
    transport: httpx2.BaseTransport | None,
    started: float,
) -> dict[str, object]:
    """ComfyUI 没有 `/chat/completions`;测活走 `/system_stats`,并确认工作流名确实配置过。"""
    workflows = provider.config.get("workflows")
    if not isinstance(workflows, dict) or channel.upstream_model not in workflows:
        configured = ", ".join(sorted(workflows)[:8]) if isinstance(workflows, dict) else ""
        return {
            "ok": False,
            "status": 422,
            "detail": (
                f"workflow not found in provider config: {channel.upstream_model}"
                f"{f' (configured: {configured})' if configured else ''}"
            ),
            "retryable": False,
            "latency_ms": int((time.monotonic() - started) * 1000),
        }
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        with httpx2.Client(transport=transport, timeout=10.0) as client:
            response = client.get(f"{provider.base_url.rstrip('/')}/system_stats", headers=headers)
            status = response.status_code
            detail = "" if status == 200 else " ".join(response.text.split())[:300]
    except httpx2.TransportError as exc:
        return {
            "ok": False,
            "status": 502,
            "detail": type(exc).__name__,
            "retryable": True,
            "latency_ms": int((time.monotonic() - started) * 1000),
        }
    return {
        "ok": status == 200,
        "status": status,
        "detail": detail,
        "retryable": status == 429 or status >= 500,
        "latency_ms": int((time.monotonic() - started) * 1000),
        "upstream_model": channel.upstream_model,
        "input_tokens": None,
        "output_tokens": None,
    }


def list_orders(db: Session, *, limit: int = 100) -> list[dict[str, object]]:
    events: list[dict[str, object]] = []
    for order in db.scalars(
        select(CloudOrder).order_by(CloudOrder.created_at.desc()).limit(limit)
    ).all():
        view = order_domain.order_view(db, order)
        user = db.get(CloudUser, order.user_id) if order.user_id else None
        view["user"] = {"email": user.email, "handle": user.handle} if user else None
        events.append(view)
    return events


def usage_summary(db: Session, *, days: int = 7) -> dict[str, object]:
    days = max(1, min(days, 90))
    since = now() - timedelta(days=days)
    calls = db.scalars(
        select(CloudGatewayCall)
        .where(CloudGatewayCall.created_at >= since)
        .order_by(CloudGatewayCall.created_at.desc())
        .limit(5000)
    ).all()
    totals = {"calls": 0, "charged": 0, "input_tokens": 0, "output_tokens": 0}
    by_day: dict[str, dict[str, int]] = defaultdict(lambda: {"calls": 0, "charged": 0})
    by_model: dict[str, dict[str, int]] = defaultdict(lambda: {"calls": 0, "charged": 0})
    by_user: dict[str, dict[str, int]] = defaultdict(
        lambda: {"calls": 0, "charged": 0, "input_tokens": 0, "output_tokens": 0}
    )
    for call in calls:
        totals["calls"] += 1
        totals["charged"] += call.charged
        totals["input_tokens"] += call.input_tokens
        totals["output_tokens"] += call.output_tokens
        day = call.created_at.date().isoformat()
        by_day[day]["calls"] += 1
        by_day[day]["charged"] += call.charged
        by_model[call.model_id]["calls"] += 1
        by_model[call.model_id]["charged"] += call.charged
        user_totals = by_user[call.user_id]
        user_totals["calls"] += 1
        user_totals["charged"] += call.charged
        user_totals["input_tokens"] += call.input_tokens
        user_totals["output_tokens"] += call.output_tokens
    labels = _model_labels(db)
    user_ids = sorted(by_user)
    users = {
        user.id: user
        for user in db.scalars(select(CloudUser).where(CloudUser.id.in_(user_ids))).all()
    } if user_ids else {}
    return {
        "days": days,
        "totals": totals,
        "by_day": [{"date": key, **value} for key, value in sorted(by_day.items())],
        "by_model": [
            {"model_id": key, "label": labels.get(key, key), **value}
            for key, value in sorted(by_model.items(), key=lambda item: -item[1]["charged"])
        ],
        "by_user": [
            {
                "user_id": key,
                "email": users[key].email if key in users else None,
                "handle": users[key].handle if key in users else None,
                **value,
            }
            for key, value in sorted(by_user.items(), key=lambda item: -item[1]["charged"])
        ],
    }


def list_usage_calls(
    db: Session,
    *,
    days: int = 7,
    page: int = 1,
    page_size: int = 20,
    query: str = "",
    status: str = "",
    provider_id: str = "",
    model_id: str = "",
) -> dict[str, object]:
    """管理台「最近调用」:服务端筛选 + 分页,避免一次把几千条塞给浏览器。"""
    days = max(1, min(days, 90))
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    since = now() - timedelta(days=days)
    conditions = [CloudGatewayCall.created_at >= since]
    if status:
        conditions.append(CloudGatewayCall.status == status)
    if provider_id:
        conditions.append(CloudUpstreamProvider.id == provider_id)
    if model_id:
        conditions.append(CloudGatewayCall.model_id == model_id)
    term = query.strip()
    if term:
        escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        conditions.append(or_(
            CloudUser.email.ilike(pattern, escape="\\"),
            CloudUser.handle.ilike(pattern, escape="\\"),
            CloudGatewayModel.label.ilike(pattern, escape="\\"),
            CloudUpstreamProvider.name.ilike(pattern, escape="\\"),
            CloudGatewayCall.status.ilike(pattern, escape="\\"),
        ))
    joined = (
        select(
            CloudGatewayCall,
            CloudUser.email,
            CloudUser.handle,
            CloudGatewayModel.label,
            CloudUpstreamProvider.name,
            CloudGenerationJob.queue_state,
            CloudGenerationJob.queue_position,
            CloudGenerationJob.queue_length,
        )
        .join(CloudUser, CloudUser.id == CloudGatewayCall.user_id)
        .outerjoin(CloudUpstreamChannel, CloudUpstreamChannel.id == CloudGatewayCall.channel_id)
        .outerjoin(CloudUpstreamProvider, CloudUpstreamProvider.id == CloudUpstreamChannel.provider_id)
        .outerjoin(CloudGatewayModel, CloudGatewayModel.id == CloudGatewayCall.model_id)
        .outerjoin(CloudGenerationJob, CloudGenerationJob.call_id == CloudGatewayCall.id)
        .where(*conditions)
    )
    total = int(db.scalar(select(func.count()).select_from(joined.subquery())) or 0)
    rows = db.execute(
        joined.order_by(CloudGatewayCall.created_at.desc(), CloudGatewayCall.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    items = []
    for call, email, handle, label, provider_name, queue_state, queue_position, queue_length in rows:
        items.append({
            "id": call.id,
            "created_at": call.created_at.isoformat(),
            "user_id": call.user_id,
            "user_email": email,
            "user_handle": handle,
            "model_id": call.model_id,
            "model_label": label or call.model_id,
            "provider_name": provider_name,
            "status": call.status,
            "charged": call.charged,
            "input_tokens": call.input_tokens,
            "output_tokens": call.output_tokens,
            "usage_reported": call.usage_reported,
            "finished_at": call.finished_at.isoformat() if call.finished_at else None,
            "duration_seconds": (
                max(0.0, (call.finished_at - call.created_at).total_seconds())
                if call.finished_at else None
            ),
            "queue": {
                "state": queue_state,
                "position": queue_position,
                "length": queue_length,
            } if queue_state else None,
        })
    return {
        "days": days,
        "page": page,
        "page_size": page_size,
        "total": total,
        "items": items,
    }


def mark_order_refunded(
    db: Session, order_id: str, *, amount_cents: int | None, note: str, at: datetime
) -> CloudOrder:
    order = db.get(CloudOrder, order_id)
    if order is None:
        raise CloudError(404, "order_not_found")
    if order.status != "paid":
        raise CloudError(409, "order_not_refundable")
    amount = order.amount_cents if amount_cents is None else amount_cents
    if amount <= 0 or amount > order.amount_cents:
        raise CloudError(400, "invalid_request")
    if order.refunded_at is not None:
        return order
    order.refunded_at = at
    order.refund_cents = amount
    order.refund_note = note[:300]
    #: 退款收回这一笔买下的那个周期(钱是运营在渠道后台退的;权益在这里收回)。账号已删、没发放过的单没有可收回的。
    subscription = db.get(CloudSubscription, order.subscription_id) if order.subscription_id else None
    plan = db.get(CloudPlan, order.plan_id)
    if subscription is not None and plan is not None:
        credits.revoke_purchase(db, subscription, plan, at=at)
    db.flush()
    return order
