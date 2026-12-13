"""子智能体用哪个模型、思考到哪一档(ADR 0126 决定 1)。

**由人定,不由模型选。** 人在「设置 → 智能体 → 子智能体」里设:模型 + 思考档(存在默认模型表的「subagent」用途格)。主智能体派发时不能自己挑
—— 挑贵的是花用户的钱,而派发那一刻用户看不见。

- 没设模型 = **跟随这段对话的模型**(那一格的模型连接停用了也一样:默认解析回 None,见 providers.models.resolve_default;
  设置页那一行同时标出「这条连接用不了」)。这和对话那格的「没设就报错」不同:子智能体本来就有一个现成的答案 ——
  它此前一直用的就是对话的模型。
- 没设思考档 = 关(子智能体此前写死的行为)。设了而模型发不出这一档时,pi 按模型能发的档位就近取(`clampThinkingLevel`),
  不会因此 400。

账记在**它实际用的那个模型**上(host 的 `_bill_subagents`),所以这里连同连接 id 与供应商名一起给。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.ai.sidecar.pi_client import SubagentChoice
from app.domain.providers import credentials as provider_credentials
from app.domain.providers import models as provider_models
from app.domain.providers.defaults import get_row
from app.domain.providers.runtime import sidecar_provider

#: 设置里那一格的名字(`domain/providers/defaults.DEFAULT_ROLES`)。
SUBAGENT_SLOT = "subagent"


@dataclass(frozen=True)
class SubagentModel:
    thinking_level: str = "off"
    #: 发给 sidecar 的供应商描述;None = 跟随这段对话的模型。
    provider: dict | None = None
    model: str = ""
    #: 记账用:实际用的那条连接与供应商。跟随对话时为空,由调用方用这一轮的那一份。
    profile_id: str = ""
    vendor: str = ""

    def choice(self) -> SubagentChoice:
        """交给运行时的那一份(见 ai/sidecar/pi_client.SubagentChoice)。"""
        return {"provider": self.provider, "model": self.model, "thinking_level": self.thinking_level}


def choose_subagent_model(db: Session, user_id: str | None) -> SubagentModel:
    """**这个人**给子智能体选的模型与思考档。没有人(后台路径)就是今天的行为:跟随对话、不思考。"""
    row = get_row(db, SUBAGENT_SLOT, user_id)
    thinking_level = (row.thinking_level if row is not None else None) or "off"
    chosen = provider_models.resolve_default(db, SUBAGENT_SLOT, user_id)
    if chosen is None:
        return SubagentModel(thinking_level=thinking_level)
    connection = provider_credentials.resolve_connection(db, chosen.profile, user_id)
    if connection is None:
        # 连接在,但这个人用不了它(别人的连接、钥匙不在):和停用同一种结局 —— 跟随对话的模型。
        return SubagentModel(thinking_level=thinking_level)
    return SubagentModel(
        thinking_level=thinking_level,
        provider=sidecar_provider(db, connection, chosen.model_id),
        model=chosen.model_id,
        profile_id=connection.id,
        vendor=connection.vendor,
    )
