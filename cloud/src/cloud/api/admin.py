"""MosaelCloud 管理端 API。

**只接受浏览器会话 + `role=admin`**。设备令牌不能管理部署。
响应全部显式组装,不含密码哈希、设备令牌或上游 Key。
"""

from __future__ import annotations

import threading

from fastapi import APIRouter, Query, Request, Response

from cloud.domain import admin_console, broadcasts as broadcast_domain, sms_templates
from cloud.api.admin_schemas import (

    AdjustIn,
    BanIn,
    ChannelIn,
    IpBanIn,
    ChannelPatch,
    GiftIn,
    ImportModelsIn,
    ModelIn,
    ModelPatch,
    PlanIn,
    PlanPatch,
    PriceIn,
    WorkflowPreviewIn,
    OrderRefundIn,
    ProviderIn,
    UserPatch,
    UserGroupsIn,
    ProviderPatch,
    RoleIn,
    AccountKindIn,
    SubscribeIn,
    ProviderModelRatesIn,
    GroupIn,
    GroupPatch,
    GroupMembersIn,
    BroadcastIn,
    SmsTemplateIn,
)
from cloud.api.deps import CurrentAdmin, CurrentConfig, DbSession, Hub
from cloud.domain import audit
from cloud.errors import CloudError
from cloud.models import CloudDeviceToken, now

router = APIRouter(tags=["admin"])


def _device_token_ids(db: DbSession, user_id: str) -> list[str]:
    """删令牌之前先记下来 —— 删完再查就查不到了,而已经连着的通道要按 id 断。"""
    from sqlalchemy import select

    return list(db.scalars(select(CloudDeviceToken.id).where(CloudDeviceToken.user_id == user_id)))


@router.get("/admin/me")
def admin_me(user: CurrentAdmin) -> dict[str, object]:
    from cloud.domain.identity import account_user

    return {"user": account_user(user)}


@router.get("/admin/overview")
def admin_overview(_user: CurrentAdmin, db: DbSession) -> dict[str, object]:
    return admin_console.overview(db)


@router.get("/admin/analytics")
def admin_analytics(
    _user: CurrentAdmin,
    db: DbSession,
    days: int = Query(default=30, ge=1, le=90),
) -> dict[str, object]:
    return admin_console.analytics(db, days=days)


