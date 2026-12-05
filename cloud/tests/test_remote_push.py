"""设备互连的推送(ADR 0115 §7):手机登记令牌 → 主机经控制通道报事件 → Cloud 推给同账号的手机。

APNs 换成记录下来的假发送器;真的 HTTP/2 请求的形状(地址、主题、推送类型、JWT)由最后两条用假传输钉住。
"""

from __future__ import annotations

import base64
import json
import os
import time

import httpx2
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from conftest import RecordingSender, RecordingSmsSender, api, login, rows, signed_in
from cloud.app import create_app
from cloud.remote.apns import ApnsSender, Outcome, Push, PushType

HOST_KEY = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode()
PHONE_SEAL = "P" * 43
PHONE_APNS = "ab" * 32
ACTIVITY_APNS = "cd" * 32
COPY_DONE = {"zh": {"title": "AI 生成", "body": "完成了"}, "en": {"title": "AI generation", "body": "Finished"}}


class RecordingPushSender:
    def __init__(self) -> None:
        self.sent: list[Push] = []
        self.answer = Outcome.DELIVERED

    async def send(self, push: Push) -> Outcome:
        self.sent.append(push)
        return self.answer

    async def close(self) -> None:
        return None


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def pushes() -> RecordingPushSender:
    return RecordingPushSender()


@pytest.fixture
def client(config, pushes):
    app = create_app(config, code_sender=RecordingSender(), sms_sender=RecordingSmsSender(), push_sender=pushes)
    made = TestClient(app)
    yield made
    made.close()


