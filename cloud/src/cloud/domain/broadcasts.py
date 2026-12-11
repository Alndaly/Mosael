"""运营用户组与邮件 / 短信群发。

用户组只影响运营受众；群发把每个真实用户落成一条收件人明细，后台逐条发送。真实邮箱 / 手机号不从
明细回传，也不写进日志；发送时从用户行临时读取。
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from cloud.errors import CloudError
from cloud.mailer import mask_email
from cloud.models import (
    CloudBroadcast,
    CloudBroadcastRecipient,
    CloudUser,
    CloudUserGroup,
    CloudUserGroupMember,
    new_id,
    now,
)
from cloud.phone import mask_phone

logger = logging.getLogger(__name__)

MAX_GROUP_MEMBERS = 5000
MAX_GROUPS_PER_USER = 200
MAX_BROADCAST_TARGETS = 20000
MAX_BODY = 4000
MAX_SMS_PARAMETER_LENGTH = 200


def _group_view(db: Session, group: CloudUserGroup) -> dict[str, object]:
    count = int(
        db.scalar(
            select(func.count())
            .select_from(CloudUserGroupMember)
            .where(CloudUserGroupMember.group_id == group.id)
        )
        or 0
    )
    return {
        "id": group.id,
        "name": group.name,
        "description": group.description,
        "member_count": count,
        "created_at": group.created_at.isoformat(),
        "updated_at": group.updated_at.isoformat(),
    }


def list_groups(db: Session) -> list[dict[str, object]]:
    return [_group_view(db, group) for group in db.scalars(select(CloudUserGroup).order_by(CloudUserGroup.name)).all()]


def create_group(db: Session, *, name: str, description: str) -> CloudUserGroup:
    name = name.strip()
    if not name:
        raise CloudError(400, "group_name_required")
    if db.scalar(select(CloudUserGroup.id).where(CloudUserGroup.name == name)) is not None:
        raise CloudError(409, "group_name_taken")
    group = CloudUserGroup(name=name, description=description.strip()[:300], created_at=now(), updated_at=now())
    db.add(group)
    db.flush()
    return group


def update_group(db: Session, group_id: str, *, name: str, description: str) -> CloudUserGroup:
    group = db.get(CloudUserGroup, group_id)
    if group is None:
        raise CloudError(404, "group_not_found")
    name = name.strip()
    if not name:
        raise CloudError(400, "group_name_required")
    duplicate = db.scalar(select(CloudUserGroup.id).where(CloudUserGroup.name == name, CloudUserGroup.id != group.id))
    if duplicate is not None:
        raise CloudError(409, "group_name_taken")
    group.name = name
    group.description = description.strip()[:300]
    group.updated_at = now()
    db.flush()
    return group


def delete_group(db: Session, group_id: str) -> None:
    group = db.get(CloudUserGroup, group_id)
    if group is None:
        raise CloudError(404, "group_not_found")
    db.delete(group)
    db.flush()


def group_members(db: Session, group_id: str) -> dict[str, object]:
    group = db.get(CloudUserGroup, group_id)
    if group is None:
        raise CloudError(404, "group_not_found")
    users = db.scalars(
        select(CloudUser)
        .join(CloudUserGroupMember, CloudUserGroupMember.user_id == CloudUser.id)
        .where(CloudUserGroupMember.group_id == group_id)
        .order_by(CloudUser.created_at)
    ).all()
    return {
        "group": _group_view(db, group),
        "users": [
            {
                "id": user.id,
                "email": user.email,
                "phone": user.phone,
                "display_name": user.display_name,
                "handle": user.handle,
            }
            for user in users
        ],
    }


def set_group_members(db: Session, group_id: str, user_ids: list[str]) -> CloudUserGroup:
    group = db.get(CloudUserGroup, group_id)
    if group is None:
        raise CloudError(404, "group_not_found")
    wanted = list(dict.fromkeys(str(one) for one in user_ids if str(one).strip()))
    if len(wanted) > MAX_GROUP_MEMBERS:
        raise CloudError(400, "group_too_large")
    existing = set(db.scalars(select(CloudUser.id).where(CloudUser.id.in_(wanted))).all()) if wanted else set()
    db.execute(delete(CloudUserGroupMember).where(CloudUserGroupMember.group_id == group_id))
    for user_id in wanted:
        if user_id in existing:
            db.add(CloudUserGroupMember(group_id=group_id, user_id=user_id, created_at=now()))
    group.updated_at = now()
    db.flush()
    return group




def groups_for_user(db: Session, user_id: str) -> list[dict[str, object]]:
    """账号详情里的「所属用户组」，按名称稳定返回。"""
    rows = db.scalars(
        select(CloudUserGroup)
        .join(CloudUserGroupMember, CloudUserGroupMember.group_id == CloudUserGroup.id)
        .where(CloudUserGroupMember.user_id == user_id)
        .order_by(CloudUserGroup.name)
    ).all()
    return [{"id": group.id, "name": group.name, "description": group.description} for group in rows]


def set_user_groups(db: Session, user_id: str, group_ids: list[str]) -> None:
    """从账号侧替换所属用户组；和组侧成员编辑写同一张关系表。"""
    if db.get(CloudUser, user_id) is None:
        raise CloudError(404, "user_not_found")
    wanted = list(dict.fromkeys(str(one) for one in group_ids if str(one).strip()))
    if len(wanted) > MAX_GROUPS_PER_USER:
        raise CloudError(400, "too_many_groups")
    existing = set(db.scalars(select(CloudUserGroup.id).where(CloudUserGroup.id.in_(wanted))).all()) if wanted else set()
    if len(existing) != len(wanted):
        raise CloudError(400, "group_not_found")
    previous = set(
        db.scalars(select(CloudUserGroupMember.group_id).where(CloudUserGroupMember.user_id == user_id)).all()
    )
    db.execute(delete(CloudUserGroupMember).where(CloudUserGroupMember.user_id == user_id))
    for group_id in wanted:
        db.add(CloudUserGroupMember(group_id=group_id, user_id=user_id, created_at=now()))
    touched = previous | set(wanted)
    if touched:
        for group in db.scalars(select(CloudUserGroup).where(CloudUserGroup.id.in_(touched))).all():
            group.updated_at = now()
    db.flush()


def _mask_target(channel: str, user: CloudUser) -> str:
    if channel == "email":
        return mask_email(user.email or "")
    return mask_phone(user.phone or "")


def _broadcast_view(db: Session, item: CloudBroadcast, *, recipients: bool = False) -> dict[str, object]:
    view: dict[str, object] = {
        "id": item.id,
        "channel": item.channel,
        "subject": item.subject,
        "body": item.body,
        "sms_template_id": item.sms_template_id,
        "sms_template_name": item.sms_template_name,
        "sms_template_external_id": item.sms_template_external_id,
        "sms_template_parameter_count": item.sms_template_parameter_count,
        "sms_parameters": item.sms_parameters,
        "status": item.status,
        "audience": item.audience,
        "total": item.total,
        "sent": item.sent,
        "delivered": item.delivered,
        "delivery_failed": item.delivery_failed,
        "failed": item.failed,
        "skipped": item.skipped,
        "note": item.note,
        "created_at": item.created_at.isoformat(),
        "started_at": item.started_at.isoformat() if item.started_at else None,
        "finished_at": item.finished_at.isoformat() if item.finished_at else None,
    }
    if recipients:
        view["recipients"] = [
            {
                "id": row.id,
                "user_id": row.user_id,
                "target": row.target,
                "status": row.status,
                "error": row.error,
                "sent_at": row.sent_at.isoformat() if row.sent_at else None,
                "provider_message_id": row.provider_message_id,
                "delivery_status": row.delivery_status,
                "delivery_error": row.delivery_error,
                "delivered_at": row.delivered_at.isoformat() if row.delivered_at else None,
            }
            for row in db.scalars(
                select(CloudBroadcastRecipient)
                .where(CloudBroadcastRecipient.broadcast_id == item.id)
                .order_by(CloudBroadcastRecipient.id)
                .limit(200)
            ).all()
        ]
    return view


def create_broadcast(
    db: Session,
    *,
    actor_id: str | None,
    channel: str,
    subject: str,
    body: str,
    user_ids: list[str],
    group_ids: list[str],
    sms_template_id: str | None = None,
    sms_template_name: str = "",
    sms_template_external_id: str = "",
    sms_template_parameter_count: int = 0,
    sms_parameters: list[str] | None = None,
) -> CloudBroadcast:
    if channel not in {"email", "sms"}:
        raise CloudError(400, "broadcast_channel_invalid")
    body = body.strip()
    parameters = [str(one).strip() for one in (sms_parameters or [])]
    if channel == "email":
        if not body:
            raise CloudError(400, "broadcast_body_required")
        if len(body) > MAX_BODY:
            raise CloudError(400, "broadcast_body_too_long")
        parameters = []
    else:
        if len(parameters) != sms_template_parameter_count:
            raise CloudError(400, "broadcast_sms_parameter_count", count=sms_template_parameter_count)
        if any(not one for one in parameters):
            raise CloudError(400, "broadcast_sms_parameter_required")
        if any(len(one) > MAX_SMS_PARAMETER_LENGTH for one in parameters):
            raise CloudError(400, "broadcast_sms_parameter_too_long", max=MAX_SMS_PARAMETER_LENGTH)
        body = ""
    subject = subject.strip()[:200]
    if channel == "email" and not subject:
        raise CloudError(400, "broadcast_subject_required")
    if channel == "sms" and not sms_template_external_id.strip():
        raise CloudError(400, "sms_template_required")

    explicit = [str(one) for one in user_ids if str(one).strip()]
    from_groups = list(
        db.scalars(
            select(CloudUserGroupMember.user_id)
            .where(CloudUserGroupMember.group_id.in_([str(one) for one in group_ids]))
        ).all()
    ) if group_ids else []
    target_ids = list(dict.fromkeys([*explicit, *from_groups]))
    if not target_ids:
        raise CloudError(400, "broadcast_targets_required")
    if len(target_ids) > MAX_BROADCAST_TARGETS:
        raise CloudError(400, "broadcast_too_large")
    users = {user.id: user for user in db.scalars(select(CloudUser).where(CloudUser.id.in_(target_ids))).all()}
    recipients: list[CloudBroadcastRecipient] = []
    skipped = 0
    for user_id in target_ids:
        user = users.get(user_id)
        if user is None:
            continue
        present = bool(user.email) if channel == "email" else bool(user.phone)
        recipients.append(
            CloudBroadcastRecipient(
                broadcast_id="",
                user_id=user.id,
                target=_mask_target(channel, user),
                status="pending" if present else "skipped",
                error="" if present else ("no_email" if channel == "email" else "no_phone"),
                sent_at=None,
            )
        )
        if not present:
            skipped += 1
    if not recipients:
        raise CloudError(400, "broadcast_targets_required")
    item = CloudBroadcast(
        actor_user_id=actor_id,
        channel=channel,
        subject=subject,
        body=body,
        sms_template_id=sms_template_id,
        sms_template_name=sms_template_name.strip()[:160],
        sms_template_external_id=sms_template_external_id.strip(),
        sms_template_parameter_count=int(sms_template_parameter_count),
        sms_parameters=parameters,
        status="queued" if len(recipients) > skipped else "failed",
        audience={"user_ids": explicit, "group_ids": [str(one) for one in group_ids]},
        total=len(recipients),
        sent=0,
        delivered=0,
        delivery_failed=0,
        failed=0,
        skipped=skipped,
        note="",
        created_at=now(),
        started_at=None,
        finished_at=now() if len(recipients) == skipped else None,
    )
    db.add(item)
    db.flush()
    for row in recipients:
        row.id = row.id or new_id()
        row.broadcast_id = item.id
        db.add(row)
    db.flush()
    return item

def list_broadcasts(db: Session, *, limit: int = 50) -> list[dict[str, object]]:
    return [
        _broadcast_view(db, item)
        for item in db.scalars(
            select(CloudBroadcast).order_by(CloudBroadcast.created_at.desc()).limit(max(1, min(limit, 100)))
        ).all()
    ]


def broadcast_detail(db: Session, broadcast_id: str) -> dict[str, object]:
    item = db.get(CloudBroadcast, broadcast_id)
    if item is None:
        raise CloudError(404, "broadcast_not_found")
    return _broadcast_view(db, item, recipients=True)


def _finish(db: Session, item: CloudBroadcast, *, failed: bool = False, note: str = "") -> None:
    item.finished_at = now()
    if failed:
        item.status = "failed" if item.sent == 0 else "partial"
    else:
        item.status = "completed" if item.failed == 0 and item.skipped == 0 else "partial"
    if note:
        item.note = note[:300]
    db.flush()


def run_broadcast(
    database: Any,
    broadcast_id: str,
    *,
    email_sender: Any,
    sms_sender: Any,
) -> None:
    """后台逐条发送。每封邮件 / 每条短信独立提交，进程中途死掉不会把已完成计数回滚。"""
    with database.session() as db:
        item = db.get(CloudBroadcast, broadcast_id)
        if item is None or item.status != "queued":
            return
        item.status = "running"
        item.started_at = now()
        db.commit()
    while True:
        with database.session() as db:
            item = db.get(CloudBroadcast, broadcast_id)
            if item is None:
                return
            row = db.scalars(
                select(CloudBroadcastRecipient)
                .where(
                    CloudBroadcastRecipient.broadcast_id == broadcast_id,
                    CloudBroadcastRecipient.status == "pending",
                )
                .order_by(CloudBroadcastRecipient.id)
                .limit(1)
            ).first()
            if row is None:
                _finish(db, item)
                db.commit()
                return
            user = db.get(CloudUser, row.user_id) if row.user_id else None
            try:
                if user is None:
                    raise CloudError(404, "user_not_found")
                if item.channel == "email":
                    email_sender.ensure_ready()
                    if not user.email:
                        raise CloudError(400, "no_email")
                    email_sender.send_notice(email=user.email, subject=item.subject, body=item.body)
                else:
                    template_id = item.sms_template_external_id.strip()
                    if not template_id:
                        raise CloudError(400, "sms_template_required")
                    sms_sender.ensure_notice_ready(template_id)
                    if not user.phone:
                        raise CloudError(400, "no_phone")
                    serial = sms_sender.send_notice(
                        phone=user.phone, parameters=list(item.sms_parameters), template_id=template_id,
                    )
                row.status = "sent"
                row.sent_at = now()
                if item.channel == "sms":
                    row.provider_message_id = serial
                    #: 腾讯云受理成功只到「待回执」；送达结果由回调更新。
                    row.delivery_status = "pending" if serial else "unknown"
                item.sent += 1
            except Exception as exc:  # noqa: BLE001 —— 单个收件人的失败不能中断整批
                row.status = "failed"
                row.error = str(exc)[:300]
                item.failed += 1
                logger.info("broadcast %s recipient %s failed: %s", broadcast_id, row.id, type(exc).__name__)
            db.commit()
    # unreachable


def _recount_delivery(db: Session, item: CloudBroadcast) -> None:
    """按收件人明细重算送达统计。回执可能重复或晚到，计数不能靠 += 累加。"""
    rows = db.scalars(
        select(CloudBroadcastRecipient).where(CloudBroadcastRecipient.broadcast_id == item.id)
    ).all()
    item.delivered = sum(1 for row in rows if row.delivery_status == "delivered")
    item.delivery_failed = sum(1 for row in rows if row.delivery_status == "failed")
    if item.status in ("queued", "running"):
        return
    if item.delivered + item.delivery_failed == 0:
        return
    if item.delivery_failed:
        item.status = "partial" if item.sent else "failed"
    elif item.failed == 0 and item.skipped == 0:
        item.status = "completed"


def apply_sms_statuses(db: Session, statuses: list[dict[str, str]]) -> int:
    """处理腾讯云短信回执；按 SerialNo 找到发送明细，返回实际更新的行数。

    腾讯云可能把同一条状态重复推送，也可能一次推多条；这里全部按最终状态覆盖，并在
    每个受影响的广播上重新统计，避免重复回调把数字加两次。
    """
    touched: dict[str, CloudBroadcast] = {}
    updated = 0
    for status in statuses:
        serial = str(status.get("sid") or "").strip()
        if not serial:
            continue
        rows = db.scalars(
            select(CloudBroadcastRecipient).where(CloudBroadcastRecipient.provider_message_id == serial)
        ).all()
        report = str(status.get("report_status") or "").upper()
        if report not in {"SUCCESS", "FAIL"}:
            continue
        error = str(status.get("description") or status.get("errmsg") or "").strip()[:300]
        received = str(status.get("user_receive_time") or "").strip()
        delivered_at = now()
        if received:
            from datetime import datetime

            try:
                delivered_at = datetime.fromisoformat(received.replace("Z", "+00:00"))
            except ValueError:
                pass
        for row in rows:
            row.delivery_status = "delivered" if report == "SUCCESS" else "failed"
            row.delivery_error = "" if report == "SUCCESS" else error
            row.delivered_at = delivered_at if report == "SUCCESS" else None
            item = db.get(CloudBroadcast, row.broadcast_id)
            if item is not None:
                touched[item.id] = item
            updated += 1
    for item in touched.values():
        _recount_delivery(db, item)
    db.flush()
    return updated


def interrupt_running(db: Session) -> int:
    """进程重启后把未完成的群发标成失败：收件人明细保留，运营可重新发一批。

    **不自动续发**：重启时不知道上一批已经发到哪一条，自动续发会重复打扰用户；标失败比重复扣量安全。
    """
    items = list(db.scalars(select(CloudBroadcast).where(CloudBroadcast.status.in_(("queued", "running")))).all())
    for item in items:
        item.status = "failed"
        item.note = "interrupted by a Cloud restart; create a new broadcast to retry"
        item.finished_at = now()
    if items:
        db.flush()
    return len(items)
