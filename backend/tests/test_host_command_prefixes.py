"""命令前缀的规则(ADR 0125 决定 6):一次批准能覆盖多少。

每一行都在回答「批了这个前缀,等于以后还批了什么」—— 规则见 domain/host_command_prefixes 的模块说明。
"""

from __future__ import annotations

import pytest

from app.domain.host_command_prefixes import covers, is_valid_prefix, proposed_prefix


@pytest.mark.parametrize(
    ("argv", "prefix"),
    [
        (["git", "status"], ["git", "status"]),
        (["pnpm", "test", "--filter", "web"], ["pnpm", "test"]),
        (["pnpm", "exec", "vitest", "run"], ["pnpm", "exec", "vitest"]),
        (["npm", "x", "tsc"], ["npm", "x", "tsc"]),
        (["python", "-m", "pytest", "-q"], ["python", "-m", "pytest", "-q"]),
        (["node", "build.js"], ["node", "build.js"]),
        (["git"], None),
        (["ls"], None),
        (["git", "-C", "/elsewhere", "push"], None),
        (["pnpm", "exec"], None),
        (["pnpm", "exec", "--", "rm"], None),
        ([], None),
    ],
)
def test_the_card_proposes_the_narrowest_safe_prefix(argv: list[str], prefix: list[str] | None) -> None:
    assert proposed_prefix(argv) == prefix


@pytest.mark.parametrize(
    "prefix",
    [["git"], [], ["git", "-c"], ["pnpm", "exec"], ["npm", "exec"], ["pnpm", "dlx"], ["git", "status", "--porcelain"]],
)
def test_prefixes_that_would_cover_too_much_are_invalid(prefix: list[str]) -> None:
    assert not is_valid_prefix(prefix)


@pytest.mark.parametrize(
    ("prefix", "argv", "covered"),
    [
        (["git", "status"], ["git", "status"], True),
        (["git", "status"], ["git", "status", "src/"], True),
        (["git", "status"], ["git", "push"], False),
        (["git", "status"], ["git"], False),
        (["git", "status"], ["git", "statuses"], False),
        (["pnpm", "exec", "vitest"], ["pnpm", "exec", "vitest", "run"], True),
        (["pnpm", "exec", "vitest"], ["pnpm", "exec", "rimraf", "/"], False),
        (["python", "-m", "pytest"], ["python", "-m", "pytest"], True),
        (["python", "-m", "pytest"], ["python", "-m", "pytest", "-x"], False),
        (["python", "-m", "pytest"], ["python", "-c", "import os"], False),
        (["npx", "vitest"], ["npx", "vitest", "--run"], False),
        #: 规则收紧之后,老记录也不再放行(covers 先判 is_valid_prefix)
        (["git"], ["git", "push"], False),
        (["pnpm", "exec"], ["pnpm", "exec", "anything"], False),
    ],
)
def test_coverage(prefix: list[str], argv: list[str], covered: bool) -> None:
    assert covers(prefix, argv) is covered
