"""管理台维护的多份腾讯云短信通知模板。

模板必须先在腾讯云控制台审核通过；这里只保存模板 id、运营名称和备注，不保存 Secret。
短信群发必须显式选择一份启用的模板；发送时把名称和腾讯模板 id 快照进广播记录。
"""

from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from cloud.config import CloudConfig
from cloud.errors import CloudError
from cloud.models import CloudSmsTemplate, now

NAME_MAX = 80
NOTE_MAX = 300
MAX_PARAMETERS = 10
_TEMPLATE = re.compile(r"^[0-9A-Za-z_-]{1,64}$")


def _template_id(value: str) -> str:
    value = value.strip()
    if not _TEMPLATE.match(value):
        raise CloudError(400, "sms_template_invalid")
    return value


def _parameter_count(value: int) -> int:
    count = int(value)
    if count < 0 or count > MAX_PARAMETERS:
        raise CloudError(400, "sms_template_parameter_count_invalid", max=MAX_PARAMETERS)
    return count


def _name(value: str) -> str:
    value = value.strip()
    if not value:
        raise CloudError(400, "sms_template_name_required")
    if len(value) > NAME_MAX:
        raise CloudError(400, "sms_template_name_too_long", max=NAME_MAX)
    return value


def _view(template: CloudSmsTemplate) -> dict[str, object]:
    return {
        "id": template.id,
        "name": template.name,
        "template_id": template.template_id,
        "note": template.note,
        "parameter_count": template.parameter_count,
        "enabled": template.enabled,
        "created_at": template.created_at.isoformat(),
        "updated_at": template.updated_at.isoformat(),
    }


def credentials_configured(config: CloudConfig) -> bool:
    return all(
        value.strip()
        for value in (
            config.tencent_sms_secret_id,
            config.tencent_sms_secret_key,
            config.tencent_sms_sdk_app_id,
            config.tencent_sms_sign_name,
        )
    )


def state(db: Session, config: CloudConfig) -> dict[str, object]:
    rows = db.scalars(select(CloudSmsTemplate).order_by(CloudSmsTemplate.created_at, CloudSmsTemplate.name)).all()
    return {
        "templates": [_view(row) for row in rows],
        "credentials_configured": credentials_configured(config),
        "delivery_callback_url": config.sms_delivery_callback_url,
    }


def get(db: Session, row_id: str) -> CloudSmsTemplate:
    row = db.get(CloudSmsTemplate, row_id)
    if row is None:
        raise CloudError(404, "sms_template_not_found")
    return row


def require_enabled(db: Session, row_id: str) -> CloudSmsTemplate:
    row = get(db, row_id)
    if not row.enabled:
        raise CloudError(400, "sms_template_disabled")
    return row


def _duplicate(db: Session, external_id: str, *, except_id: str | None = None) -> bool:
    query = select(CloudSmsTemplate.id).where(CloudSmsTemplate.template_id == external_id)
    if except_id is not None:
        query = query.where(CloudSmsTemplate.id != except_id)
    return db.scalar(query) is not None


def create(
    db: Session, *, name: str, external_id: str, note: str = "", enabled: bool = True,
    parameter_count: int = 0,
) -> CloudSmsTemplate:
    cleaned_template = _template_id(external_id)
    if _duplicate(db, cleaned_template):
        raise CloudError(409, "sms_template_duplicate")
    row = CloudSmsTemplate(
        name=_name(name),
        template_id=cleaned_template,
        note=note.strip()[:NOTE_MAX],
        parameter_count=_parameter_count(parameter_count),
        enabled=bool(enabled),
        created_at=now(),
        updated_at=now(),
    )
    db.add(row)
    db.flush()
    return row


def update(
    db: Session, row_id: str, *, name: str, external_id: str, note: str, enabled: bool,
    parameter_count: int = 0,
) -> CloudSmsTemplate:
    row = get(db, row_id)
    cleaned_template = _template_id(external_id)
    if _duplicate(db, cleaned_template, except_id=row.id):
        raise CloudError(409, "sms_template_duplicate")
    row.name = _name(name)
    row.template_id = cleaned_template
    row.note = note.strip()[:NOTE_MAX]
    row.parameter_count = _parameter_count(parameter_count)
    row.enabled = bool(enabled)
    row.updated_at = now()
    db.flush()
    return row


def delete(db: Session, row_id: str) -> None:
    row = get(db, row_id)
    db.delete(row)
    db.flush()
