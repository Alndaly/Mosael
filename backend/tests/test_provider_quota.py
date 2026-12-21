"""订阅额度的响应解析。

三家的响应形状是照各自官方/CLI 实际返回的字段写的,这里用记录下来的形状做回归 ——
解析器是纯函数,而真正会坏的地方正是"对方字段名变了"和"某个字段这次没给"。

每条断言都对应一个具体的误报:分母不存在时不能编、unlimited 时不能显示成 0、
少一个窗口时不能整体失败。
"""

from __future__ import annotations

import time

import pytest

from app.domain.providers.quota import (
    QuotaUnavailable,
    access_token,
    parse_anthropic,
    parse_codex,
    parse_copilot,
    parse_kimi,
    parse_openrouter,
    parse_xai,
    supports_quota,
)


def test_anthropic_两个滚动窗口():
    snapshot = parse_anthropic(
        {
            "five_hour": {"utilization": 42.5, "resets_at": "2026-08-01T12:00:00Z"},
            "seven_day": {"utilization": 8.0, "resets_at": "2026-08-05T00:00:00Z"},
        }
    )
    keys = [m["key"] for m in snapshot["metrics"]]
    assert keys == ["five_hour", "seven_day"]
    assert snapshot["metrics"][0]["used_percent"] == 42.5
    assert snapshot["metrics"][0]["window_seconds"] == 5 * 3600
    assert snapshot["metrics"][0]["kind"] == "percent"


def test_anthropic_只给一个窗口时不整体失败():
    """不同计划暴露的窗口不一样。要求两个都在,会让只有 5 小时窗口的计划一条都看不到。"""
    snapshot = parse_anthropic({"five_hour": {"utilization": 10}})
    assert len(snapshot["metrics"]) == 1


def test_anthropic_一个都认不出来才算失败():
    with pytest.raises(QuotaUnavailable):
        parse_anthropic({"something_else": 1})


def test_codex_窗口长度取响应给的值():
    """各计划窗口长度不同,写死 5h/7d 会在界面上标错周期。"""
    snapshot = parse_codex(
        {
            "plan_type": "pro",
            "rate_limit": {
                "primary_window": {"used_percent": 12, "limit_window_seconds": 18000, "reset_at": "x"},
                "secondary_window": {"used_percent": 3, "limit_window_seconds": 604800},
            },
        }
    )
    assert snapshot["plan"] == "pro"
    assert [m["window_seconds"] for m in snapshot["metrics"]] == [18000, 604800]


def test_codex_不限量的信用点不报成余额零():
    snapshot = parse_codex(
        {
            "rate_limit": {"primary_window": {"used_percent": 1, "limit_window_seconds": 18000}},
            "credits": {"has_credits": True, "unlimited": True, "balance": 0},
        }
    )
    credits = next(m for m in snapshot["metrics"] if m["key"] == "credits")
    assert credits["unlimited"] is True
    assert credits["limit"] is None  # 显示成「余额 0」比不显示更误导


def test_openrouter_不限额时不编分母():
    snapshot = parse_openrouter({"data": {"limit": None, "usage": 3.25, "is_free_tier": False}})
    credits = snapshot["metrics"][0]
    assert credits["used"] == 3.25
    assert credits["limit"] is None
    assert credits["unlimited"] is True
    assert credits["unit"] == "USD"


def test_openrouter_周期用量各自成条():
    snapshot = parse_openrouter({"data": {"limit": 10, "usage": 4, "usage_daily": 1, "usage_monthly": 4}})
    keys = [m["key"] for m in snapshot["metrics"]]
    assert keys == ["credits", "usage_daily", "usage_monthly"]


