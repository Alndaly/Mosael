"""Managed dependencies for Mosael's shipped offline document and vision plugins.

A host owns one immutable environment per recipe. Connections, permissions and
defaults still belong to the signed-in user. Nothing in the request is a path,
a package specifier or an executable.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tarfile
import threading
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select

from app.ai import media_transfer
from app.ai.runtime import config as runtime_config
from app.core import interpreter, pip_install
from app.core.child_process import run_logged
from app.core.config import settings
from app.core.i18n import get_current_locale, speaking, tr
from app.core.unit_of_work import unit_of_work
from app.db.models import PluginInstance, User
from app.domain.plugins import bundled, instances, runtime
from app.domain.studio_models import tasks


@dataclass(frozen=True)
class Weight:
    field: str
    url: str
    sha256: str


@dataclass(frozen=True)
class Recipe:
    name: str
    requirements: tuple[str, ...] = ()
    weights: tuple[Weight, ...] = ()


_OCR = "https://paddle-model-ecology.bj.bcebos.com/paddlex/official_inference_model/paddle3.0.0/PP-OCRv5_mobile_"
ENGINES = {
    "apple-vision": Recipe("Apple Vision"),
    "docling": Recipe("Docling", ("docling==2.159.2",)),
    "mediapipe": Recipe(
        "MediaPipe",
        ("mediapipe==0.10.35",),
        (
            Weight(
                "MODEL_FILE",
                "https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/float32/1/efficientdet_lite0.tflite",
                "40338edf5ec70d43e318b0a716a84d4564cd1802759a7a07170c7e43796dbf58",
            ),
        ),
    ),
    "paddleocr": Recipe(
        "PaddleOCR",
        ("paddleocr==3.8.0", "paddlepaddle==3.3.1"),
        (
            Weight(
                "DETECTION_DIR",
                _OCR + "det_infer.tar",
                "50446e5d01ac2a73d5319c89513281f6578414c888c602f9af13f93feefffc58",
            ),
            Weight(
                "RECOGNITION_DIR",
                _OCR + "rec_infer.tar",
                "566b9512b34e34a9f0db54d87b51fa5a0b9ed2cf1ab7e49728cc0b8b5a64f414",
            ),
        ),
    ),
}
_locks = {slug: threading.Lock() for slug in ENGINES}


def managed_root() -> Path:
    return settings.data_dir / "studio-creative"


def _venv_python(root: Path) -> Path:
    return root / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def prepare_environment(root: Path, recipe: Recipe) -> Path:
    venv = root / "venv"
    python = _venv_python(root)
    marker = root / ".installed"
    if python.is_file() and marker.is_file():
        return python
    base = interpreter.base_python()
    if not base:
        raise tasks.TaskError(tr("creativeErr_python"))
    created = run_logged(
        [base, "-m", "venv", str(venv)],
        capture_output=True,
        text=True,
        group=True,
        timeout=600,
        what=f"{recipe.name} venv",
    )
    if created.returncode or not python.is_file():
        raise tasks.TaskError(tr("creativeErr_venv"))
    try:
        pip_install.install(python, recipe.requirements, index_url=runtime_config.get().pip_index_url, what=recipe.name)
    except pip_install.PipInstallError as exc:
        raise tasks.TaskError(tr("creativeErr_pip")) from exc
    return python


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _weight(root: Path, weight: Weight) -> Path:
    archive = root / weight.url.rsplit("/", 1)[1]
    if not archive.is_file() or _sha256(archive) != weight.sha256:
        partial = archive.with_suffix(".partial")
        try:
            media_transfer.download_to_path(weight.url, partial, max_bytes=24 << 20)
            if _sha256(partial) != weight.sha256:
                raise tasks.TaskError(tr("creativeErr_digest"))
            partial.replace(archive)
        finally:
            partial.unlink(missing_ok=True)
    if archive.suffix != ".tar":
        return archive
    # Paddle's inference directories have three fixed files. No archive-provided
    # filesystem paths, links, ownership or permissions reach the host.
    target = root / archive.stem
    target.mkdir(exist_ok=True)
    with tarfile.open(archive, mode="r:") as bundle:
        for filename in ("inference.yml", "inference.json", "inference.pdiparams"):
            member = bundle.getmember(f"{archive.stem}/{filename}")
            if not member.isfile() or member.size > 24 << 20:
                raise tasks.TaskError(tr("creativeErr_tar"))
            with bundle.extractfile(member) as source, (target / (filename + ".partial")).open("wb") as dest:
                shutil.copyfileobj(source, dest)
            (target / (filename + ".partial")).replace(target / filename)
    return target


def _shipped_dir(package_id: str) -> Path:
    package = next((item for item in bundled.plugins() if item.id == package_id), None)
    target = settings.plugins_dir / package_id
    if package is None or not target.is_dir():
        raise tasks.TaskError(tr("creativeErr_missing"))
    sources = (
        package.source / "mosael.plugin.json",
        *package.source.glob("*.py"),
        *package.source.glob("*.swift"),
        *package.helpers(),
    )
    for source in sources:
        installed = target / source.name
        if not installed.is_file() or installed.is_symlink() or _sha256(installed) != _sha256(source):
            raise tasks.TaskError(tr("creativeErr_changed"))
    return target


def _connection(owner_id: str, package_id: str, config: dict[str, str], *, create: bool) -> str | None:
    # Check before any downloads and again before publishing the connection.
    # These four plugins permit exactly one connection per owner.
    with unit_of_work() as db:
        owner = db.get(User, owner_id)
        if owner is None or not owner.is_deployment_admin:
            raise tasks.TaskError(tr("creativeErr_admin"))
        existing = db.scalars(select(PluginInstance).filter_by(package_id=package_id, owner_user_id=owner_id))
        for item in existing:
            matches = all(item.config.get(k) == v for k, v in config.items())
            if item.enabled and matches and instances.permissions_granted(db, item):
                return item.id
            raise tasks.TaskError(tr("creativeErr_keepConnection"))
        if not create:
            return None
        item = instances.create(db, package_id, config, owner_user_id=owner_id, enabled=True, grant=("process:spawn",))
        return item.id


def setup(owner_id: str, plugin: str) -> tasks.Work:
    recipe = ENGINES[plugin]
    package_id = "dev.mosael." + plugin

    locale = get_current_locale()

    def install(progress: tasks.Progress, cancelled: tasks.Cancelled) -> dict | None:
        with speaking(locale):
            return run(progress, cancelled)

    def run(progress: tasks.Progress, cancelled: tasks.Cancelled) -> dict | None:
        if not _locks[plugin].acquire(blocking=False):
            raise tasks.TaskError(tr("creativeErr_busy"))
        try:
            package = _shipped_dir(package_id)
            total = 1 + len(recipe.weights) + bool(recipe.requirements)
            digest = hashlib.sha256("\n".join(recipe.requirements).encode()).hexdigest()[:12]
            root = managed_root() / f"{plugin}-{digest}"
            config = {"PYTHON_EXECUTABLE": str(_venv_python(root))} if recipe.requirements else {}
            _connection(owner_id, package_id, config, create=False)
            if recipe.requirements:
                progress("engine", 0, total)
                root.mkdir(parents=True, exist_ok=True)
                if cancelled():
                    return None
                config["PYTHON_EXECUTABLE"] = str(prepare_environment(root, recipe))
                for number, weight in enumerate(recipe.weights, start=1):
                    if cancelled():
                        return None
                    progress("weights", number, total)
                    config[weight.field] = str(_weight(root, weight))
            if cancelled():
                return None
            progress("check", total - 1, total)
            try:
                check = runtime.execute_tool(
                    package, "main.py", "check_environment", {}, credentials=config, timeout=300
                )
                if not check.output.get("ready"):
                    raise tasks.TaskError(tr("creativeErr_check"))
            except runtime.PluginRuntimeError as exc:
                (root / ".installed").unlink(missing_ok=True)
                raise tasks.TaskError(tr("creativeErr_check")) from exc
            if cancelled():
                return None
            if recipe.requirements:
                (root / ".installed").touch()
            connection = _connection(owner_id, package_id, config, create=True)
            progress("check", total, total)
            return {"instance_id": connection}
        finally:
            _locks[plugin].release()

    return install
