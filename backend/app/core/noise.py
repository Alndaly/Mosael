"""Noise IK 握手与传输加密(ADR 0115):`Noise_IK_25519_ChaChaPoly_SHA256`。

设备(发起方)事先知道主机的静态公钥(从 Cloud 的主机目录来),主机(应答方)在第一条消息里认出设备的静态公钥 ——
「认得这把钥匙」就是设备的凭据。两条消息握完,各得一对方向相反的密钥,此后每条消息一次 AEAD。

按 Noise 规范(rev 34)逐条实现,没有可选扩展:

    <- s
    ...
    -> e, es, s, ss
    <- e, ee, se

iOS 端(`MosaelCore/Noise.swift`)是同一份逐条翻译,两边用 `tests/fixtures/noise_ik_vector.json` 那组固定密钥的
向量对账;这份实现另用社区库 `noiseprotocol` 交叉核对过(见 `tests/test_noise.py`)。
"""

from __future__ import annotations

import hashlib
import hmac
import struct
from dataclasses import dataclass, field

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

PROTOCOL_NAME = b"Noise_IK_25519_ChaChaPoly_SHA256"
#: 双方都把它混进握手哈希:同一对密钥在别的协议里握出来的东西,在这里对不上。
PROLOGUE = b"mosael-remote/1"
KEY_LEN = 32
TAG_LEN = 16
#: Noise 规定的单条消息上限。
MAX_MESSAGE = 65535
#: 一条传输消息里明文最多这么多(扣掉认证标签)。
MAX_PLAINTEXT = MAX_MESSAGE - TAG_LEN


class NoiseError(Exception):
    """握手或解密失败:对方不是它声称的那把钥匙,或者消息被改过、顺序不对。"""


# ---------------------------------------------------------------- 密钥

@dataclass(frozen=True)
class KeyPair:
    private: bytes
    public: bytes

    @classmethod
    def generate(cls) -> KeyPair:
        return cls.from_private(X25519PrivateKey.generate().private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()))

    @classmethod
    def from_private(cls, private: bytes) -> KeyPair:
        key = X25519PrivateKey.from_private_bytes(private)
        return cls(private=private, public=key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))


def _dh(private: bytes, public: bytes) -> bytes:
    try:
        return X25519PrivateKey.from_private_bytes(private).exchange(X25519PublicKey.from_public_bytes(public))
    except ValueError as error:  # 全零共享密钥(对方给了低阶点)
        raise NoiseError("bad public key") from error


def _hkdf(chaining_key: bytes, material: bytes) -> tuple[bytes, bytes]:
    temp = hmac.new(chaining_key, material, hashlib.sha256).digest()
    first = hmac.new(temp, b"\x01", hashlib.sha256).digest()
    second = hmac.new(temp, first + b"\x02", hashlib.sha256).digest()
    return first, second


def _nonce(counter: int) -> bytes:
    return b"\x00\x00\x00\x00" + struct.pack("<Q", counter)


# ---------------------------------------------------------------- 一个方向的密钥

@dataclass
class CipherState:
    key: bytes | None = None
    counter: int = 0

    def encrypt(self, plaintext: bytes, ad: bytes = b"") -> bytes:
        if self.key is None:
            return plaintext
        if len(plaintext) > MAX_PLAINTEXT:
            raise NoiseError("message too large")
        sealed = ChaCha20Poly1305(self.key).encrypt(_nonce(self.counter), plaintext, ad)
        self.counter += 1
        return sealed

    def decrypt(self, ciphertext: bytes, ad: bytes = b"") -> bytes:
        ciphertext = bytes(ciphertext)
        if self.key is None:
            return ciphertext
        try:
            opened = ChaCha20Poly1305(self.key).decrypt(_nonce(self.counter), ciphertext, ad)
        except InvalidTag as error:
            raise NoiseError("decrypt failed") from error
        self.counter += 1
        return opened


@dataclass
class Transport:
    """握完之后的那一对:`send` 加密发出去的,`receive` 解开收到的。各自的计数器只增不减,丢一条就再也对不上 ——
    所以只能跑在有序、不丢的通道上(WebSocket 正是)。"""

    send: CipherState
    receive: CipherState

    def encrypt(self, plaintext: bytes) -> bytes:
        return self.send.encrypt(plaintext)

    def decrypt(self, ciphertext: bytes) -> bytes:
        return self.receive.decrypt(ciphertext)


# ---------------------------------------------------------------- 握手

