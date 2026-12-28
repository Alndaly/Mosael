"""Public Studio model sources. No login, model execution, saved credentials, or global defaults."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from app.domain.studio_models.hub import layout, sources, transfer
from app.domain.studio_models.hub.contracts import DownloadCancelled, HubError, Plan, validate_source


@contextmanager
def _errors() -> Generator[None]:
    """Malformed metadata and paths never become raw provider errors in a task response."""
    try:
        yield
    except HubError:
        raise
    except OSError:
        raise HubError("Cannot access model files. Check the target folder and available space.") from None
    except ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError, RecursionError:
        raise HubError("Invalid model metadata or unsupported file format.") from None


def search(source: str, query: str, limit: int = 20) -> list[dict]:
    with _errors():
        return sources.search_models(source, query, limit)


def _variants(snapshot: sources.Snapshot) -> list[dict]:
    if snapshot.visual_format:
        return []
    return layout.variants({name: file.size for name, file in snapshot.assets.items()}, mlx=snapshot.mlx)


def details(source: str, repo: str, revision: str = "") -> dict:
    with _errors():
        snapshot = sources.snapshot(source, repo, revision, include_license=True)
        return {
            "source": source,
            "repo": repo,
            "revision": snapshot.revision,
            "license": snapshot.license,
            "author": repo.partition("/")[0],
            "files": [{"path": f.path, "size": f.size, "sha256": f.sha256} for f in snapshot.assets.values()],
            "variants": _variants(snapshot),
            "visual_format": snapshot.visual_format,
        }


def plan(source: str, repo: str, revision: str, file: str) -> Plan:
    """Re-resolve the exact selected commit; never accept a path, URL, or checksum manifest from the UI."""
    with _errors():
        snapshot = sources.snapshot(source, repo, revision)
        if snapshot.visual_format:
            raise HubError("This is a visual generation model. Use Creative Models instead of a chat engine.")
        for item in _variants(snapshot):
            if item["file"] == file:
                return Plan(
                    source,
                    repo,
                    snapshot.revision,
                    file,
                    item["engine"],
                    tuple(snapshot.assets[name] for name in item["files"]),
                )
        raise HubError("Select a complete GGUF or MLX model from the file list.")


def download(
    plan: Plan,
    directory: Path,
    *,
    progress: transfer.Progress | None = None,
    cancelled: transfer.Cancelled | None = None,
    waiting: transfer.Waiting | None = None,
) -> Path:
    with _errors():
        validate_source(plan.source, plan.repo, plan.revision)
        return transfer.install(plan, Path(directory), progress, cancelled, waiting)


def inspect_local(path: Path) -> dict:
    with _errors():
        return layout.local_model(Path(path))
