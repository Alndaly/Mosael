"""检测器插件的受控模型下载:复用模型库的解析、校验、断点续传与后台任务。"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.core.i18n import LocalizedError
from app.db.models import PluginInstance, User
from app.domain import model_library
from app.domain.permissions import ensure_workspace_perm
from app.domain.plugins import instances as plugin_instances
from mosael_formats.plugin_manifest import MODEL_LIBRARY, SUBJECT_DETECT


class DetectorModelError(LocalizedError, ValueError):
    """检测器模型库不满足前提或参数不对。"""


def _instance(db: Session, user: User, provider_id: str) -> PluginInstance:
    instance = db.get(PluginInstance, provider_id) if provider_id else None
    if instance is None or instance.owner_user_id != user.id or not instance.enabled:
        raise DetectorModelError("detectorModelErr_noProvider", provider=provider_id or "(empty)")
    manifest = plugin_instances.manifest_for(db, instance)
    if SUBJECT_DETECT not in manifest.provides:
        raise DetectorModelError("detectorModelErr_noProvider", provider=provider_id)
    if MODEL_LIBRARY not in manifest.provides:
        raise DetectorModelError("detectorModelErr_noModelLibrary", name=instance.name)
    return instance


def list_models(db: Session, user: User, provider_id: str) -> dict:
    instance = _instance(db, user, provider_id)
    data = model_library.library(db, instance, "safest")
    return {"provider_id": instance.id, "provider": instance.name, "model_library": True, **data}


def propose_download(db: Session, user: User, workspace_id: str, payload: dict) -> None:
    instance = _instance(db, user, str(payload.get("provider_id") or ""))
    url = str(payload.get("url") or "").strip()
    if not url:
        raise DetectorModelError("detectorModelErr_modelUrl")
    filename = str(payload.get("filename") or "").strip()
    folder = str(payload.get("folder") or "").strip()
    if not filename or not folder:
        raise DetectorModelError("detectorModelErr_modelUrl")
    digest = str(payload.get("sha256") or "").strip().lower()
    if digest and not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise DetectorModelError("modelLibErr_badHash", hash=digest[:64])
    found = model_library.resolve(db, instance, url)
    known = str(found.get("filename") or "")
    if known and known != filename:
        raise DetectorModelError("workbenchErr_modelOtherFile", name=known, other=filename)
    if found.get("exists"):
        raise DetectorModelError("workbenchErr_modelExists", name=filename, folder=folder)
    ensure_workspace_perm(db, user, workspace_id, "edit")
    payload.update({
        "provider_id": instance.id,
        "instance": instance.name,
        "url": url,
        "filename": filename,
        "folder": folder,
        "size": found.get("size"),
        "source": str(found.get("source") or ""),
        "sha256": digest,
    })


def start_download(db: Session, user: User, workspace_id: str, payload: dict) -> dict:
    instance = _instance(db, user, str(payload.get("provider_id") or ""))
    job = model_library.start_download(
        db, user, instance, workspace_id=workspace_id, url=str(payload["url"]),
        folder=str(payload["folder"]), filename=str(payload["filename"]), sha256=str(payload.get("sha256") or ""),
    )
    return {
        "job_id": job.id,
        "kind": job.kind,
        "provider_id": instance.id,
        "instance": instance.name,
        "filename": str(payload["filename"]),
        "folder": str(payload["folder"]),
        "size": payload.get("size"),
        "source": str(payload.get("source") or ""),
        "url": str(payload["url"]),
    }
