"""手机交给 Cloud 的 APNs 令牌(ADR 0115 §7):登记、找推给谁、推不到了就删。

Cloud 在推送里只做两件事:**收令牌**(这里)和**转发事件**(`cloud/remote/push.py`)。推送的文案是主机写好的
(它认得任务种类,两种语言各一份),Cloud 只按令牌登记的语言挑一份;明文只有任务种类和状态(ADR 0115 拍板 4)。
详情由主机按每台设备的公钥封好(ADR 0121),Cloud 按令牌登记的 `seal_key` 挑出那一份原样转发。
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from cloud.errors import CloudError
from cloud.models import CloudDeviceToken, CloudPushToken, now

ALERT = "alert"
ACTIVITY = "activity"
ENVIRONMENTS = frozenset({"sandbox", "production"})
LOCALES = ("zh", "en")
_TOKEN = re.compile(r"^[0-9a-fA-F]{32,200}$")
#: X25519 公钥:32 字节的 base64url 无填充 = 43 个字符。
_SEAL_KEY = re.compile(r"^[A-Za-z0-9_-]{43}$")
TITLE_MAX = 120
SYMBOL_MAX = 80
JOB_ID_MAX = 64


def normalize_locale(value: str) -> str:
    """`zh-Hans`、`zh-CN` → `zh`;别的语言一律 `en`(主机只写这两种)。"""
    return "zh" if value.strip().lower().startswith("zh") else "en"


def _checked(apns_token: str, environment: str) -> str:
    if not _TOKEN.match(apns_token.strip()):
        raise CloudError(400, "push_token_invalid")
    if environment not in ENVIRONMENTS:
        raise CloudError(400, "push_environment_invalid")
    return apns_token.strip().lower()


def _row(db: Session, token: CloudDeviceToken, purpose: str, job_id: str) -> CloudPushToken:
    row = db.scalar(select(CloudPushToken).where(
        CloudPushToken.device_token_id == token.id, CloudPushToken.purpose == purpose, CloudPushToken.job_id == job_id,
    ))
    if row is None:
        row = CloudPushToken(user_id=token.user_id, device_token_id=token.id, purpose=purpose, job_id=job_id)
        db.add(row)
    return row


def register_alert(db: Session, token: CloudDeviceToken, *, apns_token: str, environment: str, locale: str,
                   seal_key: str) -> None:
    """这台设备收通知的令牌;再登记一次就是更新(令牌会变、语言会改、连了另一台电脑就换了设备公钥)。"""
    if not _SEAL_KEY.match(seal_key):
        raise CloudError(400, "push_seal_key_invalid")
    row = _row(db, token, ALERT, "")
    row.apns_token = _checked(apns_token, environment)
    row.environment = environment
    row.locale = normalize_locale(locale)
    row.seal_key = seal_key
    row.updated_at = now()
    db.commit()


def unregister_alert(db: Session, token: CloudDeviceToken) -> None:
    db.execute(delete(CloudPushToken).where(
        CloudPushToken.device_token_id == token.id, CloudPushToken.purpose == ALERT,
    ))
    db.commit()


def register_activity(db: Session, token: CloudDeviceToken, *, job_id: str, apns_token: str, environment: str,
                      title: str, symbol: str) -> None:
    """一件实时活动的更新令牌:手机开活动时登记,任务结束推完 end 就删。"""
    if not job_id.strip() or len(job_id) > JOB_ID_MAX:
        raise CloudError(400, "push_job_invalid")
    row = _row(db, token, ACTIVITY, job_id.strip())
    row.apns_token = _checked(apns_token, environment)
    row.environment = environment
    row.activity_title = title.strip()[:TITLE_MAX]
    row.activity_symbol = symbol.strip()[:SYMBOL_MAX]
    row.updated_at = now()
    db.commit()


def alert_targets(db: Session, user_id: str, *, except_device: str) -> list[CloudPushToken]:
    """这个账号下要收通知的设备,不含报事件的主机自己。"""
    return list(db.scalars(select(CloudPushToken).where(
        CloudPushToken.user_id == user_id, CloudPushToken.purpose == ALERT,
        CloudPushToken.device_token_id != except_device,
    )))


def activity_targets(db: Session, user_id: str, job_id: str) -> list[CloudPushToken]:
    return list(db.scalars(select(CloudPushToken).where(
        CloudPushToken.user_id == user_id, CloudPushToken.purpose == ACTIVITY, CloudPushToken.job_id == job_id,
    )))


def forget(db: Session, ids: Iterable[str]) -> None:
    """APNs 说令牌失效了(卸载、关了通知、活动已经结束),或这件活动推完了 end。"""
    ids = list(ids)
    if ids:
        db.execute(delete(CloudPushToken).where(CloudPushToken.id.in_(ids)))
        db.commit()
