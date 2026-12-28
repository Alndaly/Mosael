"""音色库的授权边界。远程复刻只在用户批准指定账号的上传卡后发起。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator
from sqlalchemy.orm import Session

from app.core.i18n import LocalizedError, fragment
from app.db.models import User
from app.domain.agent.confirmable.registry import CardRequest, ConfirmableTool, Summary, confirmable_tool
from app.domain.agent.errors import ConfirmationError
from app.domain.voices import remote, use_cases, voices
from app.domain.voices.errors import VoiceError
from app.domain.voices.target import speech_target
from app.domain.voices.voice_ref import VoiceRef
from app.media.paths import resolve_key


class CreateVoice(CardRequest):
    asset_id: str = Field(min_length=1)
    name: str = Field(min_length=1, max_length=120, pattern=r"\S")
    consent_kind: Literal["self", "authorized", "fictional"]
    reference_text: str = Field(default="", max_length=4000)
    speaker: str = Field(default="", max_length=120)


class VoiceAction(CardRequest):
    voice_id: str = Field(min_length=1)


class ManageVoice(VoiceAction):
    action: Literal["update", "transcribe"]
    name: str | None = Field(default=None, max_length=120, pattern=r"\S")
    reference_text: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def fields_match_action(self) -> ManageVoice:
        changes = self.name is not None or self.reference_text is not None
        if changes != (self.action == "update"):
            raise ValueError("Only update takes a name or reference text. Supply at least one change.")
        return self


class EnrollVoice(VoiceAction):
    engine: str = Field(min_length=1)
    connection: str = Field(min_length=1, max_length=64, pattern=r"^\S+$")
    model: str = Field(min_length=1, max_length=120, pattern=r"^\S+$")


def _actor(db: Session, actor: str | None) -> User:
    user = db.get(User, actor) if actor else None
    if not user:
        raise ConfirmationError("confirmErr_noActor")
    return user


def _review(db: Session, user: User, workspace: str, data: dict[str, Any], tool: str) -> dict[str, Any]:
    if tool == "create_voice":
        asset = use_cases.source_asset(db, user, data["asset_id"])
        if asset.workspace_id != workspace or asset.kind not in {"audio", "video"} or not asset.file_key:
            raise ConfirmationError("confirmErr_assetNotInWorkspace")
        return {"asset": asset.name, "name": data["name"], "kind": data["consent_kind"]}

    voice = use_cases.usable(db, user, data["voice_id"])
    if voice.workspace_id != workspace:
        raise VoiceError("voiceErr_voiceNotInWorkspace")
    review = {"name": voice.name}
    if tool == "enroll_voice":
        if not remote.clones_remotely(data["engine"]):
            raise VoiceError("voiceErr_remoteCloneUnsupported", engine=data["engine"])
        remote.refuse_undeclared(voice)
        profile, model = speech_target(db, VoiceRef(
            data["engine"], cloned_voice=voice.id, connection=data["connection"], model=data["model"],
        ), user_id=user.id)
        if profile is None or profile.id != data["connection"] or model != data["model"]:
            raise VoiceError("voiceErr_speechModelUnavailable")
        review.update(account=profile.name, connection=profile.id, model=model)
    return review


def _validator(tool: str):
    def validate(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
        try:
            payload["_review"] = _review(db, _actor(db, actor), workspace_id, payload, tool)
        except LocalizedError as exc:
            raise ConfirmationError.relay(exc) from exc
    return validate


def _create_summary(_db: Session, payload: dict[str, Any]) -> Summary:
    labels = {"self": "confirm_voiceSelf", "authorized": "confirm_voiceAuthorized", "fictional": "confirm_voiceFictional"}
    facts = payload["_review"]
    return "confirm_voiceCreate", {**facts, "kind": fragment(labels[facts["kind"]])}


def _manage_summary(_db: Session, payload: dict[str, Any]) -> Summary:
    if payload["action"] == "transcribe":
        return "confirm_voiceTranscribe", payload["_review"]
    return "confirm_voiceUpdate", {**payload["_review"], "new_name": payload.get("name") or payload["_review"]["name"]}


def _enroll_summary(_db: Session, payload: dict[str, Any]) -> Summary:
    return "confirm_voiceEnroll", payload["_review"]


def _delete_summary(_db: Session, payload: dict[str, Any]) -> Summary:
    return "confirm_voiceDelete", payload["_review"]


def _execute(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    user = _actor(db, actor)
    tool, data, workspace = confirmation.tool, confirmation.payload, confirmation.workspace_id
    # 身份、资源归属和账号在排队等待期间都可能改变。
    if _review(db, user, workspace, data, tool) != data["_review"]:
        raise ConfirmationError("confirmErr_voiceChanged")
    if tool == "create_voice":
        asset = use_cases.source_asset(db, user, data["asset_id"])
        if data.get("speaker"):
            voice = voices.create_from_speaker(
                db, workspace_id=workspace, asset_id=asset.id, speaker=data["speaker"],
                name=data["name"], consent_kind=data["consent_kind"], actor_id=user.id,
            )
        else:
            voice = voices.create_from_upload(
                db, workspace_id=workspace, source=resolve_key(asset.file_key), name=data["name"],
                reference_text=data.get("reference_text", ""), consent_kind=data["consent_kind"], actor_id=user.id,
            )
        return {"voice_id": voice.id, "name": voice.name}

    voice = use_cases.usable(db, user, data["voice_id"])
    if tool == "enroll_voice":
        job = remote.start_enrollment(
            db, voice, engine=data["engine"], actor_id=user.id, consent=True,
            provider_profile_id=data["connection"], target_model=data["model"],
        )
        return {"voice_id": voice.id, "job_id": job.id}
    if tool == "delete_voice":
        failures = voices.delete_voice(db, voice)
        return {"voice_id": data["voice_id"], "failed_copies": len(failures)}
    if data["action"] == "transcribe":
        voices.recognize_reference_text(db, voice, actor_id=user.id)
    else:
        voices.update_voice(db, voice, name=data.get("name"), reference_text=data.get("reference_text"), actor_id=user.id)
    return {"voice_id": voice.id, "name": voice.name, "reference_text": voice.reference_text}


for _tool, _request, _summary, _permission in (
    ("create_voice", CreateVoice, _create_summary, "edit"),
    ("manage_voice", ManageVoice, _manage_summary, "ai-cost"),
    ("enroll_voice", EnrollVoice, _enroll_summary, "ai-cost"),
    ("delete_voice", VoiceAction, _delete_summary, "destroy"),
):
    confirmable_tool(ConfirmableTool(
        name=_tool, request=_request, permission=_permission, cost="ai" if _permission == "ai-cost" else "none",
        writes=("voices",), validate=_validator(_tool), summarize=_summary, execute=_execute, always_asks=True,
    ))