def test_kimi_报的是百分比_和_kimi_后台一致():
    """Kimi 额度接口的真实形状(2026-10-05 只读取样):`usage` 是本周用量、`limits[]` 是 5 小时的频率限制,
    两处都是「limit 100、remaining 17」这种 —— 分母恒为 100,是百分点,不是次数。Kimi Code 后台对同一份数据
    写的是「Weekly usage 83%」「Rate limit 0%」。此前这里归一成 `83 / 100`、单位记成 call,界面上读作「用了
    83 次、共 100 次」,和后台对不上。所以两条都按百分比报(已用 / 上限),各带各的重置时间。"""
    snapshot = parse_kimi(
        {
            "usage": {"limit": "100", "used": "83", "remaining": "17", "resetTime": "2026-10-05T03:23:13.020522Z"},
            "limits": [
                {
                    "window": {"duration": 300, "timeUnit": "TIME_UNIT_MINUTE"},
                    "detail": {"limit": "100", "remaining": "100", "resetTime": "2026-10-04T18:23:13.020522Z"},
                }
            ],
        }
    )
    weekly, rate = snapshot["metrics"]
    assert (weekly["key"], weekly["kind"], weekly["used_percent"]) == ("weekly", "percent", 83.0)
    assert weekly["resets_at"] == "2026-10-05T03:23:13.020522Z"
    assert (rate["key"], rate["kind"], rate["used_percent"]) == ("rate_limit", "percent", 0.0)
    # duration + timeUnit 要一起算:只看 duration 会把「300 分钟」当成「300 秒」。
    assert rate["window_seconds"] == 5 * 3600
    assert rate["resets_at"] == "2026-10-04T18:23:13.020522Z", "频率限制的重置时间在 detail 里,此前没读"


def test_kimi_分母不是_100_时也按比例报():
    """接口哪天改成按次给(limit 1000、remaining 250),报的照样是比例:用了 75%,不编一个单位。"""
    snapshot = parse_kimi(
        {
            "usage": {"limit": 1000, "remaining": 250, "resetTime": "2026-08-01T00:00:00Z"},
            "limits": [{"window": {"duration": 5, "timeUnit": "TIME_UNIT_HOUR"}, "detail": {"limit": 300, "remaining": 90}}],
            "user": {"membership": {"level": "pro"}},
        }
    )
    assert snapshot["plan"] == "pro"
    assert [m["used_percent"] for m in snapshot["metrics"]] == [75.0, 70.0]


def test_kimi_未知时间单位不瞎猜():
    snapshot = parse_kimi({"limits": [{"window": {"duration": 5, "timeUnit": "TIME_UNIT_FORTNIGHT"}, "detail": {"limit": 1, "remaining": 0}}]})
    assert snapshot["metrics"][0]["window_seconds"] is None


def test_kimi_新版聚合窗口按比例报():
    """2026-11-20 的实际回包:`usages.limit_5h/limit_7d.used_ratio` 是 0–1 比例。"""
    snapshot = parse_kimi(
        {
            "usages": {
                "limit_5h": {"used_ratio": 0.25, "reset_time": "2026-11-20T18:00:00Z"},
                "limit_7d": {"used_ratio": 0.5},
                "limit_month_total": {"used_ratio": 1.2},
            }
        }
    )
    assert [m["key"] for m in snapshot["metrics"]] == ["five_hour", "seven_day", "month_total"]
    assert [m["used_percent"] for m in snapshot["metrics"]] == [25.0, 50.0, 100.0]
    assert snapshot["metrics"][0]["window_seconds"] == 5 * 3600
    assert snapshot["metrics"][1]["window_seconds"] == 7 * 86400
    assert snapshot["metrics"][0]["resets_at"] == "2026-11-20T18:00:00Z"


def test_kimi_新旧结构同时存在时同一窗口只报一次():
    snapshot = parse_kimi(
        {
            "usage": {"limit": 100, "remaining": 40, "resetTime": "2026-11-21T00:00:00Z"},
            "limits": [{"window": {"duration": 5, "timeUnit": "TIME_UNIT_HOUR"}, "detail": {"limit": 100, "remaining": 70}}],
            "usages": {
                "limit_5h": {"used_ratio": 0.3},
                "limit_7d": {"used_ratio": 0.6},
                "limit_month_total": {"used_ratio": 0.1},
            },
        }
    )
    assert [m["key"] for m in snapshot["metrics"]] == ["weekly", "rate_limit", "month_total"]
    assert [m["used_percent"] for m in snapshot["metrics"]] == [60.0, 30.0, 10.0]


