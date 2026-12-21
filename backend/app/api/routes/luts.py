from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse

from app.api.deps import CurrentUser, DbSession, Tx
from app.api.responses import file_response
from app.api.schemas import LutOut, LutUpdate
from app.core.i18n import tr
from app.db.models import Lut
from app.domain.luts import use_cases as luts
from app.media.paths import resolve_key

router = APIRouter(tags=["luts"])


@router.get("/luts", response_model=list[LutOut])
def list_luts(workspace_id: str, db: DbSession, user: CurrentUser) -> list[Lut]:
    return luts.list_luts(db, user, workspace_id)


@router.post("/luts", response_model=LutOut)
def upload_lut(
    db: Tx,
    user: CurrentUser,
    workspace_id: str = Form(...),
    name: str | None = Form(None),
    file: UploadFile = File(...),
) -> Lut:
    return luts.upload_lut(db, user, workspace_id, file, name)


@router.get("/luts/{lut_id}/file")
def get_lut_file(lut_id: str, db: DbSession, user: CurrentUser) -> FileResponse:
    """`.cube` 原文,监视器拿去套色。"""
    path = resolve_key(luts.readable_lut(db, user, lut_id).file_key)
    if not path.is_file():
        raise HTTPException(status_code=404, detail=tr("routeErr_lutFileMissing"))
    return file_response(db, path, media_type="text/plain")


@router.patch("/luts/{lut_id}", response_model=LutOut)
def rename_lut(lut_id: str, body: LutUpdate, db: Tx, user: CurrentUser) -> Lut:
    return luts.rename_lut(db, user, lut_id, body.name)


@router.delete("/luts/{lut_id}", status_code=204)
def delete_lut(lut_id: str, db: Tx, user: CurrentUser) -> Response:
    luts.delete_lut(db, user, lut_id)
    return Response(status_code=204)
