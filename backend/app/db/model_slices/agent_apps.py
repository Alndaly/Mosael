"""外部应用(ADR 0125 决定 1):用户授权过的一个外部宿主 —— Claude Code、Codex、一段脚本。

一行就是一次授权:叫什么、属于谁、限定在哪个工作区、能做哪几类事(`scopes`)、能替用户确认哪几档确认卡(`approves`)。
它的凭据是 `auth_sessions` 里 `kind = "app"` 的那一行(只存摘要,`app_id` 指回这里,见 core/security.mint_app_session)。

**吊销不删行**:批过的确认卡在 `decided_via` 里记着是哪个应用代为确认的,删了这一行,那条留痕就指向一个查不到的名字。
吊销 = 写上 `revoked_at` 并删掉它的凭据行;列表只给还在用的。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.db.model_base import new_id, now


class AgentApp(Base):
    __tablename__ = "agent_apps"
    __table_args__ = (Index("idx_agent_apps_user", "user_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    #: 用户起的名字(「Claude Code」「每日备份脚本」),只给人认。
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    #: 这个应用只能碰这一个工作区(见 core/credential_scope:工作区闸在 domain/permissions 里只此一处)。
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    #: 能做哪几类事:`agent:run` / `tools:call` / `cards:approve`(见 core/app_scopes)。
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    #: 能替用户确认哪几档确认卡(权限档的名字,见 domain/agent/tools/catalog.Permission)。只在有 `cards:approve` 时非空。
    approves: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=now)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)
