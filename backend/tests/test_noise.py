"""Noise IK(ADR 0115):固定向量逐字节对上、双向能通、改一个字节就失败。

固定向量和 iOS 端 `NoiseTests` 是同一份(`fixtures/noise_ik_vector.json`)—— 两端各自的实现只要和它对上,就彼此对得上。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.noise import Initiator, KeyPair, NoiseError, Responder, pairing_code

VECTOR = json.loads((Path(__file__).parent / "fixtures" / "noise_ik_vector.json").read_text())


def _key(name: str) -> KeyPair:
    return KeyPair.from_private(bytes.fromhex(VECTOR[name]))


def test_固定密钥握出来的每个字节都和向量一致() -> None:
    host, device = _key("host_private"), _key("device_private")
    assert host.public.hex() == VECTOR["host_public"]
    initiator = Initiator(device, host.public, ephemeral=_key("device_ephemeral_private"))
    responder = Responder(host, ephemeral=_key("host_ephemeral_private"))

    first = initiator.write_message(VECTOR["message1_payload"].encode())
    assert first.hex() == VECTOR["message1"]
    assert responder.read_message(first) == VECTOR["message1_payload"].encode()
    assert responder.remote_static == device.public

    second, host_side = responder.write_message(VECTOR["message2_payload"].encode())
    assert second.hex() == VECTOR["message2"]
    payload, device_side = initiator.read_message(second)
    assert payload == VECTOR["message2_payload"].encode()

    assert device_side.encrypt(VECTOR["device_to_host_plaintext"].encode()).hex() == VECTOR["device_to_host"]
    assert host_side.encrypt(VECTOR["host_to_device_plaintext"].encode()).hex() == VECTOR["host_to_device"]
    assert pairing_code(host.public, device.public) == VECTOR["pairing_code"]


def test_握完之后双向通信_计数器各走各的() -> None:
    host, device = KeyPair.generate(), KeyPair.generate()
    initiator, responder = Initiator(device, host.public), Responder(host)
    responder.read_message(initiator.write_message())
    second, host_side = responder.write_message()
    _, device_side = initiator.read_message(second)
    for index in range(3):
        assert host_side.decrypt(device_side.encrypt(f"up {index}".encode())) == f"up {index}".encode()
        assert device_side.decrypt(host_side.encrypt(f"down {index}".encode())) == f"down {index}".encode()


def test_主机公钥不对_握手就失败() -> None:
    host, impostor, device = KeyPair.generate(), KeyPair.generate(), KeyPair.generate()
    # 设备以为在和 host 说话,实际收到消息的是另一把钥匙(比如被换了公钥的中间人)。
    initiator = Initiator(device, host.public)
    with pytest.raises(NoiseError):
        Responder(impostor).read_message(initiator.write_message())


def test_传输消息被改一个字节_解不开() -> None:
    host, device = KeyPair.generate(), KeyPair.generate()
    initiator, responder = Initiator(device, host.public), Responder(host)
    responder.read_message(initiator.write_message())
    second, host_side = responder.write_message()
    _, device_side = initiator.read_message(second)
    sealed = bytearray(device_side.encrypt(b"approve"))
    sealed[0] ^= 1
    with pytest.raises(NoiseError):
        host_side.decrypt(bytes(sealed))


def test_配对码换了任一把公钥就变() -> None:
    host, device, other = KeyPair.generate(), KeyPair.generate(), KeyPair.generate()
    code = pairing_code(host.public, device.public)
    assert len(code) == 7 and code[3] == " "
    assert code != pairing_code(other.public, device.public)
    assert code != pairing_code(host.public, other.public)
