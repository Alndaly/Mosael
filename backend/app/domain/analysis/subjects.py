"""主体定位(只读):给人脸 / 运动 / 显著区域一个本地快速判断,给动效算子提供 focus_x / focus_y。"""

from __future__ import annotations

from app.db.models import Asset
from app.domain.analysis import detectors as detector_capability
from app.domain.analysis.feedback import MediaInspectError
from app.domain.permissions import require_asset
from app.media import subjects as subject_media
from app.media.paths import resolve_key


def _source(asset: Asset):
    if not asset.file_key:
        raise MediaInspectError("mediaFeedbackErr_missingFile", name=asset.name)
    path = resolve_key(asset.file_key)
    if not path.is_file():
        raise MediaInspectError("mediaFeedbackErr_missingFile", name=asset.name)
    return path


def locate_subjects(db, user, asset_id: str, *, times: list[float] | None = None, count: int = 4,
                    method: str = "auto", provider: str = "") -> dict:
    asset = require_asset(db, user, asset_id)
    if asset.kind not in ("image", "video"):
        raise subject_media.SubjectError("mediaFeedbackErr_notVisual", name=asset.name)
    source = _source(asset)
    result = detector_capability.detect(
        db, user, asset, source, kind=asset.kind, times=times, count=count, method=method,
        provider_id=provider,
    )
    return {"asset_id": asset.id, "name": asset.name, "kind": asset.kind, **result}
