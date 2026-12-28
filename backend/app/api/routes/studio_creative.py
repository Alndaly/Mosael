"""One-click setup is deliberately limited to the offline plugins we ship."""

from __future__ import annotations


from fastapi import APIRouter, HTTPException
from pydantic import ConfigDict, StrictBool

from app.api.deps import CurrentUser, DbSession
from app.api.schemas.base import ApiModel
from app.api.schemas.studio_models import StudioInstallTask
from app.core.i18n import tr
from app.domain.permissions import ensure_deployment_admin
from app.domain.studio_models import creative, tasks

router = APIRouter(prefix="/studio/creative", tags=["studio"])


class CreativeInstall(ApiModel):
    model_config = ConfigDict(extra="forbid")
    confirm_run_code: StrictBool


def _key(plugin: str) -> str:
    if plugin not in creative.ENGINES:
        raise HTTPException(404, tr("creativeErr_unknown"))
    return "creative-" + plugin


@router.get("/{plugin}", response_model=StudioInstallTask | None)
def creative_status(plugin: str, db: DbSession, user: CurrentUser) -> dict | None:
    ensure_deployment_admin(db, user)
    return tasks.get(user.id, _key(plugin))


@router.post("/{plugin}", response_model=StudioInstallTask)
def install_creative(plugin: str, body: CreativeInstall, db: DbSession, user: CurrentUser) -> dict:
    ensure_deployment_admin(db, user)
    if not body.confirm_run_code:
        raise HTTPException(422, tr("creativeErr_permission"))
    key = _key(plugin)
    try:
        return tasks.submit(user.id, key, creative.ENGINES[plugin].name, creative.setup(user.id, plugin))
    except tasks.TaskError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.delete("/{plugin}", response_model=StudioInstallTask)
def cancel_creative(plugin: str, db: DbSession, user: CurrentUser) -> dict:
    ensure_deployment_admin(db, user)
    try:
        return tasks.cancel(user.id, _key(plugin))
    except tasks.TaskError as exc:
        raise HTTPException(409, str(exc)) from exc
