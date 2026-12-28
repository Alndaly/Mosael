"""Desktop service starts are driven through the API with fake processes and loopback responses."""

import socket
import subprocess
from types import SimpleNamespace

import httpx
import pytest

from app.core.config import settings
from app.domain.providers import studio_services
from app.domain.studio_models.runtime import external
from app.domain.studio_models.runtime.control import RuntimeFailure
from tests.util import fresh_client, second_client

ROOT = "/api/studio/models"


@pytest.mark.parametrize("reason, allowed", [(ConnectionRefusedError, True), (PermissionError, False)])
def test_only_refused_connections_allow_a_new_server(monkeypatch, reason, allowed):
    def fail(address, *args, **kwargs):
        assert address == ("127.0.0.1", 11434)
        raise reason()

    monkeypatch.setattr(settings, "local_desktop", True)
    monkeypatch.setattr(external, "available", lambda vendor: True)
    monkeypatch.setattr(socket, "create_connection", fail)
    row = studio_services._probe(studio_services._SERVICES["ollama"])
    assert row["can_start"] is allowed


@pytest.fixture
def desktop(monkeypatch, tmp_path):
    client = fresh_client()
    monkeypatch.setattr(settings, "local_desktop", True)
    monkeypatch.setenv("MOSAEL_SECRET_KEY", "must-not-propagate")
    monkeypatch.setenv("OLLAMA_HOST", "0.0.0.0:8888")
    monkeypatch.setenv("LMS_SERVER_HOST", "0.0.0.0")
    installed = {}
    for vendor in ("ollama", "lmstudio"):
        path = tmp_path / (vendor + ".exe")
        path.touch(mode=0o700)
        installed[vendor] = path
    monkeypatch.setattr(external, "_candidates", lambda vendor: [installed[vendor]])
    monkeypatch.setattr(external, "_launchers", {v: external._Launcher() for v in installed})
    state = SimpleNamespace(online={}, calls=[], closed=[], installed=installed, client=client)

    def respond(self, request, **kwargs):
        assert request.url.host == "127.0.0.1"
        if request.url.port not in state.online:
            raise httpx.ConnectError("offline", request=request) from ConnectionRefusedError()
        return httpx.Response(state.online[request.url.port], request=request, json={"models": []})

    def serve(args, **kwargs):
        state.calls.append((args, kwargs["env"]))
        if args[0] == str(installed["ollama"]):
            state.online[11434] = 200
            return SimpleNamespace(poll=lambda: None)
        state.online[1234] = 200
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(studio_services.RetryingClient, "send", respond)
    monkeypatch.setattr(external, "spawn_to_file", serve)
    monkeypatch.setattr(external, "run_bounded", serve)
    monkeypatch.setattr(external, "terminate", state.closed.append)
    return state


def test_only_a_desktop_admin_can_start_installed_and_stopped_services(desktop, monkeypatch):
    client = desktop.client
    url = ROOT + "/services/ollama/start"
    assert second_client().post(url).status_code == 403
    for vendor in ("vllm", "other"):
        assert client.post(f"{ROOT}/services/{vendor}/start").status_code == 422
    desktop.installed["lmstudio"].unlink()
    rows = client.get(ROOT + "/discover").json()
    assert [s["vendor"] for s in rows if s["can_start"]] == ["ollama"]
    assert client.post(ROOT + "/services/lmstudio/start").status_code == 422
    monkeypatch.setattr(settings, "local_desktop", False)
    for language, message in (
        ("zh-CN", "请在 Mosael 桌面端启动本机服务。"),
        ("en-US", "Starting a local service requires the desktop app."),
    ):
        response = client.post(url, headers={"Accept-Language": language})
        assert response.status_code == 403
        assert response.json()["detail"] == message
    assert not any(s["can_start"] for s in client.get(ROOT + "/discover").json())
    assert not desktop.calls


def test_fixed_loopback_commands_check_readiness_and_do_not_adopt_existing_services(desktop):
    for vendor in ("ollama", "lmstudio"):
        url = f"{ROOT}/services/{vendor}/start"
        response = desktop.client.post(url, json={"command": "other", "port": 8888})
        assert response.is_success, response.text
        row = response.json()
        assert row["status"] == "ready" and not row["can_start"]
        assert desktop.client.post(url).json() == row
    (ollama, env), (lms, lms_env) = desktop.calls
    assert ollama == [str(desktop.installed["ollama"]), "serve"]
    assert env["OLLAMA_HOST"] == "127.0.0.1:11434"
    assert lms == [str(desktop.installed["lmstudio"]), "server", "start", "--bind", "127.0.0.1", "--port", "1234"]
    assert "MOSAEL_SECRET_KEY" not in env | lms_env
    assert "LMS_SERVER_HOST" not in lms_env
    owned = external._launchers["ollama"].owned
    external.shutdown()
    assert desktop.closed == [owned]


def test_conflicting_port_and_concurrent_starts_never_spawn_a_second_process(desktop):
    url = ROOT + "/services/ollama/start"
    with external._launchers["ollama"].lock:
        assert desktop.client.post(url).status_code == 422
    desktop.online[11434] = 404
    assert desktop.client.post(url).status_code == 422
    assert not desktop.calls


def test_start_timeout_cleans_up_only_the_new_child(desktop, monkeypatch):
    monkeypatch.setattr(external, "_START_TIMEOUT", 0)
    with pytest.raises(RuntimeFailure, match="in time"):
        studio_services.start_service("ollama")
    assert len(desktop.calls) == len(desktop.closed) == 1
    assert external._launchers["ollama"].owned is None


def test_failed_cli_does_not_forward_its_output_or_leak_installation_paths(desktop, monkeypatch):
    def fail(args, **kwargs):
        return subprocess.CompletedProcess(args, 1, stderr=b"sensitive diagnostic")

    monkeypatch.setattr(external, "run_bounded", fail)
    response = desktop.client.post(ROOT + "/services/lmstudio/start")
    assert response.status_code == 422 and "LM Studio" in response.text
    assert "sensitive" not in response.text and str(desktop.installed["lmstudio"]) not in response.text