@router.get("/admin/users")
def admin_users(
    _user: CurrentAdmin,
    db: DbSession,
    q: str = Query(default="", max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    role: str = Query(default="", pattern="^(member|admin)?$"),
    account_kind: str = Query(default="", pattern="^(standard|test)?$"),
    official: bool | None = Query(default=None),
    banned: bool | None = Query(default=None),
) -> dict[str, object]:
    return admin_console.list_users(
        db, query=q, page=page, page_size=page_size, role=role,
        account_kind=account_kind, official=official, banned=banned,
    )


@router.get("/admin/users/{user_id}")
def admin_user(user_id: str, _user: CurrentAdmin, db: DbSession) -> dict[str, object]:
    return {"user": admin_console.user_detail(db, user_id)}


@router.patch("/admin/users/{user_id}")
def admin_update_user(
    user_id: str, body: UserPatch, actor: CurrentAdmin, db: DbSession
) -> dict[str, object]:
    user = admin_console.update_user(db, user_id, display_name=body.display_name, handle=body.handle)
    audit.record(db, actor=actor, action="user.update", target_type="user", target_id=user_id,
                 detail={"display_name": body.display_name, "handle": body.handle})
    db.commit()
    return {"user": user}


@router.put("/admin/users/{user_id}/groups")
def admin_user_groups(user_id: str, body: UserGroupsIn, actor: CurrentAdmin, db: DbSession) -> dict[str, object]:
    broadcast_domain.set_user_groups(db, user_id, body.group_ids)
    audit.record(db, actor=actor, action="user.groups", target_type="user", target_id=user_id,
                 detail={"group_ids": list(dict.fromkeys(body.group_ids))})
    db.commit()
    return {"user": admin_console.user_detail(db, user_id)}


@router.post("/admin/users/{user_id}/ban")
async def admin_ban_user(user_id: str, body: BanIn, actor: CurrentAdmin, db: DbSession, hub: Hub) -> dict[str, object]:
    revoked = _device_token_ids(db, user_id)
    user = admin_console.set_ban(db, user_id, banned=True, reason=body.reason, acting_user_id=actor.id)
    audit.record(db, actor=actor, action="user.ban", target_type="user", target_id=user_id,
                 detail={"reason": body.reason})
    db.commit()
    for token_id in revoked:
        await hub.close_token(token_id)
    return {"user": user}


@router.post("/admin/users/{user_id}/unban")
def admin_unban_user(user_id: str, actor: CurrentAdmin, db: DbSession) -> dict[str, object]:
    user = admin_console.set_ban(db, user_id, banned=False, reason="", acting_user_id=actor.id)
    audit.record(db, actor=actor, action="user.unban", target_type="user", target_id=user_id)
    db.commit()
    return {"user": user}


@router.delete("/admin/users/{user_id}", status_code=204)
async def admin_delete_user(user_id: str, request: Request, actor: CurrentAdmin, db: DbSession, hub: Hub) -> Response:
    from sqlalchemy import select

    from cloud.models import CloudMediaArtifact, CloudMediaUpload

    keys = list(db.scalars(select(CloudMediaArtifact.storage_key).where(CloudMediaArtifact.user_id == user_id))) + list(
        db.scalars(select(CloudMediaUpload.storage_key).where(CloudMediaUpload.user_id == user_id))
    )
    revoked = _device_token_ids(db, user_id)
    admin_console.delete_user(db, user_id, acting_user_id=actor.id)
    audit.record(db, actor=actor, action="user.delete", target_type="user", target_id=user_id)
    db.commit()
    for token_id in revoked:
        await hub.close_token(token_id)
    for key in keys:
        try:
            request.app.state.artifact_storage.delete(key)
        except Exception:  # noqa: BLE001 —— DB 已删；对象清理失败由生命周期兜底
            pass
    return Response(status_code=204)


@router.post("/admin/users/{user_id}/role")
def admin_user_role(user_id: str, body: RoleIn, actor: CurrentAdmin, db: DbSession) -> dict[str, object]:
    user = admin_console.set_role(db, user_id, body.role)
    audit.record(db, actor=actor, action="user.role", target_type="user", target_id=user_id, detail={"role": body.role})
    db.commit()
    return {"user": user}


@router.post("/admin/users/{user_id}/account-kind")
def admin_user_account_kind(
    user_id: str, body: AccountKindIn, actor: CurrentAdmin, db: DbSession
) -> dict[str, object]:
    user = admin_console.set_account_kind(db, user_id, body.account_kind)
    audit.record(db, actor=actor, action="user.account_kind", target_type="user", target_id=user_id,
                 detail={"account_kind": body.account_kind})
    db.commit()
    return {"user": user}


@router.post("/admin/users/{user_id}/credits")
def admin_user_credits(user_id: str, body: GiftIn, actor: CurrentAdmin, db: DbSession) -> dict[str, object]:
    user = admin_console.gift(db, user_id, amount=body.credits, days=body.days, note=body.note)
    audit.record(db, actor=actor, action="user.credits", target_type="user", target_id=user_id,
                 detail={"credits": body.credits, "days": body.days, "note": body.note})
    db.commit()
    return {"user": user}


@router.post("/admin/users/{user_id}/credits/adjust")
def admin_adjust_user_credits(
    user_id: str, body: AdjustIn, actor: CurrentAdmin, db: DbSession
) -> dict[str, object]:
    user = admin_console.adjust_credits(db, user_id, delta=body.delta, days=body.days, note=body.note)
    audit.record(db, actor=actor, action="user.credits_adjust", target_type="user", target_id=user_id,
                 detail={"delta": body.delta, "days": body.days, "note": body.note})
    db.commit()
    return {"user": user}


@router.post("/admin/users/{user_id}/reset-password")
async def admin_reset_user_password(user_id: str, actor: CurrentAdmin, db: DbSession, hub: Hub) -> dict[str, object]:
    revoked = _device_token_ids(db, user_id)
    temporary = admin_console.reset_password(db, user_id, acting_user_id=actor.id)
    audit.record(db, actor=actor, action="user.password_reset", target_type="user", target_id=user_id)
    db.commit()
    for token_id in revoked:
        await hub.close_token(token_id)
    return {"temporary_password": temporary}


@router.delete("/admin/users/{user_id}/sessions", status_code=204)
def admin_revoke_user_sessions(user_id: str, actor: CurrentAdmin, db: DbSession) -> Response:
    admin_console.revoke_sessions(db, user_id)
    audit.record(db, actor=actor, action="user.sessions_revoke", target_type="user", target_id=user_id)
    db.commit()
    return Response(status_code=204)


@router.delete("/admin/users/{user_id}/devices", status_code=204)
async def admin_revoke_user_devices(user_id: str, actor: CurrentAdmin, db: DbSession, hub: Hub) -> Response:
    revoked = _device_token_ids(db, user_id)
    admin_console.revoke_devices(db, user_id)
    audit.record(db, actor=actor, action="user.devices_revoke", target_type="user", target_id=user_id)
    db.commit()
    for token_id in revoked:
        await hub.close_token(token_id)
    return Response(status_code=204)


@router.delete("/admin/users/{user_id}/devices/{device_id}", status_code=204)
async def admin_revoke_user_device(
    user_id: str, device_id: str, actor: CurrentAdmin, db: DbSession, hub: Hub
) -> Response:
    admin_console.revoke_device(db, user_id, device_id)
    audit.record(db, actor=actor, action="user.device_revoke", target_type="user", target_id=user_id,
                 detail={"device_id": device_id})
    db.commit()
    await hub.close_token(device_id)
    return Response(status_code=204)


@router.delete("/admin/users/{user_id}/subscriptions", status_code=204)
def admin_cancel_user_subscription(user_id: str, actor: CurrentAdmin, db: DbSession) -> Response:
    admin_console.cancel_subscription(db, user_id)
    audit.record(db, actor=actor, action="user.cancel_subscription", target_type="user", target_id=user_id)
    db.commit()
    return Response(status_code=204)


@router.post("/admin/users/{user_id}/subscriptions")
def admin_user_subscription(user_id: str, body: SubscribeIn, actor: CurrentAdmin, db: DbSession) -> dict[str, object]:
    user = admin_console.subscribe(db, user_id, plan_slug=body.plan)
    audit.record(db, actor=actor, action="user.subscribe", target_type="user", target_id=user_id,
                 detail={"plan": body.plan})
    db.commit()
    return {"user": user}


@router.get("/admin/ip-bans")
def admin_ip_bans(_user: CurrentAdmin, db: DbSession) -> dict[str, object]:
    return {"bans": admin_console.list_ip_bans(db)}


@router.post("/admin/ip-bans", status_code=201)
def admin_ban_ip(body: IpBanIn, actor: CurrentAdmin, db: DbSession) -> dict[str, object]:
    ban = admin_console.ban_ip(db, ip=body.ip, reason=body.reason)
    audit.record(db, actor=actor, action="ip.ban", target_type="ip", target_id=ban["ip"],
                 detail={"reason": body.reason})
    db.commit()
    return {"ban": ban}


@router.delete("/admin/ip-bans/{ip}", status_code=204)
def admin_unban_ip(ip: str, actor: CurrentAdmin, db: DbSession) -> Response:
    admin_console.unban_ip(db, ip)
    audit.record(db, actor=actor, action="ip.unban", target_type="ip", target_id=ip)
    db.commit()
    return Response(status_code=204)


@router.get("/admin/orders")
def admin_orders(_user: CurrentAdmin, db: DbSession) -> dict[str, object]:
    return {"orders": admin_console.list_orders(db)}


@router.get("/admin/usage/calls")
def admin_usage_calls(
    _user: CurrentAdmin,
    db: DbSession,
    days: int = Query(default=7, ge=1, le=90),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    q: str = Query(default="", max_length=120),
    status: str = Query(default="", pattern="^(reserved|settled|released)?$"),
    provider_id: str = Query(default="", max_length=64),
    model_id: str = Query(default="", max_length=64),
) -> dict[str, object]:
    return admin_console.list_usage_calls(
        db, days=days, page=page, page_size=page_size, query=q,
        status=status, provider_id=provider_id, model_id=model_id,
    )


@router.get("/admin/usage")
def admin_usage(_user: CurrentAdmin, db: DbSession, days: int = Query(default=7, ge=1, le=90)) -> dict[str, object]:
    return admin_console.usage_summary(db, days=days)


@router.get("/admin/audit")
def admin_audit(_user: CurrentAdmin, db: DbSession) -> dict[str, object]:
    return {"events": admin_console.list_audit(db)}


@router.post("/admin/orders/{order_id}/refund")
def admin_refund_order(
    order_id: str, body: OrderRefundIn, actor: CurrentAdmin, db: DbSession
) -> dict[str, object]:
    order = admin_console.mark_order_refunded(db, order_id, amount_cents=body.amount_cents, note=body.note, at=now())
    audit.record(db, actor=actor, action="order.refund", target_type="order", target_id=order_id,
                 detail={"amount_cents": order.refund_cents, "note": order.refund_note})
    db.commit()
    return {"order": {"id": order.id, "refunded_at": order.refunded_at.isoformat(),
                      "refund_cents": order.refund_cents, "note": order.refund_note}}


@router.get("/admin/models")
def admin_models(_user: CurrentAdmin, db: DbSession) -> dict[str, object]:
    return {"models": admin_console.list_models(db)}


@router.post("/admin/models", status_code=201)
def admin_create_model(body: ModelIn, actor: CurrentAdmin, db: DbSession) -> dict[str, object]:
    model = admin_console.create_model(
        db,
        label=body.label,
        interaction=body.interaction,
        capability=body.capability,
        max_output_tokens=body.max_output_tokens,
        sort_order=body.sort_order,
        enabled=body.enabled,
    )
    audit.record(db, actor=actor, action="model.create", target_type="model", target_id=model["id"],
                 detail={"label": body.label, "interaction": body.interaction})
    db.commit()
    return {"model": model}


@router.patch("/admin/models/{model_id}")
def admin_update_model(model_id: str, body: ModelPatch, actor: CurrentAdmin, db: DbSession) -> dict[str, object]:
    model = admin_console.update_model(
        db,
        model_id,
        label=body.label,
        interaction=body.interaction,
        capability=body.capability,
        max_output_tokens=body.max_output_tokens,
        sort_order=body.sort_order,
        enabled=body.enabled,
    )
    audit.record(db, actor=actor, action="model.update", target_type="model", target_id=model_id,
                 detail={"label": body.label, "max_output_tokens": body.max_output_tokens, "enabled": body.enabled})
    db.commit()
    return {"model": model}


@router.delete("/admin/models/{model_id}", status_code=204)
def admin_delete_model(model_id: str, actor: CurrentAdmin, db: DbSession) -> Response:
    admin_console.delete_model(db, model_id)
    audit.record(db, actor=actor, action="model.delete", target_type="model", target_id=model_id)
    db.commit()
    return Response(status_code=204)


@router.get("/admin/models/{model_id}/prices")
def admin_prices(model_id: str, _user: CurrentAdmin, db: DbSession) -> dict[str, object]:
    return {"prices": admin_console.list_prices(db, model_id)}


@router.post("/admin/models/{model_id}/prices", status_code=201)
def admin_add_price(model_id: str, body: PriceIn, actor: CurrentAdmin, db: DbSession) -> dict[str, object]:
    price = admin_console.add_price(
        db,
        model_id,
        components=body.components,
        effective_from=body.effective_from,
    )
    audit.record(db, actor=actor, action="model.price", target_type="model", target_id=model_id,
                 detail={"components": body.components})
    db.commit()
    return {"price": price}


@router.get("/admin/providers")
def admin_providers(_user: CurrentAdmin, db: DbSession) -> dict[str, object]:
    return {"providers": admin_console.list_providers(db)}


@router.post("/admin/providers", status_code=201)
def admin_create_provider(body: ProviderIn, actor: CurrentAdmin, config: CurrentConfig, db: DbSession) -> dict[str, object]:
    provider = admin_console.create_provider(
        db, config, name=body.name, base_url=body.base_url, api_key=body.api_key, note=body.note,
        adapter=body.adapter, adapter_config=body.config,
    )
    audit.record(db, actor=actor, action="provider.create", target_type="provider", target_id=provider["id"],
                 detail={"name": body.name, "base_url": body.base_url, "api_key_set": True})
    db.commit()
    return {"provider": provider}


@router.patch("/admin/providers/{provider_id}")
def admin_update_provider(
    provider_id: str, body: ProviderPatch, actor: CurrentAdmin, config: CurrentConfig, db: DbSession
) -> dict[str, object]:
    provider = admin_console.update_provider(
        db, config, provider_id, name=body.name, adapter=body.adapter, note=body.note,
        enabled=body.enabled, api_key=body.api_key, adapter_config=body.config
    )
    audit.record(db, actor=actor, action="provider.update", target_type="provider", target_id=provider_id,
                 detail={"enabled": body.enabled, "api_key_replaced": bool(body.api_key)})
    db.commit()
    return {"provider": provider}


@router.post("/admin/providers/workflow-preview")
def admin_preview_workflow(body: WorkflowPreviewIn, _user: CurrentAdmin) -> dict[str, object]:
    """后台编辑 ComfyUI 工作流时的预览(ADR 0116):和保存走同一套核对,能存就说桌面端会看到哪些参数,不能存就说为什么。"""
    return {"preview": admin_console.preview_comfyui_workflow(body.name, body.workflow)}


@router.delete("/admin/providers/{provider_id}", status_code=204)
def admin_delete_provider(provider_id: str, actor: CurrentAdmin, db: DbSession) -> Response:
    admin_console.delete_provider(db, provider_id)
    audit.record(db, actor=actor, action="provider.delete", target_type="provider", target_id=provider_id)
    db.commit()
    return Response(status_code=204)


@router.post("/admin/providers/{provider_id}/test")
def admin_test_provider(
    provider_id: str, actor: CurrentAdmin, request: Request, config: CurrentConfig, db: DbSession
) -> dict[str, object]:
    result = admin_console.test_provider(
        db, config, provider_id, transport=request.app.state.upstream_transport
    )
    audit.record(
        db,
        actor=actor,
        action="provider.test",
        target_type="provider",
        target_id=provider_id,
        detail={"ok": result["ok"], "status": result["status"]},
    )
    db.commit()
    return {"result": result}


@router.get("/admin/providers/{provider_id}/models")
def admin_provider_models(
    provider_id: str, request: Request, config: CurrentConfig, db: DbSession
) -> dict[str, object]:
    return admin_console.list_provider_models(
        db, config, provider_id, transport=request.app.state.upstream_transport
    )


@router.post("/admin/providers/{provider_id}/models/import")
def admin_import_provider_models(
    provider_id: str, body: ImportModelsIn, actor: CurrentAdmin, db: DbSession
) -> dict[str, object]:
    result = admin_console.import_provider_models(
        db, provider_id, [one.model_dump() for one in body.models]
    )
    audit.record(
        db,
        actor=actor,
        action="provider.import_models",
        target_type="provider",
        target_id=provider_id,
        detail=result,
    )
    db.commit()
    return {"result": result}


@router.post("/admin/providers/{provider_id}/models/rates")
def admin_update_provider_model_rates(
    provider_id: str, body: ProviderModelRatesIn, actor: CurrentAdmin, db: DbSession
) -> dict[str, object]:
    result = admin_console.update_provider_model_rates(
        db, provider_id, [one.model_dump() for one in body.models]
    )
    audit.record(
        db,
        actor=actor,
        action="provider.model_rates",
        target_type="provider",
        target_id=provider_id,
        detail=result,
    )
    db.commit()
    return {"result": result}


@router.get("/admin/channels")
def admin_channels(_user: CurrentAdmin, db: DbSession) -> dict[str, object]:
    return {"channels": admin_console.list_channels(db)}


@router.post("/admin/channels", status_code=201)
def admin_create_channel(body: ChannelIn, actor: CurrentAdmin, db: DbSession) -> dict[str, object]:
    channel = admin_console.create_channel(
        db,
        model_id=body.model_id,
        provider_id=body.provider_id,
        upstream_model=body.upstream_model,
        priority=body.priority,
        note=body.note,
    )
    audit.record(db, actor=actor, action="channel.create", target_type="channel", target_id=channel["id"],
                 detail={"model_id": body.model_id, "provider_id": body.provider_id})
    db.commit()
    return {"channel": channel}


@router.patch("/admin/channels/{channel_id}")
def admin_update_channel(
    channel_id: str,
    body: ChannelPatch,
    actor: CurrentAdmin,
    db: DbSession,
) -> dict[str, object]:
    channel = admin_console.update_channel(
        db,
        channel_id,
        upstream_model=body.upstream_model,
        priority=body.priority,
        note=body.note,
        enabled=body.enabled,
    )
    audit.record(db, actor=actor, action="channel.update", target_type="channel", target_id=channel_id,
                 detail={"enabled": body.enabled})
    db.commit()
    return {"channel": channel}


@router.delete("/admin/channels/{channel_id}", status_code=204)
def admin_delete_channel(channel_id: str, actor: CurrentAdmin, db: DbSession) -> Response:
    admin_console.delete_channel(db, channel_id)
    audit.record(db, actor=actor, action="channel.delete", target_type="channel", target_id=channel_id)
    db.commit()
    return Response(status_code=204)


@router.post("/admin/channels/{channel_id}/test")
def admin_test_channel(
    channel_id: str, actor: CurrentAdmin, request: Request, config: CurrentConfig, db: DbSession
) -> dict[str, object]:
    result = admin_console.test_channel(
        db, config, channel_id, transport=request.app.state.upstream_transport
    )
    audit.record(
        db,
        actor=actor,
        action="channel.test",
        target_type="channel",
        target_id=channel_id,
        detail={"ok": result["ok"], "status": result["status"]},
    )
    db.commit()
    return {"result": result}


@router.get("/admin/plans")
def admin_plans(_user: CurrentAdmin, db: DbSession) -> dict[str, object]:
    return {"plans": admin_console.list_plans(db)}


@router.post("/admin/plans", status_code=201)
def admin_create_plan(body: PlanIn, actor: CurrentAdmin, db: DbSession) -> dict[str, object]:
    plan = admin_console.create_plan(
        db,
        slug=body.slug,
        name=body.name,
        period=body.period,
        monthly_credits=body.monthly_credits,
        credit_ttl_days=body.credit_ttl_days,
        on_sale=body.on_sale,
        price_cents=body.price_cents,
    )
    audit.record(db, actor=actor, action="plan.create", target_type="plan", target_id=body.slug,
                 detail={"name": body.name, "monthly_credits": body.monthly_credits})
    db.commit()
    return {"plan": plan}


@router.delete("/admin/plans/{slug}", status_code=204)
def admin_delete_plan(slug: str, actor: CurrentAdmin, db: DbSession) -> Response:
    admin_console.delete_plan(db, slug)
    audit.record(db, actor=actor, action="plan.delete", target_type="plan", target_id=slug)
    db.commit()
    return Response(status_code=204)


@router.patch("/admin/plans/{slug}")
def admin_update_plan(slug: str, body: PlanPatch, actor: CurrentAdmin, db: DbSession) -> dict[str, object]:
    plan = admin_console.update_plan(
        db,
        slug,
        name=body.name,
        period=body.period,
        monthly_credits=body.monthly_credits,
        credit_ttl_days=body.credit_ttl_days,
        on_sale=body.on_sale,
        price_cents=body.price_cents,
    )
    audit.record(db, actor=actor, action="plan.update", target_type="plan", target_id=slug,
                 detail={"name": body.name, "on_sale": body.on_sale})
    db.commit()
    return {"plan": plan}


@router.get("/admin/groups")
def admin_groups(_user: CurrentAdmin, db: DbSession) -> dict[str, object]:
    return {"groups": broadcast_domain.list_groups(db)}


@router.post("/admin/groups", status_code=201)
def admin_group_create(body: GroupIn, actor: CurrentAdmin, db: DbSession) -> dict[str, object]:
    group = broadcast_domain.create_group(db, name=body.name, description=body.description)
    audit.record(db, actor=actor, action="group.create", target_type="group", target_id=group.id,
                 detail={"name": group.name})
    db.commit()
    return {"group": broadcast_domain._group_view(db, group)}


@router.patch("/admin/groups/{group_id}")
def admin_group_update(group_id: str, body: GroupPatch, actor: CurrentAdmin, db: DbSession) -> dict[str, object]:
    group = broadcast_domain.update_group(db, group_id, name=body.name, description=body.description)
    audit.record(db, actor=actor, action="group.update", target_type="group", target_id=group.id,
                 detail={"name": group.name})
    db.commit()
    return {"group": broadcast_domain._group_view(db, group)}


@router.delete("/admin/groups/{group_id}", status_code=204)
def admin_group_delete(group_id: str, actor: CurrentAdmin, db: DbSession) -> Response:
    broadcast_domain.delete_group(db, group_id)
    audit.record(db, actor=actor, action="group.delete", target_type="group", target_id=group_id)
    db.commit()
    return Response(status_code=204)


@router.get("/admin/groups/{group_id}/members")
def admin_group_members(group_id: str, _user: CurrentAdmin, db: DbSession) -> dict[str, object]:
    return broadcast_domain.group_members(db, group_id)


@router.put("/admin/groups/{group_id}/members")
def admin_group_members_set(group_id: str, body: GroupMembersIn, actor: CurrentAdmin, db: DbSession) -> dict[str, object]:
    group = broadcast_domain.set_group_members(db, group_id, body.user_ids)
    audit.record(db, actor=actor, action="group.members", target_type="group", target_id=group_id,
                 detail={"count": len(body.user_ids)})
    db.commit()
    return broadcast_domain.group_members(db, group.id)


@router.get("/admin/sms-templates")
def admin_sms_templates(_user: CurrentAdmin, config: CurrentConfig, db: DbSession) -> dict[str, object]:
    return sms_templates.state(db, config)


@router.post("/admin/sms-templates", status_code=201)
def admin_sms_template_create(
    body: SmsTemplateIn, actor: CurrentAdmin, config: CurrentConfig, db: DbSession
) -> dict[str, object]:
    row = sms_templates.create(
        db, name=body.name, external_id=body.template_id, note=body.note, enabled=body.enabled,
        parameter_count=body.parameter_count,
    )
    audit.record(db, actor=actor, action="sms_template.create", target_type="sms_template", target_id=row.id,
                 detail={"name": row.name, "template_id": row.template_id, "parameter_count": row.parameter_count})
    db.commit()
    return sms_templates.state(db, config)


@router.patch("/admin/sms-templates/{row_id}")
def admin_sms_template_update(
    row_id: str, body: SmsTemplateIn, actor: CurrentAdmin, config: CurrentConfig, db: DbSession
) -> dict[str, object]:
    row = sms_templates.update(
        db, row_id, name=body.name, external_id=body.template_id, note=body.note, enabled=body.enabled,
        parameter_count=body.parameter_count,
    )
    audit.record(db, actor=actor, action="sms_template.update", target_type="sms_template", target_id=row.id,
                 detail={"name": row.name, "template_id": row.template_id, "parameter_count": row.parameter_count})
    db.commit()
    return sms_templates.state(db, config)


@router.delete("/admin/sms-templates/{row_id}", status_code=204)
def admin_sms_template_delete(
    row_id: str, actor: CurrentAdmin, db: DbSession
) -> Response:
    sms_templates.delete(db, row_id)
    audit.record(db, actor=actor, action="sms_template.delete", target_type="sms_template", target_id=row_id)
    db.commit()
    return Response(status_code=204)


@router.get("/admin/broadcasts")
def admin_broadcasts(
    _user: CurrentAdmin,
    db: DbSession,
    limit: int = Query(default=50, ge=1, le=100),
) -> dict[str, object]:
    return {"broadcasts": broadcast_domain.list_broadcasts(db, limit=limit)}


@router.get("/admin/broadcasts/{broadcast_id}")
def admin_broadcast_detail(broadcast_id: str, _user: CurrentAdmin, db: DbSession) -> dict[str, object]:
    return {"broadcast": broadcast_domain.broadcast_detail(db, broadcast_id)}


@router.post("/admin/broadcasts", status_code=201)
def admin_broadcast_create(body: BroadcastIn, request: Request, actor: CurrentAdmin, db: DbSession) -> dict[str, object]:
    sms_template = None
    if body.channel == "email":
        request.app.state.code_sender.ensure_ready()
    else:
        if not body.sms_template_id.strip():
            raise CloudError(400, "sms_template_required")
        sms_template = sms_templates.require_enabled(db, body.sms_template_id)
        request.app.state.sms_sender.ensure_notice_ready(sms_template.template_id)
    item = broadcast_domain.create_broadcast(
        db,
        actor_id=actor.id,
        channel=body.channel,
        subject=body.subject,
        body=body.body,
        user_ids=body.user_ids,
        group_ids=body.group_ids,
        sms_template_id=sms_template.id if sms_template else None,
        sms_template_name=sms_template.name if sms_template else "",
        sms_template_external_id=sms_template.template_id if sms_template else "",
        sms_template_parameter_count=sms_template.parameter_count if sms_template else 0,
        sms_parameters=body.sms_parameters,
    )
    audit.record(db, actor=actor, action="broadcast.create", target_type="broadcast", target_id=item.id,
                 detail={"channel": item.channel, "total": item.total})
    db.commit()
    if item.status == "queued":
        threading.Thread(
            target=broadcast_domain.run_broadcast,
            args=(request.app.state.db, item.id),
            kwargs={"email_sender": request.app.state.code_sender, "sms_sender": request.app.state.sms_sender},
            name=f"broadcast-{item.id[:8]}",
            daemon=True,
        ).start()
    return {"broadcast": broadcast_domain._broadcast_view(db, item)}