def _token(client: TestClient, name: str) -> str:
    response = client.post(api("/device-tokens"), json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["secret"]


def _bearer(secret: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {secret}"}


@pytest.fixture
def pair(client):
    signed_in(client)
    mac, phone = _token(client, "工作室的 Mac"), _token(client, "Alice 的 iPhone")
    client.cookies.clear()
    assert client.put(api("/remote/host"), json={"name": "Mac", "public_key": HOST_KEY, "addresses": []},
                      headers=_bearer(mac)).status_code == 200
    return mac, phone


def _wait(condition, timeout: float = 5.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if condition():
            return True
        time.sleep(0.02)
    return condition()


def test_任务进度更新实时活动_做完了推通知并结束活动(client, pair, pushes, db_path):
    mac, phone = pair
    assert client.put(api("/remote/push/alert"), json={"token": PHONE_APNS, "environment": "sandbox", "locale": "en-US", "seal_key": PHONE_SEAL},
                      headers=_bearer(phone)).status_code == 204
    assert client.put(api("/remote/push/activity"), json={
        "job_id": "j1", "token": ACTIVITY_APNS, "environment": "sandbox", "title": "AI generation", "symbol": "sparkles",
    }, headers=_bearer(phone)).status_code == 204

    with client.websocket_connect(api("/remote/host/control"), headers=_bearer(mac)) as control:
        control.send_text(json.dumps({"type": "job", "job": {"id": "j1", "state": "ongoing", "progress": 0.4}}))
        assert _wait(lambda: len(pushes.sent) == 1)
        update = pushes.sent[0]
        assert update.push_type is PushType.LIVE_ACTIVITY and update.device_token == ACTIVITY_APNS
        assert update.payload["aps"]["event"] == "update" and update.priority == 5
        assert update.payload["aps"]["content-state"] == {
            "id": "job:j1", "state": "ongoing", "title": "AI generation", "symbol": "sparkles", "priority": 0, "progress": 0.4,
        }

        control.send_text(json.dumps({"type": "job", "job": {"id": "j1", "state": "done", "alert": COPY_DONE}}))
        assert _wait(lambda: len(pushes.sent) == 3)
    end, alert = pushes.sent[1], pushes.sent[2]
    assert end.payload["aps"]["event"] == "end" and "progress" not in end.payload["aps"]["content-state"]
    assert alert.push_type is PushType.ALERT and alert.device_token == PHONE_APNS
    assert alert.payload["aps"]["alert"] == {"title": "AI generation", "body": "Finished"}, "按手机登记的语言挑文案"
    assert alert.payload["aps"]["category"] == "mosael.job" and alert.payload["aps"]["thread-id"] == "jobs"
    assert set(alert.payload) == {"aps"} and "mutable-content" not in alert.payload["aps"], \
        "主机没封详情:只有明文层,Cloud 自己不添任何东西"
    assert rows(db_path, "SELECT purpose FROM cloud_push_tokens") == [("alert",)], "活动推完 end 就删掉令牌"


def test_主机自己不收自己的通知__确认卡也推(client, pair, pushes):
    mac, phone = pair
    for secret, token, seal in ((mac, "11" * 32, "M" * 43), (phone, PHONE_APNS, PHONE_SEAL)):
        client.put(api("/remote/push/alert"), json={"token": token, "environment": "production", "locale": "zh-Hans", "seal_key": seal},
                   headers=_bearer(secret))
    with client.websocket_connect(api("/remote/host/control"), headers=_bearer(mac)) as control:
        control.send_text(json.dumps({"type": "confirmation", "alert": {"zh": {"title": "Mosael", "body": "有一张确认卡等你批"}}}))
        assert _wait(lambda: len(pushes.sent) == 1)
    assert [push.device_token for push in pushes.sent] == [PHONE_APNS]
    assert pushes.sent[0].payload["aps"]["thread-id"] == "confirmations"


def test_详情密文按设备公钥挑给那一台__回复也推__Cloud_原样转发(client, pair, pushes):
    mac, phone = pair
    login(client)
    other = _token(client, "Alice 的 iPad")
    client.cookies.clear()
    client.put(api("/remote/push/alert"), json={"token": PHONE_APNS, "environment": "sandbox", "locale": "zh",
                                               "seal_key": PHONE_SEAL}, headers=_bearer(phone))
    client.put(api("/remote/push/alert"), json={"token": "22" * 32, "environment": "sandbox", "locale": "zh",
                                               "seal_key": "B" * 43}, headers=_bearer(other))
    sealed = {PHONE_SEAL: "c2VhbGVkLWZvci1waG9uZQ", "Z" * 43: "bm90LWZvci1hbnlvbmU"}
    with client.websocket_connect(api("/remote/host/control"), headers=_bearer(mac)) as control:
        control.send_text(json.dumps({"type": "reply", "sealed": sealed,
                                      "alert": {"zh": {"title": "Mosael", "body": "智能体回复了"}}}))
        assert _wait(lambda: len(pushes.sent) == 2)
    by_device = {push.device_token: push.payload for push in pushes.sent}
    phone_push, ipad_push = by_device[PHONE_APNS], by_device["22" * 32]
    assert phone_push["sealed"] == "c2VhbGVkLWZvci1waG9uZQ" and phone_push["aps"]["mutable-content"] == 1
    assert phone_push["aps"]["category"] == "mosael.reply" and phone_push["aps"]["thread-id"] == "replies"
    assert phone_push["aps"]["alert"] == {"title": "Mosael", "body": "智能体回复了"}
    assert "sealed" not in ipad_push and "mutable-content" not in ipad_push["aps"], "没有给它的那一份:只收明文层"


def test_令牌失效就删__认不出的消息不理(client, pair, pushes, db_path):
    mac, phone = pair
    client.put(api("/remote/push/alert"), json={"token": PHONE_APNS, "environment": "sandbox", "locale": "zh",
                                               "seal_key": PHONE_SEAL}, headers=_bearer(phone))
    pushes.answer = Outcome.GONE
    with client.websocket_connect(api("/remote/host/control"), headers=_bearer(mac)) as control:
        control.send_text("not json")
        control.send_text(json.dumps({"type": "ping"}))
        control.send_text(json.dumps({"type": "job", "job": {"id": "j2", "state": "failed", "alert": COPY_DONE}}))
        assert _wait(lambda: len(pushes.sent) == 1)
        assert _wait(lambda: rows(db_path, "SELECT COUNT(*) FROM cloud_push_tokens") == [(0,)])


def test_登记令牌的校验(client, pair):
    _mac, phone = pair
    bad = client.put(api("/remote/push/alert"), json={"token": "zz", "environment": "sandbox", "locale": "zh",
                                                      "seal_key": PHONE_SEAL}, headers=_bearer(phone))
    assert bad.status_code == 400 and bad.json()["error"] == "push_token_invalid"
    bad = client.put(api("/remote/push/alert"), json={"token": PHONE_APNS, "environment": "dev", "locale": "zh",
                                                      "seal_key": PHONE_SEAL}, headers=_bearer(phone))
    assert bad.json()["error"] == "push_environment_invalid"
    bad = client.put(api("/remote/push/alert"), json={"token": PHONE_APNS, "environment": "sandbox", "locale": "zh",
                                                      "seal_key": "not a key"}, headers=_bearer(phone))
    assert bad.status_code == 400 and bad.json()["error"] == "push_seal_key_invalid"
    assert client.put(api("/remote/push/alert"), json={"token": PHONE_APNS, "environment": "sandbox", "locale": "zh"}).status_code == 401
    assert client.delete(api("/remote/push/alert"), headers=_bearer(phone)).status_code == 204


def _sender(handler) -> tuple[ApnsSender, ec.EllipticCurvePrivateKey]:
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    return ApnsSender(key_id="KEY123", team_id="TEAM45", private_key=pem, topic="dev.mosael.ios",
                      transport=httpx2.MockTransport(handler)), key


@pytest.mark.anyio
async def test_APNs_请求的形状__实时活动走自己的主题() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200)

    sender, key = _sender(handler)
    alert = Push(PHONE_APNS, "sandbox", PushType.ALERT, {"aps": {"alert": {"title": "t", "body": "b"}}})
    activity = Push(ACTIVITY_APNS, "production", PushType.LIVE_ACTIVITY, {"aps": {"event": "update"}}, priority=5)
    assert await sender.send(alert) is Outcome.DELIVERED
    assert await sender.send(activity) is Outcome.DELIVERED
    await sender.close()

    assert str(seen[0].url) == f"https://api.sandbox.push.apple.com/3/device/{PHONE_APNS}"
    assert seen[0].headers["apns-topic"] == "dev.mosael.ios" and seen[0].headers["apns-push-type"] == "alert"
    assert str(seen[1].url).startswith("https://api.push.apple.com/3/device/")
    assert seen[1].headers["apns-topic"] == "dev.mosael.ios.push-type.liveactivity"
    assert seen[1].headers["apns-priority"] == "5"
    jwt = seen[0].headers["authorization"].removeprefix("bearer ")
    header, claims, signature = jwt.split(".")
    pad = lambda text: text + "=" * (-len(text) % 4)  # noqa: E731
    assert json.loads(base64.urlsafe_b64decode(pad(header))) == {"alg": "ES256", "kid": "KEY123"}
    assert json.loads(base64.urlsafe_b64decode(pad(claims)))["iss"] == "TEAM45"
    raw = base64.urlsafe_b64decode(pad(signature))
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
    key.public_key().verify(encode_dss_signature(int.from_bytes(raw[:32]), int.from_bytes(raw[32:])),
                            f"{header}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
    assert seen[1].headers["authorization"] == seen[0].headers["authorization"], "同一张 JWT 用到过期前"


@pytest.mark.anyio
async def test_APNs_说令牌失效就是_GONE_别的拒绝是_FAILED() -> None:
    answers = iter([httpx2.Response(410, json={"reason": "Unregistered"}),
                    httpx2.Response(400, json={"reason": "BadDeviceToken"}),
                    httpx2.Response(429, json={"reason": "TooManyRequests"})])
    sender, _key = _sender(lambda request: next(answers))
    push = Push(PHONE_APNS, "sandbox", PushType.ALERT, {"aps": {}})
    assert [await sender.send(push) for _ in range(3)] == [Outcome.GONE, Outcome.GONE, Outcome.FAILED]
    await sender.close()
