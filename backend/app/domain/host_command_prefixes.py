"""命令前缀:一张 `host_run_command` 卡上「本会话允许 `<前缀>` 运行」的那个前缀怎么取、怎么比(ADR 0125 决定 6)。

纯规则，不碰库、不碰文件系统。授权本身记在哪、谁能用，见 domain/agent/command_allowances。

规则(每一条都在回答「批了这个前缀，等于以后还批了什么」):

1. **至少要有命令名之后的一段**:`git status` 可以,`git` 不行 —— 后者等于把 `git push --force` 一起批了。
2. **前缀里不能有选项**(以 `-` 开头的段):`git -c core.sshCommand=… …` 这类选项能把一条命令改成跑任意程序。
3. **解释器只能整行精确匹配**(`python` / `python3` / `node` / `npx`):它们的下一个参数就是任意代码,
   `python -c`、`node script.js` 换个参数就是另一件事。
4. **「替你跑一个程序」的子命令要连那个程序一起写上**:`pnpm exec vitest` 可以,`pnpm exec` 不行;
   `npm exec` / `npm x` / `pnpm dlx` 同理 —— 它们和第 3 条是同一种口子。

白名单(`host_command.ALLOWED_COMMANDS`)仍然先判;这里只决定「一次批准能覆盖多少」。
"""

from __future__ import annotations

from collections.abc import Sequence

#: 下一个参数就是任意代码:只能整行精确匹配。
EXACT_ONLY = frozenset({"python", "python3", "node", "npx"})

#: 「替你跑一个程序」的子命令:前缀必须把那个程序也写上。
RUNNER_SUBCOMMANDS: dict[str, frozenset[str]] = {
    "pnpm": frozenset({"exec", "dlx"}),
    "npm": frozenset({"exec", "x"}),
}


def proposed_prefix(argv: Sequence[str]) -> list[str] | None:
    """这条命令的卡上该提议哪个前缀;规则下给不出(只有命令名、第一段就是选项……)回 None,卡上就没有这个选项。"""
    if not argv:
        return None
    command, *args = argv
    if command in EXACT_ONLY:
        return [command, *args]
    if not args or _is_option(args[0]):
        return None
    if args[0] in RUNNER_SUBCOMMANDS.get(command, ()):
        if len(args) < 2 or _is_option(args[1]):
            return None
        return [command, args[0], args[1]]
    return [command, args[0]]


def is_valid_prefix(prefix: Sequence[str]) -> bool:
    """这个前缀本身合不合规则(记下来之前、放行之前都判:规则收紧之后，老的那一条也不再放行)。"""
    if not prefix:
        return False
    command, *args = prefix
    if command in EXACT_ONLY:
        return True
    if not args or any(_is_option(one) for one in args):
        return False
    if args[0] in RUNNER_SUBCOMMANDS.get(command, ()):
        return len(args) >= 2
    return True


def covers(prefix: Sequence[str], argv: Sequence[str]) -> bool:
    """`argv`(命令名 + 参数)在不在这个前缀之下。解释器整行相等;其余按段比，前缀的每一段都要一字不差。"""
    if not is_valid_prefix(prefix):
        return False
    if prefix[0] in EXACT_ONLY:
        return list(argv) == list(prefix)
    return len(argv) >= len(prefix) and list(argv[: len(prefix)]) == list(prefix)


def _is_option(segment: str) -> bool:
    return segment.startswith("-")
