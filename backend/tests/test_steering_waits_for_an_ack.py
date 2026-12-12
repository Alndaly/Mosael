"""插话要等对面回一句「接住了」,而不是「字节写出去了」。

## 现场

用户对一条排队消息点「插入当前轮」。后端回 `{"steered": true}`,界面按成功处理,而那条消息
**既没有进正在跑的那一轮,也不会再被排队执行** —— 它从队列里消失了。

链条上每一环都写对了:sidecar 专门为「那一轮在用户打字和这一帧到达之间结束了」发一条
`queued{pending:false}`(注释写着"说出来是为了让后端把它当成普通的下一轮发过去而不是丢掉");
`steer_queued_message` 的 docstring 写着「没有活着的轮次时返回 False」;前端连
`chatSteerTooLate` 的文案都备好了。**唯独中间那一跳把问题换了** —— 从「对面接住了吗」
换成「字节写出去了吗」。这两个问题 99% 的情况下答案相同,所以它一直看着是对的;
命中那 1% 时,用户丢的是自己刚打的一句话。

竞态窗口本身很窄(sidecar 在 `send(turn_done)` 之后立刻 `active.delete`,而后端要读到
`turn_done` 才 `live.close()`),但窄不等于没有。
"""

from __future__ import annotations

import threading

from app.ai.sidecar import pi_client
from app.ai.sidecar.pi_client import _LIVE, _LIVE_LOCK, _LiveTurn, abort_turn, set_turn_queue, steer_turn


class _Pipe:
    """一根只记录写了什么的 stdin。"""

    def __init__(self) -> None:
        self.frames: list[str] = []

    def write(self, text: str) -> None:
        self.frames.append(text)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        pass


def _live(session_id: str) -> _LiveTurn:
    live = _LiveTurn(_Pipe(), "turn-1")
    with _LIVE_LOCK:
        _LIVE[session_id] = live
    return live


def _drop(session_id: str) -> None:
    with _LIVE_LOCK:
        _LIVE.pop(session_id, None)


def _answer(live: _LiveTurn, ack_type: str, value: dict | None, request_id: str | None = None) -> None:
    """回执带的是**原样负载**,不是一个布尔:steer 答 pending、queue 答 kept、abort 答 accepted。"""
    live.ack(ack_type, value, live._ack_request_id if request_id is None else request_id)


def test_对面说没接住时返回False_哪怕管道写成功了() -> None:
    live = _live("s1")
    try:
        result: list[bool] = []
        caller = threading.Thread(target=lambda: result.append(steer_turn("s1", "改成横屏")))
        caller.start()
        # sidecar:那一轮刚好结束了 —— pending=False。
        _wait_until(lambda: bool(live._ack_type))
        _answer(live, "steer_queued", {"pending": False})
        caller.join(timeout=30)

        assert result == [False], "写成功被当成了插进去 —— 这条消息会被摘掉队列标然后蒸发"
    finally:
        _drop("s1")


def test_对面说接住了才返回True() -> None:
    live = _live("s2")
    try:
        result: list[bool] = []
        caller = threading.Thread(target=lambda: result.append(steer_turn("s2", "改成横屏")))
        caller.start()
        _wait_until(lambda: bool(live._ack_type))
        _answer(live, "steer_queued", {"pending": True})
        caller.join(timeout=30)

        assert result == [True]
    finally:
        _drop("s2")


def test_那一轮当场结束时_等回执的人立刻拿到False_而不是干等满超时() -> None:
    live = _live("s3")
    try:
        result: list[bool] = []
        caller = threading.Thread(target=lambda: result.append(steer_turn("s3", "改成横屏")))
        caller.start()
        _wait_until(lambda: bool(live._ack_type))
        live.close()  # `_run_pi` 的 finally 走到了这里
        caller.join(timeout=30)

        assert result == [False]
    finally:
        _drop("s3")


def test_对面一声不吭时按没接住处理() -> None:
    live = _live("s4")
    try:
        assert live.send_awaiting_ack({"type": "steer"}, ack_type="steer_queued", timeout=0.05) is None
    finally:
        _drop("s4")


