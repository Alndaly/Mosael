"""显式选择的本机对话不可用时，不能把聊天内容改发给个人默认云端。"""

from __future__ import annotations

import pytest

from app.ai.sidecar.pi_client import SidecarError
from app.core.db import SessionLocal
from app.domain.agent.host import NO_CHAT_MODEL, resolve_chat_provider
from app.domain.providers import connections, models
from tests.util import add_provider, fresh_client


def _cloud(db):
    return add_provider(
        db,
        name="默认云端",
        vendor="openai",
        base_url="https://api.invalid/v1",
        api_key="own-key",
        model="cloud-model",
    )


@pytest.mark.parametrize("state", ["disabled", "deleted", "missing", "revoked", "model_disabled"])
def test_pinned_connection_cannot_fall_back_to_a_cloud_default(state):
    fresh_client()
    with SessionLocal() as db:
        cloud = _cloud(db)
        user_id = cloud.owner_user_id
        profile = add_provider(
            db,
            name="本机",
            vendor="ollama" if state != "revoked" else "openai",
            base_url="http://127.0.0.1:11434/v1",
            model="private-local",
            make_default=False,
        )
        profile_id = profile.id
        if state == "disabled":
            profile.enabled = False
        elif state == "deleted":
            connections.delete_connection(db, profile)
        elif state == "missing":
            profile_id = "stale-id"
        elif state == "model_disabled":
            models.get_model(db, profile.id, "private-local").enabled = False
        db.commit()

        # 默认云端确实可用。不指定连接时保留正常行为。
        payload, chosen, _ = resolve_chat_provider(db, None, "", user_id=user_id)
        assert payload["profile_id"] == cloud.id and chosen == "cloud-model"
        with pytest.raises(SidecarError) as caught:
            resolve_chat_provider(db, profile_id, "private-local", user_id=user_id)
        assert caught.value.code == NO_CHAT_MODEL
        assert "重新选择" in caught.value.human
        assert "own-key" not in caught.value.human


def test_temporary_model_without_a_saved_row_stays_on_the_pinned_service():
    fresh_client()
    with SessionLocal() as db:
        cloud = _cloud(db)
        profile = add_provider(db, name="本机", vendor="lmstudio", base_url="http://127.0.0.1:1234/v1")
        db.commit()
        payload, chosen, _ = resolve_chat_provider(db, profile.id, "dynamic-model", user_id=cloud.owner_user_id)
        assert payload["profile_id"] == profile.id and chosen == "dynamic-model"


def test_oauth_gateway_with_dynamic_catalog_does_not_need_an_openai_url_or_key():
    fresh_client()
    with SessionLocal() as db:
        cloud = _cloud(db)
        profile = add_provider(
            db,
            name="订阅",
            vendor="anthropic",
            auth_type="oauth",
            oauth_credential={"type": "oauth", "access": "test-only"},
            model_catalog=[{"id": "claude-dynamic"}],
        )
        db.commit()
        payload, chosen, _ = resolve_chat_provider(db, profile.id, "claude-dynamic", user_id=cloud.owner_user_id)
        assert payload["pi_provider"] == "anthropic"
        assert payload["profile_id"] == profile.id and chosen == "claude-dynamic"
