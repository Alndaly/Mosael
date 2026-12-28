from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.ai.runtime import separation_models
from app.api.deps import CurrentUser, DbSession
from app.api.schemas import SeparationEngineOut
from app.core.i18n import get_current_locale, tr, translate_fields
from app.domain.permissions import ensure_deployment_admin

router = APIRouter(tags=["separation"])

#: 行里存的是文案 key 的那几栏,在出口按读的人的语言翻。
_TRANSLATED = ("label", "detail", "size", "message")


@router.get("/separation/engines", response_model=list[SeparationEngineOut])
def list_separation_engines(user: CurrentUser) -> list[dict]:
    """人声/背景音分离引擎,以及它们装没装。"""
    # 领域里存的是 key,**在出口翻译**(见 core/i18n)——领域数据不必知道语言。
    locale = get_current_locale()
    return [translate_fields(row, _TRANSLATED, locale) for row in separation_models.list_status()]


@router.post("/separation/engines/{engine}/install", response_model=SeparationEngineOut)
def install_separation_engine(engine: str, db: DbSession, user: CurrentUser) -> dict:
    """把这个引擎的运行环境装上(建 venv + 装依赖)。

    和下载转写模型同一条:往**后端主机**上装东西是部署级动作,不属于任何工作区。
    """
    ensure_deployment_admin(db, user)
    try:
        return separation_models.start_install(engine)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=tr("routeErr_unknownSeparationEngine")) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/separation/engines/{engine}/cancel", status_code=204)
def cancel_separation_engine(engine: str, db: DbSession, user: CurrentUser) -> None:
    ensure_deployment_admin(db, user)
    try:
        separation_models.cancel_install(engine)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=tr("routeErr_unknownSeparationEngine")) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.delete("/separation/engines/{engine}", response_model=SeparationEngineOut)
def remove_separation_engine(engine: str, db: DbSession, user: CurrentUser) -> dict:
    """删掉这个分离引擎的托管运行环境与权重。

    和安装同一道门:删的是**后端主机**上的东西,不属于任何工作区。
    """
    ensure_deployment_admin(db, user)
    try:
        row = separation_models.remove(engine)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=tr("routeErr_unknownSeparationEngine")) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return translate_fields(row, _TRANSLATED, get_current_locale())
