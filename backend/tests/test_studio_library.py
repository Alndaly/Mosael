"""Exercise the same user-facing endpoints as Studio, with a deterministic model and engine."""

import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from app.core.db import SessionLocal
from app.domain.agent.host import resolve_chat_provider
from app.domain.studio_models import hub, runtime
from app.domain.studio_models.runtime.control import RuntimeFailure
from tests.util import fresh_client

ROOT = "/api/studio/models"


@pytest.fixture
def lab(monkeypatch, tmp_path):
    client = fresh_client()
    active = {}

    def status(engine):
        return {
            "engine": engine,
            "supported": True,
            "installed": True,
            "running": bool(active.get(engine)),
            "version": "1",
            **active.get(engine, {}),
        }

    def start(engine, model_path, *, model_id, **options):
        assert Path(model_path).exists()
        active[engine] = {"model_id": model_id, "api_key": "ephemeral-key", "base_url": "http://127.0.0.1:41002/v1"}
        return status(engine)

    def stop(engine, *, model_id=""):
        assert active[engine]["model_id"] == model_id
        active.pop(engine)
        return True

    monkeypatch.setattr(runtime, "status", status)
    monkeypatch.setattr(runtime, "start", start)
    monkeypatch.setattr(runtime, "stop", stop)
    original = tmp_path / "original.gguf"
    original.write_bytes(struct.pack("<4sIQQ", b"GGUF", 3, 1, 1) + bytes(128))
    return client, original, active


def settle(client, key):
    for _ in range(150):
        response = client.get(ROOT)
        assert response.status_code == 200, response.text
        assert "ephemeral-key" not in response.text
        task = next(x for x in response.json()["tasks"] if x["key"] == key)
        if task["state"] not in ("queued", "running"):
            return task
        time.sleep(0.02)
    pytest.fail("never finished")


def start_model(client, request):
    plan = client.post(ROOT + "/plan", json=request)
    assert plan.is_success, plan.text
    key = plan.json()["key"]
    started = client.post(ROOT + "/install", json={**request, "expected_key": key})
    assert started.is_success, started.text
    task = settle(client, key)
    assert task["state"] == "complete", task
    return key


def test_import_select_stop_resume_and_remove_leave_original_intact(lab):
    client, path, active = lab
    key = start_model(client, {"source": "local", "file": str(path)})
    selection = {"key": key}
    response = client.post(ROOT + "/select", json=selection)
    assert response.is_success and "ephemeral-key" not in response.text, response.text
    row = response.json()
    assert row == client.post(ROOT + "/select", json=selection).json()
    data = client.get(ROOT).json()
    assert len(data["library"]) == 1 and not data["library"][0]["managed"]
    with SessionLocal() as db:
        from app.db.models import ProviderProfile

        profile = db.get(ProviderProfile, row["provider_profile_id"])
        target, model, _ = resolve_chat_provider(db, profile.id, row["model"], user_id=profile.owner_user_id)
        assert "ephemeral-key" not in str(profile.extra) and target["api_key"] == "ephemeral-key"
        assert model == key == active["llama.cpp"]["model_id"]
    assert client.post(ROOT + f"/{key}/stop").is_success
    assert not active
    assert client.post(ROOT + "/select", json=selection).status_code == 422
    assert client.post(ROOT + f"/{key}/start").is_success
    assert settle(client, key)["state"] == "complete"
    assert client.delete(ROOT + f"/{key}").is_success
    assert path.exists() and not active and not client.get(ROOT).json()["library"]


def test_managed_download_is_pinned_reusable_and_removable(lab, monkeypatch):
    client, _, _ = lab
    from types import SimpleNamespace

    calls = []

    def plan(source, repo, revision, file):
        return SimpleNamespace(
            engine="llama.cpp", source=source, repo=repo, revision="a" * 40, file=file, size=256, files=(file,)
        )

    def download(plan, directory, **kwargs):
        calls.append(directory)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / plan.file
        path.write_bytes(bytes(plan.size))
        return path

    monkeypatch.setattr(hub, "plan", plan)
    monkeypatch.setattr(hub, "download", download)
    request = {"source": "huggingface", "repo": "test/model", "file": "one.gguf", "revision": "a" * 40}
    invalid = client.post(ROOT + "/install", json={**request, "expected_key": "ms-" + "0" * 20})
    assert invalid.status_code == 422 and not calls
    key = start_model(client, request)
    assert len(calls) == 1
    assert client.post(ROOT + f"/{key}/start").is_success
    assert settle(client, key)["state"] == "complete"
    assert len(calls) == 1
    assert client.delete(ROOT + f"/{key}").is_success
    assert not calls[0].exists()


