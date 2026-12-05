"""通知详情的端到端封装(ADR 0121 §1):电脑封、Cloud 只转、手机的通知扩展拆。

**不另交换密钥**:ADR 0115 的通道本来就是两把静态 X25519 钥匙 —— 电脑上这个人的主机钥匙、手机这次连接的设备钥匙
(公钥记在「已允许的设备」那一行)。两头各算一次 DH,经 HKDF 得到同一把 `seal_key`;移除一台设备,它那一行没了,
电脑就不再为它封,不需要另外的轮换。

格式(iOS `MosaelPush.PushSeal` 是另一份实现,两边都跑 `contracts/push-seal-cases.json`):

    seal_key = HKDF-SHA256(ikm = X25519(主机私钥, 设备公钥), salt = 空, info = INFO, 32 字节)
    密文     = base64url 无填充( nonce(12) ‖ ChaCha20-Poly1305(seal_key, nonce, 明文, aad = INFO) )
"""

from __future__ import annotations

import base64
import json
import os
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

INFO = b"mosael/push-seal/v1"
NONCE_BYTES = 12
#: 一份密文的上限(base64 之后):APNs 整条载荷 4KB,明文层和 `aps` 还要几百字节。超了就不封,只发明文层。
SEALED_MAX = 3000


def seal_key(host_private: bytes, device_public: bytes) -> bytes:
    """主机私钥 × 设备公钥 → 这一对专用的 32 字节密钥。设备公钥是低阶点(共享密钥全零)时抛 `ValueError`。"""
    shared = X25519PrivateKey.from_private_bytes(host_private).exchange(X25519PublicKey.from_public_bytes(device_public))
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=INFO).derive(shared)


def seal(key: bytes, detail: dict[str, Any], *, nonce: bytes | None = None) -> str:
    """把一份详情封成一串密文。`nonce` 只给测试向量用;平时每次随机。"""
    nonce = nonce if nonce is not None else os.urandom(NONCE_BYTES)
    plaintext = json.dumps(detail, ensure_ascii=False, separators=(",", ":")).encode()
    sealed = nonce + ChaCha20Poly1305(key).encrypt(nonce, plaintext, INFO)
    return base64.urlsafe_b64encode(sealed).rstrip(b"=").decode("ascii")


def open_sealed(key: bytes, text: str) -> dict[str, Any]:
    """`seal` 的逆(手机那一面在 Swift 里;这里给测试用)。密钥不对、被改过时抛 `cryptography.exceptions.InvalidTag`。"""
    raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    plaintext = ChaCha20Poly1305(key).decrypt(raw[:NONCE_BYTES], raw[NONCE_BYTES:], INFO)
    return json.loads(plaintext)


def seal_for_devices(host_private: bytes, device_publics: dict[str, bytes], detail: dict[str, Any]) -> dict[str, str]:
    """给每一台允许的设备各封一份:`{设备公钥(base64url): 密文}`。太长、公钥不对的那台不封(它收到的是明文层)。"""
    out: dict[str, str] = {}
    for encoded, public in device_publics.items():
        try:
            text = seal(seal_key(host_private, public), detail)
        except ValueError:
            continue
        if len(text) <= SEALED_MAX:
            out[encoded] = text
    return out
