"""工作区的音色库。声明、编辑、上传、识别和删除都要由人逐次确认。"""

from __future__ import annotations

from typing import Any, Literal

from app.agent_tools.registry import REQUESTED_BY, confirmation_reply, default_workspace_id, open_card, tool, use_case
from app.domain.voices import remote, use_cases, voices


@tool(effect="reads", audience="in_app")
def list_voices(workspace_id: str = "") -> list[dict[str, Any]]:
    """List workspace voices, declarations and your own remote copies, without raw audio or credentials."""
    def library(db, user, workspace):
        use_cases.ensure_can_list(db, user, workspace)
        items = voices.list_voices(db, workspace)
        copies = remote.copies_by_voice(db, [row.id for row in items], owner_user_id=user.id)
        return [
            {"voice_id": row.id, "name": row.name, "consent_kind": row.consent_kind,
             "source": row.source, "has_reference_text": bool(row.reference_text),
             "copies": [{"engine": f"builtin:{copy.engine}", "model": copy.target_model,
                         "connection": copy.provider_profile_id, "status": copy.status}
                        for copy in copies.get(row.id, [])]}
            for row in items
        ]

    return use_case(library, workspace_id or default_workspace_id())


@tool(effect="confirms", audience="in_app")
def create_voice(asset_id: str, name: str, consent_kind: Literal["self", "authorized", "fictional"],
                 reference_text: str = "", speaker: str = "", workspace_id: str = "") -> dict[str, Any]:
    """Request a new local voice from an authorized audio reference or a transcript speaker.

    Ask the user to declare self, authorized or fictional before proposing the card. Never infer consent.
    For a short reference pass reference_text if available. For a long recording specify a speaker
    from get_transcript instead. Does not upload the reference to a remote cloning service.
    """
    return confirmation_reply(open_card({
        "workspace_id": workspace_id or default_workspace_id(), "tool": "create_voice",
        "requested_by": REQUESTED_BY.get(),
        "payload": {"asset_id": asset_id, "name": name, "consent_kind": consent_kind,
                    "reference_text": reference_text, "speaker": speaker},
    }))


@tool(effect="confirms", audience="in_app")
def manage_voice(voice_id: str, action: Literal["update", "transcribe"], name: str | None = None,
                 reference_text: str | None = None, workspace_id: str = "") -> dict[str, Any]:
    """Request a rename or corrected transcript (update), or transcribe the reference with the user's
    default ASR engine (transcribe, may send audio externally). Consent cannot be changed by this tool.
    """
    return confirmation_reply(open_card({
        "workspace_id": workspace_id or default_workspace_id(), "tool": "manage_voice",
        "requested_by": REQUESTED_BY.get(),
        "payload": {"voice_id": voice_id, "action": action, "name": name, "reference_text": reference_text},
    }))


@tool(effect="confirms", audience="in_app")
def enroll_voice(voice_id: str, engine: str, connection: str, model: str, workspace_id: str = "") -> dict[str, Any]:
    """Ask the owner to approve uploading an authorized reference to a specific remote cloning account.

    List speech engines first. Always identify the exact connection and model. Only explicit human
    approval permits the upload. Poll the returned job id, then check list_voices for the new copy.
    """
    return confirmation_reply(open_card({
        "workspace_id": workspace_id or default_workspace_id(), "tool": "enroll_voice",
        "requested_by": REQUESTED_BY.get(),
        "payload": {"voice_id": voice_id, "engine": engine, "connection": connection, "model": model},
    }))


@tool(effect="confirms", audience="in_app")
def delete_voice(voice_id: str, workspace_id: str = "") -> dict[str, Any]:
    """Request irreversible deletion of the workspace voice and its remote copies. Check failed copies."""
    return confirmation_reply(open_card({
        "workspace_id": workspace_id or default_workspace_id(), "tool": "delete_voice",
        "requested_by": REQUESTED_BY.get(), "payload": {"voice_id": voice_id},
    }))
