"""桌面发布器 worker 协议(前身项目 /api/publish/worker 契约 1:1)。

执行器是本机 Electron 进程:认领 pending 的浏览器平台任务、驱动
账号内嵌视图完成上传、回报状态;账号登录态巡检同理。后端是唯一
事实源,worker 无状态。同账号任务必须串行(共享一个登录视图),
所以 claim 支持 exclude_accounts。

这里的函数都不提交:每一次回连是一次用例,由路由(routes/publish_worker,Tx)提交。
"""

from __future__ import annotations

import logging
import re
import time
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Asset, Job, PublishAccount, PublishTask, now
from app.domain.jobs import (
    emit_job_event,
    finish_job,
    record_late_success,
    register_cancel_listener,
    say,
    start_job,
)
from app.domain.notifications import notify
from app.domain.publish.post import published_post
from app.domain.publish import (
    BINDING_STATUSES,
    PUBLISH_PLATFORMS,
    TASK_STATUSES,
    TERMINAL_TASK_STATUSES,
    PublishDomainError,
    wechat_api_config,
)
from app.media.paths import resolve_key

logger = logging.getLogger(__name__)

# 登录态复检间隔:bound/login_required 的账号超过该时长未查就该复检。
BINDING_RECHECK_HOURS = 12

_last_heartbeat: float | None = None

#: 公众号文章正文内图片占位符;前端排版时把本地图片换成它,由发布执行器上传后替换为真实图片。
_WECHAT_INLINE_MARKER = re.compile(r"MOSAEL_WX_IMAGE_([A-Za-z0-9_-]+)")


def heartbeat(db: Session, *, worker: str, task_ids: list[str]) -> int:
    """执行器活着的一次心跳,顺带给**它手上那些任务**续 `updated_at`。

    `task_ids` 是执行器此刻正在跑的发布任务 id(Electron 的 claim 循环每一拍把自己的在飞任务
    带上来)。判据 2(`reclaim_orphaned_running` 的「多久没动静」)读的就是 `updated_at`:
    没有这一步时,一条跑过 STALE_RUNNING_MINUTES 的正常发布会被**任何一次** claim —— 包括它
    自己下一拍 —— 判成悬挂。短视频几分钟,长视频 / 大文件 / 平台审核慢完全可能更久,那不是卡死。

    只续**自己认领的、还没落终态的**行:别人的任务不该被一句心跳续命,已判失败/取消的也不该
    被改回来。认不出的 id(别人的、已结束的、不存在的)静默忽略 —— 心跳不该因为一条过期任务
    就失败。返回续了几行。
    """
    global _last_heartbeat
    _last_heartbeat = time.monotonic()
    wanted = [task_id for task_id in task_ids if task_id]
    if not wanted:
        return 0
    return db.execute(
        PublishTask.__table__.update()
        .where(
            PublishTask.id.in_(wanted),
            PublishTask.status.notin_(TERMINAL_TASK_STATUSES),
            PublishTask.claimed_by == worker,
        )
        .values(updated_at=now())
    ).rowcount


def worker_online() -> bool:
    return _last_heartbeat is not None and (time.monotonic() - _last_heartbeat) < 30


def _browser_platforms() -> list[str]:
    # 注册表里现在只剩需要登录态的真平台 —— 不需要浏览器的 folder/webhook 已经拆到
    # domain/delivery。所以这里不再筛选,全部都是桌面执行器要认领的。
    return list(PUBLISH_PLATFORMS)


# 一条 running 任务最长允许多久没有任何回报(含心跳);超过即视为发布器悬挂。短片上传通常几分钟内
# 就有终态,给到 30 分钟足够宽松,不会误杀正常上传。执行器活着时心跳会续在飞任务的 `updated_at`
# (见 `heartbeat`),所以这条时钟只在**执行器也没动静**时才跑完。
STALE_RUNNING_MINUTES = 30


