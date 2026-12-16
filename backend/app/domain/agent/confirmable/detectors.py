"""检测器模型的受控下载确认卡。"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.core.i18n import fragment
from app.db.models import User
from app.domain.agent.confirmable.registry import CardRequest, ConfirmableTool, Summary, confirmable_tool
from app.domain.agent.errors import ConfirmationError
from app.domain.analysis import detector_models
from app.domain.analysis.detector_models import DetectorModelError


class DetectorModelDownloadRequest(CardRequest):
    provider_id: str
    url: str
    folder: str
    filename: str
    sha256: str | None = None


def _user(db: Session, actor: str | None) -> User:
    user = db.get(User, actor) if actor else None
    if user is None:
        raise ConfirmationError("confirmErr_noActor")
    return user


def _validate(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    try:
        detector_models.propose_download(db, _user(db, actor), workspace_id, payload)
    except DetectorModelError as exc:
        raise ConfirmationError.relay(exc) from exc


def _summarize(_db: Session, payload: dict[str, Any]) -> Summary:
    size = fragment("confirm_comfyModelSize", size=_size_text(payload.get("size"))) if payload.get("size") else fragment("confirm_comfyModelSizeUnknown")
    source = fragment("confirm_comfyModelSource", source=str(payload.get("source") or "")) if payload.get("source") else ""
    return "confirm_detectorModelDownload", {
        "name": str(payload.get("filename") or ""),
        "instance": str(payload.get("instance") or ""),
        "folder": str(payload.get("folder") or ""),
        "size": size,
        "source": source,
    }


def _size_text(size: Any) -> str:
    try:
        value = float(size)
    except (TypeError, ValueError):
        return str(size)
    for unit, divisor in (("GB", 1024 ** 3), ("MB", 1024 ** 2), ("KB", 1024)):
        if value >= divisor:
            return f"{value / divisor:.1f} {unit}"
    return f"{int(value)} B"


def _execute(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    try:
        return detector_models.start_download(db, _user(db, actor), confirmation.workspace_id, dict(confirmation.payload or {}))
    except DetectorModelError as exc:
        raise ConfirmationError.relay(exc) from exc


confirmable_tool(ConfirmableTool(
    name="download_subject_detector_model",
    request=DetectorModelDownloadRequest,
    permission="external",
    cost="none",
    writes=(),
    summarize=_summarize,
    execute=_execute,
    validate=_validate,
))
