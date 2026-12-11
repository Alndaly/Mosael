"""管理台用户组与群发:分组、受众去重、后台逐条投递、缺联系方式跳过。"""

from __future__ import annotations

import time

from sqlalchemy import select

from cloud.domain import roles as role_admin
from cloud.models import CloudUser
from conftest import PASSWORD, api, login, signup


def make_admin(client, email: str = "admin@example.com") -> str:
    signup(client, email=email, password=PASSWORD)
    with client.app.state.db.session() as db:
        user = db.scalar(select(CloudUser).where(CloudUser.email == email))
        role_admin.grant(db, user)
        db.commit()
        return user.id


def member_id(client, email: str) -> str:
    with client.app.state.db.session() as db:
        return db.scalar(select(CloudUser.id).where(CloudUser.email == email))


def wait_done(client, broadcast_id: str) -> dict:
    deadline = time.time() + 5
    while time.time() < deadline:
        response = client.get(api(f"/admin/broadcasts/{broadcast_id}"))
        assert response.status_code == 200, response.text
        body = response.json()["broadcast"]
        if body["status"] in ("completed", "partial", "failed"):
            return body
        time.sleep(0.02)
    raise AssertionError("broadcast did not finish")


def test_group_members_and_email_broadcast_dedupe_targets(client):
    make_admin(client)
    signup(client, email="one@example.com", password=PASSWORD)
    signup(client, email="two@example.com", password=PASSWORD)
    login(client, email="admin@example.com", password=PASSWORD)
    one, two = member_id(client, "one@example.com"), member_id(client, "two@example.com")

    created = client.post(api("/admin/groups"), json={"name": "内测", "description": "早期用户"})
    assert created.status_code == 201, created.text
    group_id = created.json()["group"]["id"]
    members = client.put(api(f"/admin/groups/{group_id}/members"), json={"user_ids": [one, two]})
    assert members.status_code == 200, members.text
    assert len(members.json()["users"]) == 2
    groups = client.get(api("/admin/groups")).json()["groups"]
    assert groups[0]["member_count"] == 2

    sent = client.post(api("/admin/broadcasts"), json={
        "channel": "email",
        "subject": "Mosael 2.16",
        "body": "新版本已经发布。",
        "user_ids": [one],
        "group_ids": [group_id],
    })
    assert sent.status_code == 201, sent.text
    item = wait_done(client, sent.json()["broadcast"]["id"])
    assert item["total"] == 2 and item["sent"] == 2 and item["failed"] == 0 and item["skipped"] == 0
    assert len([one for one in client.app.state.code_sender.sent if one["purpose"] == "notice"]) == 2

    detail = client.get(api(f"/admin/broadcasts/{item['id']}")).json()["broadcast"]
    assert len(detail["recipients"]) == 2
    assert all(one["status"] == "sent" for one in detail["recipients"])


def test_sms_broadcast_skips_users_without_a_phone(client):
    make_admin(client)
    signup(client, email="phone@example.com", password=PASSWORD)
    signup(client, email="no-phone@example.com", password=PASSWORD)
    login(client, email="admin@example.com", password=PASSWORD)
    phone = member_id(client, "phone@example.com")
    no_phone = member_id(client, "no-phone@example.com")
    with client.app.state.db.session() as db:
        db.get(CloudUser, phone).phone = "+8613800138000"
        db.get(CloudUser, phone).phone_verified_at = db.get(CloudUser, phone).created_at
        db.commit()

    created = client.post(api("/admin/sms-templates"), json={
        "name": "版本通知", "template_id": "1234567", "note": "", "enabled": True,
        "parameter_count": 1,
    })
    assert created.status_code == 201, created.text
    template_id = created.json()["templates"][0]["id"]
    sent = client.post(api("/admin/broadcasts"), json={
        "channel": "sms", "subject": "", "body": "", "sms_parameters": ["版本通知"],
        "user_ids": [phone, no_phone], "group_ids": [], "sms_template_id": template_id,
    })
    assert sent.status_code == 201, sent.text
    item = wait_done(client, sent.json()["broadcast"]["id"])
    assert item["total"] == 2 and item["sent"] == 1 and item["skipped"] == 1
    assert item["status"] == "partial"
    assert item["sms_template_id"] == template_id
    assert item["sms_template_name"] == "版本通知"
    assert item["sms_template_external_id"] == "1234567"
    notices = [one for one in client.app.state.sms_sender.sent if one["purpose"] == "notice"]
    assert item["sms_template_parameter_count"] == 1 and item["sms_parameters"] == ["版本通知"]
    assert notices == [{
        "phone": "+8613800138000", "purpose": "notice", "parameters": ["版本通知"],
        "template_id": "1234567", "serial": "test-serial-1",
    }]