def test_xai_按需上限单独成条():
    """按需上限不能加进月度上限:那会让「月度还剩很多」看起来成立,实际早已进入按需计费。"""
    snapshot = parse_xai({"config": {"used": 80, "monthlyLimit": 100, "onDemandCap": 500}, "subscription_tier_display": "SuperGrok"})
    assert snapshot["plan"] == "SuperGrok"
    assert [m["key"] for m in snapshot["metrics"]] == ["monthly", "on_demand"]
    assert snapshot["metrics"][0]["limit"] == 100


def test_copilot_按响应里实际有的项报():
    """三种账户模式返回的结构不同,要求固定形状会让其中两种一条都读不出来。"""
    snapshot = parse_copilot(
        {
            "quota_snapshots": {
                "premium_interactions": {"remaining": 60, "entitlement": 300},
                "chat": {"remaining": 0, "entitlement": 0, "unlimited": True},
            },
            "quota_reset_date": "2026-09-01",
        }
    )
    keys = sorted(m["key"] for m in snapshot["metrics"])
    assert keys == ["copilot_chat", "copilot_premium_interactions"]
    premium = next(m for m in snapshot["metrics"] if m["key"] == "copilot_premium_interactions")
    assert premium["used"] == 240
    assert premium["resets_at"] == "2026-09-01"


def test_六家都接入了():
    for provider in ("anthropic", "openai-codex", "openrouter", "kimi-coding", "xai", "github-copilot"):
        assert supports_quota(provider) is True
    assert supports_quota("some-future-vendor") is False
    assert supports_quota(None) is False


@pytest.mark.parametrize(
    "credential,expected",
    [
        # pi 的真实形状:OAuth 用 access,API Key 用 key。第一版按 access_token / api_key 去取,
        # 六家一家都取不到,界面上全是"尚未授权登录"而档案显示已授权。
        ({"type": "oauth", "access": "tok", "refresh": "r", "expires": 123}, "tok"),
        ({"type": "api_key", "key": "sk-1"}, "sk-1"),
        ({"access_token": " abc "}, "abc"),
        ({"accessToken": "xyz"}, "xyz"),
        ({"auth": {"apiKey": "nested"}}, "nested"),
        ({"access_token": ""}, None),
        (None, None),
    ],
)
def test_取访问令牌兼容各家键名(credential, expected):
    assert access_token(credential) == expected


def test_过期判定按毫秒():
    """expires 是 epoch **毫秒**(pi 里判的是 Date.now() >= expires)。
    按秒比会让每一份凭据都显示成过期 —— 差三个数量级。"""
    from app.domain.providers.quota import is_expired

    now_ms = 1_700_000_000_000
    assert is_expired({"expires": now_ms - 1}, now_ms=now_ms) is True
    assert is_expired({"expires": now_ms + 60_000}, now_ms=now_ms) is False
    # API Key 型没有 expires,不能被当成过期
    assert is_expired({"type": "api_key", "key": "sk"}, now_ms=now_ms) is False
    assert is_expired(None, now_ms=now_ms) is False


def test_过期与无权限是两种错():
    """403 基本是"这个端点不给这个账号用",和过期是两回事。混成一句会让用户
    反复去重新授权,而问题根本不在授权上。"""
    from app.domain.providers.quota import CredentialExpired, QuotaUnavailable

    assert issubclass(CredentialExpired, QuotaUnavailable)


def test_过期的凭据不发请求直接报过期():
    from app.domain.providers.quota import CredentialExpired, fetch_quota

    with pytest.raises(CredentialExpired):
        fetch_quota("anthropic", {"type": "oauth", "access": "tok", "expires": 1})


