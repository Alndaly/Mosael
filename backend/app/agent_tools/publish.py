"""发布:发出去、看账号、看任务。

从仓库根的 mcp_server.py 按工具族拆出来(架构体检第 8 条)。登记、调用身份、领域用例的调用方式见 ./registry。
"""

from __future__ import annotations

from typing import Any

from app.agent_tools.registry import confirmation_reply, default_workspace_id, open_card, REQUESTED_BY, tool, use_case
from app.api.schemas import PublishAccountOut, PublishTaskOut
from app.domain.publish import content_kinds, content_limits, option_specs, publish_actions, use_cases as publish_uc

@tool(effect="confirms")
def publish_asset(
    account_id: str,
    asset_id: str = "",
    title: str = "",
    description: str = "",
    body: str = "",
    content_kind: str = "",
    action: str = "",
    workspace_id: str = "",
    asset_ids: list[str] | None = None,
    tags: list[str] | None = None,
    short_title: str = "",
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Confirmation required: publish an asset or article to a platform with a logged-in account.

    This posts PUBLICLY under the user's account — it always waits for their approval.
    Get account_id, kinds, limits, actions and options from list_publish_accounts.
    Use asset_ids in publication order. For content_kind="image-text", include images, body and tags.
    For "video", pass one video (asset_id or asset_ids, never both) and optional description.
    Only pass supported platform options (e.g. visibility) and short_title when applicable.
    For article platforms such as WeChat Official Account (微信公众号), pass `body` (Markdown or
    formatted HTML) and title; `asset_id` can be empty and the article is saved to drafts.
    Pass explicit `action` when the platform offers a choice (e.g. WeChat: draft).
    Do NOT use to export a file locally; that is render_sequence.
    """
    confirmation = open_card(
        {
            "workspace_id": workspace_id or default_workspace_id(),
            "tool": "publish_asset",
            "requested_by": REQUESTED_BY.get(),
            "payload": {
                "account_id": account_id,
                "asset_id": asset_id,
                "asset_ids": asset_ids,
                "tags": tags,
                "short_title": short_title,
                "options": options,
                "title": title,
                "description": description,
                "body": body,
                "content_kind": content_kind,
                "action": action,
            },
        },
    )
    return confirmation_reply(confirmation)


@tool(effect="reads")
def list_publish_accounts(workspace_id: str = "") -> list[dict[str, Any]]:
    """Read-only: the platform accounts already logged in, for publish_asset."""

    workspace_id = workspace_id or default_workspace_id()
    accounts = use_case(publish_uc.list_accounts, workspace_id, out=PublishAccountOut)
    for account in accounts:
        platform = account["platform"]
        account["actions"] = list(publish_actions(platform))
        account["content_limits"] = {kind: content_limits(platform, kind) for kind in content_kinds(platform)}
        account["options"] = [
            {"key": entry["key"], "type": entry["type"], "default": entry.get("default"),
             "choices": [item["value"] for item in entry.get("choices", [])]}
            for entry in option_specs(platform)
        ]
    return accounts


@tool(effect="reads")
def list_publish_tasks(status: str = "", limit: int = 20, workspace_id: str = "") -> list[dict[str, Any]]:
    """Read-only: recent publish tasks, newest first, with what was published where.

    A successful task carries `post`: {platform, post_id, url, ids, published_at} — the post's
    ID on the platform (Douyin/TikTok aweme_id, Bilibili bvid, Xiaohongshu note_id, YouTube
    video id). Use it to look the post up later (e.g. TikHub stats by that ID). An empty
    post_id means the platform's reply was not read at publish time — do not guess one from
    the title. `status` filters (success / failed / running / pending …).
    """

    workspace_id = workspace_id or default_workspace_id()
    tasks = use_case(publish_uc.list_tasks_with_status, workspace_id, out=PublishTaskOut)
    if status:
        tasks = [task for task in tasks if task.get("status") == status]
    keep = ("id", "platform", "account_name", "asset_id", "asset_name", "title", "status", "error", "post", "created_at")
    return [{key: task.get(key) for key in keep} for task in tasks[: max(1, min(int(limit or 20), 100))]]
