from __future__ import annotations

from sqlalchemy.orm import Session

from app.db.models import ProviderDefault, ProviderModel
from app.domain.providers.thinking import ThinkingLevel

"""每种能力的默认供应商解析(统一到 ProviderProfile)。
capability: chat / image / video / audio / podcast。"""

#: 能设默认模型的那几种能力。它曾经和 providers.ALL_CAPABILITY_IDS 差一项(embedding),
#: 而那一项在弹窗里没有格子、在模型行上却有标签 —— 有人照着错的那份抄过一次。当前产品没有
#: embedding 消费者,两份因此重新对齐;别再让它们分叉。
#:
#: **语音合成(tts)不在其中**(ADR 0087 §4):念字的模型是音色选择的一部分(`VoiceRef.model`)—— 百炼的音色按模型给,
#: 复刻出的音色绑死在建它的模型上,模型另存一格就会和音色对不上。旧的 tts 默认由迁移写进同一个人的朗读偏好后删掉。
DEFAULTABLE_CAPABILITIES = ("chat", "image", "video", "audio", "podcast")

#: 能设默认、但**不是一种模型能力**的格子:它挑的是某种能力的模型,用在别处(ADR 0126 决定 1)。
#: 子智能体用的是对话模型;单独一格,是因为派出去的调查(把 40 个素材看一遍)值得一个更便宜的模型,对话本身要好的那个。
#: 它不进 DEFAULTABLE_CAPABILITIES:那份同时是 `list_provider_models` 的能力词汇,而没有哪个模型的能力叫「子智能体」。
DEFAULT_ROLES: dict[str, str] = {"subagent": "chat"}

#: 设置页上能设默认的全部格子:能力本身,加上用途。`ProviderDefault.capability` 存的就是这里的一个词。
DEFAULT_SLOTS: tuple[str, ...] = (*DEFAULTABLE_CAPABILITIES, *DEFAULT_ROLES)


def model_capability_of(slot: str) -> str:
    """这一格要的模型能力:能力格就是它自己,用途格查 `DEFAULT_ROLES`。"""
    return DEFAULT_ROLES.get(slot, slot)


def get_row(db: Session, capability: str, user_id: str | None) -> ProviderDefault | None:
    """这个人在这项能力下的默认:**他自己那一条,没有就没有**。

    这里没有回退。曾经有过「部署默认」作为兜底 —— 一行 `owner_user_id=""`,给"还没设过的人"
    当起点 —— 删掉了。它看起来温和(只在你没设时才生效),但造成的正是这个应用里反复出现的
    那种误解:界面上你没选过任何模型,回答却来自某个你不知道的模型,花的是你的额度、用的是
    你的钥匙,而你从没同意过。

    和凭据解析同一个形状(见 domain/providers/credentials.pick),理由也同一条:替人做的选择
    必须是他自己做的。
    """
    if not user_id:
        return None
    return db.get(ProviderDefault, {"capability": capability, "owner_user_id": user_id})


def set_default(
    db: Session,
    capability: str,
    model: ProviderModel | None,
    *,
    owner_user_id: str,
    thinking_level: ThinkingLevel | None = None,
) -> None:
    """把**某个人**某一格的默认指到一行模型上。`None` = 清除。`thinking_level` 一并覆盖(见 `ProviderDefault.thinking_level`)。

    只写他自己那一条。没有"替所有人写一条"这回事(见 get_row)。

    写在这里而不是 provider_models 里:ProviderDefault 归本模块所有(见 domain/ownership.py),
    跨域直接构造会绕过归属约束 —— 棘轮测试当场拦下过。

    """
    row = db.get(ProviderDefault, {"capability": capability, "owner_user_id": owner_user_id})
    if row is None:
        row = ProviderDefault(capability=capability, owner_user_id=owner_user_id)
        db.add(row)
    row.provider_model_id = model.id if model is not None else None
    row.thinking_level = thinking_level
