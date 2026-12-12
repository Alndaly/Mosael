"""按了停止的那一轮,模型也要记得自己做过什么。

## 为什么这条曾经是空的

`aborted` 事件原本只带 `turnId` —— 而 `turn_done` 带着 `sessionState`/`usage`/`context`。
后端拿到一个没有负载的 `aborted`,于是:

- `result_text` 停在 `None`,`_run_pi` 走到「sidecar 退出了」那条兜底,把**用户主动停止**报成失败;
- `adapter_state` 是 `None`,宿主不写记忆 —— 下一轮模型不知道自己调过哪些工具、改过哪些节点,
  会把已经落库的副作用再做一遍(paid 的生成、发布、删除)。

sidecar 那侧其实算好了这一切(`pi.ts` 在 abort 之后仍然 `keepWhatWasSaid`),只是没发出来。
契约测试只检查「有没有分支接 aborted」,所以这条一直没被发现。

本测试钉的是**线上那一帧**:用假 sidecar 原样发出一帧带全套负载的 `aborted`,看后端有没有原样收下。
"""

from __future__ import annotations

import subprocess
import sys

STOPPED_WITH_WORK = r"""
import json, sys

request = json.loads(sys.stdin.readline())
turn_id = request["turnId"]
frames = [
    {"type": "text_delta", "turnId": turn_id, "delta": "改好了"},
    {
        "type": "aborted",
        "turnId": turn_id,
        "text": "改好了",
        "sessionState": [{"role": "assistant", "content": "改好了"}],
        "usage": {"input_tokens": 12, "output_tokens": 3, "total_tokens": 15, "requests": 1},
        "context": {"tokens": 42, "window": 200000},
        "compaction": None,
    },
]
for frame in frames:
    sys.stdout.write(json.dumps(frame) + "\n")
    sys.stdout.flush()
"""


def test_停止那一轮_文本记忆用量水位都要收下(monkeypatch) -> None:
    from app.ai.sidecar import pi_client

    def fake_spawn(**kwargs) -> subprocess.Popen:
        return subprocess.Popen(
            [sys.executable, "-c", STOPPED_WITH_WORK],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )

    monkeypatch.setattr(pi_client, "spawn_pi", fake_spawn)
    result = pi_client.run_turn(
        "pi",
        prompt="把节点换成 k3",
        system_prompt="",
        api_base="http://127.0.0.1:1",
        token="t",
        provider={"baseUrl": "http://127.0.0.1:1"},
        model="m",
    )

    assert result.aborted is True
    #: 停在半路的那句话是用户看着它长出来的,不能丢。
    assert result.text == "改好了"
    #: 记忆 —— 缺了它,下一轮模型会重做已经落库的事。
    assert result.adapter_state == [{"role": "assistant", "content": "改好了"}]
    #: 用量 —— 缺了它,后端退回按字符数估算,停止的那一轮等于没收过费。
    assert result.usage is not None and result.usage["total_tokens"] == 15
    #: 水位 —— 缺了它,上下文进度条停在上一轮。
    assert result.context == {"tokens": 42, "window": 200000}
