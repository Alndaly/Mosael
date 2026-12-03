"""网络素材的第三方钥匙:每人每家的一个 API Key。

**归人不归部署**:Pexels / Pixabay 的免费钥匙有调用配额,用谁的钥匙就该算在谁头上。
Openverse 不需要钥匙,所以这里没有它的行。

钥匙和 ProviderCredential 走同一套落盘加密(`core/secrets_at_rest`);这里不另发明
一种保存方式,否则「库文件泄露」那一类风险会多出一个没人检查的入口。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.secrets_at_rest import EncryptedText
from app.db.model_base import now


class StockCredential(Base):
    """某个人在某个网络素材平台上的钥匙。

    主键是 (平台, 人) 而不是单独一行 id:同一个平台每人只能有一把,换钥匙就是覆盖。
    平台标识与 `domain/stock` 里的适配器 id 一致(openverse / pexels / pixabay)。
    """

    __tablename__ = "stock_credentials"

    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    api_key: Mapped[str] = mapped_column(EncryptedText, nullable=False, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now, nullable=False)
