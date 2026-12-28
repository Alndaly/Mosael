from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("check_support_window", ROOT / "scripts" / "check-support-window.py")
assert spec and spec.loader
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)

TAGS = [
    "v3.4.0", "v3.3.0", "v3.2.0", "v3.1.2", "v3.1.1", "v3.1.0", "v3.0.2", "v3.0.1", "v3.0.0", "v2.17.4", "v2.17.3", "v2.17.2", "v2.17.1", "v2.17.0", "v2.16.3", "v2.16.2", "v2.16.1", "v2.16.0", "v2.15.0", "v2.14.0", "v2.13.0", "v2.12.0", "v2.11.0", "v2.10.3", "v2.10.2", "v2.10.1", "v2.10.0", "v2.9.0", "v2.8.1", "v2.8.0", "v2.7.0", "v2.6.15", "v2.6.14", "v2.6.13", "v2.6.12", "v2.6.11", "v2.6.10", "v2.6.9", "v2.6.8", "v2.6.7", "v2.6.6", "v2.6.5", "v2.6.4", "v2.6.3", "v2.6.2", "v2.6.1", "v2.6.0", "v2.5.1", "v2.5.0",
    "v2.4.4", "v2.4.3", "v2.4.2", "v2.4.1", "v2.4.0", "v2.3.1", "v2.3.0",
    "v2.2.4",
    "v2.2.3", "v2.2.2", "v2.2.1", "v2.2.0", "v2.1.1", "v2.1.0",
    "v2.0.1", "v2.0.0", "v1.9.11", "v1.9.10",
]


def releases(tags: list[str]) -> list[dict]:
    return [{"tag_name": tag, "draft": False, "prerelease": False} for tag in tags]


def test_current_window_is_exactly_eight_versions_behind() -> None:
    assert check.check_window(releases(TAGS), latest="v3.4.0") == 8


def test_previous_release_window_was_eight_versions_behind() -> None:
    assert check.check_window(releases(TAGS), latest="v3.3.0", oldest="v2.17.4") == 8


def test_a_major_version_counts_as_one_step_like_any_other() -> None:
    """3.0.0 排在 2.17.4 之后、只算一格:窗口按版本序号数，不按主版本号跳。"""
    assert check.check_window(releases(TAGS), latest="v3.0.0", oldest="v2.16.1") == 8


def test_next_release_requires_retiring_the_oldest_baseline() -> None:
    with pytest.raises(ValueError, match="expected exactly 8"):
        check.check_window(releases(["v3.4.1", *TAGS]), latest="v3.4.1")


def test_draft_and_prerelease_do_not_count() -> None:
    noisy = [
        {"tag_name": "v9.9.9", "draft": True, "prerelease": False},
        {"tag_name": "v9.9.8", "draft": False, "prerelease": True},
        *releases(TAGS),
    ]
    assert check.check_window(noisy, latest="v2.17.3", oldest="v2.15.0") == 8


def test_oldest_must_be_a_real_release() -> None:
    with pytest.raises(ValueError, match="not a published stable release"):
        check.check_window(releases(TAGS), latest="v2.2.3", oldest="v1.9.9")
