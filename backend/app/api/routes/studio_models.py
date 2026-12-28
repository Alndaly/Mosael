"""Local administrator actions for AI Studio. Credentials, ports and original file contents stay on the host."""

from __future__ import annotations

import hashlib
from collections.abc import Generator
from contextlib import contextmanager
from typing import Literal

from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentUser, DbSession, Tx
from app.api.schemas import (
    StudioChatChoice,
    StudioInstallTask,
    StudioLocalService,
    StudioLocalTarget,
    StudioModelInstall,
    StudioModelOverview,
    StudioModelPlan,
    StudioModelSource,
    StudioModelTiming,
    StudioOllamaPull,
    StudioRepository,
    StudioSearchHit,
    StudioSelection,
    StudioServiceSelection,
)
from app.core.config import settings
from app.core.i18n import tr
from app.domain.permissions import ensure_deployment_admin
from app.domain.providers import studio_probe, studio_services
from app.domain.studio_models import hub, library, tasks
from app.domain.studio_models.hub.contracts import HubError
from app.domain.studio_models.runtime.control import RuntimeFailure

router = APIRouter(prefix="/studio/models", tags=["studio-models"])


@contextmanager
def _checked() -> Generator[None]:
    try:
        yield
    except (tasks.TaskError, HubError, RuntimeFailure) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("", response_model=StudioModelOverview)
def studio_models(db: DbSession, user: CurrentUser):
    ensure_deployment_admin(db, user)
    with _checked():
        return library.snapshot(user.id)


@router.get("/discover", response_model=list[StudioLocalService])
def discover_local_models(db: DbSession, user: CurrentUser):
    ensure_deployment_admin(db, user)
    return studio_services.discover()


@router.post("/services/{vendor}/start", response_model=StudioLocalService)
def start_local_service(vendor: Literal["ollama", "lmstudio"], db: DbSession, user: CurrentUser):
    ensure_deployment_admin(db, user)
    if not settings.local_desktop:
        raise HTTPException(status_code=403, detail=tr("routeErr_localServiceRequiresDesktop"))
    with _checked():
        return studio_services.start_service(vendor)


@router.post("/probe", response_model=StudioModelTiming)
def probe_local_model(body: StudioLocalTarget, db: DbSession, user: CurrentUser):
    ensure_deployment_admin(db, user)
    with _checked():
        return studio_probe.probe(body.vendor, body.model)


@router.post("/connect", response_model=StudioChatChoice)
def connect_local_model(body: StudioServiceSelection, db: Tx, user: CurrentUser):
    ensure_deployment_admin(db, user)
    with _checked():
        return studio_services.activate(db, user.id, body.vendor, body.model, allow_remote=body.allow_remote)


@router.get("/search", response_model=list[StudioSearchHit])
def search_studio_models(source: str, query: str, db: DbSession, user: CurrentUser):
    ensure_deployment_admin(db, user)
    with _checked():
        return hub.search(source, query)


@router.get("/details", response_model=StudioRepository)
def get_studio_model_details(source: str, repo: str, db: DbSession, user: CurrentUser):
    ensure_deployment_admin(db, user)
    with _checked():
        return hub.details(source, repo)


@router.post("/plan", response_model=StudioModelPlan)
def plan_studio_model(body: StudioModelSource, db: DbSession, user: CurrentUser):
    ensure_deployment_admin(db, user)
    with _checked():
        entry, _ = library.prepare(user.id, **body.model_dump())
        return library.preview(user.id, entry)


@router.post("/install", response_model=StudioInstallTask)
def install_studio_model(body: StudioModelInstall, db: DbSession, user: CurrentUser):
    ensure_deployment_admin(db, user)
    with _checked():
        return library.install(user.id, **body.model_dump())


@router.post("/pull", response_model=StudioInstallTask)
def pull_ollama_model(body: StudioOllamaPull, db: DbSession, user: CurrentUser):
    ensure_deployment_admin(db, user)
    with _checked():
        name = studio_services.pull_name(body.model)
        key = "ollama-" + hashlib.sha256(name.encode()).hexdigest()[:20]
        return tasks.submit(user.id, key, name, lambda report, stop: studio_services.pull(name, report, stop))


@router.post("/select", response_model=StudioChatChoice)
def select_studio_model(body: StudioSelection, db: Tx, user: CurrentUser):
    ensure_deployment_admin(db, user)
    with _checked():
        return studio_services.activate_managed(db, user.id, body.key)


@router.post("/{key}/start", response_model=StudioInstallTask)
def start_studio_model(key: str, db: DbSession, user: CurrentUser):
    ensure_deployment_admin(db, user)
    with _checked():
        return library.start(user.id, key)


@router.post("/{key}/stop", status_code=204)
def stop_studio_model(key: str, db: DbSession, user: CurrentUser) -> None:
    ensure_deployment_admin(db, user)
    with _checked():
        library.stop(user.id, key)


@router.post("/{key}/cancel", response_model=StudioInstallTask)
def cancel_studio_install(key: str, db: DbSession, user: CurrentUser):
    ensure_deployment_admin(db, user)
    with _checked():
        return tasks.cancel(user.id, key)


@router.delete("/{key}", status_code=204)
def remove_studio_model(key: str, db: Tx, user: CurrentUser) -> None:
    ensure_deployment_admin(db, user)
    with _checked():
        studio_services.forget(db, user.id, key)
