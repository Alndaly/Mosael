"""模型与创作引擎共享的后台安装操作。"""

import threading
import time

import pytest

from app.domain.studio_models import tasks


def _settled(owner, key):
    for _ in range(200):
        item = tasks.get(owner, key)
        if item and item["state"] not in {"queued", "running"}:
            return item
        time.sleep(0.01)
    pytest.fail("task did not settle")


def test_install_is_private_cancellable_and_can_resume():
    started = threading.Event()

    def work(progress, cancelled):
        progress("download", 12, 20)
        started.set()
        while not cancelled():
            time.sleep(0.01)
        raise tasks.TaskError("cancelled")

    key = "test-install"
    tasks.submit("me", key, "Model", work)
    assert started.wait(2)
    assert tasks.get("me", key)["done"] == 12
    assert tasks.get("other", key) is None
    with pytest.raises(tasks.TaskError):
        tasks.cancel("other", key)
    with pytest.raises(tasks.TaskError):
        tasks.submit("me", key, "Model", work)
    tasks.cancel("me", key)
    assert _settled("me", key)["state"] == "cancelled"
    tasks.submit("me", key, "Model", lambda *_: {"model": "ready"})
    assert _settled("me", key)["result"] == {"model": "ready"}


def test_unexpected_failure_is_not_returned_to_the_ui():
    def fail(*_):
        raise RuntimeError("sensitive-url")

    key = "test-failure"
    tasks.submit("me", key, "Model", fail)
    task = _settled("me", key)
    assert task["state"] == "failed" and "sensitive-url" not in task["error"]
