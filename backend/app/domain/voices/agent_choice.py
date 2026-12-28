"""智能体选音色时锁定账号和型号。批准前、批准后都按当前用户的可用目标校验。"""

from typing import Any, cast

from sqlalchemy.orm import Session

from app.ai.providers import podcast_engine
from app.domain.providers.speech_targets import speech_connections
from app.domain.voices import engine_catalog, remote
from app.domain.voices.errors import VoiceError
from app.domain.voices.speech import CLONE_ENGINE
from app.domain.voices.voice_ref import VoiceRef
from app.domain.voices.voices import clone_runtime_of


def bind_agent_voice(
    db: Session, *, engine: str, voice: str, model: str, connection: str,
    user_id: str | None,
) -> VoiceRef:
    """固定目标。保存人物属性时只选音色，上传同意仍由实际合成入口检查。"""
    engine_row = next(
        (row for row in engine_catalog.describe_engines(db, user_id) if row["id"] == engine), None,
    )
    connection, model = connection.strip(), model.strip()
    if engine_row and engine_row.get("needs_key") and not engine_row.get("plugin"):
        target = next((
            option for option in cast(list[dict[str, Any]], engine_row.get("targets", []))
            if (not connection or option["connection"] == connection)
            and (not model or option["model"] == model)
        ), None)
        if target is None:
            raise VoiceError("voiceErr_speechModelUnavailable")
        connection, model = target["connection"], target["model"]
    elif connection:
        raise VoiceError("voiceErr_speechModelUnavailable")
    if engine == CLONE_ENGINE:
        local_engine, _ = clone_runtime_of(model)
        model = model or local_engine
    choice = engine_catalog.voice_choice(
        db, engine=engine, voice=voice, model=model, connection=connection, user_id=user_id,
    )
    if choice is None:
        raise VoiceError("voiceErr_noVoiceSelected")
    return choice


def select_agent_voice(
    db: Session, *, engine: str, voice: str, model: str, connection: str,
    user_id: str | None, workspace_id: str,
) -> VoiceRef:
    """确认卡也要检查工作区、引擎可用性和远端副本的上传同意。"""
    choice = bind_agent_voice(db, engine=engine, voice=voice, model=model, connection=connection, user_id=user_id)
    choice = engine_catalog.voice_for_synthesis(db, choice, workspace_id=workspace_id, user_id=user_id)
    if choice.cloned_voice and remote.clones_remotely(engine):
        remote.check_voice(db, choice, workspace_id=workspace_id, user_id=user_id)
    return choice


def podcast_targets(db: Session, user_id: str | None) -> list[dict[str, str]]:
    """播客凭证属于连接，即使账号未单独登记型号也应可选。"""
    return [
        {"profile_id": profile.id, "name": profile.name}
        for profile in speech_connections(db, user_id, {podcast_engine().engine_id})
        if profile.api_key and profile.extra.get("appid")
    ]
