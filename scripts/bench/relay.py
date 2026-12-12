#!/usr/bin/env python3
"""Cloud 中转吞吐基准:真实的 uvicorn + 真实 WebSocket,两端都走本机回环。

测的是 `RelayHub.pipe` 这条**中转只搬二进制帧、不解析**的路径:手机 → Cloud → 主机,再反向。
数字包含 WebSocket 分帧、ASGI、回环 TCP;不含 Noise 加解密(那是两端的事,Cloud 看不到)与公网 RTT。

    cloud/.venv/bin/python scripts/bench/relay.py                # 每个方向 16 MiB / 64 KiB 帧
    cloud/.venv/bin/python scripts/bench/relay.py --mib 64 --frame 16384 --rounds 3

账号、设备令牌与主机登记都走真实 HTTP 接口(SMTP / 短信换成不发货的假实现),不碰生产配置。
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import socket
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "cloud" / "src"))

import httpx2 as httpx
import uvicorn
import websockets
from cloud.app import create_app
from cloud.config import CloudConfig
from cryptography.fernet import Fernet

API = "/api/cloud/v1"
PASSWORD = "Correct-Horse-9"
EMAIL = "bench@example.com"
HOST_KEY = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode()


class FakeSender:
    """只记验证码,绝不真发。"""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    def ensure_ready(self) -> None:
        return

    def send_code(self, *, email: str, purpose: str, code: str) -> None:
        self.sent.append((email, purpose, code))

    def send_notice(self, *, email: str, subject: str, body: str) -> None:
        self.sent.append((email, "notice", subject))

    def code_for(self, email: str, purpose: str) -> str:
        return [code for who, why, code in self.sent if who == email and why == purpose][-1]


class FakeSms:
    def ensure_ready(self) -> None:
        return

    def send_code(self, **_kwargs) -> None:
        raise AssertionError("短信不在这个基准里")

    def ensure_notice_ready(self, template_id: str | None = None) -> None:
        return

    def send_notice(self, **_kwargs) -> str:
        return "bench"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_health(base: str, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{base}{API}/health", timeout=1.0).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.05)
    raise SystemExit("Cloud 没有在限定时间内起来")


def _device_token(client: httpx.Client, name: str) -> str:
    response = client.post(f"{API}/device-tokens", json={"name": name})
    response.raise_for_status()
    return response.json()["secret"]


def _pair(client: httpx.Client, sender: FakeSender) -> tuple[str, str, str]:
    """注册并登录一个账号,登记一台主机,返回 (主机令牌, 手机令牌, host_id)。"""
    client.post(f"{API}/signup/code", json={"email": EMAIL}).raise_for_status()
    code = sender.code_for(EMAIL, "signup")
    client.post(f"{API}/signup", json={"email": EMAIL, "code": code, "password": PASSWORD}).raise_for_status()
    client.post(f"{API}/login", json={"email": EMAIL, "password": PASSWORD}).raise_for_status()

    mac = _device_token(client, "bench-mac")
    phone = _device_token(client, "bench-phone")
    client.cookies.clear()
    host = client.put(
        f"{API}/remote/host",
        json={"name": "bench-mac", "public_key": HOST_KEY, "addresses": []},
        headers={"Authorization": f"Bearer {mac}"},
    )
    host.raise_for_status()
    return mac, phone, host.json()["host"]["id"]


async def _pump(sender, receiver, payload: bytes, frames: int) -> float:
    started = time.perf_counter()
    for _ in range(frames):
        await sender.send(payload)
        got = await receiver.recv()
        if len(got) != len(payload):
            raise SystemExit(f"转发的帧被改短了:{len(got)} != {len(payload)}")
    return time.perf_counter() - started


async def _measure(base: str, mac: str, phone: str, host_id: str, *, mib: int, frame: int) -> dict[str, float]:
    url = base.replace("http://", "ws://")
    frames = max(1, (mib * 1024 * 1024) // frame)
    payload = b"n" * frame
    async with (
        websockets.connect(f"{url}{API}/remote/host/control", additional_headers={"Authorization": f"Bearer {mac}"}) as control,
        websockets.connect(f"{url}{API}/remote/relay/{host_id}", additional_headers={"Authorization": f"Bearer {phone}"}) as device,
    ):
        invite = json.loads(await asyncio.wait_for(control.recv(), timeout=20))
        async with websockets.connect(
            f"{url}{API}/remote/relay/sessions/{invite['session']}",
            additional_headers={"Authorization": f"Bearer {mac}"},
        ) as host:
            assert json.loads(await asyncio.wait_for(device.recv(), timeout=20)) == {"type": "ready"}
            upstream = await _pump(device, host, payload, frames)
            downstream = await _pump(host, device, payload, frames)
    moved = frames * frame
    return {
        "mib_per_direction": round(moved / 1024 / 1024, 2),
        "frames": frames,
        "frame_bytes": frame,
        "up_mib_s": round(moved / 1024 / 1024 / upstream, 2),
        "down_mib_s": round(moved / 1024 / 1024 / downstream, 2),
        "up_seconds": round(upstream, 3),
        "down_seconds": round(downstream, 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mib", type=int, default=16, help="每个方向搬多少 MiB")
    parser.add_argument("--frame", type=int, default=65536, help="单帧字节数(WebSocket 默认上限 1 MiB)")
    parser.add_argument("--rounds", type=int, default=1)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="mosael-bench-relay-") as tmp:
        port = _free_port()
        base = f"http://127.0.0.1:{port}"
        sender = FakeSender()
        config = CloudConfig(
            data_dir=Path(tmp), public_url=base, cookie_secure=False,
            mfa_key=Fernet.generate_key().decode("ascii"),
            relay_monthly_bytes_free=10**12,
        )
        app = create_app(config, code_sender=sender, sms_sender=FakeSms())
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            _wait_health(base)
            with httpx.Client(base_url=base, timeout=30) as client:
                mac, phone, host_id = _pair(client, sender)
                rounds = [
                    asyncio.run(_measure(base, mac, phone, host_id, mib=args.mib, frame=args.frame))
                    for _ in range(args.rounds)
                ]
        finally:
            server.should_exit = True
            thread.join(timeout=10)

    print(json.dumps({
        "mib_per_direction": args.mib,
        "frame_bytes": args.frame,
        "rounds": rounds,
        "up_mib_s_median": statistics.median(one["up_mib_s"] for one in rounds),
        "down_mib_s_median": statistics.median(one["down_mib_s"] for one in rounds),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
