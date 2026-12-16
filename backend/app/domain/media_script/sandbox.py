"""Controlled media script execution: stage inputs, run in a container, register declared outputs."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import Asset, Sequence
from app.domain.assets.importer import register_file_asset
from app.domain.assets.lineage import PLUGIN, derived
from app.domain.media_script import container
from app.domain.media_script.errors import MediaScriptError
from app.domain.sequences import loading as sequence_loading
from app.domain.sequences.overview import describe_sequence
from app.media.paths import resolve_key

ROOT = "agent-media-scripts"
MAX_ASSETS = 20
MAX_INPUT_BYTES = 4 * 1024 * 1024 * 1024
MAX_SCRIPT_CHARS = 40_000
DEFAULT_TIMEOUT_SECONDS = 120
MAX_OUTPUT_FILES = 20
MAX_OUTPUT_BYTES = 2 * 1024 * 1024 * 1024
_SAFE_OUTPUT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
_SAFE_PATH = re.compile(r"[^A-Za-z0-9_-]+")


@dataclass(frozen=True)
class Prepared:
    run_dir: Path
    input_dir: Path
    output_dir: Path
    script_path: Path
    assets: list[Asset]
    sequence: Sequence | None
    manifest: dict[str, Any]
    script_sha256: str


def image() -> str:
    return settings.media_script_image.strip() or container.BUNDLED_IMAGE


def available() -> bool:
    return container.runtime() is not None


def validate_request(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    if not available():
        raise MediaScriptError("mediaScriptErr_unavailable")
    script = str(payload.get("script") or "")
    if not script.strip():
        raise MediaScriptError("mediaScriptErr_badScript", limit=MAX_SCRIPT_CHARS)
    if len(script) > MAX_SCRIPT_CHARS:
        raise MediaScriptError("mediaScriptErr_badScript", limit=MAX_SCRIPT_CHARS)
    timeout = _timeout(payload.get("timeout_seconds"))
    _output_names(payload.get("output_names"))
    assets, sequence = _collect_inputs(
        db, workspace_id, _asset_ids(payload.get("asset_ids")), str(payload.get("sequence_id") or "")
    )
    _check_input_size(assets)
    payload["_asset_count"] = len(assets)
    payload["_sequence_name"] = sequence.name if sequence is not None else ""
    payload["_timeout_seconds"] = timeout


def summarize(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    return "confirm_mediaScript", {
        "chars": len(str(payload.get("script") or "")),
        "assets": int(payload.get("_asset_count") or 0),
        "timeout": int(payload.get("_timeout_seconds") or DEFAULT_TIMEOUT_SECONDS),
    }


def execute(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload or {}
    validate_request(db, confirmation.workspace_id, payload, actor)
    assets, sequence = _collect_inputs(
        db, confirmation.workspace_id, _asset_ids(payload.get("asset_ids")),
        str(payload.get("sequence_id") or ""),
    )
    prepared = _prepare(
        confirmation.workspace_id,
        confirmation.session_id or f"workspace-{confirmation.workspace_id}",
        str(payload.get("script") or ""),
        assets,
        sequence,
        _output_names(payload.get("output_names")),
    )
    runtime = container.required()
    runtime.ensure_image(image())
    log = prepared.run_dir / "run.log"
    started = datetime.now(UTC)
    result = runtime.run(
        input_dir=prepared.input_dir,
        output_dir=prepared.output_dir,
        log=log,
        image=image(),
        command="python -I /input/script.py",
        timeout=float(_timeout(payload.get("timeout_seconds"))),
    )
    outputs: list[dict[str, Any]] = []
    if result.exit_code == 0 and not result.timed_out:
        outputs = _register_outputs(
            db,
            workspace_id=confirmation.workspace_id,
            project_id=sequence.project_id if sequence is not None else next(
                (asset.project_id for asset in assets if asset.project_id), None
            ),
            assets=assets,
            output_dir=prepared.output_dir,
            output_names=_output_names(payload.get("output_names")),
            actor=actor,
            name=str(payload.get("name") or "").strip() or "媒体脚本",
        )
    _write_audit(prepared, confirmation, actor, result, outputs, started)
    return {
        "exit_code": result.exit_code,
        "timed_out": result.timed_out,
        "seconds": result.seconds,
        "output": result.output,
        "truncated": result.truncated,
        "script_sha256": prepared.script_sha256,
        "output_assets": outputs,
    }


def clear_session_files(session_id: str) -> None:
    if not session_id:
        return
    shutil.rmtree(_session_root(session_id), ignore_errors=True)


def _asset_ids(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise MediaScriptError("mediaScriptErr_badScript", limit=MAX_SCRIPT_CHARS)
    ids = list(dict.fromkeys(str(item).strip() for item in value if str(item).strip()))
    if len(ids) > MAX_ASSETS:
        raise MediaScriptError("mediaScriptErr_tooManyAssets", max=MAX_ASSETS)
    return ids


def _timeout(value: Any) -> int:
    try:
        timeout = int(value if value is not None else DEFAULT_TIMEOUT_SECONDS)
    except (TypeError, ValueError):
        raise MediaScriptError("mediaScriptErr_badTimeout", max=int(container.MAX_TIMEOUT_SECONDS)) from None
    if not 1 <= timeout <= int(container.MAX_TIMEOUT_SECONDS):
        raise MediaScriptError("mediaScriptErr_badTimeout", max=int(container.MAX_TIMEOUT_SECONDS))
    return timeout


def _output_names(value: Any) -> list[str]:
    if value is None or value == []:
        return []
    if not isinstance(value, list) or len(value) > MAX_OUTPUT_FILES:
        raise MediaScriptError("mediaScriptErr_badOutputNames", name=str(value))
    names: list[str] = []
    for raw in value:
        name = str(raw).strip()
        if not name or name.startswith("/") or "\\" in name or ".." in Path(name).parts or not _SAFE_OUTPUT.fullmatch(name):
            raise MediaScriptError("mediaScriptErr_badOutputNames", name=name)
        names.append(name)
    return list(dict.fromkeys(names))


def _collect_inputs(db: Session, workspace_id: str, asset_ids: list[str], sequence_id: str) -> tuple[list[Asset], Sequence | None]:
    sequence = None
    wanted = list(asset_ids)
    if sequence_id:
        raw = db.get(Sequence, sequence_id)
        if raw is None or raw.workspace_id != workspace_id:
            raise MediaScriptError("mediaScriptErr_sequenceMissing", id=sequence_id)
        sequence = sequence_loading.with_timeline(db, sequence_id)
        wanted.extend(
            clip.asset_id for track in sequence.tracks for clip in track.clips if clip.asset_id
        )
        wanted = list(dict.fromkeys(wanted))
        if len(wanted) > MAX_ASSETS:
            raise MediaScriptError("mediaScriptErr_tooManyAssets", max=MAX_ASSETS)
    assets: list[Asset] = []
    for asset_id in wanted:
        asset = db.get(Asset, asset_id)
        if asset is None or asset.workspace_id != workspace_id:
            raise MediaScriptError("mediaScriptErr_assetMissing", id=asset_id)
        _asset_source(asset)
        assets.append(asset)
    return assets, sequence


def _asset_source(asset: Asset) -> Path:
    if not asset.file_key:
        raise MediaScriptError("mediaScriptErr_assetMissing", id=asset.id)
    source = resolve_key(asset.file_key)
    if not source.is_file():
        raise MediaScriptError("mediaScriptErr_assetMissing", id=asset.id)
    return source


def _check_input_size(assets: list[Asset]) -> None:
    total = sum(_asset_source(asset).stat().st_size for asset in assets)
    if total > MAX_INPUT_BYTES:
        raise MediaScriptError("mediaScriptErr_inputsTooLarge", limit=MAX_INPUT_BYTES // 1024 ** 3)


def _prepare(
    workspace_id: str,
    session_id: str,
    script: str,
    assets: list[Asset],
    sequence: Sequence | None,
    output_names: list[str],
) -> Prepared:
    _check_input_size(assets)
    run_id = uuid.uuid4().hex[:12]
    run_dir = _session_root(session_id) / run_id
    input_dir = run_dir / "input"
    media_dir = input_dir / "media"
    output_dir = run_dir / "out"
    media_dir.mkdir(parents=True)
    output_dir.mkdir(parents=True)
    manifest_assets: list[dict[str, Any]] = []
    for index, asset in enumerate(assets):
        source = _asset_source(asset)
        suffix = source.suffix.lower()
        if suffix and not re.fullmatch(r"\.[a-z0-9]{1,8}", suffix):
            suffix = ""
        target = media_dir / f"asset-{index}{suffix}"
        _stage_file(source, target)
        manifest_assets.append({
            "id": asset.id,
            "name": asset.name,
            "kind": asset.kind,
            "path": f"media/{target.name}",
            **_compact({"duration_seconds": (asset.media_info or {}).get("duration")}),
        })
    script_sha256 = hashlib.sha256(script.encode("utf-8")).hexdigest()
    script_path = input_dir / "script.py"
    script_path.write_text(script, encoding="utf-8")
    sequence_json = describe_sequence(sequence) if sequence is not None else None
    manifest = {
        "input_dir": "/input",
        "output_dir": "/out",
        "assets": manifest_assets,
        "sequence": sequence_json,
    }
    (input_dir / "inputs.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return Prepared(run_dir, input_dir, output_dir, script_path, assets, sequence, manifest, script_sha256)


def _stage_file(source: Path, target: Path) -> None:
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


def _register_outputs(
    db: Session,
    *,
    workspace_id: str,
    project_id: str | None,
    assets: list[Asset],
    output_dir: Path,
    output_names: list[str],
    actor: str | None,
    name: str,
) -> list[dict[str, Any]]:
    candidates = _output_files(output_dir, output_names)
    total = sum(path.stat().st_size for _, path in candidates)
    if len(candidates) > MAX_OUTPUT_FILES:
        raise MediaScriptError("mediaScriptErr_outputTooMany", max=MAX_OUTPUT_FILES)
    if total > MAX_OUTPUT_BYTES:
        raise MediaScriptError("mediaScriptErr_outputTooLarge", limit=MAX_OUTPUT_BYTES // 1024 ** 3)
    registered: list[dict[str, Any]] = []
    parents = [asset.id for asset in assets]
    for relative, path in candidates:
        asset = register_file_asset(
            db,
            workspace_id=workspace_id,
            project_id=project_id,
            source_path=path,
            name=f"{name} · {Path(relative).stem}",
            source="generated",
            derived_from=derived(PLUGIN, *parents),
            move=True,
            repackage=False,
        )
        registered.append({
            "asset_id": asset.id,
            "name": asset.name,
            "kind": asset.kind,
            "path": relative,
        })
    return registered


def _output_files(output_dir: Path, output_names: list[str]) -> list[tuple[str, Path]]:
    root = output_dir.resolve()
    found: list[tuple[str, Path]] = []
    if output_names:
        for relative in output_names:
            path = (output_dir / relative).resolve()
            if path.is_relative_to(root) and path.is_file() and not path.is_symlink():
                found.append((relative, path))
        return found
    for path in sorted(output_dir.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        relative = path.relative_to(output_dir).as_posix()
        found.append((relative, path))
    return found


def _write_audit(
    prepared: Prepared,
    confirmation: Any,
    actor: str | None,
    result: container.RunResult,
    outputs: list[dict[str, Any]],
    started: datetime,
) -> None:
    meta = {
        "workspace_id": confirmation.workspace_id,
        "session_id": confirmation.session_id,
        "actor_id": actor,
        "script_sha256": prepared.script_sha256,
        "asset_ids": [asset.id for asset in prepared.assets],
        "sequence_id": prepared.sequence.id if prepared.sequence is not None else "",
        "exit_code": result.exit_code,
        "timed_out": result.timed_out,
        "seconds": result.seconds,
        "outputs": outputs,
        "started_at": started.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
    }
    (prepared.run_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def _session_root(session_id: str) -> Path:
    safe = _SAFE_PATH.sub("_", session_id or "direct")[:64] or "direct"
    return settings.data_dir / ROOT / safe


def _compact(values: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in values.items() if value not in (None, "")}


__all__ = [
    "available", "clear_session_files", "execute", "image", "summarize", "validate_request",
]
