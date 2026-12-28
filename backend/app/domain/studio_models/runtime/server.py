"""Start and probe only a loopback process spawned by this backend."""

from __future__ import annotations

import json
import os
import re
import secrets
import socket
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from app.core.child_process import spawn_to_file
from app.core.http_retry import RetryingClient
from app.domain.studio_models.runtime import mlx_worker, packages
from app.domain.studio_models.runtime.control import Operation, RuntimeFailure, child_env, terminate

START_TIMEOUT = 180
# llama.cpp also caps the slot at the model's training context. Keep enough
# room for Studio's agent tools without reserving an entire long-context KV cache.
CONTEXT_LIMIT = 16_384
# Match Studio's default chat profile. Templates such as Qwen3 opt into
# reasoning by default and can spend the entire reply budget before a tool result.
CHAT_TEMPLATE_OPTIONS = json.dumps({"enable_thinking": False})


def validate_model(engine: str, model_path: str | Path, model_id: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", model_id):
        raise RuntimeFailure("Invalid model ID.")
    path = Path(model_path)
    if not path.is_absolute() or not path.exists():
        raise RuntimeFailure("Select an existing local model.")
    path = path.resolve()
    if engine == packages.LLAMA:
        if not path.is_file() or path.suffix.lower() != ".gguf" or path.name.lower().startswith("mmproj"):
            raise RuntimeFailure("Select a GGUF model file.")
        with path.open("rb") as source:
            if source.read(4) != b"GGUF":
                raise RuntimeFailure("Invalid GGUF header.")
        return path
    if not path.is_dir() or not (path / "config.json").is_file():
        raise RuntimeFailure("MLX requires a directory with config.json.")
    if not any((path / name).is_file() for name in ("tokenizer.json", "tokenizer.model")):
        raise RuntimeFailure("The local MLX tokenizer is missing.")
    if not any(file.is_file() for file in path.glob("*.safetensors")):
        raise RuntimeFailure("The local MLX model needs safetensors weights.")
    index = path / "model.safetensors.index.json"
    if index.is_file():
        try:
            if index.stat().st_size > 16 * 1024**2:
                raise ValueError("oversize index")
            files = json.loads(index.read_text(encoding="utf-8"))["weight_map"].values()
            if not files or not all(
                Path(name).name == name and name.endswith(".safetensors") and (path / name).is_file()
                for name in set(files)
            ):
                raise RuntimeFailure("Missing or invalid MLX weight shard.")
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise RuntimeFailure("Invalid safetensors index.") from exc
    return path


def command(engine: str, path: Path, alias: str, port: int) -> list[str]:
    binary = str(packages.executable(engine))
    if engine == packages.MLX:
        return [binary, "-I", "-c", mlx_worker.SOURCE, str(path), alias, str(port), CHAT_TEMPLATE_OPTIONS]
    return [
        binary,
        "--model",
        str(path),
        "--alias",
        alias,
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--parallel",
        "1",
        "--ctx-size",
        str(CONTEXT_LIMIT),
        "--chat-template-kwargs",
        CHAT_TEMPLATE_OPTIONS,
        "--no-webui",
        "--no-agent",
        "--no-slots",
        "--no-mmproj",
        "--offline",
        "--cache-ram",
        "256",
    ]


def _port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@dataclass
class Server:
    process: subprocess.Popen
    path: Path
    model_id: str
    base_url: str
    api_key: str = field(repr=False)
    context_window: int = CONTEXT_LIMIT

    def alive(self) -> bool:
        return self.process.poll() is None

    def close(self) -> None:
        terminate(self.process)

    def probe(self, op: Operation) -> None:
        # A port alone proves nothing. Require the advertised alias and a completed
        # chat request using a fixed harmless input, never the user's draft.
        deadline = time.monotonic() + START_TIMEOUT
        headers = {"Authorization": "Bearer " + self.api_key}
        with RetryingClient(max_retries=0, trust_env=False, follow_redirects=False, headers=headers) as client:
            while True:
                op.check()
                if not self.alive():
                    raise RuntimeFailure("Engine exited while loading. Check model compatibility and free memory.")
                if time.monotonic() >= deadline:
                    raise RuntimeFailure("Timed out waiting for the local model.")
                try:
                    models = client.get(self.base_url + "/models", timeout=1)
                    if models.status_code == 200:
                        entries = {item["id"]: item for item in models.json()["data"]}
                        if self.model_id not in entries:
                            raise RuntimeFailure("The local server did not advertise the selected model.")
                        size = entries[self.model_id].get("meta", {}).get("n_ctx")
                        if type(size) is int and size > 0:
                            self.context_window = min(CONTEXT_LIMIT, size)
                        break
                    if models.status_code != 503:
                        raise RuntimeFailure("The local engine rejected the startup check.")
                except httpx.ConnectError, httpx.TimeoutException:
                    pass
                time.sleep(0.2)
            op.report("engine_probe")
            result = client.post(
                self.base_url + "/chat/completions",
                json={
                    "model": self.model_id,
                    "messages": [{"role": "user", "content": "Hi"}],
                    "max_tokens": 1,
                    "stream": False,
                },
                timeout=60,
            )
            if result.status_code != 200 or not result.json()["choices"][0].get("message"):
                raise RuntimeFailure("Model failed its local chat check.")
            op.check()


def launch(engine: str, model: Path, alias: str, op: Operation) -> Server:
    op.report("engine_start")
    port = _port()
    key = secrets.token_urlsafe(32)
    env = child_env()
    env["HF_HOME"] = str(packages.folder(engine) / "hf-cache")
    env["LLAMA_API_KEY" if engine == packages.LLAMA else "MOSAEL_MLX_KEY"] = key
    with open(os.devnull, "wb") as log:
        process = spawn_to_file(command(engine, model, alias, port), log=log, cwd=str(packages.folder(engine)), env=env)
    server = Server(process, model, alias, f"http://127.0.0.1:{port}/v1", key)
    ready = False
    try:
        server.probe(op)
        ready = True
        return server
    except (httpx.HTTPError, KeyError, IndexError, ValueError, AttributeError, TypeError) as exc:
        raise RuntimeFailure("Local chat server failed its readiness check.") from exc
    finally:
        if not ready:
            server.close()