def test_broadcast_requires_a_channel_and_targets(client):
    make_admin(client)
    login(client, email="admin@example.com", password=PASSWORD)
    missing = client.post(api("/admin/broadcasts"), json={
        "channel": "email", "subject": "x", "body": "y", "user_ids": [], "group_ids": [],
    })
    assert missing.status_code == 400 and missing.json()["error"] == "broadcast_targets_required"
    bad = client.post(api("/admin/broadcasts"), json={
        "channel": "sms", "subject": "x", "body": "y", "user_ids": ["nope"], "group_ids": [],
    })
    assert bad.status_code == 400 and bad.json()["error"] == "sms_template_required"


def test_sms_templates_are_managed_as_a_list(client):
    make_admin(client)
    listed = client.get(api("/admin/sms-templates"))
    assert listed.status_code == 200
    assert listed.json()["templates"] == []
    assert listed.json()["delivery_callback_url"] == "https://mosael.test/api/cloud/v1/sms/status?token=test-callback-token"

    invalid = client.post(api("/admin/sms-templates"), json={
        "name": "坏模板", "template_id": "bad template!", "note": "", "enabled": True,
    })
    assert invalid.status_code == 400 and invalid.json()["error"] == "sms_template_invalid"

    first = client.post(api("/admin/sms-templates"), json={
        "name": "版本通知", "template_id": "1234567", "note": "发版", "enabled": True,
    })
    assert first.status_code == 201, first.text
    second = client.post(api("/admin/sms-templates"), json={
        "name": "活动通知", "template_id": "7654321", "note": "", "enabled": True,
    })
    assert second.status_code == 201, second.text
    templates = second.json()["templates"]
    assert [(one["name"], one["template_id"]) for one in templates] == [("版本通知", "1234567"), ("活动通知", "7654321")]

    duplicate = client.post(api("/admin/sms-templates"), json={
        "name": "重复", "template_id": "1234567", "note": "", "enabled": True,
    })
    assert duplicate.status_code == 409 and duplicate.json()["error"] == "sms_template_duplicate"

    target = templates[0]
    disabled = client.patch(api(f"/admin/sms-templates/{target['id']}"), json={
        "name": "版本通知", "template_id": "1234567", "note": "停用", "enabled": False,
    })
    assert disabled.status_code == 200 and disabled.json()["templates"][0]["enabled"] is False

    assert client.delete(api(f"/admin/sms-templates/{target['id']}")).status_code == 204
    remaining = client.get(api("/admin/sms-templates")).json()["templates"]
    assert [one["template_id"] for one in remaining] == ["7654321"]
def test_user_groups_can_be_assigned_from_the_account_side(client):
    make_admin(client)
    signup(client, email="grouped@example.com", password=PASSWORD)
    login(client, email="admin@example.com", password=PASSWORD)
    user = member_id(client, "grouped@example.com")
    one = client.post(api("/admin/groups"), json={"name": "一组", "description": ""}).json()["group"]["id"]
    two = client.post(api("/admin/groups"), json={"name": "二组", "description": ""}).json()["group"]["id"]

    assigned = client.put(api(f"/admin/users/{user}/groups"), json={"group_ids": [one, two, one]})
    assert assigned.status_code == 200, assigned.text
    assert {group["id"] for group in assigned.json()["user"]["groups"]} == {one, two}

    replaced = client.put(api(f"/admin/users/{user}/groups"), json={"group_ids": [two]})
    assert replaced.status_code == 200, replaced.text
    assert [group["id"] for group in replaced.json()["user"]["groups"]] == [two]

    missing = client.put(api(f"/admin/users/{user}/groups"), json={"group_ids": ["missing"]})
    assert missing.status_code == 400 and missing.json()["error"] == "group_not_found"


