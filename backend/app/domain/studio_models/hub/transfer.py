"""Bounded streaming to a digest-specific partial file. Never append a complete 200 reply."""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import time
from collections.abc import Callable
from pathlib import Path

from app.domain.studio_models.hub import sources
from app.domain.studio_models.hub.contracts import DownloadCancelled, HubError, ModelFile, Plan, validate_path
from app.domain.studio_models.hub.layout import local_model

_BLOCK = 256 * 1024
type Progress = Callable[[int, int], None]
type Cancelled = Callable[[], bool]
type Waiting = Callable[[int], None]


def _check(cancelled: Cancelled | None) -> None:
    if cancelled and cancelled():
        raise DownloadCancelled("Model download cancelled.")


def _paths(root: Path, asset: ModelFile) -> tuple[Path, Path]:
    validate_path(asset.path)
    target = root / asset.path
    directory = root
    for part in target.relative_to(root).parts[:-1]:
        directory = directory / part
        if directory.is_symlink() or directory.is_junction():
            raise HubError("The model folder cannot contain linked directories.")
        directory.mkdir(exist_ok=True)
    # Separate resumes by full content ID, including the Git blob ID for non-LFS files.
    key = hashlib.sha256(f"{asset.path}:{asset.sha256 or asset.git_blob}".encode()).hexdigest()
    partial = directory / f".{key}.part"
    return target, partial


def _existing(path: Path) -> int | None:
    try:
        meta = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
        raise HubError("Expected an ordinary model file without links.")
    return meta.st_size


def _digest(asset: ModelFile, path: Path, size: int, cancelled: Cancelled | None):
    digest = hashlib.sha256() if asset.sha256 or len(asset.git_blob) == 64 else hashlib.sha1()
    if asset.git_blob:
        digest.update(f"blob {asset.size}\0".encode())
    if size:
        with path.open("rb") as existing:
            while chunk := existing.read(_BLOCK):
                _check(cancelled)
                digest.update(chunk)
    return digest


def _publish(partial: Path, target: Path) -> None:
    if os.name == "nt":
        partial.rename(target)  # Windows fails if the destination already exists.
    else:
        # A competing process can still create target after we checked. Never replace it.
        os.link(partial, target)
        partial.unlink()


def _write(
    plan: Plan,
    asset: ModelFile,
    target: Path,
    partial: Path,
    done: int,
    progress: Progress | None,
    cancelled: Cancelled | None,
) -> None:
    def emit(size: int) -> None:
        if progress:
            progress(done + size, plan.size)
        _check(cancelled)

    expected = asset.sha256 or asset.git_blob
    size = _existing(target)
    if size is not None:
        if size != asset.size or _digest(asset, target, size, cancelled).hexdigest() != expected:
            raise HubError("An existing file does not match the pinned model. Choose another folder.")
        emit(size)
        return
    offset = _existing(partial) or 0
    if offset > asset.size:
        raise HubError("The partial file is larger than the model.")
    digest = _digest(asset, partial, offset, cancelled)
    emit(offset)
    if offset < asset.size:
        url = sources.download_url(plan.source, plan.repo, plan.revision, asset.path)
        with sources.stream(plan.source, url, offset=offset) as response:
            if response.status_code == 206:
                if response.headers.get("content-range") != f"bytes {offset}-{asset.size - 1}/{asset.size}":
                    raise HubError("The server returned a mismatched byte range.")
            elif offset:
                offset = 0
                digest = _digest(asset, partial, 0, cancelled)
                emit(0)
            length = response.headers.get("content-length")
            if length is not None and int(length) != asset.size - offset:
                raise HubError("Unexpected model file size.")
            _check(cancelled)
            with partial.open("ab" if offset else "wb") as output:
                for chunk in response.iter_bytes(_BLOCK):
                    _check(cancelled)
                    if offset + len(chunk) > asset.size:
                        raise HubError("The server exceeded the expected file size.")
                    output.write(chunk)
                    digest.update(chunk)
                    offset += len(chunk)
                    emit(offset)
    if offset != asset.size:
        raise HubError("The download was interrupted. Retry to continue.")
    if digest.hexdigest() != expected:
        partial.unlink()
        raise HubError("The downloaded model failed verification. Retry with a fresh copy.")
    _check(cancelled)
    _publish(partial, target)


def install(
    plan: Plan, root: Path, progress: Progress | None, cancelled: Cancelled | None, waiting: Waiting | None
) -> Path:
    """The host selects a dedicated installation directory and serializes jobs for it."""
    _check(cancelled)
    if root.is_symlink() or root.is_junction():
        raise HubError("The model folder cannot be a link.")
    root.mkdir(parents=True, exist_ok=True)
    files = [(asset, *_paths(root, asset)) for asset in plan.assets]
    remaining = sum(
        max(0, asset.size - (_existing(partial) or 0)) for asset, target, partial in files if _existing(target) is None
    )
    if shutil.disk_usage(root).free < remaining:
        raise HubError("Insufficient free space for the selected model.")
    done = 0
    retried = False
    for asset, target, partial in files:
        _check(cancelled)
        try:
            _write(plan, asset, target, partial, done, progress, cancelled)
        except sources.RateLimited as exc:
            # Only one automatic retry for an entire installation. Long waits need a visible countdown.
            if retried or exc.seconds > (300 if waiting else 10):
                raise
            retried = True
            for remaining_seconds in range(exc.seconds, 0, -1):
                if waiting:
                    waiting(remaining_seconds)
                _check(cancelled)
                time.sleep(1)
            _write(plan, asset, target, partial, done, progress, cancelled)
        done += asset.size
    path = root / plan.file
    local = local_model(path)
    expected = {
        str((root / name).relative_to(path if plan.engine == "mlx" else path.parent).as_posix()) for name in plan.files
    }
    if local["engine"] != plan.engine or set(local["files"]) != expected or local["size"] != plan.size:
        raise HubError("Installed files do not match the model plan.")
    return path
