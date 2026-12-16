"""Controlled media script sandbox (ADR 0127): input staging, isolation wiring, output registration."""

from __future__ import annotations

import base64
from pathlib import Path
from uuid import uuid4

import pytest

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.security import mint_service_session
from app.db.models import User
from app.domain.media_script import container, sandbox
from tests.util import fresh_client, insert_asset

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class _FakeRuntime:
    name = "fake-media-runtime"

    def __init__(self) -> None:
        self.images: list[str] = []
        self.runs: list[dict] = []

    def available(self) -> bool:
        return True

    def ensure_image(self, image: str) -> None:
        self.images.append(image)

    def run(self, *, input_dir: Path, output_dir: Path, log: Path, image: str, command: str, timeout: float):
        self.runs.append({
            "input_dir": input_dir,
            "output_dir": output_dir,
            "image": image,
            "command": command,
            "timeout": timeout,
            "manifest": (input_dir / "inputs.json").read_text(encoding="utf-8"),
            "script": (input_dir / "script.py").read_text(encoding="utf-8"),
        })
        (output_dir / "output.png").write_bytes(PNG)
        log.write_text("fake run\n", encoding="utf-8")
        return container.RunResult(exit_code=0, output="fake run\n", truncated=False, timed_out=False, seconds=0.1)


@pytest.fixture
def media_script_env(monkeypatch):
    monkeypatch.setattr(settings, "media_script_image", "media:test")
    fake = _FakeRuntime()
    monkeypatch.setattr(container, "_RUNTIMES", (fake,))
    container.forget()
    yield fake
    container.forget()


def _asset(client, workspace_id: str) -> str:
    source = settings.media_dir / "test-media-script" / f"{uuid4().hex[:8]}.png"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(PNG)
    return insert_asset(
        workspace_id,
        kind="image",
        name="输入图",
        file_key=source.relative_to(settings.data_dir).as_posix(),
        media_info={"width": 1, "height": 1},
    )


def test_media_script_is_hidden_without_a_container_runtime(monkeypatch) -> None:
    monkeypatch.setattr(settings, "media_script_image", "")
    monkeypatch.setattr(container, "_RUNTIMES", ())
    container.forget()
    try:
        client = fresh_client()
        names = {tool["name"] for tool in client.get("/api/agent/tools").json()}
        assert "media_script" not in names
    finally:
        container.forget()


def test_media_script_defaults_to_the_bundled_image(monkeypatch) -> None:
    monkeypatch.setattr(settings, "media_script_image", "")
    fake = _FakeRuntime()
    monkeypatch.setattr(container, "_RUNTIMES", (fake,))
    container.forget()
    try:
        assert sandbox.image() == container.BUNDLED_IMAGE
        client = fresh_client()
        client.post("/api/workspaces", json={"name": "W"})
        assert "media_script" in {tool["name"] for tool in client.get("/api/agent/tools").json()}
        response = client.post(
            "/api/agent/tools/media_script",
            json={"arguments": {"script": "print(1)", "output_names": ["output.png"]}},
        )
        assert response.status_code == 200, response.text
        card = response.json()["result"]
        approved = client.post(f"/api/confirmations/{card['confirmation_id']}/approve", json={})
        assert approved.status_code == 200, approved.text
        assert fake.runs[-1]["image"] == container.BUNDLED_IMAGE
    finally:
        container.forget()


def test_media_script_stages_inputs_runs_in_sandbox_and_registers_outputs(media_script_env: _FakeRuntime) -> None:
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    asset_id = _asset(client, workspace)
    tool_names = {tool["name"] for tool in client.get("/api/agent/tools").json()}
    assert "media_script" in tool_names

    response = client.post(
        "/api/agent/tools/media_script",
        json={
            "arguments": {
                "script": "print('hello')",
                "asset_ids": [asset_id],
                "output_names": ["output.png"],
                "timeout_seconds": 15,
                "name": "测试脚本",
            }
        },
    )
    assert response.status_code == 200, response.text
    card = response.json()["result"]
    assert card["status"] == "pending"
    assert card["permission"] == "external"
    assert "脚本" in card["summary"]

    approved = client.post(f"/api/confirmations/{card['confirmation_id']}/approve", json={})
    assert approved.status_code == 200, approved.text
    result = approved.json()
    assert result["status"] == "executed", result.get("error")
    payload = result["result"]
    assert payload["exit_code"] == 0 and payload["timed_out"] is False
    assert payload["output_assets"][0]["path"] == "output.png"

    run = media_script_env.runs[-1]
    assert run["image"] == "media:test"
    assert run["command"] == "python -I /input/script.py"
    assert run["timeout"] == 15
    assert run["script"] == "print('hello')"
    assert asset_id in run["manifest"]
    assert "asset-0.png" in run["manifest"]
    output_asset = payload["output_assets"][0]["asset_id"]
    assert client.get(f"/api/assets/{output_asset}").status_code == 200

    # The run workspace stays for audit, and deleting the session clears it.
    assert (run["output_dir"].parent / "meta.json").is_file()


def test_deleting_the_session_removes_its_media_script_workspace(media_script_env: _FakeRuntime) -> None:
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    asset_id = _asset(client, workspace)
    session_id = client.post(
        "/api/agent/sessions",
        json={"workspace_id": workspace, "home": {"kind": "studio"}, "title": "脚本"},
    ).json()["id"]
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "tester").one()
        token = mint_service_session(db, user.id, agent_session_id=session_id)
    response = client.post(
        "/api/agent/tools/media_script",
        headers={"Authorization": f"Bearer {token}"},
        json={"arguments": {"script": "print(1)", "asset_ids": [asset_id], "output_names": ["output.png"]}},
    )
    assert response.status_code == 200, response.text
    card = response.json()["result"]
    approved = client.post(f"/api/confirmations/{card['confirmation_id']}/approve", json={})
    assert approved.status_code == 200, approved.text
    run_dir = media_script_env.runs[-1]["output_dir"].parent
    session_root = run_dir.parent
    assert session_root.is_dir()
    assert client.delete(f"/api/agent/sessions/{session_id}").status_code == 204
    assert not session_root.exists()


def test_media_script_rejects_unsafe_output_paths_and_bad_timeout(media_script_env: _FakeRuntime) -> None:
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})
    for arguments in (
        {"script": "print(1)", "output_names": ["../escape.png"]},
        {"script": "print(1)", "timeout_seconds": 0},
        {"script": "print(1)", "timeout_seconds": 9999},
    ):
        response = client.post("/api/agent/tools/media_script", json={"arguments": arguments})
        assert response.status_code == 200, response.text
        assert "error" in response.json(), response.json()


def test_bundled_image_is_built_locally_when_missing(monkeypatch) -> None:
    import subprocess

    runtime = container.DockerRuntime()
    runtime.executable = "docker"
    calls: list[list[str]] = []

    def fake_run(args, **kwargs):
        calls.append(list(args))
        return subprocess.CompletedProcess(args, 1 if len(calls) == 1 else 0, stdout="", stderr="")

    monkeypatch.setattr(container, "run_logged", fake_run)
    runtime.ensure_image(container.BUNDLED_IMAGE)
    assert calls[0][:4] == ["docker", "image", "inspect", "--format"]
    assert calls[1][0:3] == ["docker", "build", "--tag"]
    assert calls[1][3] == container.BUNDLED_IMAGE
