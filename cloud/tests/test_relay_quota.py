"""中转额度:并发连接共用一份月额度,不能各拿「剩余全额」。"""
from __future__ import annotations

from cloud.domain.remote_hosts import RelayAllowance
from cloud.remote.quota import RelayQuota


def test_two_live_leases_share_one_limit() -> None:
    quota = RelayQuota()
    first = quota.begin("u", RelayAllowance(limit=100, used=0))
    second = quota.begin("u", RelayAllowance(limit=100, used=0))

    assert quota.charge("u", 60)
    assert quota.charge("u", 40)
    assert not quota.charge("u", 1), "两条连接加起来不能超过月额度"

    quota.finish(first)
    quota.finish(second)
    fresh = quota.begin("u", RelayAllowance(limit=100, used=0))
    assert quota.charge("u", 100)
    quota.finish(fresh)


def test_a_later_lease_starts_from_the_database_usage() -> None:
    quota = RelayQuota()
    lease = quota.begin("u", RelayAllowance(limit=100, used=80))
    assert quota.charge("u", 20)
    assert not quota.charge("u", 1)
    quota.finish(lease)