def test_sms_broadcast_with_no_deliverable_contact_is_not_reported_completed(client):
    make_admin(client)
    signup(client, email="email-only@example.com", password=PASSWORD)
    login(client, email="admin@example.com", password=PASSWORD)
    user = member_id(client, "email-only@example.com")
    created = client.post(api("/admin/sms-templates"), json={
        "name": "固定文案", "template_id": "7654323", "note": "", "enabled": True,
        "parameter_count": 0,
    })
    template_id = created.json()["templates"][0]["id"]
    sent = client.post(api("/admin/broadcasts"), json={
        "channel": "sms", "subject": "", "body": "", "sms_parameters": [],
        "user_ids": [user], "group_ids": [], "sms_template_id": template_id,
    })
    assert sent.status_code == 201, sent.text
    item = sent.json()["broadcast"]
    assert item["status"] == "failed"
    assert item["total"] == 1 and item["sent"] == 0 and item["failed"] == 0 and item["skipped"] == 1


def test_sms_broadcast_sends_multiple_template_parameters(client):
    make_admin(client)
    signup(client, email="multi@example.com", password=PASSWORD)
    login(client, email="admin@example.com", password=PASSWORD)
    user = member_id(client, "multi@example.com")
    with client.app.state.db.session() as db:
        db.get(CloudUser, user).phone = "+8613800138002"
        db.get(CloudUser, user).phone_verified_at = db.get(CloudUser, user).created_at
        db.commit()

    created = client.post(api("/admin/sms-templates"), json={
        "name": "双参数通知", "template_id": "7654322", "note": "", "enabled": True,
        "parameter_count": 2,
    })
    assert created.status_code == 201, created.text
    template_id = created.json()["templates"][0]["id"]
    sent = client.post(api("/admin/broadcasts"), json={
        "channel": "sms", "subject": "", "body": "", "sms_parameters": ["Kinda", "2.17.2"],
        "user_ids": [user], "group_ids": [], "sms_template_id": template_id,
    })
    assert sent.status_code == 201, sent.text
    item = wait_done(client, sent.json()["broadcast"]["id"])
    assert item["sms_template_parameter_count"] == 2
    assert item["sms_parameters"] == ["Kinda", "2.17.2"]
    notice = next(one for one in client.app.state.sms_sender.sent if one["purpose"] == "notice")
    assert notice["parameters"] == ["Kinda", "2.17.2"]


def test_sms_template_without_a_parameter_sends_no_template_params(client):
    make_admin(client)
    signup(client, email="plain@example.com", password=PASSWORD)
    login(client, email="admin@example.com", password=PASSWORD)
    user = member_id(client, "plain@example.com")
    with client.app.state.db.session() as db:
        db.get(CloudUser, user).phone = "+8613800138001"
        db.get(CloudUser, user).phone_verified_at = db.get(CloudUser, user).created_at
        db.commit()

    created = client.post(api("/admin/sms-templates"), json={
        "name": "无参数通知", "template_id": "7654321", "note": "", "enabled": True,
        "parameter_count": 0,
    })
    assert created.status_code == 201, created.text
    template_id = created.json()["templates"][0]["id"]
    sent = client.post(api("/admin/broadcasts"), json={
        "channel": "sms", "subject": "", "body": "", "sms_parameters": [],
        "user_ids": [user], "group_ids": [], "sms_template_id": template_id,
    })
    assert sent.status_code == 201, sent.text
    item = wait_done(client, sent.json()["broadcast"]["id"])
    assert item["sent"] == 1 and item["failed"] == 0
    assert item["sms_template_parameter_count"] == 0 and item["sms_parameters"] == []
    notice = next(one for one in client.app.state.sms_sender.sent if one["purpose"] == "notice")
    assert notice["parameters"] == []

    bad = client.post(api("/admin/broadcasts"), json={
        "channel": "sms", "subject": "", "body": "", "sms_parameters": ["不该发送"],
        "user_ids": [user], "group_ids": [], "sms_template_id": template_id,
    })
    assert bad.status_code == 400 and bad.json()["error"] == "broadcast_sms_parameter_count"


