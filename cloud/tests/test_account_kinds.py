"""账号类型:测试账号能登录、能用,但不在社区留公开内容、不下单付款;只由 CLI / 管理端设置。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from cloud.cli import main
from cloud.db import Database
from cloud.domain import account_kinds, shares
from cloud.errors import CloudError
from cloud.models import CloudPlan, CloudUser
from cloud.schema import upgrade_database
from conftest import PASSWORD, api, login, signed_in, signup
from test_admin_api import make_admin
from test_payments import FakeAlipay


def kind_of(database, email: str) -> str:
    with database.session() as db:
        return db.scalar(select(CloudUser.account_kind).where(CloudUser.email == email))


def mark_test(client, email: str) -> None:
    with client.app.state.db.session() as db:
        user = db.scalar(select(CloudUser).where(CloudUser.email == email))
        account_kinds.set_kind(user, account_kinds.TEST)
        db.commit()


def test_every_signup_is_a_standard_account(client):
    signup(client)
    assert kind_of(client.app.state.db, "alice@example.com") == account_kinds.STANDARD


def test_a_test_account_cannot_publish_or_comment(client):
    signed_in(client)
    mark_test(client, "alice@example.com")
    with client.app.state.db.session() as db:
        user = db.scalar(select(CloudUser).where(CloudUser.email == "alice@example.com"))
        with pytest.raises(CloudError) as published:
            shares.create_share(db, user, kind="workflow", title="t", summary=None, payload={},
                                license=None, locale="zh")
        with pytest.raises(CloudError) as commented:
            shares.add_comment(db, user, "any-share", "hello")
    assert (published.value.status_code, published.value.code) == (403, "test_account_cannot_post")
    assert (commented.value.status_code, commented.value.code) == (403, "test_account_cannot_post")


def test_a_test_account_cannot_place_an_order(tmp_path):
    from cloud.app import create_app
    from cloud.config import CloudConfig
    from conftest import RecordingSender

    alipay = FakeAlipay()
    config = CloudConfig(data_dir=tmp_path, public_url="https://mosael.test", cookie_secure=False)
    app = create_app(config, code_sender=RecordingSender(),
                     payment_channels={"alipay": alipay.channel("https://mosael.test/notify")})
    with app.state.db.session() as db:
        db.add(CloudPlan(slug="pro", name="Pro", period="month", monthly_credits=1000, credit_ttl_days=60,
                         price_cents=2900))
        db.commit()
    client = TestClient(app)
    signed_in(client)
    mark_test(client, "alice@example.com")

    refused = client.post(api("/orders"), json={"plan": "pro", "channel": "alipay"})
    assert refused.status_code == 403
    assert refused.json()["error"] == "test_account_cannot_pay"


def test_admin_switches_the_kind_and_it_is_audited(client):
    make_admin(client)
    signup(client, email="review@example.com", password=PASSWORD)
    login(client, email="admin@example.com", password=PASSWORD)
    with client.app.state.db.session() as db:
        review_id = db.scalar(select(CloudUser.id).where(CloudUser.email == "review@example.com"))

    switched = client.post(api(f"/admin/users/{review_id}/account-kind"), json={"account_kind": "test"})
    assert switched.status_code == 200
    assert switched.json()["user"]["account_kind"] == "test"
    listed = client.get(api("/admin/users"), params={"q": "review"}).json()["users"][0]
    assert listed["account_kind"] == "test"
    assert client.get(api("/admin/audit")).json()["events"][0]["action"] == "user.account_kind"

    unknown = client.post(api(f"/admin/users/{review_id}/account-kind"), json={"account_kind": "vip"})
    assert unknown.status_code == 422


def test_the_official_account_cannot_become_a_test_account(client):
    signup(client)
    with client.app.state.db.session() as db:
        user = db.scalar(select(CloudUser).where(CloudUser.email == "alice@example.com"))
        user.official = True
        with pytest.raises(CloudError) as refused:
            account_kinds.set_kind(user, account_kinds.TEST)
    assert refused.value.code == "official_cannot_be_test"


@pytest.fixture
def cli_db(tmp_path, monkeypatch):
    monkeypatch.setenv("CLOUD_DATA_DIR", str(tmp_path))
    for name in ("CLOUD_DATABASE_URL", "CLOUD_CHANNEL_KEY", "CLOUD_UPSTREAM_KEY", "CLOUD_OFFICIAL_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    url = f"sqlite:///{tmp_path / 'cloud.db'}"
    upgrade_database(url)
    database = Database(url)
    yield database
    database.dispose()


def run(capsys, *argv: str) -> tuple[int, str, str]:
    code = main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def test_cli_creates_a_passwordless_verified_test_account_and_switches_kind(cli_db, capsys):
    code, out, _ = run(capsys, "account-create", "--email", "Review@Example.com", "--kind", "test",
                       "--display-name", "App Review")
    assert code == 0 and "还没有密码" in out
    with cli_db.session() as db:
        user = db.scalar(select(CloudUser).where(CloudUser.email == "review@example.com"))
        assert user.account_kind == "test"
        assert user.password_hash is None
        assert user.email_verified_at is not None
        assert user.display_name == "App Review"

    code, _, err = run(capsys, "account-create", "--email", "review@example.com")
    assert code == 2 and "已经有账号" in err

    code, out, _ = run(capsys, "account-kind", "--email", "review@example.com", "--kind", "standard")
    assert code == 0 and "已改为" in out
    assert kind_of(cli_db, "review@example.com") == "standard"
