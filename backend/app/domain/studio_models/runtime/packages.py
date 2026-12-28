"""Versioned, self-contained runtime packages. Model weights live outside this tree."""

from __future__ import annotations

import hashlib
import platform
import shutil
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path

import httpx

from app.core.child_process import spawn_to_file
from app.core.config import settings
from app.core.http_retry import RetryingClient
from app.core.interpreter import base_python
from app.domain.studio_models.runtime.control import Operation, RuntimeFailure, child_env, terminate

LLAMA = "llama.cpp"
MLX = "mlx"
LLAMA_BUILD = "b13368"
MLX_VERSION = "0.32.2"
# Per-file SHA-256 and bytes from the official ggml-org/llama.cpp GitHub Release.
# CPU builds run on machines with no discrete GPU. The macOS package includes Metal.
LLAMA_BUILDS = {
    "macos-arm64": ("615d610946ca893197d29d6fe4fced29db4a65aafc06c6883617902cdf8b066c", 17629551),
    "ubuntu-arm64": ("d8d87879ea308f4f3e6bfcd2ed2b913e39da20d1da890958607be6aa51494580", 19904357),
    "ubuntu-x64": ("20bc773e5520fd593df1cd7f51d9845f4b7e565296fbda940db739727358ba83", 24501903),
    "win-cpu-arm64": ("657c75770f99e64ad1be8714244af0889e68fa77cb12fc080867e497286c7598", 15285060),
    "win-cpu-x64": ("6ddc1b22f4d41c191097cb1474e6ccc64d76f006c2b178cb04c61e64cddc103f", 27446602),
}


def platform_key() -> str:
    os_name = {"Darwin": "macos", "Windows": "win-cpu", "Linux": "ubuntu"}.get(platform.system())
    machine = platform.machine().lower()
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "amd64": "x64"}.get(machine)
    return f"{os_name}-{arch}" if os_name and arch else ""


def unsupported_reason(engine: str) -> str:
    if engine == MLX:
        if platform_key() != "macos-arm64":
            return "MLX requires an Apple silicon Mac."
        if not base_python():
            return "A Python interpreter is required to install MLX."
    elif engine == LLAMA:
        if platform_key() not in LLAMA_BUILDS:
            return "No verified llama.cpp package is available for this OS and CPU."
    else:
        raise RuntimeFailure("Unsupported runtime.")
    return ""


def version(engine: str) -> str:
    return LLAMA_BUILD if engine == LLAMA else MLX_VERSION


def folder(engine: str) -> Path:
    if engine not in (LLAMA, MLX):
        raise RuntimeFailure("Unsupported runtime.")
    target = (
        settings.data_dir.resolve() / "studio_models" / "runtimes" / engine / (version(engine) + "-" + platform_key())
    )
    if target.resolve() != target:
        raise RuntimeFailure("The runtime directory cannot contain links.")
    return target


def executable(engine: str, root: Path | None = None) -> Path:
    root = root or folder(engine)
    if engine == MLX:
        return root / "bin" / "python"
    return root / ("llama-server.exe" if platform_key().startswith("win-") else "llama-server")


def installed(engine: str) -> bool:
    try:
        root = folder(engine)
        marker = root / ".verified"
        exe = executable(engine, root)
        if engine == LLAMA and not exe.resolve().is_relative_to(root):
            return False
        return (
            exe.is_file()
            and not marker.is_symlink()
            and marker.is_file()
            and marker.stat().st_size < 128
            and marker.read_text(encoding="utf-8") == version(engine)
        )
    except RuntimeFailure, OSError, UnicodeError:
        return False


def _download(path: Path, op: Operation) -> None:
    key = platform_key()
    checksum, size = LLAMA_BUILDS[key]
    name = f"llama-{LLAMA_BUILD}-bin-{key}{''.join(path.suffixes)}"
    url = f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_BUILD}/{name}"
    digest = hashlib.sha256()
    op.report("engine_download", 0, size)
    with RetryingClient(timeout=45, follow_redirects=True) as client, client.stream("GET", url) as response:
        response.raise_for_status()
        with path.open("xb") as handle:
            for chunk in response.iter_bytes(256 * 1024):
                if handle.tell() + len(chunk) > size:
                    raise RuntimeFailure("Engine download is larger than the published package.")
                handle.write(chunk)
                digest.update(chunk)
                op.report("engine_download", handle.tell(), size)
    if path.stat().st_size != size or digest.hexdigest() != checksum:
        raise RuntimeFailure("Engine package checksum mismatch.")