def reclaim_orphaned_running(db: Session, exclude_accounts: list[str], *, worker: str = "") -> int:
    """自愈悬挂的 running 任务——账号自愈(claim_check)只管登录态复检,任务这条链一直没有兜底:
    执行器认领后翻成 running,若中途崩溃/重启(丢了在飞任务)或彻底卡死,任务就永远停在
    "运行中",UI 上一直转圈。两条判据:
      1) 账号不在 worker 当前在跑集合里 —— owner 已消失(deterministic,重启即命中);
      2) 超过 STALE_RUNNING_MINUTES 没有任何回报 —— 执行器还活着但卡死。
    置 failed 而非重排:可能其实已发布,重排会造成重复投稿;失败 + 明确文案让用户自行确认/重试。
    """
    stale_before = now() - timedelta(minutes=STALE_RUNNING_MINUTES)
    reclaimed = 0
    for task in db.scalars(select(PublishTask).where(PublishTask.status == "running")).all():
        #: **判据 1 只能用在自己认领的任务上。** 「这个账号不在我当前在跑的集合里」这句话
        #: 只有认领者说了才算数;拿自己的集合去判别人的任务,结论必然是"孤儿",于是两个
        #: 执行器会互相把对方正在跑的任务标成中断,而错误文案还写着"请到平台确认是否已发布"。
        #:
        #: 认领者说了才算数,没有例外 —— `worker` 现在是必填的(见 routes/publish_worker)。
        #: 无主的老任务不归任何人,交给判据 2 兜底。
        mine = task.claimed_by == worker
        orphaned = mine and task.account_id not in exclude_accounts
        #: **判据 2 是全局的,而且必须是。** 执行器彻底死掉之后没人再来认领它的任务,
        #: 只有"多久没动静"这条能把它们收回来 —— 限制成只有认领者能判,等于它们永远挂着。
        #: 「有动静」包括执行器的心跳:它每拍把在飞任务的 `updated_at` 续上(`heartbeat`),
        #: 所以一条跑了一小时的正常发布不会被这条判据误杀,心跳停了才开始计时。
        stalled = task.updated_at is not None and task.updated_at < stale_before
        if not (orphaned or stalled):
            continue
        task.status = "failed"
        task.error_message = "发布器中断:未收到最终结果(发布器可能重启或卡死)。请到平台确认是否已发布,未发布则重试。"
        _sync_job(db, task)
        _notify_status(db, task)
        reclaimed += 1
    if reclaimed:
        db.flush()
    return reclaimed


def _next_claimable(
    db: Session, exclude_accounts: list[str]
) -> tuple[PublishTask, PublishAccount] | None:
    """队头那一条可认领的(pending + 浏览器平台 + 账号启用),连账号一起取回。

    排除**任何人**正在跑的账号,不只是调用方自己在跑的那些:一个平台账号同时被两条任务驱动
    是不行的(平台侧的登录态、上传队列都只有一份)。此前唯一的守卫是调用方自报的
    exclude_accounts —— 那在多执行器下等于没有守卫:B 不知道 A 在跑哪个账号,照样会认领
    同一个账号的下一条。
    """
    stmt = (
        select(PublishTask, PublishAccount)
        .join(PublishAccount, PublishAccount.id == PublishTask.account_id)
        .where(
            PublishTask.status == "pending",
            PublishAccount.platform.in_(_browser_platforms()),
            PublishAccount.enabled.is_(True),
        )
        .order_by(PublishTask.created_at)
    )
    busy = set(
        db.scalars(select(PublishTask.account_id).where(PublishTask.status == "running")).all()
    )
    blocked = busy | set(exclude_accounts)
    if blocked:
        stmt = stmt.where(PublishTask.account_id.not_in(sorted(blocked)))
    return db.execute(stmt.limit(1)).first()


def _claim_row(db: Session, task_id: str, worker: str) -> bool:
    """把这一条从 pending 翻成 running;它已经不是 pending 了就不写(rowcount 0)。

    走 UPDATE 语句而不是 ORM 对象:判据和写必须是**同一条语句**,否则中间那一小段就是
    两个执行器都能通过的窗口。
    """
    return bool(
        db.execute(
            PublishTask.__table__.update()
            .where(PublishTask.id == task_id, PublishTask.status == "pending")
            .values(status="running", claimed_by=worker)
        ).rowcount
    )


