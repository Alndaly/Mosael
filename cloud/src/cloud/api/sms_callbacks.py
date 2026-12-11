"""腾讯云短信送达回执。

腾讯云在用户真实收到 / 未收到短信后 POST 一个 JSON 数组到控制台配置的回调地址。
`SendSms` 返回 `Code=Ok` 只是受理，**不是送达**；这里按 SerialNo 把最终结果写回群发明细。

安全边界：回调地址必须带 `CLOUD_TENCENT_SMS_CALLBACK_TOKEN` 生成的 query token。
没有配置令牌时接口直接 404，不开放一个任何人都能伪造送达状态的口子。
"""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from cloud.api.deps import DbSession
from cloud.domain import broadcasts as broadcast_domain
from cloud.errors import CloudError

router = APIRouter(tags=["sms"])


class SmsDeliveryStatusIn(BaseModel):
    user_receive_time: str = Field(default="", max_length=40)
    nationcode: str = Field(default="", max_length=8)
    mobile: str = Field(default="", max_length=32)
    report_status: str = Field(default="", max_length=16)
    errmsg: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=300)
    sid: str = Field(default="", max_length=96)


@router.post("/sms/status")
def sms_delivery_status(
    body: list[SmsDeliveryStatusIn],
    request: Request,
    db: DbSession,
) -> dict[str, object]:
    config = request.app.state.config
    expected = config.tencent_sms_callback_token.strip()
    supplied = request.query_params.get("token", "")
    if not expected or not secrets.compare_digest(supplied, expected):
        raise CloudError(404, "not_found")
    updated = broadcast_domain.apply_sms_statuses(
        db,
        [item.model_dump() for item in body],
    )
    db.commit()
    # 腾讯云约定：收到即回 result=0，否则会重试。未知 sid 不报错，避免把整批回调卡住。
    return {"result": 0, "errmsg": "OK", "updated": updated}
