"""检测器能力(``subject_detect``):内置本地检测 + 插件检测器并列,走宿主统一能力挑法。

插件认领契约:输入素材文件(``file``,图片/视频)、可选 ``kind`` / ``times`` / ``count`` / ``method``;
输出 ``{"frames": [{"seconds", "subjects": [{"cx", "cy", "x1", "y1", "x2", "y2", "width", "height", "score"}]}],
"focus": {"x", "y", "score"}}``。坐标与时间线 transform 相同,是半画幅 [-1,1]。
插件若同时认领 ``model_library``,模型下载走宿主模型库;否则由插件自己的工具管理。
"""

from __future__ import annotations

import math
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Asset, User
from app.domain import capabilities
from app.domain.capabilities import Builtin, Capability, CapabilityUnavailable, Use, register_use
from app.core.i18n import fragment
from app.domain.plugins import instances as plugin_instances
from app.domain.plugins import tools as plugins_tools
from app.domain.plugins.errors import PluginDomainError
from app.domain.plugins.runtime import PluginRuntimeError
from app.domain.plugins.tools import quiet_hooks
from mosael_formats.plugin_manifest import MODEL_LIBRARY, SUBJECT_DETECT

LOCAL_DETECTOR = "builtin:local"


class SubjectDetectorUnavailable(CapabilityUnavailable):
    """所选检测器不可用(插件未配置 / 缺权限 / 太旧)。"""


CAPABILITY = Capability(
    name=SUBJECT_DETECT,
    label_key="capability_subject_detect",
    description_key="capability_subject_detect_desc",
    error=SubjectDetectorUnavailable,
    builtins=(Builtin(id=LOCAL_DETECTOR, name_key="subjectDetector_local"),),
    auto_single=False,
)


def register_uses() -> None:
    register_use(Use(SUBJECT_DETECT, "app", fragment("capUse_subjectLocate")))


def _provider_view(db: Session, provider: capabilities.Provider) -> dict[str, Any]:
    has_model_library = False
    if not provider.builtin and provider.instance is not None:
        try:
            has_model_library = MODEL_LIBRARY in plugin_instances.manifest_for(db, provider.instance).provides
        except Exception:  # noqa: BLE001 插件清单坏了就当没有模型库,不要让列表整页失败
            has_model_library = False
    return {
        "id": provider.id,
        "name": provider.name,
        "builtin": provider.builtin,
        "missing": list(provider.missing),
        "tool": provider.tool,
        "model_library": has_model_library,
    }


def list_providers(db: Session, user: User) -> list[dict[str, Any]]:
    return [_provider_view(db, one) for one in capabilities.providers(db, user.id, CAPABILITY)]


def _number(value: Any, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise SubjectDetectorUnavailable("subjectDetectorErr_badOutput", detail=name) from exc
    if not math.isfinite(number):
        raise SubjectDetectorUnavailable("subjectDetectorErr_badOutput", detail=name)
    return number


def _clean_subject(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    cx = max(-1.0, min(1.0, _number(raw.get("cx"), "cx")))
    cy = max(-1.0, min(1.0, _number(raw.get("cy"), "cy")))
    width = max(0.0, _number(raw.get("width", 0.1), "width"))
    height = max(0.0, _number(raw.get("height", 0.1), "height"))
    x1 = raw.get("x1", cx - width / 2.0)
    x2 = raw.get("x2", cx + width / 2.0)
    y1 = raw.get("y1", cy - height / 2.0)
    y2 = raw.get("y2", cy + height / 2.0)
    return {
        "x1": round(max(-1.0, min(1.0, _number(x1, "x1"))), 4),
        "y1": round(max(-1.0, min(1.0, _number(y1, "y1"))), 4),
        "x2": round(max(-1.0, min(1.0, _number(x2, "x2"))), 4),
        "y2": round(max(-1.0, min(1.0, _number(y2, "y2"))), 4),
        "cx": round(cx, 4), "cy": round(cy, 4),
        "width": round(width, 4), "height": round(height, 4),
        "score": round(max(0.0, _number(raw.get("score", 1.0), "score")), 4),
        "label": str(raw.get("label") or ""),
        "method": "plugin",
    }


def _clean_output(output: Any) -> dict[str, Any]:
    if not isinstance(output, dict):
        raise SubjectDetectorUnavailable("subjectDetectorErr_badOutput", detail="not an object")
    raw_frames = output.get("frames")
    if not isinstance(raw_frames, list) or not raw_frames:
        raise SubjectDetectorUnavailable("subjectDetectorErr_badOutput", detail="frames")
    frames: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_frames):
        if not isinstance(raw, dict):
            raise SubjectDetectorUnavailable("subjectDetectorErr_badOutput", detail=f"frames[{index}]")
        subjects = raw.get("subjects") if isinstance(raw.get("subjects"), list) else []
        cleaned = [item for item in (_clean_subject(one) for one in subjects) if item is not None][:6]
        frames.append({"seconds": round(max(0.0, _number(raw.get("seconds", 0.0), "seconds")), 3), "subjects": cleaned})
    raw_focus = output.get("focus") if isinstance(output.get("focus"), dict) else {}
    focus = {
        "x": round(max(-1.0, min(1.0, _number(raw_focus.get("x", 0.0), "focus.x"))), 4),
        "y": round(max(-1.0, min(1.0, _number(raw_focus.get("y", 0.0), "focus.y"))), 4),
        "score": round(max(0.0, _number(raw_focus.get("score", 0.0), "focus.score")), 4),
    }
    return {"frames": frames, "focus": focus, "duration_seconds": round(max(0.0, _number(output.get("duration_seconds", 0.0), "duration_seconds")), 3)}


def detect(
    db: Session, user: User, asset: Asset, source: Any, *, kind: str, times: list[float] | None,
    count: int, method: str, provider_id: str = "",
) -> dict[str, Any]:
    from app.media import subjects as local_subjects

    named = None if provider_id.strip() in ("", "local", LOCAL_DETECTOR) else provider_id.strip()
    provider = capabilities.pick(db, user.id, CAPABILITY, named, subject=asset.name)
    if provider.builtin:
        result = local_subjects.locate(source, kind, times=times, count=count, method=method)
        return {**result, "provider": provider.id, "provider_name": provider.name}
    captured: dict[str, Any] = {}

    def collect(output: dict[str, Any], _scratch: Any) -> dict[str, Any]:
        captured["output"] = _clean_output(output)
        return {"frames": len(captured["output"]["frames"])}

    try:
        plugins_tools.invoke_host(
            db, provider.id, SUBJECT_DETECT,
            {"filename": asset.original_filename or source.name, "kind": kind, "times": times or [],
             "count": count, "method": method},
            files={"file": source}, collect=collect, hooks=quiet_hooks(), record=True,
        )
    except (PluginDomainError, PluginRuntimeError, SubjectDetectorUnavailable) as exc:
        if isinstance(exc, SubjectDetectorUnavailable):
            raise
        raise SubjectDetectorUnavailable("subjectDetectorErr_pluginFailed", plugin=provider.name, detail=str(exc)[:500]) from exc
    if "output" not in captured:
        raise SubjectDetectorUnavailable("subjectDetectorErr_badOutput", detail="no output")
    return {
        **captured["output"],
        "method": method,
        "detected_method": "plugin",
        "provider": provider.id,
        "provider_name": provider.name,
    }
