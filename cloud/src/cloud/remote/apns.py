"""APNs 发送(ADR 0115 §7):HTTP/2 + 令牌鉴权(ES256 签的 JWT,五十分钟换一张)。

一条推送 = (设备令牌、环境、推送类型、载荷)。结果只分三种:送到了、令牌失效(调用方删掉它)、别的失败(记日志,不重试 ——
推送本来就是尽力而为,下一个事件还会再推)。没配 APNs 时用 `LoggingSender`:手机照样能登记令牌,事件只记一行日志。
"""

from __future__ import annotations

import base64
import json
import logging
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

import httpx2
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from cloud.config import CloudConfig
from cloud.payments.base import pem

logger = logging.getLogger(__name__)

HOSTS = {"production": "https://api.push.apple.com", "sandbox": "https://api.sandbox.push.apple.com"}
#: Apple 要求令牌至少二十分钟、至多一小时换一次。
JWT_LIFETIME_SECONDS = 50 * 60
#: 这些原因说明令牌本身已经不能用了(App 卸载、关了通知、开发版令牌发到了正式环境……)。
_GONE_REASONS = frozenset({"BadDeviceToken", "Unregistered", "DeviceTokenNotForTopic", "ExpiredToken"})


class PushType(StrEnum):
    ALERT = "alert"
    LIVE_ACTIVITY = "liveactivity"


@dataclass(frozen=True)
class Push:
    device_token: str
    environment: str
    push_type: PushType
    payload: dict[str, Any]
    #: 10 = 立即;实时活动的进度更新用 5(Apple 按预算节流,高优先级留给结束那一下)。
    priority: int = 10


class Outcome(StrEnum):
    DELIVERED = "delivered"
    GONE = "gone"
    FAILED = "failed"


class PushSender(Protocol):
    async def send(self, push: Push) -> Outcome: ...

    async def close(self) -> None: ...


class LoggingSender:
    """没配 APNs 的部署:不发,只记一行(看得出事件确实到了 Cloud)。"""

    async def send(self, push: Push) -> Outcome:
        logger.info("push (APNs not configured): %s to %s…", push.push_type, push.device_token[:8])
        return Outcome.DELIVERED

    async def close(self) -> None:
        return None


class ApnsSender:
    def __init__(self, *, key_id: str, team_id: str, private_key: str, topic: str,
                 transport: httpx2.AsyncBaseTransport | None = None) -> None:
        self._key_id = key_id
        self._team_id = team_id
        #: 和支付渠道的密钥同一种写法:PEM 内容、挂进容器的 PEM 文件路径、或不带头尾的 base64(`.p8` 里那一串)。
        self._key = serialization.load_pem_private_key(pem(private_key, kind="private"), password=None)
        if not isinstance(self._key, ec.EllipticCurvePrivateKey):
            raise ValueError("APNs key must be an EC (P-256) private key")
        self._topic = topic
        self._client = httpx2.AsyncClient(http2=transport is None, transport=transport, timeout=15)
        self._jwt: tuple[str, float] | None = None

    async def send(self, push: Push) -> Outcome:
        topic = self._topic if push.push_type is PushType.ALERT else f"{self._topic}.push-type.liveactivity"
        headers = {
            "authorization": f"bearer {self._bearer()}",
            "apns-topic": topic,
            "apns-push-type": push.push_type.value,
            "apns-priority": str(push.priority),
            "apns-expiration": "0",
        }
        url = f"{HOSTS[push.environment]}/3/device/{push.device_token}"
        try:
            reply = await self._client.post(url, headers=headers, content=json.dumps(push.payload).encode())
        except httpx2.HTTPError as error:
            logger.warning("APNs request failed: %s", type(error).__name__)
            return Outcome.FAILED
        if reply.status_code == 200:
            return Outcome.DELIVERED
        reason = _reason(reply)
        if reply.status_code == 410 or reason in _GONE_REASONS:
            return Outcome.GONE
        logger.warning("APNs refused a push: %s %s", reply.status_code, reason)
        return Outcome.FAILED

    async def close(self) -> None:
        await self._client.aclose()

    def _bearer(self) -> str:
        if self._jwt is not None and time.time() - self._jwt[1] < JWT_LIFETIME_SECONDS:
            return self._jwt[0]
        issued = time.time()
        header = _b64(json.dumps({"alg": "ES256", "kid": self._key_id}).encode())
        claims = _b64(json.dumps({"iss": self._team_id, "iat": int(issued)}).encode())
        signing_input = f"{header}.{claims}".encode()
        r, s = decode_dss_signature(self._key.sign(signing_input, ec.ECDSA(hashes.SHA256())))
        token = f"{header}.{claims}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
        self._jwt = (token, issued)
        return token


def _reason(reply: httpx2.Response) -> str:
    try:
        return str(reply.json().get("reason") or "")
    except ValueError:
        return ""


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def sender_from_config(config: CloudConfig) -> PushSender:
    if not config.apns_enabled:
        return LoggingSender()
    return ApnsSender(key_id=config.apns_key_id, team_id=config.apns_team_id,
                      private_key=config.apns_private_key, topic=config.apns_topic)
