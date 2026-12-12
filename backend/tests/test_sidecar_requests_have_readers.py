"""棘轮:**协议请求方向上声明的每个字段,sidecar 那侧都要真的读它。**

`test_sidecar_events_have_consumers` 守的是**事件方向**(sidecar 发、后端接)。请求方向一直
没人守,于是它也长出了死字段 —— `RunTurnRequest.history` 声明在 `protocol.ts` 上,注释写着
「后端已经裁剪过的历史轮次」,而**后端从不发、sidecar 从不读**,两侧零引用,纯留档
(见进程审计 2.10)。

单看无害。合起来它和事件方向是同一件事:**协议的两侧没有任何一处被强制对齐**,所以两个方向
都会长出死代码 —— 一边加了没人读,一边读了从不出现。

## 为什么改成按帧、按属性访问

第一版判据是「这个字段名在 `agent-sidecar/src/` 里除 protocol.ts 之外出现过吗」,于是
`CompactRequest.systemPrompt` 一直免检:压缩从不读它,可 `systemPrompt` 在 `run_turn` /
`gateway_complete` 里到处都在 —— **名字碰撞**让「这个字段没人读」被判成「这个名字出现过」。
`provider.vendor` 更彻底:它藏在嵌套对象里,而那一版只扫顶层字段。

现在判据来自 `contracts/sidecar-protocol.json` 的 `frames`:逐帧、逐字段,读法只认**属性访问**
(点号加字段名)。解构(`const { prompt } = msg`)也算读,但那种写法下字段名多半在别处也有属性访问;
真没有时就把理由写进该帧的 `not_read` —— 请求方向目前一个豁免都不该有。
"""

from __future__ import annotations

# 这条测试是一道**棘轮**:它进 docs/CONVENTIONS.md 的清单,由 scripts/sync-ratchet-docs.py 生成。
RATCHET = True

import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
SIDECAR = REPO / "agent-sidecar" / "src"
PROTOCOL = SIDECAR / "protocol.ts"
CONTRACT = REPO / "contracts" / "sidecar-protocol.json"


def _contract() -> dict:
    return json.loads(CONTRACT.read_text(encoding="utf-8"))


def _request_frames() -> dict[str, dict]:
    """请求方向的每一帧 → 它的字段表与豁免。**契约是唯一清单**,TS 侧由 protocol-contract 测试比对。"""
    return {
        name: frame
        for name, frame in _contract()["frames"].items()
        if frame["direction"] == "request"
    }


def _nested_request_frames() -> dict[str, dict]:
    """请求帧里那些对象字段的小表(`<帧名>.<字段名>`)。方向跟着父帧走。"""
    contract = _contract()
    frames = contract["frames"]
    return {
        path: entry
        for path, entry in contract.get("nested_frames", {}).items()
        if frames[path.split(".", 1)[0]]["direction"] == "request"
    }


def _sidecar_sources() -> str:
    return "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted(SIDECAR.rglob("*.ts"))
        if path != PROTOCOL
    )


def _read(sources: str, field: str) -> bool:
    """这个字段被**当属性读过**吗(`msg.prompt`)。只认属性访问:名字出现过不等于有人读它。"""
    return re.search(rf"\.{re.escape(field)}\b", sources) is not None


def test_契约的请求清单与逐帧表一致() -> None:
    contract = _contract()
    assert sorted(contract["requests"]) == sorted(_request_frames()), (
        "contracts/sidecar-protocol.json 的 requests 与 frames 里 direction=request 的那几条对不上"
    )


def test_请求帧的每个字段都被_sidecar_读过() -> None:
    frames = _request_frames()
    assert len(frames) >= 9, f"只解析出 {len(frames)} 个请求帧 —— 契约的 frames 少了"

    sources = _sidecar_sources()
    unread = [
        f"{name}.{field}"
        for name, frame in sorted(frames.items())
        for field in frame["fields"]
        if field not in (frame.get("not_read") or {}) and not _read(sources, field)
    ]
    assert not unread, (
        "这些字段声明在协议上,而 sidecar 自己从不按属性读它 —— 两侧零引用的纯留档,"
        "下一个人会以为它有值:\n  " + "\n  ".join(unread)
    )


def test_请求帧的嵌套子字段都被_sidecar_读过() -> None:
    nested = _nested_request_frames()
    assert len(nested) >= 8, f"只解析出 {len(nested)} 张嵌套表 —— 契约的 nested_frames 少了"

    sources = _sidecar_sources()
    unread = [
        f"{path}.{field}"
        for path, entry in sorted(nested.items())
        if not (entry.get("open") or entry.get("external"))
        for field in entry["fields"]
        if field not in (entry.get("not_read") or {}) and not _read(sources, field)
    ]
    assert not unread, (
        "这些子字段声明在协议的对象字段里,而 sidecar 从不按属性读它 —— 上一版的 `provider.vendor` 就是这样活下来的:\n  "
        + "\n  ".join(unread)
    )


def test_请求方向的豁免一个都不该有() -> None:
    """没被读的字段要写进 not_read 并给理由;请求方向目前不需要任何豁免(每个字段都该被读)。"""
    frames = _request_frames()
    for name, frame in sorted(frames.items()):
        for field, reason in (frame.get("not_read") or {}).items():
            assert field in frame["fields"], f"{name}.not_read 里的 {field} 不是这一帧的字段"
            assert reason.strip(), f"{name}.{field} 的 not_read 没写理由"
    total = sum(len(frame.get("not_read") or {}) for frame in frames.values())
    assert total == 0, (
        "请求方向出现了 not_read 豁免 —— 请先确认这个字段真的没用,没用就删掉;"
        "真的有用但 sidecar 不读,那它是死声明。两者都不该留在协议上。"
    )
    sources = _sidecar_sources()
    for path, entry in sorted(_nested_request_frames().items()):
        for field, reason in (entry.get("not_read") or {}).items():
            assert field in entry["fields"], f"{path}.not_read 里的 {field} 不是它的子字段"
            assert reason.strip(), f"{path}.{field} 的 not_read 没写理由"
            # 豁免只收真的没被读的:哪天有人开始按属性读它,这条就该删掉。
            assert not _read(sources, field), f"{path}.{field} 已经被读了,从 not_read 里删掉"
