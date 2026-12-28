"""Model center installs only fixed offline engines, scoped to the consenting administrator."""

from __future__ import annotations

import threading
from pathlib import Path


from app.ai import media_transfer
from app.core import abort
from app.domain.plugins import runtime
from app.domain.studio_models import creative
from tests.util import fresh_client, second_client, until

ROOT = "/api/studio/creative/"
CONSENT = {"confirm_run_code": True}


def connections(client, plugin):
    return next(row for row in client.get("/api/plugins").json() if row["id"] == "dev.mosael." + plugin)["instances"]


def test_install_needs_admin_explicit_permission_and_a_shipped_plugin():
    admin = fresh_client()
    member = second_client()
    path = ROOT + "mediapipe"
    for method in (member.get, member.delete):
        assert method(path).status_code == 403
    assert member.post(path, json=CONSENT).status_code == 403
    assert admin.post(path, json={"confirm_run_code": False}).status_code == 422
    assert admin.post(path, json={**CONSENT, "url": "https://example.com/run.py"}).status_code == 422
    assert admin.post(ROOT + "comfyui", json=CONSENT).status_code == 404
    assert not connections(admin, "mediapipe")


def test_preflight_before_creation_repeat_reuses_connection_and_no_default_changed(monkeypatch):
    admin = fresh_client()
    member = second_client()
    path = ROOT + "apple-vision"
    calls = []

    def check(plugin_dir, entry, tool_name, input_payload, **kwargs):
        calls.append((Path(plugin_dir).name, entry, tool_name, input_payload))
        return runtime.ToolResult(output={"ready": True})

    monkeypatch.setattr(runtime, "execute_tool", check)
    for _ in range(2):
        r = admin.post(path, json=CONSENT)
        assert r.is_success, r.text
        assert until(lambda: admin.get(path).json()["state"] == "complete", timeout=3), admin.get(path).text
    assert calls == [("dev.mosael.apple-vision", "main.py", "check_environment", {})] * 2
    (item,) = connections(admin, "apple-vision")
    assert item["enabled"] and not item["pending_permissions"]
    assert admin.get(path).json()["result"]["instance_id"] == item["id"]
    assert not connections(member, "apple-vision")
    assert not any(row["current"] == item["id"] for row in admin.get("/api/settings/capabilities").json())


def test_copy_with_bad_digest_cannot_create_connection(monkeypatch, tmp_path):
    owner = fresh_client()
    monkeypatch.setattr(creative, "managed_root", lambda: tmp_path)
    monkeypatch.setattr(creative, "prepare_environment", lambda *_: tmp_path / "venv" / "python")
    monkeypatch.setattr(media_transfer, "download_to_path", lambda url, target, **kw: target.write_bytes(b"broken"))
    path = ROOT + "mediapipe"
    assert owner.post(path, json=CONSENT).is_success
    assert until(lambda: owner.get(path).json()["state"] == "failed", timeout=3)
    assert "SHA-256" in owner.get(path).json()["error"]
    assert not list(tmp_path.rglob("*.tflite"))
    assert not connections(owner, "mediapipe")


def test_cancel_stops_installation_before_preflight(monkeypatch, tmp_path):
    owner = fresh_client()
    monkeypatch.setattr(creative, "managed_root", lambda: tmp_path)
    started = threading.Event()
    released = threading.Event()

    def prepare(*args):
        scope = abort.current()
        assert scope
        scope.on_abort(released.set)
        started.set()
        assert released.wait(3)
        return tmp_path / "python"

    monkeypatch.setattr(creative, "prepare_environment", prepare)
    path = ROOT + "docling"
    try:
        assert owner.post(path, json=CONSENT).is_success and started.wait(1)
        assert owner.post(path, json=CONSENT).status_code == 409
        assert owner.delete(path).is_success
        assert released.wait(1)
        assert until(lambda: owner.get(path).json()["state"] == "cancelled")
    finally:
        released.set()
    assert not connections(owner, "docling")


def test_existing_manual_connection_is_not_reconfigured(monkeypatch, tmp_path):
    client = fresh_client()
    original = client.post(
        "/api/plugins/dev.mosael.mediapipe/instances",
        json={
            "config": {"PYTHON_EXECUTABLE": str(tmp_path / "mine"), "MODEL_FILE": str(tmp_path / "mine.tflite")},
        },
    )
    assert original.is_success, original.text
    before = connections(client, "mediapipe")
    attempted = []
    monkeypatch.setattr(creative, "managed_root", lambda: tmp_path)

    def refuse_install(*_args):
        attempted.append(True)
        raise AssertionError("should not install")

    monkeypatch.setattr(creative, "prepare_environment", refuse_install)
    path = ROOT + "mediapipe"
    response = client.post(path, json=CONSENT)
    assert response.is_success, response.text
    assert until(lambda: client.get(path).json()["state"] == "failed", timeout=3)
    assert not attempted
    assert connections(client, "mediapipe") == before


def test_failed_environment_check_never_grants_execution(monkeypatch):
    client = fresh_client()
    path = ROOT + "apple-vision"
    monkeypatch.setattr(runtime, "execute_tool", lambda *_args, **_kwargs: runtime.ToolResult(output={"ready": False}))
    assert client.post(path, json=CONSENT).is_success
    assert until(lambda: client.get(path).json()["state"] == "failed", timeout=3)
    assert not connections(client, "apple-vision")
