"""官方内容 = **官方账号发布的分享**。

维护者裁决:插件和工作流本身就是分享,官方插件 / 官方工作流就是官方账号发布的分享。
所以这里没有第二套表、没有第二套 payload:

- 官方账号是 `cloud_users` 里 `official = true` 的那一行;
- 官方分享就是同一张 `cloud_shares` 里的普通行,`kind` 用 `plugin` / `workflow`,
  `owner_user_id` 指向官方账号。

**只有这个模块会写 `official = true`。** 注册接口与 `PUT /me` 都不认识这个字段(测试钉住)。

官方账号**可以正常登录**:它是一个由部署方持有的运营账号,不是"内容占位符"。

- handle / email 来自 `CLOUD_OFFICIAL_HANDLE` / `CLOUD_OFFICIAL_EMAIL`(有缺省),**只在建号时**使用;
  已存在的账号不会被改写;
- 密码来自 `CLOUD_OFFICIAL_PASSWORD`。设了就**每次同步都写成这个值**,理由见 `_ensure_official_user`;没设就不动密码(新账号因此没有密码,密码登录 401,
  这不是错误)。密码短于 `password_min_length` 会在配置构造时直接失败(见 `cloud.config`)。
- 邮箱验证码对官方号**正常投递**,登录限流也照常生效;没有"官方号专用"的旁路。

同步命令: `python -m cloud.cli sync-official --bundle <path.json>`(发版时跑,见 docs/RELEASING.md)

**官方分享的唯一来源是仓库**(插件的 manifest、官网的工作流目录)。分享发出去之后没有编辑入口,所以库里那一行就该和仓库
一致 —— 此前这里「只补缺、不覆盖」,一条发出去就再也不变:仓库里插件升到 1.30.1,分享里还是 1.23.5,从分享导入工作流拿到的
是旧版,新加的条目也要有人记得再跑一次才出现(2026-12-03 查到 9 条过期、5 条从没发过)。

按 bundle 里的稳定 `slug` + 语言对齐(唯一索引 `(owner_user_id, kind, slug, locale)`):

- 没有的 → 发一行(和用户发布同一个 `create_share`);
- 有、标题 / 简介 / 内容 / 许可和仓库不一样 → **原地改**(`revise_share`,同一套校验),点赞、收藏、评论、下载数留着;
- 仓库里删掉了的 → 下架(`status='removed'`,软删,互动数据还在);
- 官方账号自己在官网上下架的 → 不重新上架:那是有人明确做的决定,报告里列出来。

同一条内容的 `zh-CN` / `en-US` 是两行,payload 相同、标题 / 简介各取自己的语言;用户自己的分享没有 slug,永远不会被碰到。
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from cloud.db import Database
from cloud.domain.shares import (
    HUMAN_PAYLOAD_LIMIT,
    MAX_LICENSE,
    MAX_PAYLOAD_BYTES,
    MAX_SUMMARY,
    MAX_TITLE,
    SHARE_LOCALES,
    SHARE_STATUS_LISTED,
    SHARE_STATUS_REMOVED,
    create_share,
    revise_share,
    payload_bytes,
)
from cloud.errors import CloudError
from cloud.models import CloudShare, CloudUser, now
from cloud.security import hash_password

#: 缺省短名。它在 `identity.RESERVED_HANDLES` 里,普通用户注册不到。
OFFICIAL_HANDLE = "mosael"
OFFICIAL_DISPLAY_NAME = "Mosael 官方"
#: 固定头像种子:官方头像的颜色不随部署漂移。
OFFICIAL_AVATAR_SEED = "mosael-official"
#: 缺省邮箱。RFC 2606 保留的 `.example` 顶级域:公网 DNS 永远解析不到,所以它默认收不到信。
#: 部署方必须用 `CLOUD_OFFICIAL_EMAIL` 换成一个**真实拥有**的地址,验证码登录才可用。
OFFICIAL_EMAIL = "official@mosael.example"

#: bundle 顶层键 → 分享 kind。**只认这两个**:画板不是"官方发布内容"的一部分。
BUNDLE_LISTS = {"plugins": "plugin", "workflows": "workflow"}
#: 一条 bundle 内容可以带哪几种语言。和 `SHARE_LOCALES` 是同一组值,顺序决定插入顺序。
BUNDLE_LOCALES = SHARE_LOCALES
#: 一条内容允许的键。`title` / `summary` 必须放进 `locales`,不在顶层 —— 旧格式不兼容。
ENTRY_KEYS = frozenset({"slug", "locales", "license", "payload"})
LOCALE_TEXT_KEYS = frozenset({"title", "summary"})

MAX_SLUG = 80
#: slug 是稳定标识,只允许小写字母 / 数字 / `.` `_` `-`,且以字母或数字开头。
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")


class SyncError(ValueError):
    """bundle 或落库出了人该看见的问题。CLI 把它变成 stderr + 退出码 2。"""


@dataclass(frozen=True)
class SyncReport:
    account_created: bool
    handle: str = OFFICIAL_HANDLE
    created: dict[str, int] = field(default_factory=dict)
    updated: dict[str, int] = field(default_factory=dict)
    unchanged: dict[str, int] = field(default_factory=dict)
    retired: dict[str, int] = field(default_factory=dict)
    #: 官方账号在官网上自己下架的(按 kind),不重新上架。
    kept_down: dict[str, list[str]] = field(default_factory=dict)

    def summary(self) -> str:
        parts = [
            f"官方账号 @{self.handle} "
            + ("已创建" if self.account_created else "已存在(补齐缺的字段)")
        ]
        for list_name, kind in BUNDLE_LISTS.items():
            line = (
                f"{list_name}: 新增 {self.created.get(kind, 0)} / 更新 {self.updated.get(kind, 0)} / "
                f"未变 {self.unchanged.get(kind, 0)} / 下架 {self.retired.get(kind, 0)} 行"
            )
            if self.kept_down.get(kind):
                line += f"(官方账号自己下架、未重新上架:{', '.join(self.kept_down[kind])})"
            parts.append(line)
        return ";".join(parts)


def load_bundle(path: str | Path) -> dict[str, Any]:
    """读并整份校验 bundle。**先校验、后落库**:结构不对不会留下半个官方账号。"""
    source = Path(path)
    try:
        text = source.read_text(encoding="utf-8")
    except OSError as exc:
        raise SyncError(f"读不到 bundle: {source}") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SyncError(f"bundle 不是合法 JSON: {exc}") from exc
    check_bundle(data)
    return data


def check_bundle(data: Any) -> None:
    if not isinstance(data, dict):
        raise SyncError("bundle 顶层必须是一个 JSON 对象")
    unknown = sorted(set(data) - set(BUNDLE_LISTS))
    if unknown:
        raise SyncError(f"bundle 顶层有不认识的键: {', '.join(unknown)}")
    for list_name in BUNDLE_LISTS:
        entries = data.get(list_name, [])
        if not isinstance(entries, list):
            raise SyncError(f"`{list_name}` 必须是数组")
        seen: set[str] = set()
        for index, entry in enumerate(entries):
            where = f"{list_name}[{index}]"
            if not isinstance(entry, dict):
                raise SyncError(f"{where} 必须是对象")
            unknown_keys = sorted(set(entry) - ENTRY_KEYS)
            if unknown_keys:
                raise SyncError(
                    f"{where}: 不认识的键: {', '.join(unknown_keys)}"
                    "(标题 / 简介请放进 `locales`,旧格式不再接受)"
                )
            slug = _clean_slug(entry.get("slug"), where)
            if slug in seen:
                raise SyncError(f"{where}: `{list_name}` 里 slug 重复: {slug}")
            seen.add(slug)
            _check_locales(entry.get("locales"), where)
            license_value = entry.get("license")
            if license_value is not None and not isinstance(license_value, str):
                raise SyncError(f"{where}: `license` 必须是字符串或 null")
            if isinstance(license_value, str) and len(license_value.strip()) > MAX_LICENSE:
                raise SyncError(f"{where}: `license` 超过 {MAX_LICENSE} 个字符")
            if "payload" not in entry or entry["payload"] is None:
                raise SyncError(f"{where}: `payload` 必填")
            try:
                size = payload_bytes(entry["payload"])
            except CloudError as exc:
                raise SyncError(f"{where}: `payload` 必须是一份 JSON") from exc
            if size > MAX_PAYLOAD_BYTES:
                raise SyncError(f"{where}: `payload` 超过 {HUMAN_PAYLOAD_LIMIT}")


def _check_locales(raw: Any, where: str) -> None:
    """`locales` 至少一种语言;只认 zh-CN / en-US;每种语言的标题必填、简介可选。"""
    if not isinstance(raw, dict) or not raw:
        raise SyncError(f"{where}: `locales` 必填,且至少要有一种语言(zh-CN / en-US)")
    unknown = sorted(set(raw) - set(BUNDLE_LOCALES))
    if unknown:
        raise SyncError(f"{where}: 不支持的语言: {', '.join(unknown)}(只支持 zh-CN / en-US)")
    for locale in BUNDLE_LOCALES:
        text = raw.get(locale)
        if text is None:
            continue
        place = f"{where}.locales[{locale}]"
        if not isinstance(text, dict):
            raise SyncError(f"{place} 必须是对象")
        unknown_keys = sorted(set(text) - LOCALE_TEXT_KEYS)
        if unknown_keys:
            raise SyncError(f"{place}: 不认识的键: {', '.join(unknown_keys)}")
        title = text.get("title")
        if not isinstance(title, str) or not title.strip():
            raise SyncError(f"{place}: `title` 必须是非空字符串")
        if len(title.strip()) > MAX_TITLE:
            raise SyncError(f"{place}: `title` 超过 {MAX_TITLE} 个字符")
        summary = text.get("summary")
        if summary is not None and not isinstance(summary, str):
            raise SyncError(f"{place}: `summary` 必须是字符串或 null")
        if isinstance(summary, str) and len(summary.strip()) > MAX_SUMMARY:
            raise SyncError(f"{place}: `summary` 超过 {MAX_SUMMARY} 个字符")


def _clean_slug(raw: Any, where: str) -> str:
    if not isinstance(raw, str) or not raw:
        raise SyncError(f"{where}: `slug` 必填")
    value = raw.strip()
    if len(value) > MAX_SLUG or not SLUG_RE.fullmatch(value):
        raise SyncError(f"{where}: `slug` 只能用小写字母、数字和 . _ -,最长 {MAX_SLUG},且以字母或数字开头")
    return value


def sync_official(
    database_url: str,
    bundle: Mapping[str, Any],
    *,
    handle: str = OFFICIAL_HANDLE,
    email: str = OFFICIAL_EMAIL,
    password: str = "",
) -> SyncReport:
    """把官方分享对齐到 bundle(即仓库):缺的发、变了的原地改、仓库删掉的下架。**幂等**:没变化时重复跑什么都不写。

    `handle` / `email` / `password` 来自 `CLOUD_OFFICIAL_*`(见 `cloud.cli`)。语言按 bundle
    里实际有的发:只给 zh 就只发 zh 一行,不编造英文。
    """
    check_bundle(bundle)
    chosen_handle = (handle or "").strip()
    chosen_email = (email or "").strip().lower()
    if not chosen_handle:
        raise SyncError("官方账号的 handle 不能为空")
    if not chosen_email:
        raise SyncError("官方账号的 email 不能为空")

    database = Database(database_url)
    try:
        session = database.session()
        try:
            user, account_created = _ensure_official_user(
                session, handle=chosen_handle, email=chosen_email, password=password
            )
            counts: dict[str, dict[str, int]] = {
                name: {kind: 0 for kind in BUNDLE_LISTS.values()}
                for name in ("created", "updated", "unchanged", "retired")
            }
            kept_down: dict[str, list[str]] = {}
            for list_name, kind in BUNDLE_LISTS.items():
                existing = {
                    (share.slug, share.locale): share
                    for share in session.scalars(
                        select(CloudShare).where(
                            CloudShare.owner_user_id == user.id,
                            CloudShare.kind == kind,
                            CloudShare.slug.is_not(None),
                        )
                    )
                }
                wanted: set[tuple[str, str]] = set()
                for entry in bundle.get(list_name, []):
                    slug = _clean_slug(entry["slug"], list_name)
                    for locale in BUNDLE_LOCALES:
                        text = entry["locales"].get(locale)
                        if text is None:
                            # 这种语言 bundle 里没有:只发有的那一行,不编造标题。
                            continue
                        wanted.add((slug, locale))
                        share = existing.get((slug, locale))
                        if share is None:
                            outcome = _create(session, user, kind=kind, slug=slug, locale=locale,
                                              title=text["title"], summary=text.get("summary"), entry=entry)
                            counts["created" if outcome else "unchanged"][kind] += 1
                            continue
                        if share.status == SHARE_STATUS_REMOVED:
                            kept_down.setdefault(kind, []).append(f"{slug}({locale})")
                            continue
                        outcome = _revise(session, share, kind=kind, slug=slug, locale=locale,
                                          title=text["title"], summary=text.get("summary"), entry=entry)
                        counts["updated" if outcome else "unchanged"][kind] += 1
                for key, share in existing.items():
                    if key not in wanted and share.status == SHARE_STATUS_LISTED:
                        share.status = SHARE_STATUS_REMOVED
                        share.updated_at = now()
                        counts["retired"][kind] += 1
                session.commit()
            return SyncReport(
                account_created=account_created,
                handle=user.handle or chosen_handle,
                created=counts["created"],
                updated=counts["updated"],
                unchanged=counts["unchanged"],
                retired=counts["retired"],
                kept_down=kept_down,
            )
        finally:
            session.close()
    finally:
        database.dispose()


def _ensure_official_user(
    session: Session, *, handle: str, email: str, password: str
) -> tuple[CloudUser, bool]:
    """找到(或建立)官方账号,补上空字段,并按环境变量写密码。

    官方账号按**公开标记**认,不按 handle:运营把 `CLOUD_OFFICIAL_HANDLE` 改掉时,
    旧账号仍然是官方账号,不应该因此多建一个。没有官方标记时按配置的 handle 兼容
    "上一条种子写出来的行"。

    已存在时**只补空字段**(昵称 / 头像种子),不改邮箱、handle,也不动它已经发的东西。
    """
    user = session.scalar(
        select(CloudUser)
        .where(CloudUser.official.is_(True))
        .order_by(CloudUser.created_at, CloudUser.id)
        .limit(1)
    )
    if user is None:
        # 这个 handle 是保留字,能落在它上面的只可能是早先的种子输出。
        user = session.scalar(select(CloudUser).where(CloudUser.handle == handle))
    if user is not None:
        changed = False
        if not user.official:
            user.official = True
            changed = True
        if not user.display_name:
            user.display_name = OFFICIAL_DISPLAY_NAME
            changed = True
        if not user.avatar_seed:
            user.avatar_seed = OFFICIAL_AVATAR_SEED
            changed = True
        if password:
            # handle / email 是身份,建号后不覆盖。密码只有一个来源 ——
            # 部署环境变量。不每次写回,运营改环境变量就永远改不了密码,轮换也无法完成。
            # 每次都重新 hash(新盐):语义就是"库里这行的密码等于当前环境变量的值"。
            user.password_hash = hash_password(password)
            changed = True
        if changed:
            session.commit()
        return user, False

    user = CloudUser(
        email=email,
        password_hash=hash_password(password) if password else None,
        email_verified_at=None,
        display_name=OFFICIAL_DISPLAY_NAME,
        handle=handle,
        avatar_seed=OFFICIAL_AVATAR_SEED,
        official=True,
    )
    session.add(user)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise SyncError(
            f"{email} 或 @{handle} 已经被另一个账号占用;官方账号没有建出来。"
            "先人工确认那个账号是谁,再决定是否手工处理。"
        ) from exc
    return user, True


def _revise(
    session: Session,
    share: CloudShare,
    *,
    kind: str,
    slug: str,
    locale: str,
    title: str,
    summary: str | None,
    entry: Mapping[str, Any],
) -> bool:
    """已发的这一行改成仓库现在的样子(和发布同一套校验);没变返回 False。"""
    try:
        return revise_share(share, title=title, summary=summary, payload=entry["payload"], license=entry.get("license"))
    except CloudError as exc:
        session.rollback()
        raise SyncError(f"{kind} `{slug}` ({locale}): {exc.code}") from exc


def _create(
    session: Session,
    user: CloudUser,
    *,
    kind: str,
    slug: str,
    locale: str,
    title: str,
    summary: str | None,
    entry: Mapping[str, Any],
) -> bool:
    """走**和用户发布完全一样**的 `create_share`(标题 / 简介 / 2 MB 校验、同一 serializer)。

    返回 False 表示唯一索引撞上了(并发种子),不是错误。
    """
    try:
        create_share(
            session,
            user,
            kind=kind,
            locale=locale,
            title=title,
            summary=summary,
            payload=entry["payload"],
            license=entry.get("license"),
            slug=slug,
        )
    except IntegrityError:
        session.rollback()
        return False
    except CloudError as exc:
        session.rollback()
        raise SyncError(f"{kind} `{slug}` ({locale}): {exc.code}") from exc
    return True