def claim_next_pending(
    db: Session, exclude_accounts: list[str], *, worker: str = ""
) -> dict[str, Any] | None:
    """认领最老的一条 pending 浏览器任务并翻成 running。

    **认领是一次 CAS,不是先判再写。** 此前是「select 一条 pending → 把它改成 running」:
    读和写之间别人完全可能已经把这一条拿走了(多开一个后端实例、或同一进程里两个请求交错),
    于是同一条任务被两个执行器各发一遍 —— 平台上是两条作品。现在写的时候带上
    `WHERE status = 'pending'`(与 jobs 的 worker 认领同一套做法),写不进去(rowcount 0)
    就说明这条已经不归我们:丢掉手里的陈旧行,回到队头重选下一条。

    `exclude_accounts` 是调用方正在跑的账号;**任何**人正在跑的账号也会被排除(见 `_next_claimable`)。
    `worker` 是执行器的稳定身份,记在 claimed_by 上 —— 回收、心跳续期都靠它分辨归属。
    """
    # 每次轮询顺手回收悬挂的 running 任务(worker 活着就会持续调这里,重启后第一拍即清理)。
    reclaim_orphaned_running(db, exclude_accounts, worker=worker)
    while True:
        row = _next_claimable(db, exclude_accounts)
        if row is None:
            return None
        task, account = row
        if not _claim_row(db, task.id, worker):
            # 另一个执行器抢先了:这一条在库里已经不是 pending,下一次选不会再选到它。
            # 手里的对象不动它 —— 我们从没写过它,留在 identity map 里也回不到候选。
            continue
        db.refresh(task)
        break
    # 素材删了、发布记录留着的(asset_id 置空,见 PublishTask.asset_id)。还在发的素材删不掉,所以排着的任务正常走不到这里。
    #: 图文 / 文章可能有多份素材(ADR 0076):`asset_ids` 为空(老任务)时回退到 `[asset_id]`。
    wanted_ids = list(task.asset_ids or []) or ([task.asset_id] if task.asset_id else [])
    items: list[Asset] = []
    for asset_id in wanted_ids:
        one = db.get(Asset, asset_id)
        if one is None or not one.file_key:
            task.status = "failed"
            task.error_message = "素材文件缺失"
            _sync_job(db, task)
            db.flush()
            return None
        items.append(one)
    if not items and task.content_kind != "article":
        task.status = "failed"
        task.error_message = "素材文件缺失"
        _sync_job(db, task)
        db.flush()
        return None
    asset = items[0] if items else None

    inline_media: dict[str, str] = {}
    for inline_id in dict.fromkeys(_WECHAT_INLINE_MARKER.findall(task.body or "")):
        inline_asset = db.get(Asset, inline_id)
        if inline_asset is None or inline_asset.workspace_id != task.workspace_id or not inline_asset.file_key:
            task.status = "failed"
            task.error_message = "正文图片素材缺失"
            _sync_job(db, task)
            db.flush()
            return None
        inline_media[inline_id] = str(resolve_key(inline_asset.file_key))

    if task.job_id:
        job = db.get(Job, task.job_id)
        if job is not None and start_job(db, job):
            say(job, "jobMsg_publishRunning", title=task.title or (asset.name if asset is not None else ""))
    db.flush()
    return {
        "id": task.id,
        "account_id": account.id,
        "account_name": account.name,
        "platform": account.platform,
        "proxy": account.proxy,
        #: 公众号 API 直连凭据（仅当账号同时配置了 AppID + AppSecret 时存在）。
        "api_config": wechat_api_config(account.config) or {},
        #: 内容形状与多份素材(ADR 0076):执行器按 kind 挑上传方法,视频仍只取第一份。
        "content_kind": task.content_kind or "video",
        "body": task.body or "",
        #: 素材路径,按发出去的顺序。视频就是只装一份的那个列表 —— 执行器认这一个字段。
        "media_paths": [str(resolve_key(one.file_key)) for one in items],
        "inline_media": inline_media,
        "title": task.title,
        "tags": list(task.tags or []),
        "description": task.description,
        "short_title": task.short_title,
        "options": dict(task.options or {}),
        "status": task.status,
    }