def _expired_oauth_client(name: str):
    """建一个凭据已过期的订阅档案,返回 (client, profile_id)。"""
    import time as _time

    from app.domain.providers import auth as provider_auth
    from app.core.db import SessionLocal
    from tests.util import add_provider, fresh_client

    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})
    # 上一条用例留下的失败冷却会让这条根本不去刷新。
    provider_auth._refresh_failed_at.clear()
    past = int((_time.time() - 3600) * 1000)
    with SessionLocal() as db:
        profile = add_provider(
            db,
            name=name,
            vendor="anthropic",
            base_url="",
            api_key="",
            auth_type="oauth",
            oauth_credential={"type": "oauth", "access": "tok", "refresh": "r", "expires": past},
        )
        db.commit()
        return client, profile.id, past


def test_列出档案时自动刷新过期令牌(monkeypatch):
    """**过期本身不该走到用户面前**:订阅计划的 access token 只有几小时,刷新是协议里
    就有的一步。此前只有对话和查额度会触发刷新,于是隔夜打开设置页必然看到一行已过期 ——
    而它只要被用到就会自己好。这条锁住:列表接口自己先刷,刷成了就不再报过期。"""
    from app.domain.providers import auth as provider_auth
    from app.core.db import SessionLocal
    from app.db.models import ProviderCredential

    client, profile_id, past = _expired_oauth_client("隔夜的订阅")

    def fake_refresh(**kwargs):
        # 刷新写回的是**那个人**的钥匙,不再是档案行(见 domain/providers/credentials)。
        with SessionLocal() as inner:
            row = inner.query(ProviderCredential).filter(ProviderCredential.profile_id == profile_id).one()
            row.oauth_credential = {"type": "oauth", "access": "new", "refresh": "r2", "expires": past + 10**7}
            inner.commit()
        return True

    monkeypatch.setattr(provider_auth, "refresh_oauth_credential", fake_refresh)

    # 刷新**在后台**跑,不占着这次请求(见 tests/test_listing_connections_does_not_block:
    # 它此前会让整个设置页等一次跨网 token 交换,断网时几十秒)。所以第一次拉到的仍然是
    # 「已过期」,下一次才对 —— 而"下一次"在界面上就是一次轮询。
    import time as _time

    client.get("/api/settings/providers")
    deadline = _time.time() + 30
    row = None
    while _time.time() < deadline:
        row = next(r for r in client.get("/api/settings/providers").json() if r["id"] == profile_id)
        if row["oauth_expired"] is False:
            break
        _time.sleep(0.05)
    assert row is not None and row["oauth_linked"] is True
    assert row["oauth_expired"] is False, "后台刷新没生效"


def test_刷新失败才报过期_且不会每次都重试(monkeypatch):
    """刷不动才是用户需要知道的事(refresh token 被吊销、账号在别处登出)—— 那时前端用
    警告色说"需重新授权"。同时:失败不该让最常被拉的这个接口每次都去起一次 node 撞同一堵墙。"""
    from app.domain.providers import auth as provider_auth
    from tests.refusing_sidecar import KIMI_REJECTED, refusing

    client, profile_id, _ = _expired_oauth_client("掉线的订阅")

    attempts = {"n": 0}
    refuse = refusing(KIMI_REJECTED)

    def failing_refresh(**kwargs):
        attempts["n"] += 1
        refuse(**kwargs)

    monkeypatch.setattr(provider_auth, "refresh_oauth_credential", failing_refresh)
    # 第一次拉列表只是把刷新放到后台(列表不等它):这一次说「已授权」还是「需重新授权」都行 —— 看后台那次刷新
    # 跑得多快(见 refresh_recently_failed)。此前这里从第一次就要「需重新授权」,CI 上测试并行跑、机器一忙就红。
    client.get("/api/settings/providers")
    deadline = time.monotonic() + 30
    while not provider_auth.refresh_recently_failed(profile_id) and time.monotonic() < deadline:
        time.sleep(0.01)
    for _ in range(3):
        row = next(r for r in client.get("/api/settings/providers").json() if r["id"] == profile_id)
        assert row["oauth_linked"] is True
        assert row["oauth_expired"] is True
    assert attempts["n"] == 1


