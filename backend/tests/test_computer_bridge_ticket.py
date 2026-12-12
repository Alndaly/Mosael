"""Host bridge ticket:签名向量与 Electron 验证器逐字节一致。

同一条固定向量也钉在 `test/host-bridge-ticket.test.cjs`;两边任何一边改了拼接顺序或编码,
这里会先红。
"""
from __future__ import annotations

from app.domain.agent.computer_use import _bridge_ticket

KEY = "00112233445566778899aabbccddeeff00112233445566778899aabbccddeeff"


def test_the_ticket_matches_the_electron_vector() -> None:
    assert (
        _bridge_ticket(
            "computer:screenshot",
            '{"scale":1}',
            KEY,
            exp=1700000000,
            nonce="n-1",
        )
        == "1db87671160ce576429f2de1fff55340879294a782edc4bed026a94e0ccc0ba5"
    )
