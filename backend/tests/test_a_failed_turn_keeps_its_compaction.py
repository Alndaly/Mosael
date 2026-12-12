"""压缩过之后才失败的那一轮,后端也要知道「早期消息已经被摘要掉了」。

`error` 是第三种终态。`turn_done` / `aborted` 都带着 `compaction`,失败路径曾经只带
`sessionState / usage / context`:记忆回存的是压缩后的消息(对的),可「早期消息已经被摘要掉了」
这句话在侧边丢了 —— 用户只看见失败,下一轮模型像失忆,谁也说不清这是压缩造成的。

sidecar 一侧由 `agent-sidecar/test/error-keeps-compaction.test.mjs` 钉住「error 帧真的带」;
这里钉后端:收到那一帧之后 `SidecarError.compaction` 有值(host 的失败分支据此写进消息 payload,
和成功路径同一个字段名)。
"""

from __future__ import annotations

import subprocess
import sys

FAILED_AFTER_COMPACTION = r"""
import json, sys

request = json.loads(sys.stdin.readline())
turn_id = request["turnId"]
sys.stdout.write(json.dumps({
    "type": "error",
    "turnId": turn_id,
    "message": "回复在本轮 8192 Token 输出额度处被截断了",
    "code": "output_limit",
    "sessionState": [{"role": "user", "content": "【早期对话的交接说明】"}],
    "usage": {"input_tokens": 7, "output_tokens": 3, "total_tokens": 10, "requests": 1},
    "context": {"tokens": 321, "window": 200000},
    "compaction": {"droppedMessages": 6, "tokensBefore": 9000, "tokensAfter": 321, "summary": "先看过素材库"},
}) + "\n")
sys.stdout.flush()
"""


def test_失败帧里的_compaction_不会在_sidecar_这一层被丢掉(monkeypatch) -> None:
    import pytest

    from app.ai.sidecar import pi_client

    def fake_spawn(**kwargs) -> subprocess.Popen:
        return subprocess.Popen(
            [sys.executable, "-c", FAILED_AFTER_COMPACTION],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )

    monkeypatch.setattr(pi_client, "spawn_pi", fake_spawn)
    with pytest.raises(pi_client.SidecarError) as caught:
        pi_client.run_turn(
            "pi",
            prompt="接着做",
            system_prompt="",
            api_base="http://127.0.0.1:1",
            token="t",
            provider={"baseUrl": "http://127.0.0.1:1"},
            model="m",
        )

    exc = caught.value
    assert exc.code == "output_limit"
    #: 记忆 —— 失败点之前的工具调用真的发生过,必须回存。
    assert exc.adapter_state == [{"role": "user", "content": "【早期对话的交接说明】"}]
    #: 水位 / 用量 —— 失败现场,和成功路径一样不能丢。
    assert exc.context == {"tokens": 321, "window": 200000}
    assert exc.usage is not None and exc.usage["total_tokens"] == 10
    #: **压缩** —— 这一轮压过之后才失败;丢了它,用户就只看到「失败」,不知道记忆是被摘要了。
    assert exc.compaction is not None
    assert exc.compaction["droppedMessages"] == 6
