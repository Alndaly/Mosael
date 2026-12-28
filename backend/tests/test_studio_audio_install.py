"""安装与取消共用管理员门禁，停止时不暴露半份引擎。"""
from __future__ import annotations

import threading

import pytest

from app.ai.runtime import denoise_models, separation_models
from app.core import abort
from tests.util import fresh_client, second_client, until


@pytest.mark.parametrize("kind,engine", [("denoise", "builtin:deepfilternet"), ("separation", "demucs")])
def test_only_admin_can_cancel_and_staged_output_is_never_published(kind, engine, monkeypatch, tmp_path):
    owner = fresh_client()
    member = second_client()
    base = f"/api/{kind}/engines"
    route = f"{base}/{engine}"
    started = threading.Event()
    release = threading.Event()
    interrupted = threading.Event()

    def work(*args, **kwargs):
        scope = abort.current()
        started.set()
        if scope:
            scope.on_abort(interrupted.set)
        release.wait(3)
        raise RuntimeError("interrupted install")

    if kind == "denoise":
        monkeypatch.setattr(denoise_models, "MANAGED_DENOISE_ROOT", tmp_path)
        monkeypatch.setattr(denoise_models, "_this_platform", lambda: ("darwin", "arm64"))
        denoise_models.deepfilter_ready.cache_clear()
        monkeypatch.setattr(denoise_models.media_transfer, "download_to_path", work)
    else:
        monkeypatch.setattr(separation_models, "runtime_status", lambda _: (False, True))
        monkeypatch.setattr(separation_models, "refresh_runtime_status", lambda _: False)
        monkeypatch.setattr(separation_models, "ensure_runtime", work)

    def status():
        return next(row for row in owner.get(base).json() if row["engine"] == engine)["status"]

    try:
        result = owner.post(route + "/install")
        assert result.is_success, result.text
        assert started.wait(1)
        assert member.post(route + "/cancel").status_code == 403
        assert not interrupted.is_set()
        assert owner.post(route + "/cancel").is_success
        assert interrupted.wait(1)
    finally:
        release.set()
        assert until(lambda: status() != "installing")
    assert status() == "missing"
    assert not list(tmp_path.glob("deep-filter*"))
    assert owner.post(route + "/cancel").status_code == 409
