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