def unpack(archive: Path, stage: Path) -> None:
    """Only a digest-checked archive reaches here. Keep platform dylib links inside its root."""
    try:
        if archive.suffix == ".zip":
            with zipfile.ZipFile(archive) as source:
                for item in source.infolist():
                    if not (stage / item.filename).resolve().is_relative_to(stage.resolve()):
                        raise RuntimeFailure("Unsafe engine archive entry.")
                source.extractall(stage)
        else:
            with tarfile.open(archive, "r:gz") as source:
                source.extractall(stage, filter="data")
    except (tarfile.TarError, zipfile.BadZipFile, ValueError) as exc:
        raise RuntimeFailure("Invalid runtime archive.") from exc


def _checked(args: list[str], cwd: Path, op: Operation, *, timeout: int = 60, install: bool = False) -> None:
    op.check()
    deadline = time.monotonic() + timeout
    with tempfile.TemporaryFile() as log:
        process = spawn_to_file(args, log=log, cwd=str(cwd), env=child_env(install=install))
        try:
            while process.poll() is None:
                op.check()
                if time.monotonic() >= deadline:
                    raise RuntimeFailure("Runtime setup timed out.")
                time.sleep(0.15)
            if process.returncode:
                raise RuntimeFailure("Runtime dependency setup failed." if install else "Runtime self-check failed.")
        finally:
            terminate(process)


def check_build(engine: str, stage: Path, op: Operation) -> None:
    args = [str(executable(engine, stage))]
    if engine == MLX:
        args.extend(
            ["-I", "-c", "from mlx_lm.server import APIHandler, LRUPromptCache, ModelProvider, ResponseGenerator"]
        )
    else:
        args.append("--version")
    _checked(args, stage, op)


def _install_mlx(stage: Path, op: Operation) -> None:
    op.report("engine_environment")
    _checked([base_python(), "-I", "-m", "venv", str(stage)], stage.parent, op, install=True)
    op.report("engine_dependencies")
    _checked(
        [
            str(executable(MLX, stage)),
            "-I",
            "-m",
            "pip",
            "--isolated",
            "--disable-pip-version-check",
            "install",
            "--only-binary=:all:",
            "--index-url",
            "https://pypi.org/simple",
            f"mlx-lm=={MLX_VERSION}",
        ],
        stage,
        op,
        timeout=1200,
        install=True,
    )


def provision(engine: str, op: Operation) -> None:
    if reason := unsupported_reason(engine):
        raise RuntimeFailure(reason)
    destination = folder(engine)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(destination.parent).free < (1024 if engine == MLX else 300) * 1024**2:
        raise RuntimeFailure("Not enough free space for the runtime.")
    try:
        with tempfile.TemporaryDirectory(prefix=".install-", dir=destination.parent) as tmp:
            stage = Path(tmp) / "package"
            if engine == LLAMA:
                archive = Path(tmp) / ("engine.zip" if platform_key().startswith("win-") else "engine.tar.gz")
                _download(archive, op)
                op.report("engine_unpack")
                unpack(archive, stage)
                servers = list(stage.rglob(executable(engine).name))
                if len(servers) != 1:
                    raise RuntimeFailure("Runtime package does not contain a unique server.")
                stage = servers[0].parent
            else:
                _install_mlx(stage, op)
            op.report("engine_verify")
            check_build(engine, stage, op)
            op.check()
            (stage / ".verified").write_text(version(engine), encoding="utf-8")
            if destination.exists():
                destination.rename(Path(tmp) / "incomplete")
            stage.rename(destination)
    except (OSError, httpx.HTTPError) as exc:
        raise RuntimeFailure(
            "Runtime installation failed. Check the network, permissions and available space."
        ) from exc
