"""Managed local model engines. Tests use isolated directories and no network except loopback."""

from __future__ import annotations

import hashlib
import io
import json
import socket
import sys
import tarfile
import threading
import zipfile
from contextlib import contextmanager
from urllib import parse

import httpx
import pytest

from app.core.config import settings
from app.core.http_retry import RetryingClient
from app.domain.studio_models import runtime
from app.domain.studio_models.runtime import packages


ALIAS = "ms-" + "a" * 20


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "local_desktop", True)
    monkeypatch.setattr(packages, "platform_key", lambda: "ubuntu-x64")
    yield
    runtime.shutdown()


def _archive(name="llama-test/llama-server"):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        member = tarfile.TarInfo(name)
        content = b"test executable"
        member.mode = 0o755
        member.size = len(content)
        archive.addfile(member, io.BytesIO(content))
    return buffer.getvalue()


def _source(monkeypatch, data, *, corrupt=False):
    sha = hashlib.sha256(data).hexdigest()
    monkeypatch.setattr(
        packages,
        "LLAMA_BUILDS",
        {
            "ubuntu-x64": ("0" * 64 if corrupt else sha, len(data)),
        },
    )

    @contextmanager
    def stream(self, method, url, **kwargs):
        assert url.startswith("https://github.com/ggml-org/llama.cpp/releases/download/")
        yield httpx.Response(200, request=httpx.Request(method, url), content=data)

    monkeypatch.setattr(packages.RetryingClient, "stream", stream)
    monkeypatch.setattr(packages, "check_build", lambda *args: None)


def test_install_is_verified_atomic_and_idempotent(monkeypatch):
    events = []
    _source(monkeypatch, _archive(), corrupt=True)
    with pytest.raises(runtime.RuntimeFailure, match="checksum"):
        runtime.install("llama.cpp")
    assert not runtime.status("llama.cpp")["installed"]
    _source(monkeypatch, _archive())
    result = runtime.install("llama.cpp", progress=lambda *a: events.append(a))
    assert result["installed"] and not result["running"] and events
    _source(monkeypatch, _archive(), corrupt=True)
    assert runtime.install("llama.cpp")["installed"]
    assert runtime.uninstall("llama.cpp")
    assert not runtime.status("llama.cpp")["installed"]
    assert not runtime.uninstall("llama.cpp")


@pytest.mark.parametrize("kind", ["tar", "zip"])
def test_archive_may_not_escape_engine_root(tmp_path, kind):
    folder = tmp_path / "stage"
    folder.mkdir()
    archive = tmp_path / ("package.zip" if kind == "zip" else "package.tar.gz")
    if kind == "zip":
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("../escaped", b"bad")
    else:
        archive.write_bytes(_archive("../escaped"))
    with pytest.raises(runtime.RuntimeFailure):
        packages.unpack(archive, folder)
    assert not (tmp_path / "escaped").exists()


def test_platform_and_model_validation_are_before_download(tmp_path, monkeypatch):
    monkeypatch.setattr(packages, "provision", lambda *a: pytest.fail("should not provision"))
    assert not runtime.status("mlx")["supported"]
    with pytest.raises(runtime.RuntimeFailure):
        runtime.install("mlx")
    with pytest.raises(runtime.RuntimeFailure):
        runtime.uninstall("../../outside")
    model = tmp_path / "image.gguf"
    model.write_bytes(b"not gguf")
    with pytest.raises(runtime.RuntimeFailure, match="GGUF"):
        runtime.start("llama.cpp", model, model_id=ALIAS)
    model.write_bytes(b"GGUF" + bytes(64))
    with pytest.raises(runtime.RuntimeFailure):
        runtime.start("llama.cpp", model, model_id="../invalid")
    with pytest.raises(runtime.RuntimeFailure, match="installed"):
        runtime.start("llama.cpp", model, model_id=ALIAS, install_if_missing=False)
    with pytest.raises(runtime.RuntimeFailure, match="ancel"):
        runtime.start("llama.cpp", model, model_id=ALIAS, cancelled=lambda: True)
    assert model.is_file()


def test_mlx_requires_an_offline_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(packages, "platform_key", lambda: "macos-arm64")
    monkeypatch.setattr(packages, "provision", lambda *a: pytest.fail("should not provision"))
    (tmp_path / "config.json").write_text("{}")
    (tmp_path / "tokenizer.json").write_text("{}")
    with pytest.raises(runtime.RuntimeFailure, match="safetensors"):
        runtime.start("mlx", tmp_path, model_id=ALIAS)
    (tmp_path / "model.safetensors").write_bytes(b"abc")
    (tmp_path / "model.safetensors.index.json").write_text(json.dumps({"weight_map": {"w": "missing.safetensors"}}))
    with pytest.raises(runtime.RuntimeFailure, match="shard"):
        runtime.start("mlx", tmp_path, model_id=ALIAS)


