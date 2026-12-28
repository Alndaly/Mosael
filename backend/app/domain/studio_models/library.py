"""Owner-scoped model records. A local import is a reference, never a file owned by Studio."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import threading
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from app.core.config import settings
from app.domain.studio_models import hub, runtime, tasks
from app.domain.studio_models.hub.contracts import HubError, Plan
from app.domain.studio_models.runtime.control import RuntimeFailure

GIB = 1024**3
ENGINES = ("llama.cpp", "mlx")
_transitions: set[tuple[str, str]] = set()
_lock = threading.Lock()


@contextmanager
def _transition(owner: str, key: str) -> Generator[None]:
    """Reserve one entry until submission or release. A submitted task keeps it busy afterwards."""
    identity = (owner, key)
    with _lock:
        if identity in _transitions:
            raise tasks.TaskError("Another operation on this model is in progress.")
        _transitions.add(identity)
    try:
        if (tasks.get(owner, key) or {}).get("state") in tasks.ACTIVE:
            raise tasks.TaskError("Cancel the installation first.")
        yield
    finally:
        with _lock:
            _transitions.remove(identity)


def _ram() -> int:
    if os.name == "nt":
        import ctypes

        # MEMORYSTATUSEX starts with two DWORDs and seven 64-bit byte counts.
        memory = (ctypes.c_ulonglong * 8)()
        memory[0] = ctypes.sizeof(memory)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
            return int(memory[1])
        return 0
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except ValueError, OSError:
        return 0


def _root(owner: str) -> Path:
    scope = hashlib.sha256(owner.encode()).hexdigest()[:24]
    return settings.data_dir / "studio_models" / "library" / scope


def machine() -> dict:
    return {
        "os": platform.system(),
        "arch": platform.machine(),
        "memory": _ram(),
        "cores": os.cpu_count() or 1,
        "free": shutil.disk_usage(settings.data_dir).free,
    }


def _key(owner: str, source: str, repo: str, revision: str, file: str) -> str:
    identity = json.dumps([owner, source, repo, revision, file]).encode()
    return "ms-" + hashlib.sha256(identity).hexdigest()[:20]


@dataclass(frozen=True)
class Entry:
    key: str
    name: str
    source: str
    repo: str
    revision: str
    file: str
    engine: str
    size: int
    files: int

    @property
    def managed(self) -> bool:
        return self.source != "local"

    def public(self, owner: str) -> dict:
        directory = _root(owner) / self.key
        ready = (directory / "ready").is_file()
        path = Path(self.file) if not self.managed else directory / "weights" / self.file
        state = runtime.status(self.engine)
        running = state.get("running") and state.get("model_id") == self.key
        return {
            **asdict(self),
            "managed": self.managed,
            "ready": ready and bool(state["installed"]) and path.exists(),
            "running": bool(running),
            "stored": _stored(directory / "weights") if self.managed else 0,
        }


def _stored(folder: Path) -> int:
    if not folder.is_dir() or folder.is_symlink():
        return 0
    total = 0
    for file in folder.rglob("*"):
        if not file.is_symlink() and file.is_file():
            try:
                total += file.stat().st_size
            except FileNotFoundError:
                continue
    return total


def read(owner: str, key: str) -> Entry:
    if not re.fullmatch("ms-[a-f0-9]{20}", key):
        raise tasks.TaskError("Invalid model ID.")
    directory = _root(owner) / key
    if directory.is_symlink() or directory.is_junction():
        raise tasks.TaskError("Unexpected model directory.")
    try:
        item = Entry(**json.loads((directory / "entry.json").read_text(encoding="utf8")))
        if item.key == key == _key(owner, item.source, item.repo, item.revision, item.file) and item.engine in ENGINES:
            return item
    except ValueError, OSError, TypeError:
        pass
    raise tasks.TaskError("This model is missing from the library.")


def _remember(owner: str, item: Entry) -> Path:
    directory = _root(owner) / item.key
    if directory.is_symlink() or directory.is_junction():
        raise tasks.TaskError("Unexpected model directory.")
    directory.mkdir(parents=True, exist_ok=True)
    tmp = directory / "entry.tmp"
    tmp.unlink(missing_ok=True)
    with tmp.open("x", encoding="utf8") as handle:
        json.dump(asdict(item), handle)
    tmp.replace(directory / "entry.json")
    return directory


def _inventory(owner: str) -> list[dict]:
    items = []
    for manifest in _root(owner).glob("ms-*/entry.json"):
        try:
            items.append(read(owner, manifest.parent.name).public(owner))
        except tasks.TaskError, OSError:
            continue
    return sorted(items, key=lambda row: (not row["running"], row["name"]))


def snapshot(owner: str) -> dict:
    engines = []
    for engine in ENGINES:
        state = runtime.status(engine)
        # In particular, bearer tokens and random ports must never cross this boundary.
        engines.append(
            {key: state.get(key) for key in ("engine", "version", "supported", "installed", "reason", "running")}
        )
    return {
        "machine": machine(),
        "engines": engines,
        "library": _inventory(owner),
        "tasks": [row for row in tasks.recent(owner) if not row["key"].startswith("creative-")],
    }


def prepare(owner: str, *, source: str, repo: str, revision: str, file: str) -> tuple[Entry, Plan | None]:
    if source == "local":
        try:
            path = Path(file).expanduser()
            # Reject links and network paths before following or even probing them.
            local = hub.inspect_local(path)
            canonical = path.resolve(strict=True)
        except RuntimeError, OSError:
            raise tasks.TaskError("Select an existing GGUF file or MLX directory.") from None
        if canonical.is_relative_to((settings.data_dir / "studio_models").resolve()):
            raise tasks.TaskError("Use the existing entry under Installed.")
        file = str(canonical)
        engine = local["engine"]
        size = local["size"]
        name = Path(file).name
        repo = revision = ""
        files = len(local["files"])
        plan = None
    else:
        plan = hub.plan(source, repo, revision, file)
        revision = plan.revision
        engine = plan.engine
        size = plan.size
        files = len(plan.files)
        name = repo.split("/")[-1] if file == "." else Path(file).name
    key = _key(owner, source, repo, revision, file)
    return Entry(key, name, source, repo, revision, file, engine, size, files), plan


def preview(owner: str, entry: Entry) -> dict:
    item = entry.public(owner)
    engine = runtime.status(entry.engine)
    reserve = 0 if engine["installed"] else (2 * GIB if entry.engine == "mlx" else 256 * 1024**2)
    required = max(0, entry.size - item["stored"]) if entry.managed else 0
    available = machine()
    return {
        **item,
        "additional": required,
        "reserve": reserve,
        "free": available["free"],
        "low_memory": bool(available["memory"] and entry.size > available["memory"] * 0.7),
        "supported": engine["supported"],
        "reason": engine.get("reason") or "",
        "replaces": bool(engine.get("running") and engine.get("model_id") != entry.key),
    }


def _launch(owner: str, item: Entry, plan: Plan | None, *, reuse: bool = False) -> dict:
    def work(progress: tasks.Progress, cancelled: tasks.Cancelled) -> dict:
        try:
            directory = _remember(owner, item)
            ready = directory / "ready"
            if not reuse:
                ready.unlink(missing_ok=True)
            if plan:
                progress("download", 0, item.size)
                path = hub.download(
                    plan,
                    directory / "weights",
                    progress=lambda done, total: progress("download", done, total),
                    waiting=lambda seconds: progress("rate_limit", seconds, 0),
                    cancelled=cancelled,
                )
            else:
                path = directory / "weights" / item.file if item.managed else Path(item.file)
                if not item.managed:
                    inspected = hub.inspect_local(path)
                    if inspected["engine"] != item.engine or inspected["size"] != item.size:
                        raise tasks.TaskError("The referenced files changed. Import them again.")
            if not path.exists():
                raise tasks.TaskError("Model files are missing.")
            if cancelled():
                raise tasks.TaskError("Cancelled")
            runtime.start(
                item.engine,
                path,
                model_id=item.key,
                progress=progress,
                cancelled=cancelled,
                install_if_missing=not reuse,
            )
            if not reuse:
                ready.touch(exist_ok=False)
            return {"key": item.key}
        except (HubError, RuntimeFailure) as exc:
            raise tasks.TaskError(str(exc)) from exc

    return tasks.submit(owner, item.key, item.name, work)


def install(owner: str, expected_key: str, **selection: str) -> dict:
    with _transition(owner, expected_key):
        item, plan = prepare(owner, **selection)
        if expected_key != item.key:
            raise tasks.TaskError("The model revision changed. Review the new plan.")
        info = preview(owner, item)
        if not info["supported"]:
            raise tasks.TaskError(info["reason"])
        if info["additional"] + info["reserve"] > info["free"]:
            raise tasks.TaskError("Insufficient free disk space.")
        return _launch(owner, item, plan)


def start(owner: str, key: str) -> dict:
    with _transition(owner, key):
        item = read(owner, key)
        if not item.public(owner)["ready"]:
            raise tasks.TaskError("Review and resume the incomplete installation first.")
        return _launch(owner, item, None, reuse=True)


def _stop(owner: str, key: str) -> None:
    item = read(owner, key)
    if item.public(owner)["running"]:
        runtime.stop(item.engine, model_id=key)


def stop(owner: str, key: str) -> None:
    with _transition(owner, key):
        _stop(owner, key)


def remove(owner: str, key: str) -> None:
    with _transition(owner, key):
        _stop(owner, key)
        # Only the owner's private, validated slot can be removed. No path from the
        # incoming request or imported model is passed to rmtree.
        shutil.rmtree(_root(owner) / key)