def withdraw_cancelled(db: Session, job: Job) -> None:
    """发布任务被取消:它那张还没结束的发布单落 cancelled(不提交,跟着取消的那个事务走)。
    桌面发布器下一次 report / heartbeat 读到 cancelled 就中止自动化,不会照样点下「发布」。"""
    task = db.scalar(select(PublishTask).where(PublishTask.job_id == job.id))
    if task is not None and task.status not in TERMINAL_TASK_STATUSES:
        task.status = "cancelled"


def install() -> None:
    """装配(app/main._wire_seams):任务总线取消发布任务时,由这里撤发布单 —— 总线不认识发布单。"""
    register_cancel_listener("publish", withdraw_cancelled)


def report_task(
    db: Session,
    *,
    task_id: str,
    status: str,
    error_message: str | None = None,
    screenshot_path: str | None = None,
    post: dict[str, Any] | None = None,
) -> PublishTask:
    """执行器回报一次状态。`post` 是发成功时读到的那条作品(见 domain/publish/post.py)。"""
    if status not in TASK_STATUSES:
        raise PublishDomainError("publishErr_unknownTaskStatus", status=status)
    task = db.get(PublishTask, task_id)
    if task is None:
        raise PublishDomainError("publishErr_taskNotFound")
    if task.status == "cancelled":
        # 已取消的任务不给后到的 worker 回报复活(老版规则)。
        return task
    previous = task.status
    # 终态是单向的:成功之后,任何后到的 failed / login_required 都不能把它改回去。
    # 发布器可能重发一次请求、或两条回报在网络上错序;任务中心和等工作流的人此前会看到
    # 「已经发出去的作品又失败了」。取消已经在上面挡住了。
    if previous == "success":
        logger.info("publish task %s already succeeded; ignoring late %s report", task_id, status)
        return task
    # 反过来是允许的:回收器把卡住的 running 判成 failed 之后,发布器又回报成功 —— 视频
    # 确实发出去了,平台上的事实优先。但 failed 之后的其他状态(又一次 failed、running、
    # 等登录)都不该复活它。
    if previous == "failed" and status != "success":
        logger.info("publish task %s already failed; ignoring late %s report", task_id, status)
        return task
    task.status = status
    task.error_message = error_message
    task.screenshot_path = screenshot_path
    if status == "success" and previous != "success":
        account = db.get(PublishAccount, task.account_id)
        task.post = published_post(account.platform if account else "", post, at=now())
    _sync_job(db, task)
    if status != previous:
        _notify_status(db, task)
        if status == "success":
            logger.info("publish task %s → %s: %s", task_id, status, task.title)
        elif status != "running":
            # failed / login_required / blocked / permission_required / waiting_manual…
            logger.warning("publish task %s → %s: %s", task_id, status, error_message or task.title)
    db.flush()
    db.refresh(task)
    return task


# 状态跃迁 → 通知文案;running/pending 之类的中间态不打扰。
_NOTIFY_TITLES = {
    "success": "发布成功",
    "failed": "发布失败",
    "login_required": "发布需要重新登录",
    "waiting_manual": "发布等待人工处理",
    "permission_required": "发布权限不足",
    "blocked": "发布被平台拦截",
}


def _notify_status(db: Session, task: PublishTask) -> None:
    title = _NOTIFY_TITLES.get(task.status)
    if title is None:
        return
    account = db.get(PublishAccount, task.account_id)
    notify(
        db,
        task.workspace_id,
        type="publish",
        title=f"{title}: {task.title}",
        body=task.error_message or "",
        link="#/publish",
        payload={"task_id": task.id, "platform": account.platform if account else "", "status": task.status},
    )


