"""对话内的定时任务和作业。只给模型任务摘要，不传回触发密钥或运行结果正文。"""

from __future__ import annotations

from typing import Any

from app.agent_tools.registry import REQUESTED_BY, confirmation_reply, default_workspace_id, open_card, tool, use_case
from app.domain.scheduler import use_cases as schedules


@tool(effect="reads", audience="in_app")
def list_scheduled_tasks(workspace_id: str = "", project_id: str = "") -> list[dict[str, Any]]:
    """List visible scheduled tasks in this workspace. Only the owner can manage or run one.

    Inspect kind, target IDs, schedule, timezone, enabled, next_run_at (UTC), and awaiting_approval.
    Task inputs and webhook secrets are omitted.
    """
    return use_case(schedules.task_summaries, workspace_id or default_workspace_id(), project_id or None)


@tool(effect="reads", audience="in_app")
def list_scheduled_task_runs(task_id: str, workspace_id: str = "") -> list[dict[str, Any]]:
    """Inspect recent runs for one visible scheduled task. Use get_job for an authorized run's details."""
    return use_case(schedules.run_summaries, workspace_id or default_workspace_id(), task_id)


def _request(tool_name: str, workspace_id: str, **payload: Any) -> dict[str, Any]:
    return confirmation_reply(open_card({
        "tool": tool_name, "workspace_id": workspace_id or default_workspace_id(),
        "requested_by": REQUESTED_BY.get(), "payload": payload,
    }))


@tool(effect="confirms", audience="in_app")
def create_scheduled_task(
    name: str,
    kind: str,
    payload: dict[str, Any],
    trigger_type: str,
    schedule: dict[str, Any] | None = None,
    timezone: str = "UTC",
    enabled: bool = True,
    project_id: str = "",
    workspace_id: str = "",
) -> dict[str, Any]:
    """Confirm a scheduled task. Future runs act as the owner and may spend money or publish.

    kind and payload: workflow {workflow_id, params?}, render {sequence_id}, ai_generation
    {kind: image|video|audio, prompt, provider_profile_id?, model?, parameters?, source_assets?}.
    trigger_type and schedule: manual {}, once {run_at: ISO with UTC offset}, interval {seconds},
    daily {time:"HH:MM"}, weekly {weekday:0..6 (Monday=0), time:"HH:MM"}, webhook {}.
    Set an IANA timezone for local clock times. For webhook tasks the user must reset the secret in
    the Scheduled Tasks page to obtain a URL. Never request or include secrets. Use enabled=false to stage.
    """
    return _request("create_scheduled_task", workspace_id, name=name, kind=kind, payload=payload,
                    trigger_type=trigger_type, schedule=schedule or {}, timezone=timezone,
                    enabled=enabled, project_id=project_id or None)


@tool(effect="confirms", audience="in_app")
def update_scheduled_task(
    task_id: str,
    name: str | None = None,
    enabled: bool | None = None,
    trigger_type: str | None = None,
    schedule: dict[str, Any] | None = None,
    timezone: str | None = None,
    payload: dict[str, Any] | None = None,
    workspace_id: str = "",
) -> dict[str, Any]:
    """Confirm changes to your scheduled task. Use enabled=false to pause or true to resume.

    Omitted fields stay unchanged. Supplied schedule and payload each REPLACE the entire object.
    See create_scheduled_task for formats. Never supply webhook secrets.
    """
    fields = {"name": name, "enabled": enabled, "trigger_type": trigger_type, "schedule": schedule,
              "timezone": timezone, "payload": payload}
    return _request("update_scheduled_task", workspace_id, task_id=task_id,
                    **{key: value for key, value in fields.items() if value is not None})


@tool(effect="confirms", audience="in_app")
def delete_scheduled_task(task_id: str, workspace_id: str = "") -> dict[str, Any]:
    """Confirm permanent deletion of your scheduled task. Use update_scheduled_task to pause instead."""
    return _request("delete_scheduled_task", workspace_id, task_id=task_id)


@tool(effect="confirms", audience="in_app")
def run_scheduled_task(task_id: str, workspace_id: str = "") -> dict[str, Any]:
    """Confirm running your task now. This approves the workflow revision shown and may spend money.
    A one-time task is disabled after dispatch. Poll get_job with the returned job_id.
    """
    return _request("run_scheduled_task", workspace_id, task_id=task_id)


@tool(effect="confirms", audience="in_app")
def cancel_job(job_id: str, workspace_id: str = "") -> dict[str, Any]:
    """Confirm cancellation of an active job and its children. Cannot undo charges or prior actions."""
    return _request("cancel_job", workspace_id, job_id=job_id)