def test_install_and_uninstall_do_not_follow_a_link_out_of_the_runtime_tree(tmp_path, monkeypatch):
    _source(monkeypatch, _archive())
    managed = tmp_path / "studio_models"
    managed.mkdir()
    outside = tmp_path / "documents"
    outside.mkdir()
    try:
        (managed / "runtimes").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Cannot create a directory symlink.")
    victim = outside / "llama.cpp" / f"{packages.LLAMA_BUILD}-ubuntu-x64"
    victim.mkdir(parents=True)
    (victim / "project.txt").touch()
    with pytest.raises(runtime.RuntimeFailure, match="directory"):
        runtime.install("llama.cpp")
    with pytest.raises(runtime.RuntimeFailure, match="directory"):
        runtime.uninstall("llama.cpp")
    assert (victim / "project.txt").exists()


def test_concurrent_install_can_be_inspected_and_cancelled(monkeypatch):
    _source(monkeypatch, _archive())
    entered = threading.Event()
    cancelled = threading.Event()
    errors = []

    def progress(stage, done, total):
        if stage == "engine_verify":
            entered.set()
            assert cancelled.wait(timeout=10)

    def install():
        try:
            runtime.install("llama.cpp", progress=progress, cancelled=cancelled.is_set)
        except runtime.RuntimeFailure as exc:
            errors.append(str(exc))

    thread = threading.Thread(target=install)
    thread.start()
    try:
        assert entered.wait(timeout=5)
        assert not runtime.status("llama.cpp")["installed"]
        with pytest.raises(runtime.RuntimeFailure, match="progress"):
            runtime.uninstall("llama.cpp")
    finally:
        cancelled.set()
        thread.join(timeout=5)
    assert errors == ["Cancelled"]
    assert not runtime.status("llama.cpp")["installed"]
    assert not list(packages.folder("llama.cpp").parent.iterdir())
    assert runtime.install("llama.cpp")["installed"]


def test_engine_size_accommodates_mosael_tools_and_arguments_omit_credentials(tmp_path):
    args = runtime.server.command("llama.cpp", tmp_path / "sample.gguf", ALIAS, 12345)
    assert args[args.index("--ctx-size") + 1] == "16384"
    assert args[args.index("--parallel") + 1] == "1"
    assert args[args.index("--host") + 1] == "127.0.0.1"
    assert "--offline" in args and "--no-agent" in args and "--no-webui" in args
    assert "--api-key" not in args


def test_chat_template_defaults_match_the_agent_without_thinking(tmp_path):
    llama = runtime.server.command("llama.cpp", tmp_path / "model.gguf", ALIAS, 12345)
    mlx = runtime.server.command("mlx", tmp_path / "model", ALIAS, 12345)
    options = json.loads(llama[llama.index("--chat-template-kwargs") + 1])
    assert options == {"enable_thinking": False}
    assert json.loads(mlx[-1]) == options


def test_mlx_dead_generation_thread_exits_instead_of_leaving_an_http_server(monkeypatch, tmp_path):
    """mlx-lm catches a model load error in its generation thread. HTTP can outlive it."""
    monkeypatch.setattr(packages, "platform_key", lambda: "macos-arm64")
    monkeypatch.setattr(packages, "base_python", lambda: sys.executable)
    monkeypatch.setattr(packages, "installed", lambda *a: True)
    monkeypatch.setattr(runtime.server, "START_TIMEOUT", 4)
    packages.folder("mlx").mkdir(parents=True)
    (tmp_path / "config.json").write_text("{}")
    (tmp_path / "tokenizer.json").write_text("{}")
    (tmp_path / "model.safetensors").touch()
    fake = tmp_path / "mlx_lm"
    fake.mkdir()
    (fake / "__init__.py").touch()
    (fake / "server.py").write_text(
        """
from http.server import BaseHTTPRequestHandler
class ModelProvider:
    model = None
    def __init__(self, config): pass
class ResponseGenerator:
    is_healthy = False
    def __init__(self, provider, cache):
        self.model_provider = provider
LRUPromptCache = int
class APIHandler(BaseHTTPRequestHandler):
    def __init__(self, generator, *args):
        self.response_generator = generator
        super().__init__(*args)
    def _set_completion_headers(self, status):
        self.send_response(status)
"""
    )
    build_command = runtime.server.command

    def command(*args):
        argv = build_command(*args)
        argv[0] = sys.executable
        argv[3] = f"import sys; sys.path.insert(0, {str(tmp_path)!r})\n" + argv[3]
        return argv

    monkeypatch.setattr(runtime.server, "command", command)
    # The worker may close its socket while the first status request is in flight.
    with pytest.raises(runtime.RuntimeFailure, match="exited|readiness"):
        runtime.start("mlx", tmp_path, model_id=ALIAS, install_if_missing=False)
    assert not runtime.status("mlx")["running"]