def _sms_broadcast_with_one_recipient(client):
    make_admin(client)
    signup(client, email="receipt@example.com", password=PASSWORD)
    login(client, email="admin@example.com", password=PASSWORD)
    user = member_id(client, "receipt@example.com")
    with client.app.state.db.session() as db:
        db.get(CloudUser, user).phone = "+8613800138010"
        db.get(CloudUser, user).phone_verified_at = db.get(CloudUser, user).created_at
        db.commit()
    created = client.post(api("/admin/sms-templates"), json={
        "name": "回执模板", "template_id": "7654330", "note": "", "enabled": True,
        "parameter_count": 0,
    })
    template_id = created.json()["templates"][0]["id"]
    sent = client.post(api("/admin/broadcasts"), json={
        "channel": "sms", "subject": "", "body": "", "sms_parameters": [],
        "user_ids": [user], "group_ids": [], "sms_template_id": template_id,
    })
    assert sent.status_code == 201, sent.text
    item = wait_done(client, sent.json()["broadcast"]["id"])
    detail = client.get(api(f"/admin/broadcasts/{item['id']}")).json()["broadcast"]
    return item["id"], detail["recipients"][0]["provider_message_id"]


def test_sms_delivery_failure_receipt_is_not_reported_as_sent(client):
    broadcast_id, serial = _sms_broadcast_with_one_recipient(client)
    response = client.post(api("/sms/status?token=test-callback-token"), json=[{
        "user_receive_time": "2026-12-11 20:39:08",
        "nationcode": "86", "mobile": "13800138010",
        "report_status": "FAIL", "errmsg": "MK:0005", "description": "运营商频率限制",
        "sid": serial,
    }])
    assert response.status_code == 200, response.text
    assert response.json()["updated"] == 1

    detail = client.get(api(f"/admin/broadcasts/{broadcast_id}")).json()["broadcast"]
    assert detail["sent"] == 1
    assert detail["delivered"] == 0
    assert detail["delivery_failed"] == 1
    assert detail["status"] == "partial"
    assert detail["recipients"][0]["delivery_status"] == "failed"
    assert detail["recipients"][0]["delivery_error"] == "运营商频率限制"
    assert detail["recipients"][0]["delivery_error"] != ""


def test_sms_delivery_success_receipt_is_idempotent(client):
    broadcast_id, serial = _sms_broadcast_with_one_recipient(client)
    payload = [{
        "user_receive_time": "2026-12-11 20:39:08",
        "nationcode": "86", "mobile": "13800138010",
        "report_status": "SUCCESS", "errmsg": "DELIVRD", "description": "用户短信送达成功",
        "sid": serial,
    }]
    for _ in range(2):
        response = client.post(api("/sms/status?token=test-callback-token"), json=payload)
        assert response.status_code == 200, response.text
    detail = client.get(api(f"/admin/broadcasts/{broadcast_id}")).json()["broadcast"]
    assert detail["delivered"] == 1
    assert detail["delivery_failed"] == 0
    assert detail["recipients"][0]["delivery_status"] == "delivered"
    assert detail["recipients"][0]["delivery_error"] == ""


def test_sms_delivery_callback_requires_the_configured_token(client):
    response = client.post(api("/sms/status?token=wrong"), json=[])
    assert response.status_code == 404
