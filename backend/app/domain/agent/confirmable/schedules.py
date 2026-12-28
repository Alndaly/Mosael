"""定时任务的每次改动单独确认。批准时再次核对发起人、目标归属和用户看到的版本。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, StrictBool
from sqlalchemy.orm import Session

from app.core.i18n import LocalizedError, fragment
from app.db.models import Project, ScheduledTask, User
from app.domain.agent.confirmable.registry import CardRequest, ConfirmableTool, Summary, confirmable_tool
from app.domain.agent.errors import ConfirmationError
from app.domain.generation.operations import parse_source_assets
from app.domain.generation.sessions import ensure_job_writable
from app.domain.job_center import use_cases as job_center
from app.domain.jobs.constants import IN_FLIGHT_STATUSES
from app.domain.permissions import ensure_workspace_perm, require_asset, require_own_profile, require_sequence_access
from app.domain.scheduler import operations as ops, use_cases as schedules
from app.domain.workflows import use_cases as workflows

Trigger = Literal["manual", "once", "interval", "daily", "weekly", "webhook"]


class CreateTask(CardRequest):
    name: str = Field(min_length=1, max_length=180)
    kind: Literal["workflow", "render", "ai_generation"]
    payload: dict[str, Any]
    trigger_type: Trigger
    schedule: dict[str, Any] = Field(default_factory=dict)
    timezone: str = Field(default="UTC", min_length=1, max_length=80)
    enabled: StrictBool = True
    project_id: str | None = None


class TaskRef(CardRequest):
    task_id: str = Field(min_length=1)


class UpdateTask(TaskRef):
    name: str | None = Field(default=None, min_length=1, max_length=180)
    enabled: StrictBool | None = None
    trigger_type: Trigger | None = None
    schedule: dict[str, Any] | None = None
    timezone: str | None = Field(default=None, min_length=1, max_length=80)
    payload: dict[str, Any] | None = None


class CancelJob(CardRequest):
    job_id: str = Field(min_length=1)


def _user(db: Session, actor: str | None) -> User:
    user = db.get(User, actor) if actor else None
    if user is None:
        raise ConfirmationError("confirmErr_noActor")
    return user


def _in_workspace(item: Any, workspace_id: str) -> None:
    if item is None or item.workspace_id != workspace_id:
        raise ConfirmationError("confirmErr_dispatchTarget")


def _schedule(trigger: str, schedule: dict[str, Any], zone: str) -> dict[str, Any]:
    try:
        ZoneInfo(zone)
        required = {
            "once": {"run_at"}, "interval": {"seconds"}, "weekly": {"weekday", "time"}, "daily": {"time"},
            "manual": set(), "webhook": set(),
        }
        if set(schedule) != required[trigger] or any(isinstance(v, bool) for v in schedule.values()):
            raise ValueError
        if trigger == "once":
            # 任务存 UTC。带偏移量的时间先换算成 UTC，避免 SQLite 存储时丢掉偏移量。
            when = datetime.fromisoformat(schedule["run_at"])
            if when.tzinfo is None:
                raise ValueError
            schedule = {"run_at": when.astimezone(UTC).isoformat().replace("+00:00", "Z")}
        ops.compute_next_run_at(trigger, schedule, timezone=zone)
        return schedule
    except (ZoneInfoNotFoundError, TypeError, ValueError, OverflowError) as exc:
        raise ConfirmationError("confirmErr_dispatchSchedule") from exc


def _target(db: Session, user: User, workspace_id: str, fields: dict[str, Any]) -> str:
    """检查具体会用到的资源。保存的目标说明同时用于确认和批准时的版本比对。"""
    kind, data = fields["kind"], fields["payload"]
    if fields.get("project_id"):
        _in_workspace(db.get(Project, fields["project_id"]), workspace_id)
    if kind == "workflow":
        workflow = workflows.readable(db, user, str(data.get("workflow_id") or ""))
        _in_workspace(workflow, workspace_id)
        if not isinstance(data.get("params", {}), dict):
            raise ConfirmationError("confirmErr_dispatchTarget")
        if fields["enabled"]:
            ops.ensure_runnable(db, kind=kind, workspace_id=workspace_id, payload=data, owner=user.id)
        return f"{workflow.name} · v{workflow.revision}"
    if kind == "render":
        sequence = require_sequence_access(db, user, str(data.get("sequence_id") or ""), perm="edit")
        _in_workspace(sequence, workspace_id)
        return f"{sequence.name} · v{sequence.revision}"
    if kind != "ai_generation" or not data:
        raise ConfirmationError("confirmErr_dispatchTarget")
    ensure_workspace_perm(db, user, workspace_id, "ai")
    if data.get("provider_profile_id"):
        require_own_profile(db, user, str(data["provider_profile_id"]))
    media = str(data.get("kind") or "image")
    if media not in ("image", "video", "audio") or not isinstance(data.get("parameters", {}), dict):
        raise ConfirmationError("confirmErr_dispatchTarget")
    for entry in parse_source_assets(data.get("source_assets"), kind=media):
        _in_workspace(require_asset(db, user, entry["asset_id"]), workspace_id)
    return " · ".join(filter(None, (media, str(data.get("model") or ""), str(data.get("prompt") or "")[:100])))


def _review(
    db: Session, user: User, workspace_id: str, operation: str, args: dict[str, Any],
) -> dict[str, Any]:
    ensure_workspace_perm(db, user, workspace_id, "schedule")
    task: ScheduledTask | None = None
    if operation == "create":
        fields = CreateTask.model_validate(args).model_dump()
    else:
        task = schedules.manageable_task(db, user, args["task_id"])
        _in_workspace(task, workspace_id)
        fields = {key: getattr(task, key) for key in CreateTask.model_fields}
    values = {key: value for key, value in args.items() if key != "task_id" and value is not None}
    if operation == "update" and not values:
        raise ConfirmationError("confirmErr_dispatchEmpty")
    if operation == "update":
        fields.update(values)
    if not fields["name"].strip() or "webhook_secret" in (values.get("payload") or {}):
        raise ConfirmationError("confirmErr_dispatchEmpty")
    refresh = operation == "create" or any(key in values for key in ("schedule", "trigger_type", "timezone"))
    if refresh:
        clock = _schedule(fields["trigger_type"], fields["schedule"], fields["timezone"])
        fields["schedule"] = values["schedule"] = clock
    # 即使目标已经被删掉，仍然可以关闭或删除原任务。
    target = ""
    if operation == "run" or (operation != "delete" and (fields["enabled"] or "payload" in values)):
        target = _target(db, user, workspace_id, fields)
    return {
        "actor": user.id, "version": task.updated_at.isoformat() if task else "",
        "name": fields["name"], "kind": fields["kind"], "target": target,
        "trigger": fields["trigger_type"], "clock": fields["schedule"], "zone": fields["timezone"],
        "enabled": fields["enabled"], "values": fields if operation == "create" else values,
    }


def _validator(operation: str):
    def validate(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
        try:
            review = _review(db, _user(db, actor), workspace_id, operation, payload)
        except LocalizedError as exc:
            raise ConfirmationError.relay(exc) from exc
        payload["_review"] = {k: v for k, v in review.items() if k != "values"}
    return validate


def _summarizer(operation: str):
    def summarize(db: Session, payload: dict[str, Any]) -> Summary:
        review = payload["_review"]
        trigger, clock = review["trigger"], review["clock"]
        return "confirm_scheduledOperation", {
            "operation": fragment(f"confirm_schedule_{operation}"), "name": review["name"],
            "state": fragment("confirm_schedule_on" if review["enabled"] else "confirm_schedule_off"),
            "target": review["target"] or review["kind"],
            "when": " ".join([trigger, *[str(clock[key]) for key in ("weekday", "time", "seconds", "run_at") if key in clock],
                              review["zone"]]),
        }
    return summarize


def _executor(operation: str):
    def execute(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
        args = dict(confirmation.payload)
        opened = args.pop("_review")
        user = _user(db, actor)
        ws = confirmation.workspace_id
        review = _review(db, user, ws, operation, args)
        values = review.pop("values")
        if opened != review:
            raise ConfirmationError("confirmErr_dispatchChanged")
        if operation == "delete":
            schedules.delete(db, user, args["task_id"])
            return {"task_id": args["task_id"], "deleted": True}
        if operation == "run":
            task, run, job = schedules.run_now(db, user, args["task_id"])
            return {"task_id": task.id, "run_id": run.id, "job_id": job.id, "status": run.status}
        if operation == "create":
            task, secret = schedules.create(db, user, ws, **values)
        else:
            task, secret = schedules.update(db, user, args["task_id"], values)
        return {"task_id": task.id, "enabled": task.enabled, "webhook_reset_in_app_required": bool(secret),
                "next_run_at": task.next_run_at.isoformat() if task.next_run_at else None}
    return execute


for _operation, _request in (
    ("create", CreateTask), ("update", UpdateTask), ("run", TaskRef), ("delete", TaskRef),
):
    confirmable_tool(ConfirmableTool(
        name=f"{_operation}_scheduled_task", request=_request,
        permission="destroy" if _operation == "delete" else "external", cost="none",
        writes=("scheduled_tasks", "jobs") if _operation == "run" else ("scheduled_tasks",),
        validate=_validator(_operation), summarize=_summarizer(_operation), execute=_executor(_operation),
        always_asks=True,
    ))


def _validate_cancel(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    user = _user(db, actor)
    try:
        job = job_center.readable(db, user, payload["job_id"])
        _in_workspace(job, workspace_id)
        ensure_workspace_perm(db, user, workspace_id, "edit")
        ensure_job_writable(db, user, job.id)
    except LocalizedError as exc:
        raise ConfirmationError.relay(exc) from exc
    if job.status not in IN_FLIGHT_STATUSES:
        raise ConfirmationError("confirmErr_dispatchFinished")
    payload["_kind"] = job.kind
    payload["_actor"] = user.id


def _summarize_cancel(db: Session, payload: dict[str, Any]) -> Summary:
    return "confirm_cancelJobTree", {"kind": payload["_kind"], "id": payload["job_id"]}


def _cancel(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    user = _user(db, actor)
    if confirmation.payload["_actor"] != user.id:
        raise ConfirmationError("confirmErr_dispatchChanged")
    job = job_center.readable(db, user, confirmation.payload["job_id"])
    _in_workspace(job, confirmation.workspace_id)
    cancelled = job_center.cancel(db, user, job.id)
    return {"job_id": cancelled.id, "status": cancelled.status}


confirmable_tool(ConfirmableTool(
    name="cancel_job", request=CancelJob, permission="destroy", cost="none",
    writes=("jobs", "scheduled_tasks"), validate=_validate_cancel, summarize=_summarize_cancel,
    execute=_cancel, always_asks=True,
))
