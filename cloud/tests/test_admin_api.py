"""管理端 API:成员 / 角色 / 积分 / 套餐 / 模型目录。"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import httpx2
from cryptography.fernet import Fernet
from sqlalchemy import select

from cloud.domain import admin_console
from cloud.domain import roles as role_admin
from cloud.models import (
    CloudGatewayCall,
    CloudGatewayModel,
    CloudGenerationJob,
    CloudOrder,
    CloudPlan,
    CloudUpstreamChannel,
    CloudUpstreamProvider,
    CloudUser,
    now,
)
from conftest import PASSWORD, api, login, signup


def make_admin(client, email="admin@example.com"):
    signup(client, email=email, password=PASSWORD)
    with client.app.state.db.session() as db:
        user = db.scalar(select(CloudUser).where(CloudUser.email == email))
        role_admin.grant(db, user)
        db.commit()
    return user.id


def test_admin_overview_users_and_role_changes(client):
    make_admin(client)
    signup(client, email="member@example.com", password=PASSWORD)
    login(client, email="admin@example.com", password=PASSWORD)
    with client.app.state.db.session() as db:
        member_id = db.scalar(select(CloudUser.id).where(CloudUser.email == "member@example.com"))

    overview = client.get(api("/admin/overview"))
    assert overview.status_code == 200
    assert overview.json()["users"] == 2
    assert overview.json()["admins"] == 1

    users = client.get(api("/admin/users"), params={"q": "member"})
    assert users.status_code == 200
    assert users.json()["users"][0]["email"] == "member@example.com"
    assert users.json()["total"] == 2
    paged = client.get(api("/admin/users"), params={"page": 1, "page_size": 1})
    assert paged.status_code == 200
    assert paged.json()["total"] == 2 and len(paged.json()["users"]) == 1
    admins = client.get(api("/admin/users"), params={"role": "admin"})
    assert admins.json()["total"] == 1

    promoted = client.post(api(f"/admin/users/{member_id}/role"), json={"role": "admin"})
    assert promoted.status_code == 200
    assert promoted.json()["user"]["role"] == "admin"

    demoted = client.post(api(f"/admin/users/{member_id}/role"), json={"role": "member"})
    assert demoted.status_code == 200
    assert demoted.json()["user"]["role"] == "member"

    events = client.get(api("/admin/audit")).json()["events"]
    assert [one["action"] for one in events[:2]] == ["user.role", "user.role"]
    assert events[0]["actor_email"] == "admin@example.com"
    assert "password" not in str(events).lower()


def test_last_admin_cannot_be_demoted(client):
    admin_id = make_admin(client)
    response = client.post(api(f"/admin/users/{admin_id}/role"), json={"role": "member"})
    assert response.status_code == 409
    assert response.json()["error"] == "last_admin"


def test_admin_can_reset_a_members_password_and_invalidates_sessions(client):
    make_admin(client)
    signup(client, email="reset@example.com", password=PASSWORD)
    login(client, email="admin@example.com", password=PASSWORD)
    with client.app.state.db.session() as db:
        customer_id = db.scalar(select(CloudUser.id).where(CloudUser.email == "reset@example.com"))

    reset = client.post(api(f"/admin/users/{customer_id}/reset-password"))
    assert reset.status_code == 200, reset.text
    temporary = reset.json()["temporary_password"]
    assert len(temporary) >= 8

    old = client.post(api("/login"), json={"email": "reset@example.com", "password": PASSWORD})
    assert old.status_code == 401
    fresh = client.post(api("/login"), json={"email": "reset@example.com", "password": temporary})
    assert fresh.status_code == 200, fresh.text
    login(client, email="admin@example.com", password=PASSWORD)

    with client.app.state.db.session() as db:
        db_user = db.scalar(select(CloudUser).where(CloudUser.email == "admin@example.com"))
        self_reset = client.post(api(f"/admin/users/{db_user.id}/reset-password"))
    assert self_reset.status_code == 400
    assert self_reset.json()["error"] == "cannot_reset_self"


def test_admin_can_gift_credits_and_subscribe(client):
    make_admin(client)
    signup(client, email="customer@example.com", password=PASSWORD)
    login(client, email="admin@example.com", password=PASSWORD)
    with client.app.state.db.session() as db:
        customer_id = db.scalar(select(CloudUser.id).where(CloudUser.email == "customer@example.com"))

    gift = client.post(api(f"/admin/users/{customer_id}/credits"), json={"credits": 100, "days": 30, "note": "test"})
    assert gift.status_code == 200, gift.text
    assert gift.json()["user"]["credits"] == 100

    plan = client.post(
        api("/admin/plans"),
        json={"slug": "pro", "name": "Pro", "period": "month", "monthly_credits": 200, "credit_ttl_days": 60, "on_sale": False},
    )
    assert plan.status_code == 201, plan.text
    subscribed = client.post(api(f"/admin/users/{customer_id}/subscriptions"), json={"plan": "pro"})
    assert subscribed.status_code == 200, subscribed.text
    assert subscribed.json()["user"]["subscription"]["plan"] == "pro"
    assert subscribed.json()["user"]["credits"] > 100
    plans = client.get(api("/admin/plans")).json()["plans"]
    assert next(one for one in plans if one["slug"] == "pro")["active_subscriptions"] == 1


def test_admin_can_test_provider_and_import_upstream_models(client):
    make_admin(client)
    with client.app.state.db.session() as db:
        provider = CloudUpstreamProvider(
            name="Local gateway",
            adapter="openai",
            base_url="https://gateway.example/v1",
            api_key_encrypted="",
            config={},
        )
        db.add(provider)
        db.commit()
        provider_id = provider.id

    def handler(request: httpx2.Request) -> httpx2.Response:
        assert str(request.url) == "https://gateway.example/v1/models"
        return httpx2.Response(200, json={"data": [{
            "id": "local/chat",
            "display_name": "Local Chat",
            #: 网关字段名并不统一:这里故意用 context_window / max_tokens,目录仍要认出。
            "context_window": "32000",
            "max_tokens": 4096,
            "pricing": {"prompt": "0.0000001", "completion": "0.0000004"},
        }]})

    with client.app.state.db.session() as db:
        tested = admin_console.test_provider(
            db, client.app.state.config, provider_id, transport=httpx2.MockTransport(handler)
        )
        assert tested["ok"] is True
        assert tested["models_count"] == 1

        listed = admin_console.list_provider_models(
            db, client.app.state.config, provider_id, transport=httpx2.MockTransport(handler)
        )["models"]
        assert listed[0]["id"] == "local/chat"
        assert listed[0]["imported"] is False
        assert listed[0]["context_length"] == 32000
        assert listed[0]["max_output_tokens"] == 4096
        assert listed[0]["suggested_input"] >= 1

        report = admin_console.import_provider_models(db, provider_id, [{
            "id": "local/chat",
            "label": "Local Chat",
            "max_output_tokens": 4096,
            "token_input": 1,
            "token_output": 3,
        }])
        db.commit()
        assert report == {"created": 1, "reused": 0, "channels": 1, "skipped": 0}
        model = db.scalar(select(CloudGatewayModel).where(CloudGatewayModel.label == "Local Chat"))
        assert model is not None
        channel = db.scalar(select(CloudUpstreamChannel).where(CloudUpstreamChannel.provider_id == provider_id))
        assert channel is not None
        assert channel.upstream_model == "local/chat"
        assert channel.model_id == model.id
        provider_model_id = model.id
        refreshed = admin_console.list_provider_models(
            db, client.app.state.config, provider_id, transport=httpx2.MockTransport(handler)
        )["models"]
        assert refreshed[0]["imported"] is True
        assert refreshed[0]["model_id"] == provider_model_id
        assert (refreshed[0]["current_input"], refreshed[0]["current_output"]) == (1, 3)

    login(client, email="admin@example.com", password=PASSWORD)
    changed = client.post(
        api(f"/admin/providers/{provider_id}/models/rates"),
        json={"models": [{"model_id": provider_model_id, "token_input": 2, "token_output": 8}]},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["result"] == {"updated": 1, "unchanged": 0, "skipped": 0}
    with client.app.state.db.session() as db:
        prices = admin_console.list_prices(db, provider_model_id)
        assert prices[0]["components"] == {"token_input": 2, "token_output": 8}


def test_admin_can_build_a_model_catalog_and_price(client):
    make_admin(client)
    created = client.post(
        api("/admin/models"),
        json={"label": "DeepSeek V3", "max_output_tokens": 8000, "sort_order": 1},
    )
    assert created.status_code == 201, created.text
    model = created.json()["model"]
    assert len(model["id"]) == 32 and int(model["id"], 16) >= 0
    assert model["display_label"] == "DeepSeek V3"
    assert model["listed"] is False
    assert model["not_listed_reasons"] == ["missing_price", "missing_channel"]

    priced = client.post(api(f"/admin/models/{model['id']}/prices"), json={"components": {"token_input": 2, "token_output": 8}})
    assert priced.status_code == 201, priced.text
    models = client.get(api("/admin/models")).json()["models"]
    assert models[0]["current_price"]["components"]["token_input"] == 2
    assert models[0]["not_listed_reasons"] == ["missing_channel"]
    prices = client.get(api(f"/admin/models/{model['id']}/prices")).json()["prices"]
    assert len(prices) == 1


def test_admin_channel_api_never_returns_the_upstream_key(client):
    make_admin(client)
    with client.app.state.db.session() as db:
        db.add(CloudGatewayModel(id="m1", label="M1", kind="chat", max_output_tokens=100, interaction="stream", capability={"max_output_tokens": 100}))
        db.commit()
    config = replace(client.app.state.config, channel_key=Fernet.generate_key().decode("ascii"))
    with client.app.state.db.session() as db:
        provider = admin_console.create_provider(
            db, config, name="upstream", base_url="https://upstream.example/v1", api_key="sk-never-return-this", note=""
        )
        channel = admin_console.create_channel(
            db,
            model_id="m1",
            provider_id=provider["id"],
            upstream_model="m1",
            priority=0,
            note="",
        )
        db.commit()
    assert channel["has_api_key"] is True
    assert "sk-never-return-this" not in str(channel)


def test_channel_connectivity_test_uses_the_stored_key_without_returning_it(client):
    make_admin(client)
    with client.app.state.db.session() as db:
        db.add(CloudGatewayModel(id="m2", label="M2", kind="chat", max_output_tokens=100, interaction="stream", capability={"max_output_tokens": 100}))
        db.commit()
    config = replace(client.app.state.config, channel_key=Fernet.generate_key().decode("ascii"))
    seen = {}
    def handler(request):
        seen["auth"] = request.headers.get("authorization")
        return httpx2.Response(200, json={"choices": [], "usage": {"prompt_tokens": 1, "completion_tokens": 1}})
    with client.app.state.db.session() as db:
        provider = admin_console.create_provider(
            db, config, name="upstream", base_url="https://upstream.example/v1", api_key="sk-test", note=""
        )
        channel = admin_console.create_channel(
            db, model_id="m2", provider_id=provider["id"],
            upstream_model="m2", priority=0, note="",
        )
        db.commit()
        result = admin_console.test_channel(db, config, channel["id"], transport=httpx2.MockTransport(handler))
    assert result["ok"] is True
    assert result["status"] == 200
    assert seen["auth"] == "Bearer sk-test"
    assert "sk-test" not in str(result)


def test_admin_can_read_orders_and_usage_summary(client):
    make_admin(client)
    signup(client, email="usage@example.com", password=PASSWORD)
    login(client, email="admin@example.com", password=PASSWORD)
    with client.app.state.db.session() as db:
        user = db.scalar(select(CloudUser).where(CloudUser.email == "usage@example.com"))
        provider = CloudUpstreamProvider(
            name="Usage upstream",
            adapter="openai",
            base_url="https://upstream.example/v1",
            api_key_encrypted="",
            config={},
        )
        model = CloudGatewayModel(
            id="m1",
            label="Usage model",
            interaction="stream",
            capability={},
            kind="chat",
            max_output_tokens=32768,
        )
        db.add_all([provider, model])
        db.flush()
        channel = CloudUpstreamChannel(
            model_id="m1",
            provider_id=provider.id,
            upstream_model="usage-model",
        )
        db.add(channel)
        db.flush()
        provider_id = provider.id
        started_at = now()
        call = CloudGatewayCall(
            user_id=user.id,
            model_id="m1",
            channel_id=channel.id,
            status="settled",
            reserved=10,
            charged=3,
            input_tokens=10,
            output_tokens=5,
            created_at=started_at,
            finished_at=started_at + timedelta(seconds=12),
        )
        db.add(call)
        db.flush()
        db.add(CloudGenerationJob(
            user_id=user.id,
            model_id="m1",
            call_id=call.id,
            idempotency_key="usage-queue",
            status="running",
            input={},
            capability={},
            price_snapshot={},
            queue_state="pending",
            queue_position=2,
            queue_length=3,
            created_at=started_at,
            updated_at=started_at,
        ))
        db.commit()

    orders = client.get(api("/admin/orders"))
    assert orders.status_code == 200
    assert orders.json() == {"orders": []}

    usage = client.get(api("/admin/usage"), params={"days": 7})
    assert usage.status_code == 200
    body = usage.json()
    assert body["totals"]["calls"] == 1
    assert body["totals"]["charged"] == 3
    assert body["by_model"][0]["model_id"] == "m1"
    assert body["by_user"][0]["email"] == "usage@example.com"
    assert body["by_user"][0]["calls"] == 1
    calls = client.get(api("/admin/usage/calls"), params={
        "days": 7, "page": 1, "page_size": 10,
        "q": "Usage upstream", "status": "settled",
        "provider_id": provider_id, "model_id": "m1",
    })
    assert calls.status_code == 200, calls.text
    page = calls.json()
    assert page["total"] == 1 and page["page"] == 1 and page["page_size"] == 10
    assert page["items"][0]["model_id"] == "m1"
    assert page["items"][0]["provider_name"] == "Usage upstream"
    assert page["items"][0]["status"] == "settled"
    assert page["items"][0]["user_email"] == "usage@example.com"
    assert page["items"][0]["created_at"]
    assert page["items"][0]["duration_seconds"] == 12
    assert page["items"][0]["finished_at"]
    assert page["items"][0]["queue"] == {"state": "pending", "position": 2, "length": 3}
    empty = client.get(api("/admin/usage/calls"), params={"days": 7, "q": "no-such-user"})
    assert empty.status_code == 200
    assert empty.json()["total"] == 0 and empty.json()["items"] == []


def test_admin_analytics_series_and_account_detail(client):
    make_admin(client)
    signup(client, email="detail@example.com", password=PASSWORD)
    login(client, email="detail@example.com", password=PASSWORD)
    login(client, email="admin@example.com", password=PASSWORD)
    with client.app.state.db.session() as db:
        member = db.scalar(select(CloudUser).where(CloudUser.email == "detail@example.com"))
        plan = CloudPlan(
            slug="analytics",
            name="Analytics",
            period="month",
            monthly_credits=1000,
            credit_ttl_days=30,
            price_cents=2900,
        )
        db.add(plan)
        db.flush()
        db.add(
            CloudOrder(
                id="analytics-order",
                user_id=member.id,
                plan_id=plan.id,
                amount_cents=2900,
                currency="CNY",
                channel="alipay",
                status="paid",
                expires_at=now() + timedelta(days=1),
                paid_at=now(),
            )
        )
        db.add(
            CloudGatewayCall(
                user_id=member.id,
                model_id="m1",
                status="settled",
                reserved=10,
                charged=3,
                input_tokens=10,
                output_tokens=5,
            )
        )
        db.commit()
        member_id = member.id

    analytics = client.get(api("/admin/analytics"), params={"days": 7})
    assert analytics.status_code == 200
    body = analytics.json()
    assert body["days"] == 7
    assert len(body["calls"]) == 7
    assert len(body["signups"]) == 7
    assert len(body["revenue"]) == 7
    assert body["totals"] == {"calls": 1, "charged": 3, "signups": 2, "orders": 1, "revenue_cents": 2900}
    assert body["calls"][-1]["calls"] == 1
    assert body["models"][0]["model_id"] == "m1"

    detail = client.get(api(f"/admin/users/{member_id}")).json()["user"]
    assert detail["created_at"]
    assert detail["last_login_at"]
    assert detail["active_sessions"] >= 1
    assert detail["devices"] == 0
    assert detail["orders_paid"] == 1
    assert detail["paid_cents"] == 2900
    assert detail["usage_30d"] == {"calls": 1, "charged": 3}
    assert detail["email_verified_at"]


def test_admin_provider_routes_share_credentials_across_channels_and_never_return_them(client):
    make_admin(client)
    client.app.state.config = replace(
        client.app.state.config, channel_key=Fernet.generate_key().decode("ascii")
    )
    with client.app.state.db.session() as db:
        db.add(CloudGatewayModel(id="m3", label="M3", kind="chat", max_output_tokens=100, interaction="stream", capability={"max_output_tokens": 100}))
        db.commit()

    created = client.post(
        api("/admin/providers"),
        json={
            "name": "Primary",
            "base_url": "https://upstream.example/v1",
            "api_key": "sk-provider-secret",
            "note": "",
        },
    )
    assert created.status_code == 201, created.text
    provider = created.json()["provider"]
    assert provider["has_api_key"] is True
    assert "sk-provider-secret" not in created.text

    channel = client.post(
        api("/admin/channels"),
        json={"model_id": "m3", "provider_id": provider["id"], "upstream_model": "m3", "priority": 0, "note": ""},
    )
    assert channel.status_code == 201, channel.text
    assert channel.json()["channel"]["provider_name"] == "Primary"
    assert "sk-provider-secret" not in channel.text

    listed = client.get(api("/admin/channels")).json()["channels"]
    assert listed[0]["provider_id"] == provider["id"]
    assert listed[0]["base_url"] == "https://upstream.example/v1"

    patched = client.patch(
        api(f"/admin/channels/{channel.json()['channel']['id']}"),
        json={"upstream_model": "m3-new", "priority": 1, "note": "backup", "enabled": True},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["channel"]["upstream_model"] == "m3-new"
    assert "sk-provider-secret" not in client.get(api("/admin/providers")).text


def test_job_models_record_an_explicit_capability_kind(client):
    make_admin(client)
    created = client.post(
        api("/admin/models"),
        json={"label": "Image job", "interaction": "job", "capability": {"reservation": {"image": 1}, "kind": "image"}},
    )
    assert created.status_code == 201, created.text
    assert created.json()["model"]["capability"]["kind"] == "image"

    old = client.post(
        api("/admin/models"),
        json={"label": "Old image job", "interaction": "job", "capability": {"reservation": {"image": 1}}},
    )
    assert old.status_code == 201, old.text
    assert old.json()["model"]["capability"]["kind"] == "image"

    ambiguous = client.post(
        api("/admin/models"),
        json={"label": "Ambiguous job", "interaction": "job", "capability": {"reservation": {"request": 1}}},
    )
    assert ambiguous.status_code == 422
    assert ambiguous.json()["error"] == "gateway_capability_invalid"


def test_a_job_price_must_cover_every_reserved_unit(client):
    make_admin(client)
    model = client.post(
        api("/admin/models"),
        json={"label": "Priced image job", "interaction": "job", "capability": {"reservation": {"image": 1}, "kind": "image"}},
    ).json()["model"]
    incomplete = client.post(api(f"/admin/models/{model['id']}/prices"), json={"components": {"token_input": 2}})
    assert incomplete.status_code == 422
    assert incomplete.json()["error"] == "gateway_model_price_incomplete"

    complete = client.post(api(f"/admin/models/{model['id']}/prices"), json={"components": {"image": 5}})
    assert complete.status_code == 201, complete.text
    assert complete.json()["price"]["components"] == {"image": 5}


def test_admin_deletes_a_channel_then_provider_and_model_but_blocks_in_use_rows(client):
    make_admin(client)
    client.app.state.config = replace(
        client.app.state.config, channel_key=Fernet.generate_key().decode("ascii")
    )
    model = client.post(api("/admin/models"), json={"label": "M4", "max_output_tokens": 100}).json()["model"]
    provider = client.post(
        api("/admin/providers"),
        json={"name": "P4", "base_url": "https://p4.example/v1", "api_key": "sk-p4", "note": ""},
    ).json()["provider"]
    channel = client.post(
        api("/admin/channels"),
        json={"model_id": model["id"], "provider_id": provider["id"], "upstream_model": "m4"},
    ).json()["channel"]

    blocked_provider = client.delete(api(f"/admin/providers/{provider['id']}"))
    assert blocked_provider.status_code == 409
    assert blocked_provider.json()["error"] == "provider_in_use"
    blocked_model = client.delete(api(f"/admin/models/{model['id']}"))
    assert blocked_model.status_code == 409
    assert blocked_model.json()["error"] == "model_in_use"

    assert client.delete(api(f"/admin/channels/{channel['id']}")).status_code == 204
    assert client.delete(api(f"/admin/providers/{provider['id']}")).status_code == 204
    assert client.delete(api(f"/admin/models/{model['id']}")).status_code == 204
    assert client.get(api("/admin/channels")).json()["channels"] == []
    assert client.get(api("/admin/providers")).json()["providers"] == []
    assert all(one["id"] != model["id"] for one in client.get(api("/admin/models")).json()["models"])


def test_comfyui_channel_test_uses_system_stats_and_never_sends_an_empty_bearer(client):
    make_admin(client)
    client.app.state.config = replace(
        client.app.state.config, channel_key=Fernet.generate_key().decode("ascii")
    )
    with client.app.state.db.session() as db:
        db.add(CloudGatewayModel(id="m-comfy", label="Comfy", kind="chat", max_output_tokens=100, interaction="stream", capability={"max_output_tokens": 100}))
        db.commit()
        provider = admin_console.create_provider(
            db,
            client.app.state.config,
            name="Comfy",
            base_url="https://comfy.example",
            api_key="",
            note="",
            adapter="comfyui",
            adapter_config={"workflows": {"wf": {
                "prompt": {"6": {"class_type": "CLIPTextEncode", "inputs": {"text": ""}},
                           "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0]}}},
                "bindings": {"prompt": "6.inputs.text"},
            }}},
        )
        channel = admin_console.create_channel(
            db, model_id="m-comfy", provider_id=provider["id"], upstream_model="wf", priority=0, note=""
        )
        missing = admin_console.create_channel(
            db, model_id="m-comfy", provider_id=provider["id"], upstream_model="missing", priority=1, note=""
        )
        db.commit()
        seen = {}
        def handler(request):
            seen["path"] = request.url.path
            seen["auth"] = request.headers.get("authorization")
            return httpx2.Response(200, json={"system": {}})

        result = admin_console.test_channel(
            db, client.app.state.config, channel["id"], transport=httpx2.MockTransport(handler)
        )
        absent = admin_console.test_channel(db, client.app.state.config, missing["id"], transport=httpx2.MockTransport(handler))
    assert result["ok"] is True
    assert result["status"] == 200
    assert seen == {"path": "/system_stats", "auth": None}
    assert absent["ok"] is False
    assert absent["status"] == 422


def test_admin_can_add_comfyui_without_a_key_and_must_declare_workflows(client):
    make_admin(client)
    client.app.state.config = replace(
        client.app.state.config, channel_key=Fernet.generate_key().decode("ascii")
    )
    base = {
        "name": "Deployed ComfyUI",
        "adapter": "comfyui",
        "base_url": "https://comfy.example",
        "api_key": "",
        "note": "",
    }
    invalid = client.post(api("/admin/providers"), json={**base, "config": {}})
    assert invalid.status_code == 422

    graph = {"6": {"class_type": "CLIPTextEncode", "inputs": {"text": ""}},
             "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0]}}}
    #: 规则在保存那一刻查(ADR 0116):坏配置存不进去,而且说清是哪张图、哪一项。
    unbound = client.post(api("/admin/providers"), json={
        **base, "config": {"workflows": {"txt2img": {"prompt": graph, "bindings": {"prompt": "6.inputs.prompt"}}}},
    })
    assert unbound.status_code == 422
    assert unbound.json()["error"] == "provider_config_invalid"
    assert "「txt2img」" in unbound.json()["message"]["zh"] and "6.inputs.prompt" in unbound.json()["message"]["zh"]

    created = client.post(api("/admin/providers"), json={
        **base, "config": {"workflows": {"txt2img": {"prompt": graph, "bindings": {"prompt": "6.inputs.text"}}}},
    })
    assert created.status_code == 201, created.text
    assert created.json()["provider"]["adapter"] == "comfyui"
    assert created.json()["provider"]["has_api_key"] is False


def test_admin_previews_a_workflow_with_the_same_check_as_saving(client):
    make_admin(client)
    graph = {"6": {"class_type": "CLIPTextEncode", "inputs": {"text": ""}},
             "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0]}}}
    ok = client.post(api("/admin/providers/workflow-preview"),
                     json={"name": "txt2img", "workflow": {"prompt": graph, "bindings": {"prompt": "6.inputs.text"}}})
    assert ok.status_code == 200, ok.text
    assert ok.json()["preview"] == {"kind": "image", "node_count": 2, "output": "SaveImage",
                                    "parameters": {"modes": ["text-to-image"], "parameter_keys": [], "prompt": "required"}}

    bad = client.post(api("/admin/providers/workflow-preview"),
                      json={"name": "txt2img", "workflow": {"prompt": graph, "bindings": {"prompt": "6.inputs.nope"}}})
    assert bad.status_code == 422
    assert "6.inputs.nope" in bad.json()["message"]["zh"]


def test_workflow_preview_is_for_admins_only(client):
    signup(client, email="member@example.com", password=PASSWORD)
    assert client.post(api("/admin/providers/workflow-preview"),
                       json={"name": "w", "workflow": {}}).status_code == 403


def test_duplicate_model_names_get_stable_display_suffixes_and_channels_use_them(client):
    make_admin(client)
    client.app.state.config = replace(
        client.app.state.config, channel_key=Fernet.generate_key().decode("ascii")
    )
    first = client.post(api("/admin/models"), json={"label": "DeepSeek V3", "max_output_tokens": 8000})
    second = client.post(api("/admin/models"), json={"label": "DeepSeek V3", "max_output_tokens": 4000})
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text

    models = client.get(api("/admin/models")).json()["models"]
    assert [one["display_label"] for one in models] == ["DeepSeek V3 (1)", "DeepSeek V3 (2)"]

    created = client.post(
        api("/admin/providers"),
        json={"name": "P", "base_url": "https://p.example/v1", "api_key": "sk-p", "note": ""},
    )
    provider_id = created.json()["provider"]["id"]
    channel = client.post(
        api("/admin/channels"),
        json={
            "model_id": first.json()["model"]["id"],
            "provider_id": provider_id,
            "upstream_model": "deepseek-v3",
        },
    )
    assert channel.status_code == 201, channel.text
    assert channel.json()["channel"]["model_label"] == "DeepSeek V3 (1)"