def test_令牌过期时先刷新再查(monkeypatch):
    """自动刷新原本只发生在对话路径上,于是"很久没聊天"之后额度查询一律撞 401,
    而档案上明明写着已授权。这条锁住:过期时旁路也会先让 pi 刷新一次。"""
    import time as _time

    from app.api.routes.settings import provider_oauth as settings_routes
    from app.core.db import SessionLocal
    from tests.util import add_provider, fresh_client

    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})
    past = int((_time.time() - 3600) * 1000)
    with SessionLocal() as db:
        profile = add_provider(
            db,
            name="过期订阅",
            vendor="anthropic",
            base_url="",
            api_key="",
            auth_type="oauth",
            oauth_credential={"type": "oauth", "access": "old", "refresh": "r", "expires": past},
        )
        db.commit()
        profile_id = profile.id

    called: dict = {}

    def fake_refresh(**kwargs):
        called.update(kwargs)
        # 模拟 pi 刷新后写回:换上一个尚未过期的令牌
        # 刷新写回的是**那个人**的钥匙,不再是档案行(见 domain/providers/credentials)。
        from app.db.models import ProviderCredential

        with SessionLocal() as inner:
            row = inner.query(ProviderCredential).filter(ProviderCredential.profile_id == profile_id).one()
            row.oauth_credential = {"type": "oauth", "access": "new", "refresh": "r2", "expires": past + 10**7}
            inner.commit()
        return True

    monkeypatch.setattr(settings_routes, "refresh_oauth_credential", fake_refresh)
    seen: dict = {}
    monkeypatch.setattr(
        settings_routes,
        "fetch_quota",
        lambda provider, credential: seen.update(credential=credential) or {"plan": None, "metrics": []},
    )

    response = client.post(f"/api/settings/providers/{profile_id}/quota")
    assert response.status_code == 200
    assert called.get("pi_provider") == "anthropic"
    # 查询拿到的必须是刷新后的那份,而不是过期的老令牌
    assert seen["credential"]["access"] == "new"


def test_探活把_凭据不对_和_服务没起_分开(monkeypatch) -> None:
    """401/403 说明**端点是通的**,只是凭据不对 —— 这与"服务没起"是两回事。
    混成一个"离线"会让用户去重启一个根本没问题的服务。"""
    import httpx

    from app.domain.providers.credentials import ResolvedConnection

    # 探活拿到的是**解析过的连接**(连接 + 这个人的钥匙),不再是 ORM 档案。
    profile = ResolvedConnection(
        id="p", name="X", vendor="openai-compatible", base_url="http://example.invalid/v1",
        auth_type="api_key", enabled=True, api_key="k",
    )

    class _Stub:
        def __init__(self, status): self.status = status
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def get(self, url, headers=None): return httpx.Response(self.status, request=httpx.Request("GET", url))

    import app.domain.providers.health as mod

    monkeypatch.setattr(mod, "RetryingClient", lambda **kw: _Stub(401))
    assert mod.probe(profile).online is True
    monkeypatch.setattr(mod, "RetryingClient", lambda **kw: _Stub(500))
    assert mod.probe(profile).online is False


def test_订阅计划不探活() -> None:
    """它们没有我们持有的 base_url,端点在 pi 的 Provider 定义里。返回 supported=False,
    界面据此整列不显示,而不是显示一个假的"离线"。"""
    from app.domain.providers import health as provider_health
    from app.domain.providers.credentials import ResolvedConnection

    profile = ResolvedConnection(id="p", name="Kimi", vendor="kimi", base_url="", auth_type="oauth", enabled=True)
    assert provider_health.probe(profile).supported is False