_SERVER = r"""
import json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
port, alias = sys.argv[1:]
assert not os.getenv("MOSAEL_TEST_PRIVATE")
assert os.getenv("HF_HUB_OFFLINE") == "1"
key = os.environ["LLAMA_API_KEY"]
class Handler(BaseHTTPRequestHandler):
    def reply(self, response):
        ok = self.headers.get("Authorization") == "Bearer " + key
        self.send_response(200 if ok else 401)
        self.end_headers()
        self.wfile.write(json.dumps(response if ok else {}).encode())
    def do_GET(self):
        assert self.path == "/v1/models"
        self.reply({"data":[{"id":alias,"meta":{"n_ctx":8192}}]})
    def do_POST(self):
        assert self.path == "/v1/chat/completions"
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert data["model"] == alias
        self.reply({"choices":[{"message":{"role":"assistant","content":"OK"}}]})
HTTPServer(("127.0.0.1",int(port)),Handler).serve_forever()
"""


def test_start_probe_reuse_switch_and_shutdown(monkeypatch, tmp_path):
    _source(monkeypatch, _archive())
    monkeypatch.setenv("MOSAEL_TEST_PRIVATE", "do-not-pass")
    monkeypatch.setattr(
        runtime.server,
        "command",
        lambda engine, path, alias, port: [sys.executable, "-I", "-c", _SERVER, str(port), alias],
    )
    model = tmp_path / "sample.gguf"
    model.write_bytes(b"GGUF" + bytes(64))
    first = runtime.start("llama.cpp", model, model_id=ALIAS)
    assert first["context_window"] == 8192
    assert first["running"] and first["model_id"] == ALIAS and first["api_key"]
    assert first["base_url"].startswith("http://127.0.0.1:")
    assert runtime.status("llama.cpp") == first
    assert runtime.start("llama.cpp", model, model_id=ALIAS) == first
    with RetryingClient(trust_env=False, max_retries=0) as client:
        assert client.get(first["base_url"] + "/models").status_code == 401
    second = runtime.start("llama.cpp", model, model_id="ms-" + "b" * 20)
    assert second["api_key"] != first["api_key"]
    assert not runtime.stop("llama.cpp", model_id=ALIAS)
    runtime.shutdown()
    assert not runtime.status("llama.cpp")["running"]
    assert not runtime.status("llama.cpp")["api_key"]
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", parse.urlsplit(second["base_url"]).port), timeout=1)
    assert runtime.uninstall("llama.cpp")
    assert model.is_file()


def test_bad_start_keeps_credentials_out_of_errors_and_cleans_process(monkeypatch, tmp_path):
    _source(monkeypatch, _archive())
    model = tmp_path / "sample.gguf"
    model.write_bytes(b"GGUF" + bytes(64))
    monkeypatch.setattr(
        runtime.server, "command", lambda *args: [sys.executable, "-I", "-c", "raise SystemExit('do-not-echo')"]
    )
    with pytest.raises(runtime.RuntimeFailure) as exc:
        runtime.start("llama.cpp", model, model_id=ALIAS)
    assert "do-not-echo" not in str(exc.value)
    assert not runtime.status("llama.cpp")["running"]


def test_unexpected_server_alias_is_not_ready(monkeypatch, tmp_path):
    _source(monkeypatch, _archive())
    model = tmp_path / "sample.gguf"
    model.write_bytes(b"GGUF" + bytes(64))
    monkeypatch.setattr(
        runtime.server,
        "command",
        lambda engine, path, alias, port: [sys.executable, "-I", "-c", _SERVER, str(port), "wrong-model"],
    )
    with pytest.raises(runtime.RuntimeFailure, match="selected model"):
        runtime.start("llama.cpp", model, model_id=ALIAS)
    assert not runtime.status("llama.cpp")["running"]
    assert not runtime.status("llama.cpp")["api_key"]


def test_switch_rejects_invalid_input_and_can_restart_previous_model_offline(monkeypatch, tmp_path):
    _source(monkeypatch, _archive())
    model = tmp_path / "working.gguf"
    model.write_bytes(b"GGUF" + bytes(64))
    candidate = tmp_path / "candidate.gguf"
    other = "ms-" + "b" * 20

    def command(engine, path, alias, port):
        if path == candidate.resolve():
            return [sys.executable, "-I", "-c", "raise SystemExit(1)"]
        return [sys.executable, "-I", "-c", _SERVER, str(port), alias]

    monkeypatch.setattr(runtime.server, "command", command)
    previous = runtime.start("llama.cpp", model, model_id=ALIAS)
    candidate.write_bytes(b"not a GGUF file")
    with pytest.raises(runtime.RuntimeFailure, match="GGUF"):
        runtime.start("llama.cpp", candidate, model_id=other)
    assert runtime.status("llama.cpp") == previous

    candidate.write_bytes(b"GGUF" + bytes(64))
    with pytest.raises(runtime.RuntimeFailure, match="exited"):
        runtime.start("llama.cpp", candidate, model_id=other)
    failed = runtime.status("llama.cpp")
    assert failed["installed"] and not failed["running"]
    assert not failed["api_key"] and not failed["base_url"]
    monkeypatch.setattr(packages, "provision", lambda *a: pytest.fail("unexpected reinstall"))
    restored = runtime.start("llama.cpp", model, model_id=ALIAS, install_if_missing=False)
    assert restored["running"] and restored["model_id"] == ALIAS
    assert restored["api_key"] != previous["api_key"]
