"""个人配音连接与可用型号。设置、音色目录和合成共用相同的筛选规则。"""

from __future__ import annotations

from collections.abc import Iterator
from sqlalchemy.orm import Session

from app.ai.providers import connection_vendor_for_speech_engine
from app.domain.providers import credentials, models as provider_models, selection


def speech_connections(
    db: Session | None, user_id: str | None, vendors: set[str],
) -> Iterator[credentials.ResolvedConnection]:
    """不跨用户，跳过已禁用、删除或没有凭据的连接。"""
    if db is None or not user_id:
        return
    for profile in selection.list_enabled_connections(db, owner_user_id=user_id):
        if profile.vendor not in vendors:
            continue
        conn = credentials.resolve_connection(db, profile, user_id)
        if conn is not None and (conn.api_key or conn.extra):
            yield conn


def speech_models_for(db, profile, engine_cls) -> tuple[str, ...]:
    """同一连接上的可用型号。未配置该模型族时允许引擎默认值，明确停用时不能改用默认值。"""
    prefixes = getattr(engine_cls, "MODEL_PREFIXES", ())
    rows = [
        row for row in (provider_models.list_models(db, profile.id) if profile is not None else [])
        if (not prefixes or row.model_id.lower().startswith(prefixes))
        and "tts" in provider_models.effective_capabilities(row)
    ]
    if rows:
        return tuple(row.model_id for row in rows if row.enabled)
    # 有些协议由音色决定模型，此时空串也是合法的目标。
    return (getattr(engine_cls, "DEFAULT_MODEL", ""),)


def select_speech_connection(
    db: Session, user_id: str | None, engine_cls, connection_id: str = "",
) -> credentials.ResolvedConnection | None:
    """点名时严格按账号选择。没有点名时只考虑含启用型号的账号。"""
    vendor = connection_vendor_for_speech_engine(engine_cls.engine_id)
    if connection_id:
        return selection.resolve_connection(db, vendor, connection_id, user_id=user_id)
    for profile in speech_connections(db, user_id, {vendor}):
        if speech_models_for(db, profile, engine_cls):
            return profile
    return None
