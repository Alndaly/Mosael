from __future__ import annotations

import logging
import threading
import time
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.db.models import ScheduledTask, now
from app.core.unit_of_work import unit_of_work
from app.domain import deployment
from app.domain.agent.host import recover_orphaned_agent_sessions
from app.domain.jobs import expire_worker_leases
from app.domain.jobs.retention import (
    DELETE_JOBS_BATCH,
    PRUNE_BATCH,
    delete_jobs,
    delete_task_events,
    expired_job_trees,
    prunable_task_events,
)
from app.domain.scheduler.operations import (
    SchedulerBusy,
    SchedulerDomainError,
    trigger_scheduled_task,
    compute_next_run_at,
)
from app.domain.scheduler.executors import notify_run_failed, sync_run_states
from app.domain.workflows import approvals as run_approvals

"""
Scheduler runner (plan §13.4): a background loop that finds due tasks and triggers them.
The loop only decides *when*; what a scheduled task does lives in domain/scheduler, shared
with the run-now route and the webhook.
"""

logger = logging.getLogger(__name__)

TICK_SECONDS = 5.0

_stop_event: threading.Event | None = None


def start_scheduler_loop() -> None:
    global _stop_event
    if _stop_event is not None:
        return
    _stop_event = threading.Event()
    threading.Thread(target=_loop, args=(_stop_event,), daemon=True).start()


def stop_scheduler_loop() -> None:
    global _stop_event
    if _stop_event is not None:
        _stop_event.set()
        _stop_event = None


PRUNE_INTERVAL_SECONDS = 6 * 3600


def _loop(stop: threading.Event) -> None:
    last_prune = 0.0
    while not stop.wait(TICK_SECONDS):
        try:
            with SessionLocal() as db:
                tick(db)
            # Task-event retention (plan §12.3) and task-row retention (ADR 0050) piggyback on this loop.
            if time.monotonic() - last_prune >= PRUNE_INTERVAL_SECONDS:
                last_prune = time.monotonic()
                removed = prune_events(stop)
                if removed:
                    logger.info("Task-event retention removed %d rows", removed)
                expired = prune_jobs(stop)
                if expired:
                    logger.info("Task retention removed %d jobs", expired)
        except Exception:  # the loop must survive any single bad tick
            logger.exception("Scheduler tick failed")


def prune_events(stop: threading.Event | None = None) -> int:
    """按保留规则清任务事件:先读出该删的(不占写锁),再**一批一个事务**地删。返回一共删了几条。

    此前整张表一个事务:一年的量要一分多钟,全程攥着写锁,别的写入 5 秒后失败。一批两千条是几十毫秒的事,
    批与批之间别的写入照常插进来。停机信号来了就停在批与批之间 —— 剩下的下一轮再删。
    """
    with SessionLocal() as db:
        ids = prunable_task_events(db)
    removed = 0
    for start in range(0, len(ids), PRUNE_BATCH):
        if stop is not None and stop.is_set():
            break
        with unit_of_work() as db:
            removed += delete_task_events(db, ids[start:start + PRUNE_BATCH])
    return removed


def prune_jobs(stop: threading.Event | None = None) -> int:
    """按部署的保留天数删结束得够久的任务(ADR 0050 D29):先读出该删的整棵树,再**一批一个事务**地删(同 prune_events)。
    永久保留就什么都不做。返回删了几个任务。

    这是任务行唯一被物理删除的地方 —— 任务中心的「清空已结束」只挪水位线。中途停下(停机信号、出错):删掉的那几批就是
    删掉了,剩下的下一轮再删;一棵树被拆开时留下的子任务没了父任务,下一轮当顶层再算。
    """
    with SessionLocal() as db:
        days = deployment.job_retention_days(db)
        if days is None:
            return 0
        ids = expired_job_trees(db, cutoff=now() - timedelta(days=days))
    removed = 0
    for start in range(0, len(ids), DELETE_JOBS_BATCH):
        if stop is not None and stop.is_set():
            break
        with unit_of_work() as db:
            removed += delete_jobs(db, ids[start:start + DELETE_JOBS_BATCH])
    return removed


def tick(db: Session) -> list[str]:
    """One pass: sync run states, then trigger due tasks. Returns run ids created.

    这里是入口:领域函数不提交,每一步在这里提交 —— 一个任务触发失败回滚时,不带走前面已经做完的。
    """
    expire_worker_leases(db)
    #: 同一类活性对账:没有活线程却还标着 running 的对话收尾(见 domain/agent/host)。和下面的活儿同一个提交。
    recovered = recover_orphaned_agent_sessions(db)
    if recovered:
        logger.info("Agent sessions left running without a live turn: %d", recovered)
    sync_run_states(db)
    #: 工作流「等人确认」到点的那些(见 domain/workflows/approvals.expire_due):**和别的活儿同一个
    #: 提交**。它自己会唤醒到点的运行(wake 登记在提交之后),所以这一笔提交必须在它之后。

    expired = run_approvals.expire_due(db)
    db.commit()
    if expired:
        logger.info("Workflow run approvals timed out: %d", expired)

    created: list[str] = []
    due = db.scalars(
        select(ScheduledTask).where(
            ScheduledTask.enabled.is_(True),
            ScheduledTask.next_run_at.is_not(None),
            ScheduledTask.next_run_at <= now(),
        )
    ).all()
    for task in due:
        try:
            run, _job = trigger_scheduled_task(db, task)
        except SchedulerBusy:
            # No reentry: push the schedule forward and skip.
            task.next_run_at = compute_next_run_at(task.trigger_type, task.schedule, timezone=task.timezone)
            db.commit()
            continue
        except SchedulerDomainError as exc:
            # 跑不起来的任务(绑的工作流没了)不该是启用的 —— 删除时就停掉了。万一漏到这里,
            # 停掉它,别让这一个任务的异常把这一轮后面所有到点的任务一起带走。
            logger.warning("定时任务 %s 跑不起来,已停用:%s", task.id, exc)
            db.rollback()
            task.enabled = False
            task.next_run_at = None
            #: 到点的那一刻没人看着:停用要说一声,说清为什么(改好工作流再把它打开)。
            notify_run_failed(db, task, None, str(exc), disabled=True)
            db.commit()
            continue
        except Exception as exc:  # noqa: BLE001 — 一个任务炸了,不带走这一拍后面到点的
            # 别的异常(插件、权限、库忙……):这一个任务这一次没跑起来,排在它后面的照跑。此前它冒到 _loop:同一个会话里
            # flush 了一半的运行记录没回滚、它的 next_run_at 没往后推 —— 这一拍后面到点的全跳过,而它每 5 秒再炸一次。
            logger.exception("定时任务 %s 这一次没跑起来", task.id)
            db.rollback()
            _skip_this_run(db, task, str(exc))
            db.commit()
            continue
        db.commit()
        created.append(run.id)
    return created


def _skip_this_run(db: Session, task: ScheduledTask, reason: str) -> None:
    """这一次跳过:周期任务排到下一次,说一声;只跑一次的(或者排不出下一次的)停用,也说一声。不提交。"""
    try:
        upcoming = None if task.trigger_type == "once" else compute_next_run_at(
            task.trigger_type, task.schedule, timezone=task.timezone
        )
    except SchedulerDomainError:
        upcoming = None
    if upcoming is None:
        task.enabled = False
    task.next_run_at = upcoming
    notify_run_failed(db, task, None, reason, disabled=upcoming is None)