def test_invalid_id_and_non_admin_cannot_access_models(lab):
    from tests.util import second_client

    client, path, _ = lab
    mate = second_client("mate")
    assert mate.get(ROOT).status_code == 403
    assert mate.get(ROOT + "/discover").status_code == 403
    assert mate.post(ROOT + "/plan", json={"source": "local", "file": str(path)}).status_code == 403
    assert client.delete(ROOT + "/invalid").status_code in (404, 422)
    assert path.exists()


def test_local_selection_rejects_links_and_bad_home_before_planning(lab, monkeypatch):
    client, path, _ = lab
    link = path.with_name("linked.gguf")
    link.symlink_to(path)
    assert client.post(ROOT + "/plan", json={"source": "local", "file": str(link)}).status_code == 422
    assert client.post(ROOT + "/plan", json={"source": "local", "file": "~missing-home/file.gguf"}).status_code == 422

    exists = Path.exists

    def check_local_only(item):
        assert not str(item).startswith(("//", "\\\\"))
        return exists(item)

    monkeypatch.setattr(Path, "exists", check_local_only)
    response = client.post(ROOT + "/plan", json={"source": "local", "file": "//remote.example.invalid/net/m.gguf"})
    assert response.status_code == 422


def test_missing_engine_and_failed_launch_offer_reinstall_instead_of_start(lab, monkeypatch):
    client, path, active = lab
    request = {"source": "local", "file": str(path)}
    status, start = runtime.status, runtime.start
    installed = False
    attempts = []

    def provision(engine, model_path, **options):
        nonlocal installed
        attempts.append(options["install_if_missing"])
        installed = True
        if len(attempts) == 1:
            raise RuntimeFailure("First launch failed")
        return start(engine, model_path, **options)

    monkeypatch.setattr(runtime, "start", provision)
    monkeypatch.setattr(runtime, "status", lambda engine: {**status(engine), "installed": installed})
    key = client.post(ROOT + "/plan", json=request).json()["key"]
    assert client.post(ROOT + "/install", json={**request, "expected_key": key}).is_success
    assert settle(client, key)["state"] == "failed"
    assert not client.get(ROOT).json()["library"][0]["ready"]
    assert start_model(client, request) == key
    assert client.get(ROOT).json()["library"][0]["ready"]
    active.clear()
    installed = False
    assert not client.get(ROOT).json()["library"][0]["ready"]
    assert client.post(ROOT + f"/{key}/start").status_code == 422
    assert start_model(client, request) == key
    assert attempts == [True, True, True]


@pytest.mark.parametrize("remove", [False, True], ids=["stop", "delete"])
def test_stop_or_delete_excludes_concurrent_start_and_install(lab, monkeypatch, remove):
    client, path, active = lab
    request = {"source": "local", "file": str(path)}
    key = start_model(client, request)
    stop = runtime.stop
    entered = threading.Event()
    resume = threading.Event()

    def pause(*args, **kwargs):
        entered.set()
        assert resume.wait(5)
        return stop(*args, **kwargs)

    monkeypatch.setattr(runtime, "stop", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        url = ROOT + "/" + key
        pending = pool.submit(client.delete, url) if remove else pool.submit(client.post, url + "/stop")
        try:
            assert entered.wait(3)
            assert client.post(url + "/start").status_code == 422
            assert client.post(ROOT + "/install", json={**request, "expected_key": key}).status_code == 422
        finally:
            resume.set()
        assert pending.result().is_success
    assert not active and path.exists()
    if remove:
        assert not client.get(ROOT).json()["library"]
    else:
        assert client.post(url + "/start").is_success and settle(client, key)["state"] == "complete"


def test_cancelling_engine_install_preserves_retry_and_excludes_delete(lab, monkeypatch):
    client, path, _ = lab
    request = {"source": "local", "file": str(path)}
    key = client.post(ROOT + "/plan", json=request).json()["key"]
    url = ROOT + "/" + key
    entered = threading.Event()
    release = threading.Event()

    def provision(*args, cancelled, **kwargs):
        entered.set()
        assert release.wait(5)
        assert cancelled()
        raise RuntimeFailure("Interrupted")

    with monkeypatch.context() as scoped:
        scoped.setattr(runtime, "start", provision)
        assert client.post(ROOT + "/install", json={**request, "expected_key": key}).is_success
        try:
            assert entered.wait(3)
            assert not client.get(ROOT).json()["library"][0]["ready"]
            assert client.delete(url).status_code == 422
            assert client.post(url + "/stop").status_code == 422
            assert client.post(url + "/cancel").is_success
            assert client.delete(url).status_code == 422
        finally:
            release.set()
        assert settle(client, key)["state"] == "cancelled"
    assert not client.get(ROOT).json()["library"][0]["ready"]
    assert start_model(client, request) == key
    assert client.delete(url).is_success and path.exists()
