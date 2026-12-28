"""企业对话接入按当前用户的密钥和连接地区执行，禁止猜目录或借用服务进程的云凭证。"""

from __future__ import annotations

import pytest

from app.ai.sidecar.pi_client import sidecar_env
from app.core.db import SessionLocal
from app.db.models import ProviderProfile
from app.domain import ai_chat
from app.domain.providers import credentials, health, models, runtime, thinking
from tests.util import fresh_client


@pytest.mark.parametrize(
    ("vendor", "model_id", "options", "endpoint"),
    [
        (
            "amazon-bedrock",
            "us.anthropic.claude-sonnet-4-6",
            {"region": "us-west-2"},
            "https://bedrock-runtime.us-west-2.amazonaws.com",
        ),
        ("google-vertex", "gemini-2.5-pro", {}, "https://aiplatform.googleapis.com"),
    ],
)
def test_personal_key_connection_uses_native_agent_and_gateway_only(vendor, model_id, options, endpoint):
    client = fresh_client()
    presets = {row["vendor"]: row for row in client.get("/api/settings/provider-vendors").json()}
    preset = presets[vendor]
    assert preset["native_chat"] and preset["auth"] == ["api_key"]
    assert preset["capability_ids"] == ["chat"]
    fields = {field["key"]: field for field in preset["fields"]}
    assert fields["api_key"]["required"] and fields["api_key"]["secret"]
    assert "base_url" not in fields
    config = {"api_key": "owner-personal-key", "default_model": model_id, **options}
    response = client.post("/api/settings/providers", json={"vendor": vendor, "name": vendor, "config": config})
    assert response.is_success, response.text
    assert "owner-personal-key" not in response.text
    with SessionLocal() as db:
        profile = db.get(ProviderProfile, response.json()["id"])
        assert credentials.resolve_connection(db, profile, "other") is None
        conn = credentials.resolve_connection(db, profile, profile.owner_user_id)
        assert conn is not None and conn.base_url == endpoint
        assert not health.probe(conn).supported
        assert models.catalog(conn) == []
        assert models.evidenced_capabilities(vendor, model_id) == ["chat"]
        with pytest.raises(ai_chat.AiChatError) as caught:
            ai_chat.target_for(db, conn, surface="direct")
        assert caught.value.key == "aiChat_nativeOnly"
        assert ai_chat.target_for(db, conn, surface="automation").model == model_id
        payload = runtime.sidecar_provider(db, conn, model_id)
        assert payload["pi_provider"] == vendor and payload["api_key"] == "owner-personal-key"
        assert payload["base_url"] == endpoint and "credential" not in payload


def test_bedrock_region_cannot_redirect_key_to_another_host():
    client = fresh_client()
    data = {"name": "AWS", "vendor": "amazon-bedrock", "config": {"region": "us-west-2.example.org/"}}
    result = client.post("/api/settings/providers", json=data)
    assert result.status_code == 422 and "us-east-1" in result.text
    result = client.post("/api/settings/providers", json={**data, "config": {}})
    assert result.is_success and result.json()["base_url"] == "https://bedrock-runtime.us-east-1.amazonaws.com"


def test_vertex_is_gemini_chat_only_and_uses_its_thinking_levels():
    assert models.evidenced_capabilities("google-vertex", "imagen-4.0-generate-001") == []
    assert thinking.profile_for("google-vertex", "gemini-2.5-pro") == thinking.profile_for("google", "gemini-2.5-pro")


def test_sidecar_ignores_machine_cloud_profile_region_and_endpoint():
    ambient = {
        "AWS_PROFILE": "other",
        "AWS_REGION": "us-west-1",
        "AWS_BEDROCK_SKIP_AUTH": "1",
        "AWS_ENDPOINT_URL_BEDROCK_RUNTIME": "https://unrelated.invalid",
        "GOOGLE_CLOUD_PROJECT": "other",
        "GOOGLE_VERTEX_BASE_URL": "https://unrelated.invalid",
        "GCLOUD_PROJECT": "other",
    }
    env = sidecar_env(ambient)
    assert not (env.keys() & ambient.keys())
    assert env["AWS_EC2_METADATA_DISABLED"] == "true"
    assert env["AWS_IGNORE_CONFIGURED_ENDPOINT_URLS"] == "true"
