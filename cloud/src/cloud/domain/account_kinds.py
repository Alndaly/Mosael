"""账号类型:真实用户之外,还有给审核 / 演示用的**测试账号**。

`cloud_users.account_kind` 只有两个值:

- `standard`:真实用户。注册、短信、第三方登录建出来的账号一律是它;
- `test`:专用测试账号(比如交给 App Store 审核员登录的那个)。由运营用 CLI `account-create --kind test`
  建,或在管理台切换。它能登录、能连自己的电脑、能用积分生成 —— 审核要看的就是这些;
  但**不能往社区留下公开内容**(发布、评论),也**不能下单付款**:审核员随手点一下,不该在社区里留下一条
  「测试」,也不该真的扣到谁的钱。

它和 `role`(member / admin)、`official`(官方内容账号)是三个独立事实:测试账号不会因此成为管理员,
官方账号也不是测试账号。
"""

from __future__ import annotations

from typing import Literal

from cloud.errors import CloudError
from cloud.models import CloudUser

AccountKind = Literal["standard", "test"]
STANDARD: AccountKind = "standard"
TEST: AccountKind = "test"
ACCOUNT_KINDS: tuple[AccountKind, ...] = (STANDARD, TEST)


def is_test(user: CloudUser) -> bool:
    return user.account_kind == TEST


def set_kind(user: CloudUser, kind: AccountKind) -> bool:
    """改账号类型;返回是否真的变了(调用方据此决定要不要记审计、提交)。官方账号不能当测试账号。"""
    if kind not in ACCOUNT_KINDS:
        raise ValueError(f"unknown account kind: {kind}")
    if kind == TEST and user.official:
        raise CloudError(409, "official_cannot_be_test")
    if user.account_kind == kind:
        return False
    user.account_kind = kind
    return True


def ensure_may_post_publicly(user: CloudUser) -> None:
    """发布分享、发表评论之前调用:测试账号不往社区留公开内容。"""
    if is_test(user):
        raise CloudError(403, "test_account_cannot_post")


def ensure_may_pay(user: CloudUser) -> None:
    """下单之前调用:测试账号不发起真实付款。"""
    if is_test(user):
        raise CloudError(403, "test_account_cannot_pay")
