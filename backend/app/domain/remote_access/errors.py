"""远程访问的领域错误:带文案 key 和 HTTP 状态(由 api/domain_errors 按 OWN_STATUS 翻)。"""

from __future__ import annotations

from app.core.i18n import LocalizedError


class RemoteAccessError(LocalizedError):
    def __init__(self, status: int, key: str, **params: object) -> None:
        super().__init__(key, **params)
        self.status = status
