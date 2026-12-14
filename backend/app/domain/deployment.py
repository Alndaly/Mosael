from __future__ import annotations

from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from app.db.models import DeploymentConfig

"""部署级开关 —— **这台后端**怎么对外。

只有一处读、一处写。此前它是环境变量,于是"改它"意味着能碰到部署机并重启进程;而这是部署
管理员在界面上就该能做的决定(和发邀请码、授予管理员同一类)。

**库是唯一真相**;环境变量只在首次迁移时播一次种(见 core/db._migrate_deployment_config)。
"""


def _row(db: Session) -> DeploymentConfig:
    row = db.get(DeploymentConfig, "default")
    if row is None:
        row = DeploymentConfig(id="default")
        db.add(row)
        db.flush()
    return row


def open_registration(db: Session) -> bool:
    """陌生人能不能自己建账号。"""
    return bool(_row(db).open_registration)


def set_open_registration(db: Session, value: bool) -> None:
    _row(db).open_registration = bool(value)


def shared_host_folders(db: Session) -> list[str]:
    """管理员共享给成员的本机文件夹。校验与判定在 domain/host_files,这里只管存取。"""
    return [str(item) for item in (_row(db).shared_host_folders or [])]


def set_shared_host_folders(db: Session, folders: list[str]) -> None:
    _row(db).shared_host_folders = list(folders)


def coding_sandbox_images(db: Session) -> dict[str, str]:
    """编码沙箱每种项目用的镜像里**改过的**那几项(没改的不在里面)。缺省与挑法在 domain/coding_sandbox/images。"""
    return {str(key): str(value) for key, value in (_row(db).coding_sandbox_images or {}).items()}


def set_coding_sandbox_images(db: Session, chosen: dict[str, str]) -> None:
    _row(db).coding_sandbox_images = {key: value.strip() for key, value in chosen.items() if value.strip()}


def plugin_registry_url(db: Session) -> str:
    """部署管理员配的插件市场索引地址;没配是空串(用哪一份默认由 plugins.registry 决定)。"""
    return (_row(db).plugin_registry_url or "").strip()


def set_plugin_registry_url(db: Session, value: str) -> None:
    _row(db).plugin_registry_url = _normalize_download_url(value)


def update_feed_url(db: Session) -> str:
    """应用更新包的下载根地址;空串 = 只用 GitHub Releases。"""
    return (_row(db).update_feed_url or "").strip()


def set_update_feed_url(db: Session, value: str) -> None:
    _row(db).update_feed_url = _normalize_download_url(value, trailing_slash=True)


def _normalize_download_url(value: str, *, trailing_slash: bool = False) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    try:
        parts = urlsplit(value)
        valid = parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("download source URL must be an absolute http(s) URL")
    return value.rstrip("/") + "/" if trailing_slash else value


def web_url(db: Session) -> str:
    """成员用浏览器打开 Mosael 的地址(ADR 0054);空串 = 没有网页版(桌面单机)。"""
    return (_row(db).web_url or "").strip()


def set_web_url(db: Session, value: str) -> None:
    _row(db).web_url = value.strip()


def outbound_allowlist(db: Session) -> list[str]:
    """用户给的地址可以去的内网地址。解析与判定在 core/outbound_guard,推进进程在 domain/outbound_allowlist。"""
    return [str(item) for item in (_row(db).outbound_allowlist or [])]


def set_outbound_allowlist(db: Session, entries: list[str]) -> None:
    _row(db).outbound_allowlist = list(entries)


#: 任务行保留多久(天),部署管理员能选的几档;`None` = 永久(ADR 0050 D29)。默认 365。
JOB_RETENTION_CHOICES: tuple[int, ...] = (90, 180, 365)


def job_retention_days(db: Session) -> int | None:
    """结束多少天的任务行由保留清理删掉;`None` = 永久保留。"""
    return _row(db).job_retention_days


def set_job_retention_days(db: Session, days: int | None) -> None:
    """只认那几档(或永久):随手填一个 3 天,一次清理就把三天前的执行历史全删了。"""
    if days is not None and days not in JOB_RETENTION_CHOICES:
        raise ValueError(days)
    _row(db).job_retention_days = days
