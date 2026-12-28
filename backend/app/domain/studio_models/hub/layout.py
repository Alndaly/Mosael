"""Compute an exact file set for a runnable variant, shared by remote and local models."""

from __future__ import annotations

import json
import re
import struct
from pathlib import Path, PurePosixPath

from app.domain.studio_models.hub.contracts import HubError, validate_path

_SHARD = re.compile(r"(.+)-(\d{5})-of-(\d{5})(\.(?:gguf|safetensors))", re.I)
_AUXILIARY = re.compile(r"(?:^|[._/-])(?:mmproj|mtp|lora|imatrix|projector|adapter)(?:[._/-]|$)", re.I)
_MLX_SUPPORT = {
    "config.json",
    "model.safetensors.index.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "tokenizer.model",
    "generation_config.json",
    "added_tokens.json",
    "merges.txt",
    "vocab.json",
    "chat_template.jinja",
}
_MAX_SHARDS = 256


def _series(filename: str, available: set[str]) -> list[str]:
    match = _SHARD.fullmatch(filename)
    if not match:
        return [filename]
    prefix, index, count, suffix = match.groups()
    if index != "00001" or not 1 <= int(count) <= _MAX_SHARDS:
        return []
    names = [f"{prefix}-{i:05d}-of-{count}{suffix}" for i in range(1, int(count) + 1)]
    return names if available.issuperset(names) else []


def _mlx_names(names: set[str]) -> list[str]:
    if "config.json" not in names or not names.intersection({"tokenizer.json", "tokenizer.model"}):
        return []
    weights = {name for name in names if name.endswith(".safetensors") and name.startswith("model")}
    if not weights:
        return []
    first = min(weights)
    shard = _SHARD.fullmatch(first)
    if first != "model.safetensors" and (not shard or shard[1] != "model"):
        return []
    parts = _series(first, weights)
    if set(parts) != weights or len(parts) > 1 and "model.safetensors.index.json" not in names:
        return []
    return sorted(weights | names.intersection(_MLX_SUPPORT))


def variants(files: dict[str, int], *, mlx: bool) -> list[dict]:
    output = []
    directories: dict[str, set[str]] = {}
    available = set(files)
    for name in sorted(files):
        path = PurePosixPath(name)
        if path.suffix.lower() == ".gguf":
            if _AUXILIARY.search(name):
                continue
            parts = _series(name, available)
            if parts:
                output.append(
                    {"file": name, "engine": "llama.cpp", "files": parts, "size": sum(files[x] for x in parts)}
                )
        elif mlx or "mlx" in str(path.parent).lower():
            directories.setdefault(str(path.parent), set()).add(path.name)
    for directory, names in directories.items():
        items = [str(PurePosixPath(directory) / name) for name in _mlx_names(names)]
        if items:
            output.append({"file": directory, "engine": "mlx", "files": items, "size": sum(files[x] for x in items)})
    return output


def _read_json(path: Path) -> dict:
    if path.stat().st_size > 16 << 20:
        raise HubError("Unexpectedly large model configuration.")
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise HubError("Unexpected model configuration.")
    return data


def _check_gguf(path: Path) -> None:
    with path.open("rb") as handle:
        header = handle.read(24)
    if len(header) != 24:
        raise HubError("Incomplete GGUF header.")
    magic, version, tensors, metadata = struct.unpack("<4sIQQ", header)
    if magic != b"GGUF" or version not in (2, 3) or not tensors or not metadata:
        raise HubError("Expected GGUF model weights.")
    if path.stat().st_size < 24 + tensors * 24 + metadata * 13:
        raise HubError("The GGUF model appears truncated.")


def _check_safetensors(path: Path) -> None:
    with path.open("rb") as handle:
        size = int.from_bytes(handle.read(8), "little")
        if not 0 < size <= 32 << 20:
            raise HubError("Invalid safetensors header length.")
        header = json.loads(handle.read(size))
    total = path.stat().st_size - 8 - size
    ends = []
    for name, tensor in header.items():
        if name == "__metadata__":
            continue
        start, end = tensor["data_offsets"]
        if not (0 <= start <= end <= total):
            raise HubError("Invalid safetensors data offsets.")
        ends.append(end)
    if not ends or max(ends) != total:
        raise HubError("Incomplete safetensors file.")


def _check_mlx(path: Path, names: list[str]) -> None:
    config = _read_json(path / "config.json")
    if not config.get("model_type"):
        raise HubError("Missing model_type in config.json.")
    for file in ("config.json", "tokenizer_config.json"):
        if file in names:
            settings = _read_json(path / file)
            if settings.get("auto_map") or settings.get("trust_remote_code"):
                raise HubError("This model requires custom code. Choose a standard MLX model.")
    weights = {name for name in names if name.endswith(".safetensors")}
    if "model.safetensors.index.json" in names:
        index = _read_json(path / "model.safetensors.index.json")
        if set(index["weight_map"].values()) != weights:
            raise HubError("Model index does not match the safetensors files.")
    for name in weights:
        _check_safetensors(path / name)


def _regular(path: Path) -> bool:
    return not path.is_symlink() and not path.is_junction() and path.is_file()


def local_model(path: Path) -> dict:
    """Read only metadata, never copy, modify or execute user-provided model files."""
    if not path.is_absolute() or str(path).startswith(("//", "\\\\")) or path.is_symlink() or path.is_junction():
        raise HubError("Choose a local model file or directory using an absolute path.")
    if path.is_dir():
        names = _mlx_names({p.name for p in path.iterdir()})
        if not names or not all(_regular(path / name) for name in names):
            raise HubError("Select a complete MLX model folder or a GGUF file.")
        engine = "mlx"
        directory = path
        _check_mlx(directory, names)
    elif path.suffix.lower() == ".gguf" and _regular(path):
        directory = path.parent
        names = _series(
            path.name, {p.name for p in directory.iterdir() if _regular(p)} if _SHARD.fullmatch(path.name) else set()
        )
        if not names or _AUXILIARY.search(path.name):
            raise HubError("Select the first GGUF weight shard and keep all shards together.")
        engine = "llama.cpp"
        for name in names:
            _check_gguf(directory / name)
    else:
        raise HubError("Select a GGUF model file or MLX directory.")
    for name in names:
        validate_path(name)
    return {
        "path": str(path),
        "engine": engine,
        "files": names,
        "size": sum((directory / name).stat().st_size for name in names),
    }
