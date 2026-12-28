"""插件连接的管理卡。逐次由本人确认，不授权插件，也不安装代码。"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, StrictBool
from sqlalchemy.orm import Session

from app.core.i18n import fragment
from app.db.models import User
from app.domain.agent.confirmable.registry import CardRequest, ConfirmableTool, Summary, confirmable_tool
from app.domain.agent.errors import ConfirmationError
from app.domain import plugin_connections
from app.domain.plugins.errors import PluginDomainError


class ManagePluginConnection(CardRequest):
    operation: Literal["create", "update", "delete"]
    package_id: str = Field(min_length=1, max_length=160)
    instance_id: str = ""
    name: str = Field(default="", max_length=200)
    enabled: StrictBool | None = None
    config: dict[str, Any] = Field(default_factory=dict)


def _user(db: Session, actor: str | None) -> User:
    user = db.get(User, actor) if actor else None
    if user is None:
        raise ConfirmationError("confirmErr_noActor")
    return user


def _validate(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    try:
        payload["_review"] = plugin_connections.review(db, _user(db, actor), payload)
    except PluginDomainError as exc:
        raise ConfirmationError.relay(exc) from exc


def _summary(db: Session, payload: dict[str, Any]) -> Summary:
    info = payload["_review"]
    fields = {"package": info["package"], "name": info["name"]}
    if payload["operation"] == "delete":
        return "pluginAgent_delete", fields
    return "pluginAgent_change", {
        **fields, "operation": fragment("pluginAgent_create" if payload["operation"] == "create" else "pluginAgent_update"),
        "state": fragment("pluginAgent_enabled" if info["enabled"] else "pluginAgent_disabled"),
        "changes": ", ".join(filter(None, [payload.get("name") or "", *[
            f"{key}={value}" for key, value in (payload.get("config") or {}).items()
        ]])),
    }


def _execute(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    return plugin_connections.apply(db, _user(db, actor), confirmation.payload)


confirmable_tool(ConfirmableTool(
    name="manage_plugin_connection", request=ManagePluginConnection,
    permission="external", cost="none", writes=("plugins",), always_asks=True,
    validate=_validate, summarize=_summary, execute=_execute,
))
