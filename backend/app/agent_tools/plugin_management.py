"""插件管理。涉及安装、授权和凭据时只给用户通往本机插件页的入口。"""
from __future__ import annotations

import re
from typing import Any

from app.agent_tools.registry import REQUESTED_BY, ToolCallerError, confirmation_reply, default_workspace_id, open_card, tool, use_case
from app.domain import plugin_connections, plugin_page
from app.domain.permissions import ensure_deployment_admin


@tool(effect="reads", audience="in_app")
def list_plugin_packages(package_id: str = "", include_market: bool = False) -> list[dict[str, Any]]:
    """List installed plugin packages, capabilities, permissions, editable fields and MY connections.

    include_market=true also requests the admin-only marketplace index and adds uninstalled packages.
    Use open_plugin_settings to let the user install or authorize a plugin themselves.
    """
    def listed(db, user):
        found = plugin_connections.list_packages(db, user, package_id)
        if include_market:
            ensure_deployment_admin(db, user)
            seen = {one["id"] for one in found}
            market = plugin_page.market_page(db)
            if market["index_error"]:
                raise ToolCallerError("pluginAgent_marketUnavailable")
            for entry in market["plugins"]:
                if entry["id"] not in seen and (not package_id or package_id == entry["id"]):
                    found.append({key: entry[key] for key in ("id", "name", "version", "provides", "permissions")} |
                                 {"installed": False})
        return found
    return use_case(listed)


@tool(effect="reads", audience="in_app")
def open_plugin_settings(package_id: str) -> dict[str, Any]:
    """Show a clickable plugin page link. For new packages the link opens the marketplace.

    Use for installation/removal, updates, local services, credentials, permissions, URLs, paths or
    tool exposure. Only supply a plugin ID from list_plugin_packages. A person must finish the action.
    """
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,159}", package_id):
        raise ToolCallerError("pluginAgent_badPackage")
    return {"plugin_settings": package_id, "requires_user_action": True}


@tool(effect="confirms", audience="in_app")
def manage_plugin_connection(
    operation: str,
    package_id: str,
    instance_id: str = "",
    name: str = "",
    enabled: bool | None = None,
    config: dict[str, Any] | None = None,
    workspace_id: str = "",
) -> dict[str, Any]:
    """Confirm create, update (including enable/disable), or delete of one personal plugin connection.

    Select package_id, instance_id and allowed enum/number/boolean config fields via list_plugin_packages.
    New connections default to disabled without grants. For update/delete supply instance_id. Deleting
    a connection removes that connection's credentials and grants but keeps the installed plugin.
    NEVER include secrets, arbitrary text fields or URLs. For those, show open_plugin_settings instead.
    """
    return confirmation_reply(open_card({
        "tool": "manage_plugin_connection", "workspace_id": workspace_id or default_workspace_id(),
        "requested_by": REQUESTED_BY.get(),
        "payload": {"operation": operation, "package_id": package_id, "instance_id": instance_id,
                    "name": name, "enabled": enabled, "config": config or {}},
    }))