def _sync_job(db: Session, task: PublishTask) -> None:
    """把任务富状态映射到任务总线 job(供任务中心/工作流等待方消费)。"""
    if not task.job_id:
        return
    job = db.get(Job, task.job_id)
    if job is None:
        return
    if task.status == "success":
        fields = {
            "progress": 1.0,
            # 作品信息跟着进 job 结果:工作流的发布节点等的是 job,下游节点(比如拿作品 ID 去查数据)
            # 从这里取。
            "result": {"platform_status": task.status, "post": dict(task.post or {})},
        }
        #: 正常收尾走 finish_job;被回收成「失败」之后又回报了成功(视频确实发出去了)走
        #: record_late_success —— 终态改写只开这一条(见 jobs)。
        if finish_job(db, job, status="succeeded", **fields) or record_late_success(db, job, **fields):
            say(job, "jobMsg_publishDone", title=task.title)
            emit_job_event(db, job.id, "publish.finished", {"status": task.status})
    elif task.status in ("failed", "cancelled"):
        if finish_job(db, job, status="failed", error=task.error_message or task.status):
            say(job, "jobMsg_publishFailed" if task.status == "failed" else "jobMsg_publishCancelled", title=task.title)
            emit_job_event(db, job.id, "publish.failed", {"status": task.status, "error": job.error})
    elif start_job(db, job):
        # 中间态(要登录、等人工……)。任务已经落了终态的(回收成失败之后发布器又报了一句进度)不写回「在跑」。
        say(job, "jobMsg_publishStatus", status=task.status, title=task.title)
        emit_job_event(db, job.id, "publish.status", {"status": task.status})


def claim_check(db: Session) -> dict[str, Any] | None:
    """认领一个该复检登录态的账号(unknown,或 bound/login_required 且太久没查)。"""
    cutoff = now() - timedelta(hours=BINDING_RECHECK_HOURS)
    stmt = (
        select(PublishAccount)
        .where(
            PublishAccount.platform.in_(_browser_platforms()),
            PublishAccount.enabled.is_(True),
        )
        .order_by(PublishAccount.last_checked_at.asc().nulls_first())
    )
    stale_checking = now() - timedelta(minutes=10)
    for account in db.scalars(stmt):
        due = (
            account.binding_status == "unknown"
            or (
                account.binding_status in ("bound", "login_required")
                and (account.last_checked_at is None or account.last_checked_at < cutoff)
            )
            # 自愈:复检中途执行器崩溃/出错会把账号永远留在 checking(不在任何
            # 认领条件里)。超过 10 分钟的 checking 视为悬挂,重新认领。
            or (
                account.binding_status == "checking"
                and (account.last_checked_at is None or account.last_checked_at < stale_checking)
            )
        )
        if due:
            previous = account.binding_status
            account.binding_status = "checking"
            account.last_checked_at = now()
            db.flush()
            return {
                "account_id": account.id,
                "platform": account.platform,
                "name": account.name,
                "proxy": account.proxy,
                "binding_status": previous,
            }
    return None


def mark_due(db: Session) -> int:
    """全量巡检:清空 last_checked_at,让每个浏览器账号都进入待复检(worker 开机时调)。"""
    accounts = db.scalars(
        select(PublishAccount).where(PublishAccount.platform.in_(_browser_platforms()))
    ).all()
    for account in accounts:
        account.last_checked_at = None
    db.flush()
    return len(accounts)


def patch_account(
    db: Session,
    *,
    account_id: str,
    binding_status: str | None = None,
    last_error: str | None = None,
) -> PublishAccount:
    account = db.get(PublishAccount, account_id)
    if account is None:
        raise PublishDomainError("publishErr_accountNotFound")
    if binding_status is not None:
        if binding_status not in BINDING_STATUSES:
            raise PublishDomainError("publishErr_unknownBindingStatus", status=binding_status)
        account.binding_status = binding_status
        account.last_checked_at = now()
    account.last_error = last_error
    db.flush()
    db.refresh(account)
    return account
