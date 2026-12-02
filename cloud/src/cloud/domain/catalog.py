"""网关的模型目录、积分单价与上游通道(ADR 0088 §3、§4)。

- 一个模型对外是一个 id(桌面端选的就是它);**列不列出来**看三件事:启用了、此刻有生效的单价、至少一条启用的通道。
- 单价带生效时间,调价是加一行;一次调用按它预占那一刻生效的那一行算。
- 通道按优先级排;冷却中的排到最后(全都在冷却时照样按优先级试 —— 总比直接拒绝好)。
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from cloud.config import CloudConfig
from cloud.domain.channel_keys import seal
from cloud.models import CloudGatewayModel, CloudModelPrice, CloudModelPriceComponent, CloudUpstreamChannel, CloudUpstreamProvider

#: 一条通道回了 429 / 5xx / 超时之后歇多久。
CHANNEL_COOLDOWN = timedelta(seconds=60)


def display_labels(models: Iterable[CloudGatewayModel]) -> dict[str, str]:
    """模型的展示名。**同名时按创建顺序补 (1)/(2)**,不把内部 UUID 漏给界面。

    下拉框只能靠展示名选;两个都叫「DeepSeek V3」时总得有个区分。编号按
    `(created_at, id)` 排,新增同名模型只会往后追加,不会把已有编号打乱。
    """
    ordered = sorted(models, key=lambda one: (one.created_at, one.id))
    counts = Counter(one.label for one in ordered)
    seen: Counter[str] = Counter()
    labels: dict[str, str] = {}
    for model in ordered:
        if counts[model.label] > 1:
            seen[model.label] += 1
            labels[model.id] = f"{model.label} ({seen[model.label]})"
        else:
            labels[model.id] = model.label
    return labels


def upsert_model(
    db: Session,
    *,
    model_id: str,
    label: str,
    interaction: str,
    capability: dict[str, object],
    enabled: bool = True,
    sort_order: int = 0,
) -> CloudGatewayModel:
    model = db.get(CloudGatewayModel, model_id)
    if model is None:
        model = CloudGatewayModel(id=model_id)
        db.add(model)
    model.label = label
    model.interaction = interaction
    model.capability = capability
    #: contract 迁移前旧列仍是 NOT NULL;新代码不读它们。
    model.kind = "chat"
    model.max_output_tokens = int(capability.get("max_output_tokens") or 1)
    model.enabled = enabled
    model.sort_order = sort_order
    db.flush()
    return model


def max_output_tokens(model: CloudGatewayModel) -> int:
    return int(model.capability.get("max_output_tokens") or 1)


def set_price(
    db: Session, *, model_id: str, input_per_1k: int, output_per_1k: int, effective_from: datetime
) -> CloudModelPrice:
    price = CloudModelPrice(
        model_id=model_id, input_per_1k=input_per_1k, output_per_1k=output_per_1k, effective_from=effective_from
    )
    db.add(price)
    db.flush()
    db.add_all([
        CloudModelPriceComponent(price_id=price.id, unit="token_input", credits_per_unit=input_per_1k),
        CloudModelPriceComponent(price_id=price.id, unit="token_output", credits_per_unit=output_per_1k),
    ])
    db.flush()
    return price


def add_price_components(
    db: Session, *, model_id: str, components: dict[str, int], effective_from: datetime
) -> CloudModelPrice:
    if any(value < 0 for value in components.values()):
        raise ValueError("credits_per_unit must be non-negative")
    price = CloudModelPrice(
        model_id=model_id,
        input_per_1k=int(components.get("token_input", 0)),
        output_per_1k=int(components.get("token_output", 0)),
        effective_from=effective_from,
    )
    db.add(price)
    db.flush()
    db.add_all([
        CloudModelPriceComponent(price_id=price.id, unit=unit, credits_per_unit=value)
        for unit, value in components.items()
    ])
    db.flush()
    return price


def price_components(db: Session, price_id: str) -> dict[str, int]:
    rows = db.scalars(select(CloudModelPriceComponent).where(CloudModelPriceComponent.price_id == price_id)).all()
    return {row.unit: row.credits_per_unit for row in rows}


def current_price(db: Session, model_id: str, *, at: datetime) -> CloudModelPrice | None:
    return db.scalars(
        select(CloudModelPrice)
        .where(CloudModelPrice.model_id == model_id, CloudModelPrice.effective_from <= at)
        .order_by(CloudModelPrice.effective_from.desc())
    ).first()


def add_provider(
    db: Session,
    config: CloudConfig,
    *,
    name: str,
    base_url: str,
    api_key: str,
    note: str = "",
    adapter: str = "openai",
    adapter_config: dict[str, object] | None = None,
) -> CloudUpstreamProvider:
    provider = CloudUpstreamProvider(
        name=name,
        adapter=adapter,
        config=dict(adapter_config or {}),
        base_url=base_url.rstrip("/"),
        api_key_encrypted=seal(config, api_key) if api_key else "",
        note=note,
    )
    db.add(provider)
    db.flush()
    return provider


def replace_provider_key(db: Session, config: CloudConfig, provider: CloudUpstreamProvider, api_key: str) -> None:
    provider.api_key_encrypted = seal(config, api_key)
    db.flush()


def add_channel(
    db: Session,
    *,
    model_id: str,
    provider_id: str,
    upstream_model: str,
    priority: int = 0,
    note: str = "",
) -> CloudUpstreamChannel:
    channel = CloudUpstreamChannel(
        model_id=model_id,
        provider_id=provider_id,
        upstream_model=upstream_model,
        priority=priority,
        note=note,
    )
    db.add(channel)
    db.flush()
    return channel


@dataclass(frozen=True)
class RoutedChannel:
    channel: CloudUpstreamChannel
    provider: CloudUpstreamProvider


def channels_in_order(db: Session, model_id: str, *, at: datetime) -> list[RoutedChannel]:
    """这个模型可试的通道:没在冷却的按优先级在前,冷却中的按优先级排在后面。"""
    found = db.execute(
        select(CloudUpstreamChannel, CloudUpstreamProvider)
        .join(CloudUpstreamProvider, CloudUpstreamProvider.id == CloudUpstreamChannel.provider_id)
        .where(
            CloudUpstreamChannel.model_id == model_id,
            CloudUpstreamChannel.enabled.is_(True),
            CloudUpstreamProvider.enabled.is_(True),
        )
        .order_by(CloudUpstreamChannel.priority, CloudUpstreamChannel.created_at)
    ).all()
    routes = [RoutedChannel(channel=channel, provider=provider) for channel, provider in found]
    cooling = [one for one in routes if one.channel.cooldown_until is not None and one.channel.cooldown_until > at]
    return [one for one in routes if one not in cooling] + cooling


def cool_down(channel: CloudUpstreamChannel, *, at: datetime) -> None:
    channel.cooldown_until = at + CHANNEL_COOLDOWN


@dataclass(frozen=True)
class ListedModel:
    model: CloudGatewayModel
    price: CloudModelPrice
    #: 此刻可试的通道(和任务路由同一个顺序);参数面由它们背后的适配器说(ADR 0116)。
    routes: list[RoutedChannel]


def listed_models(db: Session, *, at: datetime) -> list[ListedModel]:
    """此刻能用的模型:启用、有生效单价、至少一条启用的通道。"""
    listed: list[ListedModel] = []
    models = db.scalars(
        select(CloudGatewayModel)
        .where(CloudGatewayModel.enabled.is_(True))
        .order_by(CloudGatewayModel.sort_order, CloudGatewayModel.id)
    ).all()
    for model in models:
        price = current_price(db, model.id, at=at)
        routes = channels_in_order(db, model.id, at=at) if price is not None else []
        if price is None or not routes:
            continue
        listed.append(ListedModel(model=model, price=price, routes=routes))
    return listed


def usable_model(db: Session, model_id: str, *, at: datetime) -> ListedModel | None:
    return next((one for one in listed_models(db, at=at) if one.model.id == model_id), None)
