"""Build the provider payload understood by the pi sidecar.

Agent turns and tool-free Gateway completions share this exact runtime description. Keeping it in
one Module prevents OAuth identity, catalog limits and per-model overrides from drifting between
the two execution surfaces.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.domain.providers import model_limits
from app.domain.providers import models as provider_models
from app.domain.providers.credentials import ResolvedConnection
from app.domain.providers.selection import pi_provider_id


def sidecar_provider(db: Session, profile: ResolvedConnection, model: str) -> dict:
    row = provider_models.get_model(db, profile.id, model)
    payload: dict = {
        "base_url": profile.base_url,
        "api_key": profile.api_key,
        "vendor": profile.vendor,
        "profile_id": profile.id,
    }
    # 由 pi 的原生 Provider 承载的(订阅授权,或 Gemini 这类 API Key 连接):带上 Provider id,sidecar 据此用 pi 自己的
    # 协议实现,而不是拿 base_url 拼一个 OpenAI 兼容端点。钥匙仍是上面那把 api_key;订阅的另带 OAuth 凭据。
    if pi_provider := pi_provider_id(profile.vendor):
        payload["pi_provider"] = pi_provider
    if profile.auth_type == "oauth":
        payload["credential"] = profile.oauth_credential
    else:
        # **窗口和输出额度在这边定死,不留给 sidecar 回退。** sidecar 那侧同样有一套回退
        # (contracts/context-meter-cases.json 钉住两边形状一致),但只有这边看得到内置的
        # 查证表和用户在模型设置里填的值 —— 把"不知道"发过去,sidecar 只能按未知云模型猜,
        # 而界面显示的是这边算出来的数,两个数就对不上了。
        catalog = provider_models.catalog_entry(profile, model)
        resolved = model_limits.resolve(
            model_id=model,
            base_url=profile.base_url or "",
            vendor=profile.vendor,
            override_window=row.context_window if row else None,
            override_output=row.max_output_tokens if row else None,
            catalog_window=catalog.context_window if catalog else None,
            catalog_output=catalog.max_output_tokens if catalog else None,
            reasoning=row.reasoning if row else None,
        )
        payload["context_window"] = resolved.effective_context_window
        payload["max_output_tokens"] = resolved.effective_max_output_tokens
    payload.update(provider_models.runtime_limits(row))
    return payload


def sees_images(provider: dict | None) -> bool | None:
    """这一轮模型收不收得到图片 —— 和 sidecar 拼 `input` 用的是同一条规则(agent-sidecar/src/pi.ts)。

    - 带了 `vision`(用户设过,或参考表查得到):就是它;
    - 没带、走 pi 原生 Provider 的(订阅 / Gemini):pi 自己的目录说了算,这边**不知道** → None;
    - 没带、走 OpenAI 兼容端点的:sidecar 按保守值只发文字 → False。
    """
    if not provider:
        return None
    vision = provider.get("vision")
    if isinstance(vision, bool):
        return vision
    return None if provider.get("pi_provider") else False
