"""远程访问(ADR 0115):这台电脑作为「主机」的密钥与开关,和被允许连进来的设备。

- `RemoteHost`:每个本地用户一行。主机的 X25519 私钥(落盘加密)、「允许我的其他设备连接」开关、
  「同账号设备自动允许」开关。手机连上来,就是以这个本地用户的身份操作。
- `RemoteDevice`:点过「允许」的设备。**设备的凭据就是它的公钥** —— 握手时认出这把公钥才回第二条消息;
  撤销 = 删掉这一行(并断开它正连着的通道)。

两张表都不放任何通道里的数据;远程会话本身是 `auth_sessions` 里 `kind = "remote"` 的行(见 core/security)。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.secrets_at_rest import EncryptedText
from app.db.model_base import new_id, now


class RemoteHost(Base):
    __tablename__ = "remote_hosts"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    #: 主机静态私钥(32 字节,hex)。落盘加密;只在握手时读出来。
    private_key: Mapped[str] = mapped_column(EncryptedText, nullable=False)
    #: 「允许我的其他设备连接这台电脑」。默认关(ADR 0115 拍板 1)。
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: 同账号的新设备免确认。默认关:每台新设备都要在桌面点一次「允许」(拍板 2)。
    auto_approve: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=now)


class RemoteDevice(Base):
    __tablename__ = "remote_devices"
    __table_args__ = (
        UniqueConstraint("user_id", "public_key", name="uq_remote_devices_user_key"),
        Index("idx_remote_devices_user", "user_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    #: Cloud 报上来的设备名(「Alice 的 iPhone」),只给人认。
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    #: 设备的 X25519 静态公钥,base64url 无填充。
    public_key: Mapped[str] = mapped_column(String(64), nullable=False)
    approved_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=now)
    #: 最近一次握手成功的时刻。
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)
