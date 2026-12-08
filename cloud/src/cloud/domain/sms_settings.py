"""管理台可配置的短信通知设置。

腾讯云短信的通知模板必须先在控制台审核通过；这里只保存模板 id，不保存 Secret。没设过时回退到
`CLOUD_TENCENT_SMS_NOTICE_TEMPLATE_ID`，部署配置仍是兜底来源。
"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from cloud.config import CloudConfig
from cloud.errors import CloudError
from cloud.models import CloudSetting, now

KEY = "sms.notice_template_id"
_TEMPLATE = re.compile(r"^[0-9A-Za-z_-]{1,64}$")


def _configured_template(value: str) -> str:
    value = value.strip()
    if value and not _TEMPLATE.match(value):
        raise CloudError(400, "sms_template_invalid")
    return value


def effective_template(db: Session, config: CloudConfig) -> str:
    row = db.get(CloudSetting, KEY)
    return (row.value.strip() if row and row.value.strip() else config.tencent_sms_notice_template_id.strip())


def state(db: Session, config: CloudConfig) -> dict[str, object]:
    template = effective_template(db, config)
    return {
        "notice_template_id": template,
        "configured": bool(template),
        #: 只说明腾讯云基础凭据是否齐了，不返回 Secret / AppId / 签名。
        "credentials_configured": all(
            value.strip()
            for value in (
                config.tencent_sms_secret_id,
                config.tencent_sms_secret_key,
                config.tencent_sms_sdk_app_id,
                config.tencent_sms_sign_name,
            )
        ),
    }


def set_template(db: Session, value: str) -> str:
    cleaned = _configured_template(value)
    row = db.get(CloudSetting, KEY)
    if not cleaned:
        if row is not None:
            db.delete(row)
        db.flush()
        return ""
    if row is None:
        row = CloudSetting(key=KEY, value=cleaned, updated_at=now())
        db.add(row)
    else:
        row.value = cleaned
        row.updated_at = now()
    db.flush()
    return cleaned
