"""对话中的插件管理。只列出本人的连接，不搬运凭据、网址、路径或插件安装源。"""

from __future__ import annotations

import math
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.unit_of_work import after_commit, unit_of_work
from app.db.models import PluginInstance, PluginPackage, User
from app.domain.plugins import host_capabilities, instances as inst, tools
from app.domain.plugins.errors import PluginDomainError
from app.domain.plugins.manifest import manifest_of
from mosael_formats.plugin_manifest import Manifest


def _settings(manifest: Manifest) -> dict[str, dict[str, Any]]:
    # 只允许无自由文本的配置。字符串可能指向代码、服务器地址或外部安装源，仍交给本人。
    return {
        field.key: {
            "type": field.type,
            "options": [opt["value"] for opt in field.options] if field.type == "enum" else [],
        }
        for field in manifest.config
        if not field.secret and field.type in ("boolean", "number", "enum")
    }


def _connection(db: Session, instance: PluginInstance) -> dict[str, Any]:
    return {
        "id": instance.id, "name": instance.name, "enabled": instance.enabled,
        "pending_permissions": inst.pending_permissions(db, instance),
        "exposed_tools": sorted(inst.exposed_tools(db, instance.id)),
        "missing_config": [field.key for field in inst.missing_config_fields(db, instance)],
        "missing_credentials": bool(inst.missing_credentials(db, instance)),
    }


def list_packages(db: Session, user: User, package_id: str = "") -> list[dict[str, Any]]:
    packages = select(PluginPackage).order_by(PluginPackage.id)
    if package_id:
        packages = packages.where(PluginPackage.id == package_id)
    instances = select(PluginInstance).where(PluginInstance.owner_user_id == user.id)
    if package_id:
        instances = instances.where(PluginInstance.package_id == package_id)
    by_package: dict[str, list[PluginInstance]] = {}
    for instance in db.scalars(instances):
        by_package.setdefault(instance.package_id, []).append(instance)
    result = []
    for package in db.scalars(packages):
        manifest = manifest_of(package)
        result.append({
            "id": package.id, "name": manifest.name, "version": package.version, "installed": True,
            "provides": manifest.provides, "permissions": manifest.permissions,
            "config": _settings(manifest),
            "connections": [_connection(db, item) for item in by_package.get(package.id, [])],
        })
    return result


def _validate_config(manifest: Manifest, config: dict[str, Any]) -> None:
    fields = _settings(manifest)
    for key, value in config.items():
        spec = fields.get(key)
        if spec is not None:
            if spec["type"] == "enum" and isinstance(value, str) and value in spec["options"]:
                continue
            if spec["type"] == "boolean" and isinstance(value, bool):
                continue
            if spec["type"] == "number" and type(value) in (float, int) and math.isfinite(value):
                continue
        raise PluginDomainError("pluginAgent_useSettings")


def review(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    package = db.get(PluginPackage, args["package_id"])
    if package is None:
        raise PluginDomainError("pluginErr_notFound")
    manifest = manifest_of(package)
    _validate_config(manifest, args.get("config") or {})
    instance_id = args.get("instance_id") or ""
    name = (args.get("name") or "").strip()
    enabled = args.get("enabled")
    operation = args["operation"]
    info: dict[str, Any] = {"actor": user.id, "package": manifest.name, "version": package.version}
    if operation == "create":
        if instance_id or (not manifest.multiple and db.scalar(select(PluginInstance.id).where(
            PluginInstance.package_id == package.id, PluginInstance.owner_user_id == user.id,
        ))):
            raise PluginDomainError("pluginErr_singleConnection", name=manifest.name)
        return {**info, "name": name or manifest.name, "enabled": bool(enabled)}
    instance = inst.owned(db, instance_id, user.id)
    if not instance or instance.package_id != package.id:
        raise PluginDomainError("routeErr_pluginConnectionNotFound")
    changing = bool(name or args.get("config") or enabled is not None)
    if (operation == "update") != changing:
        raise PluginDomainError("pluginAgent_badChanges")
    return {
        **info, "name": instance.name, "changed_at": instance.updated_at.isoformat(),
        "enabled": instance.enabled if enabled is None else enabled,
    }


def _refresh(instance_id: str, user_id: str, refresh: bool) -> None:
    # 连接和确认回执一起落库后再触发工具发现。对齐失败不会回滚已经批准的操作。
    with unit_of_work() as db:
        instance = inst.owned(db, instance_id, user_id)
        if instance is None:
            return
        if refresh and instance.enabled:
            tools.pull_tools_quietly(db, instance)
        host_capabilities.notify(db, instance, refresh=refresh)


def _cleanup(instance_id: str) -> None:
    from app.domain import local_services, model_library

    local_services.forget_instance(instance_id)
    model_library.drop_cache(instance_id)


def apply(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    if args["_review"] != review(db, user, args):
        raise PluginDomainError("pluginAgent_changed")
    operation = args["operation"]
    config = args.get("config") or {}
    name = (args.get("name") or "").strip()
    enabled = args.get("enabled")
    if operation == "create":
        instance = inst.add(db, args["package_id"], config, name, owner_user_id=user.id, enabled=bool(enabled))
    else:
        instance = inst.owned(db, args["instance_id"], user.id)
        if instance is None:
            raise PluginDomainError("routeErr_pluginConnectionNotFound")
        if operation == "delete":
            instance_id = instance.id
            inst.delete_instance(db, instance)
            after_commit(db, lambda: _cleanup(instance_id))
            return {"instance_id": instance_id, "deleted": True}
        if config:
            inst.write_config(db, instance, config)
        if name:
            instance.name = name
        if enabled is not None:
            instance.enabled = enabled
        db.flush()
    instance_id, user_id = instance.id, user.id
    refresh = bool(config) or enabled is not None or operation == "create"
    after_commit(db, lambda: _refresh(instance_id, user_id, refresh))
    return {"instance_id": instance_id, "enabled": instance.enabled, "name": instance.name}
