"""远程通道开着时,会话要跟着续;半小时没有一次请求不等于人走了。"""
from __future__ import annotations

from datetime import timedelta

from app.core.db import SessionLocal
from app.core.security import find_session, mint_remote_session
from app.db.models import now
from app.domain.remote_access.channel import _renew_session
from tests.util import fresh_client, user_id


def test_renewing_a_live_remote_session_extends_it() -> None:
    fresh_client()
    with SessionLocal() as db:
        token = mint_remote_session(db, user_id())
        session = find_session(db, token)
        session.expires_at = now() + timedelta(minutes=1)
        db.commit()

    assert _renew_session(token) is True

    with SessionLocal() as db:
        session = find_session(db, token)
        assert session.expires_at > now() + timedelta(minutes=20)


def test_renewing_a_gone_session_reports_false() -> None:
    fresh_client()
    assert _renew_session("not-a-session") is False