@dataclass
class _Symmetric:
    chaining_key: bytes = b""
    handshake_hash: bytes = b""
    cipher: CipherState = field(default_factory=CipherState)

    @classmethod
    def start(cls) -> _Symmetric:
        # 协议名正好 32 字节 = 哈希长度,按规范原样作为初值。
        state = cls(chaining_key=PROTOCOL_NAME, handshake_hash=PROTOCOL_NAME)
        state.mix_hash(PROLOGUE)
        return state

    def mix_hash(self, data: bytes) -> None:
        self.handshake_hash = hashlib.sha256(self.handshake_hash + data).digest()

    def mix_key(self, material: bytes) -> None:
        self.chaining_key, key = _hkdf(self.chaining_key, material)
        self.cipher = CipherState(key=key)

    def encrypt_and_hash(self, plaintext: bytes) -> bytes:
        sealed = self.cipher.encrypt(plaintext, self.handshake_hash)
        self.mix_hash(sealed)
        return sealed

    def decrypt_and_hash(self, ciphertext: bytes) -> bytes:
        opened = self.cipher.decrypt(ciphertext, self.handshake_hash)
        self.mix_hash(ciphertext)
        return opened

    def split(self) -> tuple[CipherState, CipherState]:
        first, second = _hkdf(self.chaining_key, b"")
        return CipherState(key=first), CipherState(key=second)


class Initiator:
    """设备那一端:知道主机公钥,先说话。`ephemeral` 只给测试向量用,平时每次握手现生成。"""

    def __init__(self, static: KeyPair, remote_static: bytes, *, ephemeral: KeyPair | None = None) -> None:
        self._static = static
        self.remote_static = remote_static
        self._ephemeral = ephemeral or KeyPair.generate()
        self._state = _Symmetric.start()
        self._state.mix_hash(remote_static)

    def write_message(self, payload: bytes = b"") -> bytes:
        state, e = self._state, self._ephemeral
        state.mix_hash(e.public)
        state.mix_key(_dh(e.private, self.remote_static))  # es
        sealed_static = state.encrypt_and_hash(self._static.public)
        state.mix_key(_dh(self._static.private, self.remote_static))  # ss
        return e.public + sealed_static + state.encrypt_and_hash(payload)

    def read_message(self, message: bytes) -> tuple[bytes, Transport]:
        message = bytes(message)
        if len(message) < KEY_LEN + TAG_LEN:
            raise NoiseError("short handshake message")
        state = self._state
        remote_ephemeral = message[:KEY_LEN]
        state.mix_hash(remote_ephemeral)
        state.mix_key(_dh(self._ephemeral.private, remote_ephemeral))  # ee
        state.mix_key(_dh(self._static.private, remote_ephemeral))  # se
        payload = state.decrypt_and_hash(message[KEY_LEN:])
        to_responder, to_initiator = state.split()
        return payload, Transport(send=to_responder, receive=to_initiator)


class Responder:
    """主机那一端:读第一条消息时才知道对面是哪把钥匙(`remote_static`),据此决定回不回第二条。"""

    def __init__(self, static: KeyPair, *, ephemeral: KeyPair | None = None) -> None:
        self._static = static
        self._ephemeral = ephemeral or KeyPair.generate()
        self._state = _Symmetric.start()
        self._state.mix_hash(static.public)
        self._remote_ephemeral = b""
        self.remote_static = b""

    def read_message(self, message: bytes) -> bytes:
        message = bytes(message)
        if len(message) < KEY_LEN + KEY_LEN + TAG_LEN + TAG_LEN:
            raise NoiseError("short handshake message")
        state = self._state
        self._remote_ephemeral = message[:KEY_LEN]
        state.mix_hash(self._remote_ephemeral)
        state.mix_key(_dh(self._static.private, self._remote_ephemeral))  # es
        self.remote_static = state.decrypt_and_hash(message[KEY_LEN:KEY_LEN + KEY_LEN + TAG_LEN])
        state.mix_key(_dh(self._static.private, self.remote_static))  # ss
        return state.decrypt_and_hash(message[KEY_LEN + KEY_LEN + TAG_LEN:])

    def write_message(self, payload: bytes = b"") -> tuple[bytes, Transport]:
        state, e = self._state, self._ephemeral
        state.mix_hash(e.public)
        state.mix_key(_dh(e.private, self._remote_ephemeral))  # ee
        state.mix_key(_dh(e.private, self.remote_static))  # se
        message = e.public + state.encrypt_and_hash(payload)
        to_responder, to_initiator = state.split()
        return message, Transport(send=to_initiator, receive=to_responder)


# ---------------------------------------------------------------- 配对指纹

def pairing_code(host_public: bytes, device_public: bytes) -> str:
    """两端各自算、给人比对的六位数(「123 456」)。Cloud 换了任何一把公钥,两边的数就对不上。"""
    digest = hashlib.sha256(b"mosael-pair" + host_public + device_public).digest()
    number = int.from_bytes(digest[:8], "big") % 1_000_000
    return f"{number // 1000:03d} {number % 1000:03d}"
