"""Internal, immutable file manifest. No caller-provided download URLs or executable hooks."""

from __future__ import annotations

import ntpath
import re
from dataclasses import dataclass


class HubError(ValueError):
    """Safe to show. Never include provider response bodies, signed URLs or local paths."""


class DownloadCancelled(HubError):
    """Already written chunks are available to the next attempt for the same digest."""


@dataclass(frozen=True, slots=True)
class ModelFile:
    path: str
    size: int
    sha256: str = ""
    git_blob: str = ""


@dataclass(frozen=True, slots=True)
class Plan:
    source: str
    repo: str
    revision: str
    file: str
    engine: str
    assets: tuple[ModelFile, ...]

    @property
    def size(self) -> int:
        return sum(asset.size for asset in self.assets)

    @property
    def files(self) -> tuple[str, ...]:
        return tuple(asset.path for asset in self.assets)


def validate_path(path: str) -> None:
    """Repo paths are POSIX relative and must remain distinct on Windows and macOS."""
    if not isinstance(path, str) or len(path) > 768:
        raise HubError("Invalid repository path.")
    for part in path.split("/"):
        if (
            not part
            or part in (".", "..")
            or len(part.encode()) > 220
            or "\\" in part
            or ":" in part
            or "\x7f" in part
            or ntpath.isreserved(part)
        ):
            raise HubError("Invalid repository path.")


def validate_provider(source: str) -> None:
    if source not in ("huggingface", "modelscope"):
        raise HubError("Select Hugging Face or ModelScope.")


def validate_source(source: str, repo: str, revision: str) -> None:
    validate_provider(source)
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,159}", repo):
        raise HubError("Expected a model repository in owner/name format.")
    if revision and not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision):
        raise HubError("Expected a pinned repository commit.")