def test_停止也等回执_一轮刚开始时按下不算数() -> None:
    """sidecar 的 `active` 表要到 `await buildAllTools(...)` 之后才写。那几百毫秒里来的 abort
    原先落进空里一声不吭,而这一层返回 True —— 界面显示已停止,那一轮继续跑到底。"""
    live = _live("s5")
    try:
        result: list[bool] = []
        caller = threading.Thread(target=lambda: result.append(abort_turn("s5")))
        caller.start()
        _wait_until(lambda: live._ack_type == "aborted_ack")
        _answer(live, "aborted_ack", {"accepted": False})
        caller.join(timeout=30)

        assert result == [False]
    finally:
        _drop("s5")


def test_整队声明的回执带剩余条数_不是布尔() -> None:
    """`queue` 问的是「声明之后还剩几条」,和 steer 的「插进去了吗」不是一件事。0 也是有效回答
    (声明之后队列空了),所以它不能和「没有在跑的轮次」共用一个 false。"""
    live = _live("s8")
    try:
        result: list[int | None] = []
        caller = threading.Thread(target=lambda: result.append(set_turn_queue("s8", [])))
        caller.start()
        _wait_until(lambda: live._ack_type == "queue_declared")
        _answer(live, "queue_declared", {"kept": 3})
        caller.join(timeout=30)

        assert result == [3], "整队声明的回执被压成了一个布尔 —— 剩余条数没人看得见"
    finally:
        _drop("s8")


def test_没有在跑的轮次时_整队声明回None() -> None:
    """None 才是「没有轮次可谈」;0 说的是「声明之后为空」。这两个答案不一样。"""
    assert set_turn_queue("no-such-session", []) is None


def test_回执认类型_别人的回执不算数() -> None:
    live = _live("s6")
    try:
        result: list[dict | None] = []
        caller = threading.Thread(
            target=lambda: result.append(
                live.send_awaiting_ack({"type": "abort"}, ack_type="aborted_ack", timeout=30)
            )
        )
        caller.start()
        _wait_until(lambda: live._ack_type == "aborted_ack")
        _answer(live, "steer_queued", {"pending": True})
        #: 收不收是 ack() 当场定的:看那一下之后等待有没有被唤醒。此前是等的一方只等 0.4 秒,别人的回执晚到也是 False ——
        #: 机器一忙,类型不对的回执被收下了也看不出来。
        assert not live._ack.is_set(), "别人的回执把等待唤醒了"
        _answer(live, "aborted_ack", {"accepted": False})
        caller.join(timeout=30)

        assert result == [{"accepted": False}]
    finally:
        _drop("s6")


def test_迟到的上一帧回执不能替下一帧作答() -> None:
    live = _live("s7")
    try:
        first = threading.Thread(
            target=lambda: live.send_awaiting_ack({"type": "steer"}, ack_type="steer_queued", timeout=0.05)
        )
        first.start()
        _wait_until(lambda: bool(live._ack_request_id))
        previous = live._ack_request_id
        first.join(timeout=30)

        result: list[dict | None] = []
        caller = threading.Thread(
            target=lambda: result.append(
                live.send_awaiting_ack({"type": "steer"}, ack_type="steer_queued", timeout=30)
            )
        )
        caller.start()
        _wait_until(lambda: bool(live._ack_request_id) and live._ack_request_id != previous)
        _answer(live, "steer_queued", {"pending": True}, previous)
        assert not live._ack.is_set(), "上一帧迟到的回执错配给了这次请求"
        _answer(live, "steer_queued", {"pending": False})
        caller.join(timeout=30)
        assert result == [{"pending": False}]
    finally:
        _drop("s7")


def _wait_until(predicate, timeout: float = 30.0) -> None:
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.005)
    raise AssertionError("等待条件超时")


def test_超时常量是给本地管道的_不是给网络的() -> None:
    assert 0 < pi_client.ACK_TIMEOUT_SECONDS <= 5, "这是一次本地管道来回,不该让用户等更久"
