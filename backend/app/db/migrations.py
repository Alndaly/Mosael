"""建表与历史数据迁移 —— **依赖序的顶端**,爱 import 谁 import 谁。

从 `app/core/db.py` 搬出来的。那里是被所有人 import 的底座,而迁移必须认识领域层
(声音克隆的共用 venv 往哪搬、插件表怎么拆成包/实例/能力),两者方向相反。挤在一个模块
里的那段时间,这些 import 只能写在函数体里把环推迟到运行时;搬出来之后写在文件顶上即可。

**新增迁移就写在这里,并挂进 `init_db()`** —— 顺序有讲究,函数各自的 docstring 说明了
自己必须排在 create_all 之前还是之后。仓库不用 alembic:每条迁移都先探 schema 再动手
(见各函数开头的 `inspect(engine)`),重复跑是安全的。

**只保留滚动支持窗口内的迁移**:最早支持版本是最新公开版往前 8 个版本序号(见
`app.db.support_window`)。更早版本已经跑过的步骤在发版推进门槛时退休,不在读取期保留分支。
"""

from __future__ import annotations

import json
import logging
import math
import re
from typing import Any

from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import Base, PARTITION_PREFIX, engine
from app.core.file_lock import exclusive
from app.db.migration_runner import MigrationPhase, MigrationPlan, MigrationStep
from app.db.model_base import new_id
from app.db.models import ProviderModel, ProviderProfile, Workflow
from app.db.safety import DATABASE_SCHEMA_VERSION, mark_database_version, snapshot_before_upgrade

logger = logging.getLogger(__name__)


def _migrate_tool_confirmations_make_tool_calls_idempotent() -> None:
    """一次对话里的一个 tool_call_id 只能开一张卡；空 id 的外部调用不受限制。

    旧版本可能已经留下重复卡。保留最早那张的关联，其余历史卡仍在，但不再冒充那次调用的
    唯一确认单；这样升级能建立唯一索引，新重试也不会再放大旧重复。
    """
    inspector = inspect(engine)
    if "tool_confirmations" not in set(inspector.get_table_names()):
        return
    if "tool_call_id" not in {column["name"] for column in inspector.get_columns("tool_confirmations")}:
        return
    with engine.begin() as conn:
        conn.execute(text(
            "UPDATE tool_confirmations SET tool_call_id = NULL "
            "WHERE session_id IS NOT NULL AND tool_call_id IS NOT NULL "
            "AND rowid NOT IN ("
            "SELECT MIN(rowid) FROM tool_confirmations "
            "WHERE session_id IS NOT NULL AND tool_call_id IS NOT NULL "
            "GROUP BY session_id, tool_call_id)"
        ))
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_tool_confirmations_session_tool_call "
            "ON tool_confirmations (session_id, tool_call_id) "
            "WHERE session_id IS NOT NULL AND tool_call_id IS NOT NULL"
        ))


def _migrate_tool_confirmations_feishu_message_id() -> None:
    """tool_confirmations 新增 feishu_message_id:工具确认卡发到飞书后的消息 id。

    回调超时、应用内批准、会话过期时用它把原卡换成结果态。老卡留空 —— 没有消息 id
    就无法安全地就地更新,不猜、不回填。
    """
    inspector = inspect(engine)
    if "tool_confirmations" not in set(inspector.get_table_names()):
        return
    if "feishu_message_id" in {c["name"] for c in inspector.get_columns("tool_confirmations")}:
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE tool_confirmations ADD COLUMN feishu_message_id VARCHAR(128)"))


def _migrate_auth_sessions_name_their_app() -> None:
    """auth_sessions 新增 app_id:外部应用的凭据指回 `agent_apps`(ADR 0125 决定 1)。

    老凭据都不是应用的,留空。必须在 SCHEMA 之前:已有库上的 `create_all` 不会补列。
    """
    inspector = inspect(engine)
    if "auth_sessions" not in set(inspector.get_table_names()):
        return
    if "app_id" in {c["name"] for c in inspector.get_columns("auth_sessions")}:
        return
    with engine.begin() as conn:
        conn.execute(text(
            "ALTER TABLE auth_sessions ADD COLUMN app_id VARCHAR(64) REFERENCES agent_apps(id) ON DELETE CASCADE"
        ))


def _migrate_tool_confirmations_record_the_approving_app() -> None:
    """tool_confirmations 新增 decided_via:经哪个外部应用确认的(ADR 0125 决定 3)。老卡都是在 Mosael 里定的,留空。"""
    inspector = inspect(engine)
    if "tool_confirmations" not in set(inspector.get_table_names()):
        return
    if "decided_via" in {c["name"] for c in inspector.get_columns("tool_confirmations")}:
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE tool_confirmations ADD COLUMN decided_via VARCHAR(64)"))


def _migrate_agent_sessions_remember_the_mode_before_planning() -> None:
    """agent_sessions 新增 plan_return_mode:进「先计划」档之前是哪一档,计划批了回到它(ADR 0125 决定 6)。

    老会话都不在这一档,留空。必须在 SCHEMA 之前:已有库上的 `create_all` 不会补列。
    """
    inspector = inspect(engine)
    if "agent_sessions" not in set(inspector.get_table_names()):
        return
    if "plan_return_mode" in {c["name"] for c in inspector.get_columns("agent_sessions")}:
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE agent_sessions ADD COLUMN plan_return_mode VARCHAR(16)"))


def _migrate_provider_models_choose_a_prompt_cache() -> None:
    """provider_models 新增 prompt_cache:提示缓存留多久(ADR 0126 决定 2)。

    老的模型行都没设过，留空 = 自动(和今天的行为一样)。必须在 SCHEMA 之前：已有库上的 `create_all` 不会补列。
    """
    inspector = inspect(engine)
    if "provider_models" not in set(inspector.get_table_names()):
        return
    if "prompt_cache" in {c["name"] for c in inspector.get_columns("provider_models")}:
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE provider_models ADD COLUMN prompt_cache VARCHAR(8)"))


def _migrate_deployment_config_chooses_coding_sandbox_images() -> None:
    """deployment_config 新增 coding_sandbox_images:编码沙箱每种项目用的镜像里改过的那几项(ADR 0126 决定 5)。

    老库没设过,空 = 都用缺省。必须在 SCHEMA 之前:已有库上的 `create_all` 不会补列。
    """
    inspector = inspect(engine)
    if "deployment_config" not in set(inspector.get_table_names()):
        return
    if "coding_sandbox_images" in {c["name"] for c in inspector.get_columns("deployment_config")}:
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE deployment_config ADD COLUMN coding_sandbox_images JSON NOT NULL DEFAULT '{}'"))


def _migrate_provider_defaults_remember_a_thinking_level() -> None:
    """provider_defaults 新增 thinking_level:用这一格的模型时思考到哪一档(ADR 0126 决定 1,子智能体那格读它)。

    老的默认行都没设过,留空 = 关(子智能体此前写死的行为)。必须在 SCHEMA 之前:已有库上的 `create_all` 不会补列。
    """
    inspector = inspect(engine)
    if "provider_defaults" not in set(inspector.get_table_names()):
        return
    if "thinking_level" in {c["name"] for c in inspector.get_columns("provider_defaults")}:
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE provider_defaults ADD COLUMN thinking_level VARCHAR(10)"))


def _migrate_agent_questions_feishu_message_id() -> None:
    """agent_questions 新增 feishu_message_id:选择卡发到飞书后的消息 id。

    回答、跳过、过期时用它把原卡换成结果态;老问题卡留空。
    """
    inspector = inspect(engine)
    if "agent_questions" not in set(inspector.get_table_names()):
        return
    if "feishu_message_id" in {c["name"] for c in inspector.get_columns("agent_questions")}:
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE agent_questions ADD COLUMN feishu_message_id VARCHAR(128)"))


def _migrate_agent_sessions_working_set() -> None:
    """agent_sessions 新增 working_set:这次对话当前操作的项目与面板。

    空对象 = 还没有指定工作上下文;AI Studio 首次切换项目时写入。新列必须在 SCHEMA 之前加,
    否则已有库上的 `create_all` 不会补这一列。
    """
    inspector = inspect(engine)
    if "agent_sessions" not in set(inspector.get_table_names()):
        return
    if "working_set" in {column["name"] for column in inspector.get_columns("agent_sessions")}:
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE agent_sessions ADD COLUMN working_set JSON NOT NULL DEFAULT '{}'"))


def _migrate_jobs_list_recent_index() -> None:
    """任务列表按工作区 + 创建时间倒序取最近 N 条,不能随着历史任务增长每次全表临时排序。"""
    inspector = inspect(engine)
    if "jobs" not in set(inspector.get_table_names()):
        return
    if "idx_jobs_workspace_created_id" in {index["name"] for index in inspector.get_indexes("jobs")}:
        return
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE INDEX idx_jobs_workspace_created_id ON jobs (workspace_id, created_at, id)"
        ))


#: 已下线、档案随之删掉的能力档案 → 接替它的那份(2026-12-06:方舟 Seedream 3.0 / 4.x、Seedance 1.x 关停;
#: 百炼第一代 qwen-image 与 qwen-image-edit 下线,由一个 id 文生图编辑两用的 Qwen-Image 2.x 接替)。
#: 档案 id 是用户在自己那行模型上存下的指针(`profile:<id>`),删了档案不改指针,那行就变回「还没认出来」。
_RETIRED_CAPABILITY_PROFILES = {
    "seedream-3-image": "seedream-5-image",
    "seedream-4-image": "seedream-5-image",
    "seedance-1-video": "seedance-25-video",
    "seedance-15-video": "seedance-25-video",
    "qwen-text-image": "qwen-pro-image",
    "qwen-edit-image": "qwen-pro-image",
}


def _migrate_retired_capability_profiles_point_at_their_successor() -> None:
    """把指向已删能力档案的 `profile:<id>` 改指接替它的那份。

    两处存着这个指针:按 kind 拆开的 `generation_capability_declarations.catalog_ref`,以及模型行上
    那一列 `provider_models.generation_capability_ref`。幂等:改过的值不再匹配旧 id。
    """
    columns = (
        ("generation_capability_declarations", "catalog_ref"),
        ("provider_models", "generation_capability_ref"),
    )
    tables = set(inspect(engine).get_table_names())
    with engine.begin() as conn:
        for table, column in columns:
            if table not in tables:
                continue
            for retired, successor in _RETIRED_CAPABILITY_PROFILES.items():
                conn.execute(
                    text(f"UPDATE {table} SET {column} = :successor WHERE {column} = :retired"),
                    {"successor": f"profile:{successor}", "retired": f"profile:{retired}"},
                )


#: 中转(openai-compatible)不再在内置目录里占行(见 generation_catalog.SAME_NAMES_AS):端点列出的 gpt-image-2.6-*
#: 照 OpenAI 那几行认,而 gpt-image-2 已停服、OpenAI 那边也没有它了 —— 中转上已经加过的那行要有一份明确的档案。
_RELAY_GPT_IMAGE_2_REF = "model:openai-compatible/gpt-image-2"
_GPT_IMAGE_2_PROFILE = "profile:openai-image"


def _migrate_relay_gpt_image_2_names_its_profile() -> None:
    """中转上的 `gpt-image-2` 改指能力档案 `openai-image`,参数照旧认得出来。

    1. 指着 `model:openai-compatible/gpt-image-2` 的指针(按 kind 的 `generation_capability_declarations.catalog_ref`、
       模型行上那一列 `provider_models.generation_capability_ref`)→ `profile:openai-image`;
    2. OpenAI 兼容连接上 id 为 `gpt-image-2`、图像这一格**还没声明过**的模型行:补一条图像声明指这份档案。
       此前它靠内置目录那一行认出来;那一行删了,不补的话它会变回「参数还没认出来」。
    幂等:改过的指针不再匹配,补过声明的行第二次跳过。
    """
    tables = set(inspect(engine).get_table_names())
    if not {"provider_profiles", "provider_models", "generation_capability_declarations"} <= tables:
        return
    with engine.begin() as conn:
        for table, column in (
            ("generation_capability_declarations", "catalog_ref"),
            ("provider_models", "generation_capability_ref"),
        ):
            conn.execute(
                text(f"UPDATE {table} SET {column} = :profile WHERE {column} = :ref"),
                {"profile": _GPT_IMAGE_2_PROFILE, "ref": _RELAY_GPT_IMAGE_2_REF},
            )
        undeclared = conn.execute(
            text(
                "SELECT m.id FROM provider_models m JOIN provider_profiles p ON p.id = m.provider_profile_id "
                "WHERE p.vendor = 'openai-compatible' AND m.model_id = 'gpt-image-2' "
                "AND (m.generation_capability_ref IS NULL OR m.generation_capability_ref = '') "
                "AND NOT EXISTS (SELECT 1 FROM generation_capability_declarations d "
                "WHERE d.provider_model_id = m.id AND d.kind = 'image')"
            )
        ).scalars().all()
        for model_row_id in undeclared:
            conn.execute(
                text(
                    "INSERT INTO generation_capability_declarations "
                    "(id, provider_model_id, kind, catalog_ref, template_id, created_at, updated_at) "
                    "VALUES (:id, :model, 'image', :profile, NULL, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {"id": new_id(), "model": model_row_id, "profile": _GPT_IMAGE_2_PROFILE},
            )


def _migrate_update_feed_url() -> None:
    """deployment_config 新增 update_feed_url(应用更新包下载根地址)。空串 = 只用 GitHub Releases。

    create_all 只建新表,不给已有表补列;加列要在 SCHEMA 之前。幂等。
    """
    inspector = inspect(engine)
    if "deployment_config" not in set(inspector.get_table_names()):
        return
    if "update_feed_url" in {c["name"] for c in inspector.get_columns("deployment_config")}:
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE deployment_config ADD COLUMN update_feed_url VARCHAR(500) NOT NULL DEFAULT ''"))


def _cleanup_orphan_resource_shares() -> None:
    """清掉指向已删资源的共享记录。

    `resource_shares.resource_id` 是多态引用(同一列指向五张表),建不了外键、也就没有级联,
    而删除路径此前没人清 —— 记录留在库里指向一个不存在的 id,越攒越多。真库里撞见的时候,
    19 条 generation_session 记录里有 16 条是这样的。

    删除路径现在都会清了(由 tests/test_sharing_forgets_on_delete.py 钉住),这一条只处理
    存量。**每次启动都跑**:它按 kind 逐张表反查,没有孤儿时是几条空查询。
    """
    tables = {
        "publish_account": "publish_accounts",
        "browser_profile": "browser_profiles",
        "agent_session": "agent_sessions",
        "generation_session": "generation_sessions",
        "scheduled_task": "scheduled_tasks",
    }
    inspector = inspect(engine)
    present = set(inspector.get_table_names())
    if "resource_shares" not in present:
        return
    with engine.begin() as conn:
        for kind, table in tables.items():
            if table not in present:
                continue
            removed = conn.execute(
                text(
                    f"DELETE FROM resource_shares WHERE kind = :kind "  # noqa: S608 — 表名来自上面那张常量表
                    f"AND resource_id NOT IN (SELECT id FROM {table})"
                ),
                {"kind": kind},
            ).rowcount
            if removed:
                logger.info("清掉 %d 条指向已删 %s 的共享记录", removed, kind)


def _migrate_bound_profiles_use_the_account_partition() -> None:
    """把「绑定了发布账号的浏览器档案」的分区改回**那个账号的规范分区**。

    现场(2026-10-22):同一个抖音账号有两份分区 —— 发布账号登录落在
    `persist:mosael-<accountId>`(真正的 sessionid 就在这儿),而浏览器池档案的 `partition`
    还指着一个历史前缀 `persist:openstudio-<accountId>`(里面只有 `sid_guard` 这类不认证的票据)。
    于是:账号池卡片显示「已登录」(那是发布账号的 binding_status)、点「打开」走发布账号的视图
    也是登录态,但**智能体经浏览器池开会话**打开的是那份旧分区 —— 平台让他登录。

    这正是 contracts/shared-constants.json 里 `publish_partition_prefix` 警告过的那种事故:
    改前缀之后,已登录账号的 cookie「凭空消失」,而且不会有任何报错。

    幂等:只改「挂着的账号还在、且分区不等于规范值」的那几行。
    """
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if "publish_accounts" not in tables or "browser_profiles" not in tables:
        return
    with engine.begin() as conn:
        rows = conn.execute(
            text(
                "SELECT a.id AS account_id, a.profile_id AS profile_id, p.\"partition\" AS partition "
                "FROM publish_accounts a JOIN browser_profiles p ON p.id = a.profile_id "
                "WHERE a.profile_id IS NOT NULL"
            )
        ).fetchall()
        for row in rows:
            canonical = f"persist:{PARTITION_PREFIX}-{row.account_id}"
            if (row.partition or "") == canonical:
                continue
            conn.execute(
                text('UPDATE browser_profiles SET "partition" = :part, updated_at = CURRENT_TIMESTAMP WHERE id = :pid'),
                {"part": canonical, "pid": row.profile_id},
            )


def init_db() -> None:
    """Prepare storage, then execute the validated startup migration plan."""

    from app.db import models  # noqa: F401

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.media_dir.mkdir(parents=True, exist_ok=True)
    settings.plugins_dir.mkdir(parents=True, exist_ok=True)
    # 迁移是「读计划 → 拍快照 → 跑 → 写版本号」的一整段。两个进程同时进来,后一个会把
    # 前一个做了一半的 schema 当成起点;SQLite 的写锁只保证单条语句,不保证这一段。
    with exclusive(settings.data_dir / ".migration.lock"):
        plan = migration_plan()
        # **先问要不要拍快照,再跑。** 判据是"有没有待跑的一次性迁移",不是版本号相不相等 ——
        # 后者要人记得改一个常量,而它整整十四个迁移没被改过(见 db/safety 顶上那段)。
        snapshot_before_upgrade(
            settings.db_path, target_version=DATABASE_SCHEMA_VERSION, pending=len(plan.pending())
        )
        plan.run()
        mark_database_version(settings.db_path, DATABASE_SCHEMA_VERSION)


#: Google 原生视频的接替者(2026-12-06):Veo 3.1 全系 2026-10-22 在 Gemini API 停服，由 Gemini Omni 1.2 Flash 接替;
#: 能力档案跟着从 `google-veo-video` 换成 `google-omni-video`。
_GEMINI_OMNI_VIDEO_MODEL = "gemini-omni-1.2-flash"
_GOOGLE_VIDEO_PROFILE_RENAME = ("google-veo-video", "google-omni-video")


def _migrate_google_veo_becomes_gemini_omni() -> None:
    """Google 连接上的 Veo 模型改成 Gemini Omni,存着的引用一起改。

    两件事:
    1. 每条 Google 连接上的 `veo`(内置目录此前的别名)与 `veo-*` 模型改成 Omni,引用跟着改(见 `_move_retired_models`);
    2. 能力档案指针 `profile:google-veo-video` → `profile:google-omni-video`(两处，同 retired-capability 那一步)。
    幂等:改过之后再没有 Veo 的模型名和档案 id 可匹配。
    """
    tables = set(inspect(engine).get_table_names())
    if not {"provider_profiles", "provider_models"} <= tables:
        return
    _move_retired_models(
        "google", lambda model_id: model_id == "veo" or model_id.startswith("veo-"), _GEMINI_OMNI_VIDEO_MODEL,
        aliases=("veo",),
    )

    retired, successor = _GOOGLE_VIDEO_PROFILE_RENAME
    with engine.begin() as conn:
        for table, column in (
            ("generation_capability_declarations", "catalog_ref"),
            ("provider_models", "generation_capability_ref"),
        ):
            if table in tables:
                conn.execute(
                    text(f"UPDATE {table} SET {column} = :successor WHERE {column} = :retired"),
                    {"successor": f"profile:{successor}", "retired": f"profile:{retired}"},
                )


def _move_retired_models(vendor: str, retired: Any, successor: str, *, aliases: tuple[str, ...] = ()) -> None:
    """这家供应商下线了一批模型、由 `successor` 接替:每条连接上的那几行改名，存着的引用跟着改。

    按「连接上的模型改了名」处理(providers.moved_models.apply,`why=retired`):模型行原地改名，生成记录、用量、定时任务、
    画板、工作流里存着的引用由各领域自己的监听跟着改(组装根在导入 app.main 时就登记好了，早于建库迁移)。一条连接上
    有几行旧模型只有第一行能改名，其余的(以及原本就有一行接替者的)引用照样改过去，留下的旧行删掉 —— 它们已经调不通了。
    `retired(model_id)` 认旧模型;`aliases` 是没有行、却可能被引用的旧名字(内置目录此前的别名)。
    """
    from app.domain.providers import moved_models  # 迁移调领域函数：分层允许的反向依赖，只能写在函数里

    with Session(engine) as db:
        for profile in db.scalars(select(ProviderProfile).where(ProviderProfile.vendor == vendor)):
            rows = [
                row for row in db.scalars(select(ProviderModel).where(ProviderModel.provider_profile_id == profile.id))
                if retired(row.model_id)
            ]
            renames = {**dict.fromkeys(aliases, successor), **{row.model_id: successor for row in rows}}
            moved_models.apply(db, profile, renames, why=moved_models.RETIRED)
            for row in rows:
                if row.model_id != successor:
                    db.delete(row)
        db.commit()


#: OpenAI 念字的接替者(2026-12-06):`gpt-4o-mini-tts`(含快照)、`tts-1`、`tts-1-hd` 连同 `/v1/audio/speech` 2027-01-06
#: 停服，由 Realtime 接口上的 `gpt-realtime-2.1-mini` 接替。Realtime 没有的三个旧音色换成最接近的那个(都是官方内置音色)。
_OPENAI_SPEECH_MODEL = "gpt-realtime-2.1-mini"
_OPENAI_RETIRED_SPEECH_MODELS = frozenset({
    "gpt-4o-mini-tts", "gpt-4o-mini-tts-2025-03-20", "gpt-4o-mini-tts-2025-12-15", "tts-1", "tts-1-hd",
})
_OPENAI_RETIRED_VOICES = {"nova": "marin", "onyx": "cedar", "fable": "verse"}
_OPENAI_SPEECH_ENGINE = "builtin:openai"


def _retarget_openai_voice_refs(value: Any) -> Any:
    """一份存着的数据(任意嵌套)里，OpenAI 引擎的音色选择(`VoiceRef`)改到 Realtime:停服的模型换成接替者，没有的旧音色换掉。"""
    if isinstance(value, list):
        return [_retarget_openai_voice_refs(item) for item in value]
    if not isinstance(value, dict):
        return value
    out = {key: _retarget_openai_voice_refs(item) for key, item in value.items()}
    if out.get("engine") == _OPENAI_SPEECH_ENGINE:
        if out.get("model") in _OPENAI_RETIRED_SPEECH_MODELS:
            out["model"] = _OPENAI_SPEECH_MODEL
        if out.get("voice") in _OPENAI_RETIRED_VOICES:
            out["voice"] = _OPENAI_RETIRED_VOICES[out["voice"]]
    return out


def _migrate_openai_speech_moves_to_realtime() -> None:
    """OpenAI 念字从 `/v1/audio/speech` 换到 Realtime:连接上的模型行、以及存着的音色选择一起改。

    1. 每条 OpenAI 连接上停服的念字模型行 → `gpt-realtime-2.1-mini`(`_move_retired_models`,引用跟着改);
    2. 音色选择(`VoiceRef`)存在这几处：语音对话的音色、配音默认、人物资产的 `attributes.voice`、画板、工作流。
       前四处直接改列;工作流追加一版 migration 修订(和插件节点改写同一条路，作者与认可沿用上一版)。
    生成记录与任务里的旧音色是历史，照原样留着。幂等：改过之后再没有可匹配的旧模型和旧音色。
    """
    from app.domain.workflows.revisions import commit_mechanical_revision  # 同上：迁移调领域函数

    tables = set(inspect(engine).get_table_names())
    if {"provider_profiles", "provider_models"} <= tables:
        _move_retired_models("openai", _OPENAI_RETIRED_SPEECH_MODELS.__contains__, _OPENAI_SPEECH_MODEL)

    with engine.begin() as conn:
        for table, column in (
            ("agent_voice_prefs", "voice"), ("voice_default_config", "voice"), ("entities", "attributes"),
            ("boards", "canvas"),
        ):
            if table not in tables:
                continue
            for row_id, raw in conn.execute(text(f"SELECT rowid, {column} FROM {table}")).fetchall():
                if not raw or _OPENAI_SPEECH_ENGINE not in str(raw):
                    continue
                doc = json.loads(raw) if isinstance(raw, str) else raw
                retargeted = _retarget_openai_voice_refs(doc)
                if retargeted != doc:
                    conn.execute(
                        text(f"UPDATE {table} SET {column} = :doc WHERE rowid = :id"),
                        {"doc": json.dumps(retargeted, ensure_ascii=False), "id": row_id},
                    )

    if "workflows" not in tables:
        return
    with Session(engine) as db:
        for workflow in db.scalars(select(Workflow)):
            if _OPENAI_SPEECH_ENGINE not in str(workflow.graph) or _retarget_openai_voice_refs(workflow.graph) == workflow.graph:
                continue
            commit_mechanical_revision(
                db, workflow, _retarget_openai_voice_refs, "OpenAI 念字换到 Realtime:停服的模型与没有了的音色改用接替它们的那一个",
            )
        db.commit()


def _migrate_document_parse_results_name_their_source() -> None:
    """文档解析任务的结果:`asset_id` 改名 `source_asset_id`;发给智能体的回执不再把原件算成产出。

    那是被解析的原件，而任务结果里的 `asset_id` 读作「做出来的」—— 用户自己传的文档因此挂进了任务中心的「结果」、
    智能体回答下面的结果区。回执(`agent_messages.role = job_receipt`)的 `payload.asset_ids` 是同一件事，
    解析任务的那几条改成空表。规则抄一份在这里：迁移不跟着领域代码变。已经是新形状的不动，重跑什么都不做。
    """
    tables = set(inspect(engine).get_table_names())
    if "jobs" not in tables:
        return
    with engine.begin() as conn:
        parses = conn.execute(text("SELECT id, result FROM jobs WHERE kind = 'document_parse'")).fetchall()
        for row in parses:
            result = json.loads(row.result) if isinstance(row.result, str) else (row.result or {})
            if not isinstance(result, dict) or "asset_id" not in result:
                continue
            source = result.pop("asset_id")
            conn.execute(
                text("UPDATE jobs SET result = :result WHERE id = :id"),
                {"result": json.dumps({"source_asset_id": source, **result}, ensure_ascii=False), "id": row.id},
            )
        if "agent_messages" not in tables:
            return
        parse_ids = {row.id for row in parses}
        for row in conn.execute(text("SELECT id, payload FROM agent_messages WHERE role = 'job_receipt'")).fetchall():
            payload = json.loads(row.payload) if isinstance(row.payload, str) else (row.payload or {})
            if not isinstance(payload, dict) or str(payload.get("job_id") or "") not in parse_ids or not payload.get("asset_ids"):
                continue
            conn.execute(
                text("UPDATE agent_messages SET payload = :payload WHERE id = :id"),
                {"payload": json.dumps({**payload, "asset_ids": []}, ensure_ascii=False), "id": row.id},
            )


def _drop_venvs_built_on_another_python() -> None:
    """托管 venv 是用另一个次版本的解释器建的,就删掉,让引擎回到「未安装」。

    随包的解释器会随应用升级换次版本(这一次是 3.12 → 3.13),而 venv 不能跨次版本用 —— 留着它,
    引擎看起来「装好了」却一跑就炸。这是**对账**不是一次性迁移:下一次换次版本时同样的事会
    再发生,判据(venv 的版本 ≠ 现在建 venv 用的解释器的版本)也不随哪一次升级而变。
    """
    from app.ai.runtime import asr_models, config as tts_config, separation_models
    from app.core.interpreter import drop_venvs_built_on_another_python

    for venv in drop_venvs_built_on_another_python((
        tts_config.MANAGED_TTS_ROOT, asr_models.MANAGED_ASR_ROOT, separation_models.MANAGED_SEPARATION_ROOT,
    )):
        logger.info("删掉用另一个 Python 次版本建的托管运行环境,用到时按现在的解释器重装:%s", venv)


def _upgrade_stored_plugin_manifests() -> None:
    """包记录里存着的清单跟着清单迁移链(mosael_formats.plugin_manifest_upgrade)升到当前版本。

    **对账,不是迁移**:清单版本随哪一版应用都可能 +1。磁盘上的清单只在扫描时升,而扫描要人点「扫描插件」
    或装包才跑;在那之前读的一直是记录里存的那份。清单规则收紧时(Manim 0.2 的 `PIP_INDEX_URL` 配置项成了
    宿主占着的名字),那份就解析不过 —— 插件页、智能体会话、工作流一碰到插件就 500。

    只动记录:`_path` 是扫描写进去的运行时字段,迁移链会清掉它,这里放回去。磁盘那份下次扫描时由同一串步骤改。
    """
    from app.domain.plugins.manifest import PATH_KEY
    from mosael_formats.plugin_manifest_upgrade import upgrade

    if "plugin_packages" not in set(inspect(engine).get_table_names()):
        return
    with engine.begin() as conn:
        for package_id, stored in conn.execute(text("SELECT id, manifest FROM plugin_packages")).fetchall():
            try:
                raw = json.loads(stored) if isinstance(stored, str) else dict(stored or {})
            except (TypeError, ValueError):
                continue
            if not isinstance(raw, dict):
                continue
            path = raw.get(PATH_KEY)
            if not upgrade(raw):
                continue
            if path:
                raw[PATH_KEY] = path
            conn.execute(
                text("UPDATE plugin_packages SET manifest = :m WHERE id = :i"),
                {"m": json.dumps(raw, ensure_ascii=False), "i": package_id},
            )


def _install_bundled_plugins() -> None:
    """随应用发的插件(`plugins/bundled/`)装进插件目录并登记包记录。

    **对账,不是迁移**:每个版本带的插件都可能变,判据是内容指纹(见 domain/plugins/bundled)。
    在这里而不是 lifespan:把老数据搬到插件上的迁移(ComfyUI 连接 → ComfyUI 插件实例)要先有
    这个包;而且不跑 lifespan 的入口(TestClient、脚本)拿到的也该是装好的系统。
    """
    from sqlalchemy.orm import Session

    from app.domain.plugins import bundled_install

    if "plugin_packages" not in set(inspect(engine).get_table_names()):
        return
    with Session(engine) as db:
        bundled_install.install(db, settings.plugins_dir)


def _rewrite_replaced_plugin_tools() -> None:
    """工作流里、画板上(内容格的能力、空格子上的生成器)存着的、已被插件运行时报出的新工具取代的老插件节点,改写成新工具(见
    domain/workflows/plugin_references 与 domain/boards/plugin_references)。ComfyUI 的 `run_workflow` + 某张工作流 → 那张工作流自己的工具。
    老工具已经从插件里删掉了的(ComfyUI 的 `run_workflow` 就是),新工具上没有位置的格子丢掉、记进修订说明 ——
    留着一个跑不起来的节点不是保住了用户的值。

    **对账,不是一次性迁移**:依据是插件上一次报出的工具清单(缓存在 `plugin_instances.discovered_tools`),
    清单会变(用户在 ComfyUI 里新存了工作流),新出现的对应关系下次启动也该迁;清单刷新时同一个函数也会跑。
    没有可迁的就什么都不做。

    画板上还多一件:工具声明了 `mirrors`(和一个生成模型是同一件事)、连接的主人用得上那个模型时,空格子上存着的
    这个生成器改挂生成、选那个模型(见 domain/boards/plugin_references 的「被生成取代的生成器」)。同一个道理是对账:
    `mirrors` 只在插件报出清单之后才有。
    """
    from sqlalchemy.orm import Session

    from app.domain.boards import plugin_references as board_references
    from app.domain.workflows import plugin_references

    if not {"plugin_instances", "workflows", "workflow_revisions", "boards"} <= set(inspect(engine).get_table_names()):
        return
    with Session(engine) as db:
        plugin_references.rewrite_replaced_tools(db)
        board_references.reconcile_plugin_tool_cells(db)


def _migrate_job_keys_are_keys() -> None:
    """jobs 的 message_key / error_key 里只能是**文案 key**(或空)。

    改正之前(见 core/i18n.is_message_key),`WorkflowDomainError(str(exc))` 把第三方报错原文当 key,
    `blame()` 截成 80 字写进 error_key;读的时候拿它当模板 format,花括号一炸,整个执行历史接口 500。
    写入端已经不会再这么写了 —— 库里已有的那些在这里一次改掉,读取端只认新形状,不为旧行留分支。

    顺手救回失败原因:当年写 `error` 时,原文里花括号之后的部分被当成"填不上的占位符"抹掉了
    (只剩「调用 LLM失败:Error: 403」),而那半截"key"里还留着原文的前 80 个字 —— 比 `error`
    完整,就挪回 `error`。

    每次启动都跑、幂等:不变式是 key ∈ 文案表 ∪ {""},将来删掉某条文案时,引用它的旧行也会在
    这里被清掉(显示退回到落库时渲好的那句 message/error)。
    """
    from app.core.i18n import MESSAGES

    if "jobs" not in set(inspect(engine).get_table_names()):
        return
    with engine.begin() as conn:
        rows = conn.execute(
            text("SELECT id, message_key, error_key, error FROM jobs WHERE message_key != '' OR error_key != ''")
        ).fetchall()
        for job_id, message_key, error_key, error in rows:
            if message_key and message_key not in MESSAGES:
                conn.execute(
                    text("UPDATE jobs SET message_key = '', message_params = '{}' WHERE id = :id"), {"id": job_id}
                )
            if error_key and error_key not in MESSAGES:
                recovered = error_key if len(error_key) > len(error or "") and error_key.startswith(error or "") else error
                conn.execute(
                    text("UPDATE jobs SET error_key = '', error_params = '{}', error = :error WHERE id = :id"),
                    {"error": recovered, "id": job_id},
                )


def _migrate_publish_tasks_get_content_shape() -> None:
    """发布任务从「一份视频」变成「三种内容形状」(ADR 0076,见 domain/publish)。

    **迁移一次、之后只有一种形状**:`content_kind` 一律有值(默认 video),`asset_ids` 一律装
    着这份任务的素材(单份视频就是它自己的 id)。此前读的一侧还带着「`asset_ids` 为空就回退到
    `[asset_id]`」的运行时分支 —— 那让"老任务"永远活着,读代码的人得同时想两种数据。
    现在回填到底,读的一侧只认 `asset_ids`。
    """
    with engine.begin() as conn:
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(publish_tasks)"))}
        if not columns:
            return
        if "content_kind" not in columns:
            conn.execute(text("ALTER TABLE publish_tasks ADD COLUMN content_kind VARCHAR(20) NOT NULL DEFAULT 'video'"))
        if "asset_ids" not in columns:
            conn.execute(text("ALTER TABLE publish_tasks ADD COLUMN asset_ids JSON NOT NULL DEFAULT '[]'"))
        if "body" not in columns:
            conn.execute(text("ALTER TABLE publish_tasks ADD COLUMN body TEXT NOT NULL DEFAULT ''"))
        if "media_meta" not in columns:
            conn.execute(text("ALTER TABLE publish_tasks ADD COLUMN media_meta JSON NOT NULL DEFAULT '{}'"))
        #: 回填:`asset_ids` 为空而有 `asset_id` 的行,把那一份写进去(单素材任务的唯一形状)。
        rows = conn.execute(
            text("SELECT id, asset_id, asset_ids, content_kind FROM publish_tasks"),
        ).fetchall()
        for task_id, asset_id, raw_ids, content_kind in rows:
            #: 这一行是**裸文本**(迁移直接走 SQL,不经过 ORM 的 JSON 列):`'[]'` 是个非空字符串,
            #: 拿它当布尔判会以为"已经有素材了"。先解成列表再看。
            try:
                current_ids = json.loads(raw_ids) if raw_ids else []
            except (TypeError, ValueError):
                current_ids = []
            updates: dict[str, Any] = {}
            if (not current_ids) and asset_id:
                updates["asset_ids"] = json.dumps([asset_id])
            if not content_kind:
                updates["content_kind"] = "video"
            if updates:
                assignments = ", ".join(f"{key} = :{key}" for key in updates)
                conn.execute(text(f"UPDATE publish_tasks SET {assignments} WHERE id = :id"), {**updates, "id": task_id})
        #: 迁移之后这两种形状不该再出现:出现了就是这条迁移的漏洞,当场说出来,别留给运行时猜。
        leftovers = conn.execute(
            text("SELECT COUNT(*) FROM publish_tasks WHERE asset_ids = '[]' AND asset_id IS NOT NULL"),
        ).scalar()
        if leftovers:
            #: 迁移内部的硬失败(不是给用户看的报错):留给运行时猜更糟,宁可启动时就炸。
            raise RuntimeError(
                f"publish_tasks migration incomplete: {leftovers} row(s) have asset_id but empty asset_ids",
            )


def _migrate_workflow_publish_nodes_get_content_kind() -> None:
    """工作流里的发布节点补上 `content_kind`(ADR 0076)。

    节点声明里有默认值,但那是**新建节点**的默认;已经存下来的图里没有这个键。执行器不再写
    「没填就当 video」这种回退(回退会让"旧图"永远活着,读代码要同时想两种),所以在这里一次补齐:
    没有 `content_kind` 的发布节点写成 `video` —— 它们当初只能是视频。
    """
    with engine.begin() as conn:
        tables = {row[0] for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
        if "workflows" not in tables:
            return
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(workflows)"))}
        json_columns = [name for name in ("graph", "nodes", "definition") if name in columns]
        for column in json_columns:
            for workflow_id, raw in conn.execute(text(f"SELECT id, {column} FROM workflows")).fetchall():
                if not raw:
                    continue
                try:
                    doc = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                changed = _backfill_publish_nodes(doc)
                if changed:
                    conn.execute(
                        text(f"UPDATE workflows SET {column} = :doc WHERE id = :id"),
                        {"doc": json.dumps(doc, ensure_ascii=False), "id": workflow_id},
                    )


def _backfill_publish_nodes(doc: Any) -> bool:
    """把一处 JSON 文档里所有 publish 节点的 `config.content_kind` 补成 `video`;返回有没有改动。"""
    if isinstance(doc, dict):
        changed = False
        if doc.get("type") == "publish":
            config = doc.get("config")
            if isinstance(config, dict) and not config.get("content_kind"):
                config["content_kind"] = "video"
                changed = True
        for value in doc.values():
            changed = _backfill_publish_nodes(value) or changed
        return changed
    if isinstance(doc, list):
        return any(_backfill_publish_nodes(one) for one in doc)
    return False


def _migrate_browser_profiles_pin_identity() -> None:
    """档案记下自己的浏览器身份(见 BrowserProfile.identity)。

    已有的档案**留空** —— 空 = 跟着平台的规矩走,与迁移前行为一致。这一列是给「把身份钉在账号上」
    留的入口:全局改一次身份会把所有已登录账号的样子一起换掉(2026-10-22 两次事故的根)。
    """
    with engine.begin() as conn:
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(browser_profiles)"))}
        if columns and "identity" not in columns:
            conn.execute(text("ALTER TABLE browser_profiles ADD COLUMN identity VARCHAR(20)"))


def _migrate_cloud_login_keeps_a_device_token() -> None:
    """`cloud_login` 从「存会话 cookie」改为「存设备令牌」(ADR 0088 第 1 步)。

    旧行里只有一枚 cookie,离线换不出令牌 —— **删表,由 create_all 按新形状建回**。代价是已登录
    MosaelCloud 的用户要在设置里重新登录一次;本地账号、本地数据都不受影响。
    """
    with engine.begin() as conn:
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(cloud_login)"))}
        if "cookie_value" in columns:
            conn.execute(text("DROP TABLE cloud_login"))


# ---------------- 音色选择改存一个 VoiceRef(ADR 0087 第 2 步) ----------------
#
# 此前六处各存一种形状(`engine_voice` / `voice_id` / `engine_model` / `clone_engine` / `clone_model` /
# `engine_voice_resource` / `provider_profile_id`)。下面几步把库里的每一处改写成同一个 `VoiceRef` 的 JSON,
# 之后读的一侧只认它(domain/voices/voice_ref)。旧形状到新形状的对应**只在 `_legacy_voice_ref` 一处**。

#: 本机克隆在旧形状里是「引擎」和「权重」两格(`clone_engine` / `clone_model`),新形状写进 `model`:`f5-tts/fr`。
_CLONE_ENGINE_ID = "builtin:clone"
#: 这几步迁移要认的远端念字引擎:裸名 → (连接的厂商, 模型族前缀)。**冻结在迁移里**,不 import 契约层:
#: `app.db` 不认识 `app.ai`(tests/test_import_layering),而且一步已经记过账的迁移不该随着以后的 Adapter 改动变行为。
_SPEECH_ENGINES_AT_ADR_0087 = {
    "openai": ("openai", ()),
    "alibaba": ("alibaba", ("qwen-tts", "qwen3-tts")),
    "alibaba-cosyvoice": ("alibaba", ("cosyvoice",)),
    "volcano": ("volcano", ()),
    "edge": ("edge", ()),
}
#: 字幕配音认句子的嗓子身份串里,各格的先后(和 domain/voices/voice_ref.voice_identity 同一个形状,冻结在这里)。
_DUB_IDENTITY_FIELDS = ("engine", "voice", "cloned_voice", "model")


def _legacy_voice_ref(
    *, engine: str, voice: str = "", engine_voice: str = "", voice_id: str = "", model: str = "",
    clone_engine: str = "", clone_model: str = "", connection: str = "", resource: str = "",
    library: set[str],
) -> dict[str, Any]:
    """旧形状的一次音色选择 → `VoiceRef` 的 JSON;选不成一把嗓子(没引擎或没音色)是 `{}`。

    `voice` 是「一格音色」的旧写法(人物资产、创作页记录):克隆引擎上、或者正好是配音库里一把嗓子的 id(能复刻的远端引擎
    念它的副本)时是克隆音色,否则是引擎自己的音色。`engine_voice` / `voice_id` 是分开两格的旧写法(朗读偏好、合成参数)。
    `library`:库里所有克隆音色的 id。
    """
    engine = (engine or "").strip()
    engine_voice = (engine_voice or "").strip()
    cloned = (voice_id or "").strip()
    single = (voice or "").strip()
    if single:
        if engine == _CLONE_ENGINE_ID or single in library:
            cloned = cloned or single
        else:
            engine_voice = engine_voice or single
    if not engine or not (engine_voice or cloned):
        return {}
    if engine == _CLONE_ENGINE_ID:
        model = "/".join(part for part in ((clone_engine or "").strip(), (clone_model or "").strip()) if part)
    ref: dict[str, Any] = {"engine": engine}
    if cloned and (engine == _CLONE_ENGINE_ID or not engine_voice):
        ref["cloned_voice"] = cloned
    else:
        ref["voice"] = engine_voice
    if (model or "").strip():
        ref["model"] = model.strip()
    if (connection or "").strip():
        ref["connection"] = connection.strip()
    if (resource or "").strip():
        ref["extra"] = {"resource_id": resource.strip()}
    return ref


def _library_voice_ids(conn: Any) -> set[str]:
    tables = {row[0] for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
    return {row[0] for row in conn.execute(text("SELECT id FROM voices"))} if "voices" in tables else set()


def _columns(conn: Any, table: str) -> set[str]:
    return {row[1] for row in conn.execute(text(f"PRAGMA table_info({table})"))}


def _json_value(raw: Any) -> Any:
    """迁移走裸 SQL,JSON 列读出来是文本;坏的当作没有。"""
    if raw is None or isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


def _tts_default_model(conn: Any, owner_user_id: str, engine: str) -> tuple[str, str]:
    """这个人旧的「语音合成默认模型」(`provider_defaults` 里 capability='tts' 那一行)在这个引擎上意味着什么:
    `(模型, 连接)`;不是这个引擎那一家、那一族的模型就是 `("", "")`。

    它此前只在一处生效:合成时「全局默认正好指在这条连接上就用它」(ADR 0087 §4)。所以只有连接的厂商和这个引擎对得上、
    模型在这个引擎那一族里(百炼一条连接两个引擎),才把它写进这个人朗读偏好的那把嗓子。
    """
    row = conn.execute(text(
        "SELECT m.model_id, m.provider_profile_id, p.vendor FROM provider_defaults d "
        "JOIN provider_models m ON m.id = d.provider_model_id JOIN provider_profiles p ON p.id = m.provider_profile_id "
        "WHERE d.capability = 'tts' AND d.owner_user_id = :owner"
    ), {"owner": owner_user_id}).first()
    if row is None or not engine.startswith("builtin:"):
        return "", ""
    known = _SPEECH_ENGINES_AT_ADR_0087.get(engine.removeprefix("builtin:"))
    model_id, profile_id, vendor = str(row[0] or ""), str(row[1] or ""), str(row[2] or "")
    if known is None:
        return "", ""
    engine_vendor, prefixes = known
    if vendor != engine_vendor or (prefixes and not model_id.lower().startswith(prefixes)):
        return "", ""
    return model_id, profile_id


def _migrate_agent_voice_prefs_store_a_voice_ref() -> None:
    """`agent_voice_prefs` 的六格音色(`engine` / `engine_voice` / `engine_voice_resource` / `engine_model` /
    `provider_profile_id` / `voice_id`)并成一列 `voice`(`VoiceRef` 的 JSON,ADR 0087)。

    同一个人旧的「语音合成默认模型」(`provider_defaults` capability='tts')在这一步并进他那把嗓子的 `model`(只在厂商、
    模型族对得上、而朗读偏好自己没写模型时),然后**删掉所有 tts 默认行**:念字的模型从此只由音色选择带着。
    六列都没有索引和约束,`DROP COLUMN` 直接删。表还没有、或已经是新形状就什么都不做。幂等。
    """
    with engine.begin() as conn:
        tables = {row[0] for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
        if "agent_voice_prefs" in tables and "engine" in _columns(conn, "agent_voice_prefs"):
            library = _library_voice_ids(conn)
            if "voice" not in _columns(conn, "agent_voice_prefs"):
                conn.execute(text("ALTER TABLE agent_voice_prefs ADD COLUMN voice JSON NOT NULL DEFAULT '{}'"))
            rows = conn.execute(text(
                "SELECT owner_user_id, engine, engine_voice, engine_voice_resource, engine_model, provider_profile_id, voice_id "
                "FROM agent_voice_prefs"
            )).fetchall()
            has_defaults = {"provider_defaults", "provider_models", "provider_profiles"} <= tables
            for owner, engine_id, engine_voice, resource, model, profile_id, voice_id in rows:
                model, connection = (model or "").strip(), (profile_id or "").strip()
                if not model and has_defaults:
                    model, default_connection = _tts_default_model(conn, owner, engine_id or "")
                    connection = connection or default_connection
                ref = _legacy_voice_ref(
                    engine=engine_id or "", engine_voice=engine_voice or "", voice_id=voice_id or "", model=model,
                    connection=connection, resource=resource or "", library=library,
                )
                conn.execute(text("UPDATE agent_voice_prefs SET voice = :voice WHERE owner_user_id = :owner"),
                             {"voice": json.dumps(ref, ensure_ascii=False), "owner": owner})
            for dead in ("engine", "engine_voice", "engine_voice_resource", "engine_model", "provider_profile_id", "voice_id"):
                if dead in _columns(conn, "agent_voice_prefs"):
                    conn.execute(text(f"ALTER TABLE agent_voice_prefs DROP COLUMN {dead}"))
        if "provider_defaults" in tables:
            conn.execute(text("DELETE FROM provider_defaults WHERE capability = 'tts'"))


def _migrate_voice_default_stores_a_voice_ref() -> None:
    """`voice_default_config` 的「引擎 + 音色」两格(`engine` / `voice`)并成一列 `voice`(`VoiceRef` 的 JSON,ADR 0087)。

    新列和旧的音色列同名:先把旧列改名腾出名字,建新列、回填,再删旧的两列。部署默认只收内置引擎的引擎音色,
    所以旧的那一格就是 `voice`。表还没有、或已经是新形状就什么都不做。幂等。
    """
    with engine.begin() as conn:
        columns = _columns(conn, "voice_default_config")
        if "engine" not in columns:
            return
        if "legacy_voice" not in columns:
            conn.execute(text("ALTER TABLE voice_default_config RENAME COLUMN voice TO legacy_voice"))
        if "voice" not in _columns(conn, "voice_default_config"):
            conn.execute(text("ALTER TABLE voice_default_config ADD COLUMN voice JSON NOT NULL DEFAULT '{}'"))
        for row_id, engine_id, voice in conn.execute(text("SELECT id, engine, legacy_voice FROM voice_default_config")).fetchall():
            ref = _legacy_voice_ref(engine=engine_id or "", engine_voice=voice or "", library=set())
            conn.execute(text("UPDATE voice_default_config SET voice = :voice WHERE id = :id"),
                         {"voice": json.dumps(ref, ensure_ascii=False), "id": row_id})
        for dead in ("engine", "legacy_voice"):
            conn.execute(text(f"ALTER TABLE voice_default_config DROP COLUMN {dead}"))


def _migrate_character_voices_become_voice_refs() -> None:
    """人物资产属性里的 `voice_engine` + `voice_id` 两格并成一个 `voice`(`VoiceRef` 的 JSON,ADR 0087)。

    旧的 `voice_id` 是「一格音色」:引擎是本机克隆、或者它正好是配音库里一把嗓子时是克隆音色,否则是那个引擎自己的音色;
    没写引擎的是配音库里的(旧的规范化就这么补)。只有一格的(没挑嗓子)等于没选,两个键一起删。幂等。
    """
    with engine.begin() as conn:
        if "attributes" not in _columns(conn, "entities"):
            return
        library = _library_voice_ids(conn)
        rows = conn.execute(text(
            "SELECT id, attributes FROM entities WHERE attributes LIKE '%\"voice_engine\"%' OR attributes LIKE '%\"voice_id\"%'"
        )).fetchall()
        for entity_id, raw in rows:
            attributes = _json_value(raw)
            if not isinstance(attributes, dict) or not ({"voice_engine", "voice_id"} & set(attributes)):
                continue
            engine_id = str(attributes.pop("voice_engine", "") or "") or _CLONE_ENGINE_ID
            ref = _legacy_voice_ref(engine=engine_id, voice=str(attributes.pop("voice_id", "") or ""), library=library)
            if ref:
                attributes["voice"] = ref
            conn.execute(text("UPDATE entities SET attributes = :attributes WHERE id = :id"),
                         {"attributes": json.dumps(attributes, ensure_ascii=False), "id": entity_id})


def _migrate_speech_records_store_a_voice_ref() -> None:
    """创作页的语音记录(`generation_jobs` kind='speech')在 `request` 里记的音色改成一个 `VoiceRef`(ADR 0087)。

    旧的 `request.voice` 是「一格音色」,引擎在记录的 `provider` 上,连接在 `provider_profile_id` 上,本机克隆的引擎 / 权重
    和火山的资源族各占一个键(`clone_engine` / `clone_model` / `voice_resource`)—— 并成一把嗓子之后那三个键删掉。
    产出那一行(`generated_assets.parameters`)是建记录时 `request` 去掉 `prompt` 的副本,照新的 `request` 重写。幂等:
    `voice` 已经是对象的跳过。
    """
    with engine.begin() as conn:
        tables = {row[0] for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
        if "generation_jobs" not in tables:
            return
        library = _library_voice_ids(conn)
        rows = conn.execute(text(
            "SELECT id, job_id, provider, provider_profile_id, request FROM generation_jobs WHERE kind = 'speech'"
        )).fetchall()
        for record_id, job_id, provider, profile_id, raw in rows:
            request = _json_value(raw)
            if not isinstance(request, dict) or isinstance(request.get("voice"), dict):
                continue
            #: ADR 0055 并进「以前的语音」的那批老记录,`provider` 是引擎的裸名(`edge`),那时引擎 id 还没统一成
            #: `builtin:*`(真库试跑时撞到的);音色选择只认能力表里的 id。
            engine_id = str(provider or "")
            if engine_id in _SPEECH_ENGINES_AT_ADR_0087:
                engine_id = f"builtin:{engine_id}"
            ref = _legacy_voice_ref(
                engine=engine_id, voice=str(request.get("voice") or ""), connection=profile_id or "",
                clone_engine=str(request.pop("clone_engine", "") or ""), clone_model=str(request.pop("clone_model", "") or ""),
                resource=str(request.pop("voice_resource", "") or ""), library=library,
            )
            request["voice"] = ref
            conn.execute(text("UPDATE generation_jobs SET request = :request WHERE id = :id"),
                         {"request": json.dumps(request, ensure_ascii=False), "id": record_id})
            if job_id and "generated_assets" in tables:
                parameters = {key: value for key, value in request.items() if key != "prompt"}
                conn.execute(text("UPDATE generated_assets SET parameters = :parameters WHERE job_id = :job"),
                             {"parameters": json.dumps(parameters, ensure_ascii=False), "job": job_id})


def _shots_use_shot_angle(content: Any) -> bool:
    """场景内容里每个镜头的 `camera_angle` 改名 `shot_angle`(就地改)。改了返回 True。"""
    changed = False
    shots = content.get("shots") if isinstance(content, dict) else None
    for shot in shots if isinstance(shots, list) else []:
        if isinstance(shot, dict) and "camera_angle" in shot:
            angle = shot.pop("camera_angle")
            if angle and not shot.get("shot_angle"):
                shot["shot_angle"] = angle
            changed = True
    return changed


def _migrate_entities_carry_a_character_sheet() -> None:
    """资产成了一张设定卡(ADR 0058):资产补关键词 `keywords`、配色 `palette` 两列,参考图补「在组里叫什么」`label`。

    加列必须在 SCHEMA 之前:之后 ORM 上的 Entity / EntityReference 已经指望它们在了。老数据不用搬 —— 老的角度全都还在
    新词表里(表情图落进「表情」组、名字空着等用户补;正面 / 侧面 / 背面落进「多角度」的对应格子),新列从空开始。幂等。
    """
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    with engine.begin() as conn:
        if "entities" in tables:
            columns = {column["name"] for column in inspector.get_columns("entities")}
            if "keywords" not in columns:
                conn.execute(text("ALTER TABLE entities ADD COLUMN keywords JSON NOT NULL DEFAULT '[]'"))
            if "palette" not in columns:
                conn.execute(text("ALTER TABLE entities ADD COLUMN palette JSON NOT NULL DEFAULT '[]'"))
        if "entity_references" in tables:
            columns = {column["name"] for column in inspector.get_columns("entity_references")}
            if "label" not in columns:
                conn.execute(text("ALTER TABLE entity_references ADD COLUMN label VARCHAR(40) NOT NULL DEFAULT ''"))


def _migrate_assets_record_their_voices() -> None:
    """素材记下自己用到了哪几把克隆嗓子(`assets.voices`,ADR 0093),派生素材从出处继承。

    此前只有克隆音色的配音产出在 `media_info.voice_id` 里记了一把,截取、拼接、补静音出来的素材要靠每道工序手抄,
    多数没抄:数字人长片每段的驱动音频都是截出来的,授权检查读到的是空,等于没查。迁移之后只有一种形状:
    - 加列(`JSON NOT NULL DEFAULT '[]'`);
    - 每份素材的 `voices` = 它自己 `media_info.voice_id` 记的那把 ∪ 全部出处的 `voices`(顺着 `derived_from`,
      反复传到不再变 —— 出处总是先登记的,一两轮就停;坏数据成环也会停);
    - `media_info.voice_id` 去掉:不留两份。

    规则抄在这里,不调领域代码:迁移不跟着领域代码变。
    """
    with engine.begin() as conn:
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(assets)"))}
        if not columns:
            return
        if "voices" not in columns:
            conn.execute(text("ALTER TABLE assets ADD COLUMN voices JSON NOT NULL DEFAULT '[]'"))

        def loads(raw: Any, default: Any) -> Any:
            if not isinstance(raw, str):
                return raw if raw is not None else default
            try:
                return json.loads(raw)
            except ValueError:
                return default

        rows = conn.execute(text("SELECT id, media_info, derived_from, voices FROM assets")).fetchall()
        info: dict[str, dict[str, Any]] = {}
        parents: dict[str, list[str]] = {}
        voices: dict[str, set[str]] = {}
        for asset_id, raw_info, raw_derived, raw_voices in rows:
            media = loads(raw_info, {})
            info[asset_id] = media if isinstance(media, dict) else {}
            derived = loads(raw_derived, [])
            parents[asset_id] = [str(one["asset_id"]) for one in derived if isinstance(one, dict) and one.get("asset_id")] \
                if isinstance(derived, list) else []
            own = loads(raw_voices, [])
            voices[asset_id] = {str(one) for one in own if one} if isinstance(own, list) else set()
            if info[asset_id].get("voice_id"):
                voices[asset_id].add(str(info[asset_id]["voice_id"]))
        changed = True
        while changed:
            changed = False
            for asset_id, sources in parents.items():
                inherited = set().union(*(voices.get(one, set()) for one in sources)) if sources else set()
                if not inherited <= voices[asset_id]:
                    voices[asset_id] |= inherited
                    changed = True
        for asset_id, media in info.items():
            updates: dict[str, Any] = {"voices": json.dumps(sorted(voices[asset_id]))}
            if "voice_id" in media:
                updates["media_info"] = json.dumps({key: value for key, value in media.items() if key != "voice_id"},
                                                   ensure_ascii=False)
            assignments = ", ".join(f"{key} = :{key}" for key in updates)
            conn.execute(text(f"UPDATE assets SET {assignments} WHERE id = :id"), {**updates, "id": asset_id})
        leftovers = conn.execute(text("SELECT COUNT(*) FROM assets WHERE json_extract(media_info, '$.voice_id') IS NOT NULL")).scalar()
        if leftovers:
            #: 迁移内部的硬失败:旧键留着就是两份出处,宁可启动时就炸。
            raise RuntimeError(f"assets voices migration incomplete: {leftovers} row(s) still carry media_info.voice_id")


def _migrate_shot_angle_replaces_camera_angle() -> None:
    """「这一镜的机位」统一叫 `shot_angle`(entities.shot_angles,ADR 0091):

    - 3D 场景的镜头(`scenes_3d.content`、`scene_3d_revisions.snapshot` 的 `shots[].camera_angle`)改名 —— 场景的值类型
      `extra="forbid"`,不改的话老场景一打开就校验失败;
    - 生成记录(`generation_jobs.request`)和产出那一行的副本(`generated_assets.parameters`)里的 `pose_mentions_role` /
      `pose_angle` 并成一笔 `pose`,3D 参考回执里的 `camera_angle` 改名 `shot_angle`。

    只在 2.4.0 起的数据里出现(这两个字段 2026-11-01 才有)。幂等:已经是新键的跳过。
    """
    with engine.begin() as conn:
        tables = {row[0] for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
        for table, column, key in (("scenes_3d", "content", "id"), ("scene_3d_revisions", "snapshot", "scene_id, revision")):
            if table not in tables:
                continue
            for row in conn.execute(text(f"SELECT {key}, {column} FROM {table} WHERE {column} LIKE '%\"camera_angle\"%'")).fetchall():
                content = _json_value(row[-1])
                if not _shots_use_shot_angle(content):
                    continue
                where = "id = :a" if table == "scenes_3d" else "scene_id = :a AND revision = :b"
                conn.execute(text(f"UPDATE {table} SET {column} = :value WHERE {where}"),
                             {"value": json.dumps(content, ensure_ascii=False), "a": row[0], "b": row[1] if len(row) > 2 else None})
        if "generation_jobs" not in tables:
            return
        rows = conn.execute(text(
            "SELECT id, job_id, request FROM generation_jobs WHERE request LIKE '%\"pose_angle\"%' "
            "OR request LIKE '%\"pose_mentions_role\"%' OR request LIKE '%\"camera_angle\"%'"
        )).fetchall()
        for record_id, job_id, raw in rows:
            request = _json_value(raw)
            if not isinstance(request, dict):
                continue
            pose: dict[str, Any] = {}
            if request.get("pose_angle"):
                pose["shot_angle"] = request["pose_angle"]
            if request.get("pose_mentions_role") == "reference_image":
                pose["as_reference"] = True
            had_old = "pose_angle" in request or "pose_mentions_role" in request
            request.pop("pose_angle", None)
            request.pop("pose_mentions_role", None)
            if pose:
                request["pose"] = pose
            reference = request.get("scene_reference")
            renamed = isinstance(reference, dict) and "camera_angle" in reference
            if renamed:
                angle = reference.pop("camera_angle")
                if angle:
                    reference["shot_angle"] = angle
            if not had_old and not renamed:
                continue
            conn.execute(text("UPDATE generation_jobs SET request = :request WHERE id = :id"),
                         {"request": json.dumps(request, ensure_ascii=False), "id": record_id})
            if job_id and "generated_assets" in tables:
                parameters = {key: value for key, value in request.items() if key != "prompt"}
                conn.execute(text("UPDATE generated_assets SET parameters = :parameters WHERE job_id = :job"),
                             {"parameters": json.dumps(parameters, ensure_ascii=False), "job": job_id})


def _legacy_dub_identity(identity: str, library: set[str]) -> str:
    """字幕配音记在音频上的旧「嗓子身份」串(`engine=…|engine_voice=…|speed=1.0`)→ 新的(`voice_ref.voice_identity`)。"""
    fields = dict(part.split("=", 1) for part in identity.split("|") if "=" in part)
    ref = _legacy_voice_ref(
        engine=fields.get("engine", "") or _CLONE_ENGINE_ID, engine_voice=fields.get("engine_voice", ""),
        voice_id=fields.get("voice_id", ""), model=fields.get("engine_model", ""),
        clone_engine=fields.get("clone_engine", ""), clone_model=fields.get("clone_model", ""), library=library,
    )
    if not ref:
        return identity
    try:
        speed = float(fields.get("speed") or 1.0)
    except ValueError:
        speed = 1.0
    parts = [f"{name}={ref[name]}" for name in _DUB_IDENTITY_FIELDS if ref.get(name)]
    return "|".join([*parts, f"speed={speed}"])


def _migrate_dub_lines_use_the_voice_ref_identity() -> None:
    """字幕配音产出的音频上记着「这是哪一句、哪把嗓子念的」(`media_info.dub_line`,见 voices/subtitle_dub.DUB_LINE_KEY)。
    嗓子那一半改由 `VoiceRef` 算(ADR 0087),旧串照同样的对应重算 —— 不然重配同一句时认不出,每一句都再买一次。

    新串以 `engine=` 开头、带着 `voice=` 或 `cloned_voice=`;已经是新串的(带这两样之一)跳过。幂等。
    """
    with engine.begin() as conn:
        if "media_info" not in _columns(conn, "assets"):
            return
        library = _library_voice_ids(conn)
        rows = conn.execute(text("SELECT id, media_info FROM assets WHERE media_info LIKE '%\"dub_line\"%'")).fetchall()
        for asset_id, raw in rows:
            info = _json_value(raw)
            line = info.get("dub_line") if isinstance(info, dict) else None
            identity = str(line.get("voice") or "") if isinstance(line, dict) else ""
            if not identity or "|voice=" in identity or "|cloned_voice=" in identity:
                continue
            line["voice"] = _legacy_dub_identity(identity, library)
            conn.execute(text("UPDATE assets SET media_info = :info WHERE id = :id"),
                         {"info": json.dumps(info, ensure_ascii=False), "id": asset_id})


def _rewrite_workflow_graphs(rewrite: Any, note: Any, *, only: Any = None) -> int:
    """把每个工作流的当前图过一遍 `rewrite`(连同循环体 / 子图,由 `rewrite` 自己走);变了的追加一版修订。

    修订表建好之后的图迁移都得这么落(`workflows.graph` 是最新修订的投影,只改投影会让两边对不上):
    作者沿用上一版,认可过上一版的人照样为这一版担保 —— 机械改写不换担保人,也不该让跑得好好的流程停下来等人认可
    (同 domain/workflows/plugin_references)。`only(workflow)` 给了的话,只看它说是的那些。`note` 可以是一个函数
    (改写前的图 → 说明),说明里要点名这一张图里的哪几个节点时用。
    """
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.db.models import Workflow, WorkflowRevisionAttestation
    from app.domain.workflows.revisions import commit_graph_revision, current_workflow_revision, revision_vouchers

    changed = 0
    with Session(engine) as db:
        for workflow in db.scalars(select(Workflow)).all():
            if only is not None and not only(workflow):
                continue
            if rewrite(json.loads(json.dumps(workflow.graph))) == workflow.graph:
                continue
            previous = current_workflow_revision(db, workflow)
            vouchers = revision_vouchers(db, previous)
            revision = commit_graph_revision(
                db, workflow, rewrite, source="migration", created_by=previous.created_by,
                note=note(workflow.graph) if callable(note) else note,
            )
            if revision is not None:
                for user in vouchers - {revision.created_by}:
                    db.add(WorkflowRevisionAttestation(revision_id=revision.id, user_id=user))
                changed += 1
        db.commit()
    return changed


def _plugin_array_inputs_follow_their_declarations() -> None:
    """对账:插件节点的数组入参还存成「名字 → 值」对象的,按插件**此刻**报出的声明改成值的列表。

    一次性的那条(migrate-plugin-array-inputs-are-lists)只改得了它跑的那一刻认得出的 —— 那一刻连接停着、
    工具清单还没报上来的,节点原样留下,跑的时候交给插件的还是一个对象。清单会变,所以这是对账:每次启动按
    当前的声明(plugins.nodes 的节点类型,数组是 `"type": "list"`)走一遍规范化里的同一步
    (normalization.canonicalize_list_fields);没有可改的就什么都不做。改了的落一版修订,作者和担保人沿用上一版。
    """
    if not {"workflows", "workflow_revisions", "plugin_instances"} <= set(inspect(engine).get_table_names()):
        return
    from sqlalchemy.orm import Session

    from app.domain.plugins.nodes import plugin_node_types
    from app.domain.workflows.normalization import canonicalize_list_fields

    with Session(engine) as db:
        types = plugin_node_types(db)
    if not any(
        isinstance(spec, dict) and spec.get("type") == "list"
        for declared in types.values()
        for spec in (declared.get("config") or {}).values()
    ):
        return
    _rewrite_workflow_graphs(
        lambda graph: canonicalize_list_fields(graph, node_types=types),
        "插件节点的数组入参改成一行一项:存成「名字 → 值」的,按顺序改成值的列表",
    )


def _reindex_record_references() -> None:
    """引用表(record_references)是派生数据:抽取规则一变,整张按新规则重建。"""
    from app.db.references import reindex

    with engine.begin() as conn:
        reindex(conn)


def _create_current_schema() -> None:
    """The single boundary between migrations for existing tables and new-table creation."""

    from app.db.agent_turn_events import TURN_EVENTS

    Base.metadata.create_all(bind=engine)
    #: 事件表故意不进 Base.metadata(它不是领域实体),但新装机也必须有;旧库已存在时 checkfirst 空操作。
    TURN_EVENTS.create(engine, checkfirst=True)
    for index in TURN_EVENTS.indexes:
        index.create(engine, checkfirst=True)


#: 滤镜库之前的 5 个字符串预设(`effects.filter`),在滤镜库里是同名条目(ADR 0117 §1)。
_LEGACY_FILTER_PRESETS = frozenset({"bw", "warm", "cool", "vivid", "fade"})


def _filter_becomes_look(node: Any) -> bool:
    """递归把 `{"filter": "<旧预设>"}` 换成 `{"look": {"id": …, "intensity": 1}}`;空字符串的 filter 直接去掉。改了返回 True。"""
    changed = False
    if isinstance(node, dict):
        value = node.get("filter")
        if isinstance(value, str) and (value in _LEGACY_FILTER_PRESETS or value == ""):
            node.pop("filter")
            if value:
                node.setdefault("look", {"id": value, "intensity": 1.0})
            changed = True
        for child in node.values():
            changed = _filter_becomes_look(child) or changed
    elif isinstance(node, list):
        for child in node:
            changed = _filter_becomes_look(child) or changed
    return changed


def _migrate_clip_filter_becomes_look() -> None:
    """片段的旧滤镜预设 `effects.filter` → 滤镜库 `effects.look`(ADR 0117 §1),连同撤销记录里存的片段副本一起改 ——
    不改的话,撤销一步就把读不到的旧键写回片段。幂等:已经没有旧键的行跳过。"""
    with engine.begin() as conn:
        tables = {row[0] for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
        for table, column in (("clips", "effects"), ("sequence_operations", "payload")):
            if table not in tables:
                continue
            for row_id, raw in conn.execute(
                text(f"SELECT id, {column} FROM {table} WHERE {column} LIKE '%\"filter\"%'")
            ).fetchall():
                value = _json_value(raw)
                if _filter_becomes_look(value):
                    conn.execute(text(f"UPDATE {table} SET {column} = :value WHERE id = :id"),
                                 {"value": json.dumps(value, ensure_ascii=False), "id": row_id})


#: 一个圆角用几个点描(加上四角,一共 32 个,正好是多边形蒙版的上限)。
_CORNER_POINTS = 8


def _frame_crop_points(media: tuple[float, float], frame: tuple[float, float], radius: float) -> list[list[float]]:
    """「铺满画幅再裁到画幅」留下的那一块,写成素材自己坐标里的多边形。`radius` 是圆角占画幅短边的比例。"""
    cover = max(frame[0] / media[0], frame[1] / media[1])
    width, height = media[0] * cover, media[1] * cover
    left, top = (width - frame[0]) / 2, (height - frame[1]) / 2
    corner = min(0.5, max(0.0, radius)) * min(frame)
    if corner <= 0:
        spots = [(0.0, 0.0), (frame[0], 0.0), (frame[0], frame[1]), (0.0, frame[1])]
    else:
        centers = ((corner, corner, 180), (frame[0] - corner, corner, 270),
                   (frame[0] - corner, frame[1] - corner, 0), (corner, frame[1] - corner, 90))
        spots = [(x + corner * math.cos(math.radians(start + 90 * step / (_CORNER_POINTS - 1))),
                  y + corner * math.sin(math.radians(start + 90 * step / (_CORNER_POINTS - 1))))
                 for x, y, start in centers for step in range(_CORNER_POINTS)]
    return [[round(min(1.0, max(0.0, (left + x) / width)), 6), round(min(1.0, max(0.0, (top + y) / height)), 6)]
            for x, y in spots]


def _keep_the_frame_crop(effects: Any, media: tuple[float, float], frame: tuple[float, float]) -> bool:
    """一段的 `effects`:圆角 / 只有投影、素材比例又和画幅不同的,把当时被裁成画幅的那一块记成多边形。改了返回 True。"""
    appearance = effects.get("appearance") if isinstance(effects, dict) else None
    if not isinstance(appearance, dict):
        return False

    def part(name: str) -> dict[str, Any]:
        return appearance[name] if isinstance(appearance.get(name), dict) else {}

    mask = part("mask")
    shape = mask.get("shape") or "none"
    only_shadow = shape == "none" and part("shadow").get("enabled") is True and part("border").get("enabled") is not True
    if shape != "rounded" and not only_shadow:
        return False
    if abs(media[0] * frame[1] - media[1] * frame[0]) < 0.01 * media[1] * frame[1]:
        return False
    radius = float(mask.get("radius") or 0.0) if shape == "rounded" else 0.0
    appearance["mask"] = {"shape": "polygon", "points": _frame_crop_points(media, frame, radius)}
    return True


def _migrate_framed_clips_keep_their_crop() -> None:
    """圆角和投影此前会把画面裁成画幅的比例;现在它们只是装饰,元素保持素材自己的比例(ADR 0128)。

    已经剪好的片子不该因此变样:素材比例和画幅不同的那几段,把当时看得见的那一块写成多边形蒙版,画面不变。比例相同的
    (绝大多数)两种规则画出来一样,不动。幂等:改成多边形的不再是圆角 / 只有投影。"""
    with engine.begin() as conn:
        tables = {row[0] for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
        if not {"clips", "assets", "sequences"} <= tables:
            return
        rows = conn.execute(text(
            "SELECT clips.id, clips.effects, assets.media_info, sequences.width, sequences.height FROM clips "
            "JOIN assets ON assets.id = clips.asset_id JOIN sequences ON sequences.id = clips.sequence_id "
            "WHERE clips.effects LIKE '%\"appearance\"%'")).fetchall()
        for clip_id, raw, raw_info, width, height in rows:
            effects, info = _json_value(raw), _json_value(raw_info)
            media = (info.get("width"), info.get("height")) if isinstance(info, dict) else (None, None)
            if not all(isinstance(side, (int, float)) and side > 0 for side in (*media, width, height)):
                continue
            if _keep_the_frame_crop(effects, media, (width, height)):
                conn.execute(text("UPDATE clips SET effects = :value WHERE id = :id"),
                             {"value": json.dumps(effects, ensure_ascii=False), "id": clip_id})


#: 旧字幕样式里那几项(ADR 0117 §3 之前):位置是「上 / 中 / 下 + 偏移」,底框是底色 + 不透明度。
_LEGACY_SUBTITLE_KEYS = frozenset({"position", "offset", "bg_color", "bg_opacity", "show_speaker"})
#: 这一版之前字幕的样子,迁移时换算用(和当时 subtitleStyle.ts 的 SUBTITLE_DEFAULTS / SUBTITLE_BOX 同值)。
_LEGACY_SUBTITLE_FONT_STACK = 'system-ui, -apple-system, "PingFang SC", "Microsoft YaHei", "Helvetica Neue", sans-serif'
#: 旧字幕框一行高多少个字号:行高 1.45 + 上下内边距各 0.16。
_LEGACY_SUBTITLE_LINE_EM = 1.45 + 2 * 0.16


def _subtitle_style_becomes_text_look(style: Any, frame_height: float) -> bool:
    """一份旧字幕样式 → 新形状(外观 + 锚点),原地改;不是旧形状的回 False。

    - 位置:底部 offset% → 框的下沿在 (100 − offset)% 处(`anchor: bottom`);顶部 → 上沿在 offset% 处;居中的 offset
      是框自己高度的百分比,按一行框高(1.77 个字号)换成画面坐标。
    - 底框:不透明度大于 0 的换成 TextLook 的底框(圆角 0.33、内边距 0.55 / 0.16 em,和当时一样);透明的就是没有框,
      当时字上那层淡阴影(0.055 em)换成字的投影。
    - 空字体当时两边都按系统黑体画,写成那一串;`show_speaker` 没人读,去掉。
    """
    if not isinstance(style, dict) or not (_LEGACY_SUBTITLE_KEYS & set(style)):
        return False
    font_size = float(style.get("font_size") or 32.0)
    position = str(style.pop("position", "bottom"))
    offset = float(style.pop("offset", 8.0) or 0.0)
    bg_color = str(style.pop("bg_color", "#000000"))
    bg_opacity = float(style.pop("bg_opacity", 0.5) or 0.0)
    style.pop("show_speaker", None)
    if bg_opacity > 0:
        style["box"] = {"color": bg_color, "opacity": bg_opacity, "radius": 0.33, "padding_x": 0.55, "padding_y": 0.16}
    else:
        style["box"] = None
        style["shadow"] = round(0.055 * font_size, 2)
    if not style.get("font_family"):
        style["font_family"] = _LEGACY_SUBTITLE_FONT_STACK
    style["x"] = 0.0
    if position == "top":
        style["anchor"], style["y"] = "top", round(offset / 50 - 1, 6)
    elif position == "center":
        shift = offset / 100 * _LEGACY_SUBTITLE_LINE_EM * font_size
        style["anchor"], style["y"] = "center", round(shift * 2 / max(frame_height, 1.0), 6)
    else:
        style["anchor"], style["y"] = "bottom", round(1 - offset / 50, 6)
    return True


def _migrate_subtitle_style_becomes_text_look() -> None:
    """序列的字幕样式换成 TextLook + 锚点(ADR 0117 §3),连同 `set_subtitle_style` 撤销记录里存的前后两份 ——
    不改的话,撤销一步就把读不到的旧形状写回序列。居中位置要按画幅高换算,所以撤销记录按它那条序列的高度算。幂等。"""
    with engine.begin() as conn:
        tables = {row[0] for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
        if "sequences" not in tables:
            return
        heights = {row_id: float(height or 1080) for row_id, height in conn.execute(text("SELECT id, height FROM sequences"))}
        for row_id, raw in conn.execute(text("SELECT id, subtitle_style FROM sequences")).fetchall():
            style = _json_value(raw)
            if _subtitle_style_becomes_text_look(style, heights.get(row_id, 1080.0)):
                conn.execute(text("UPDATE sequences SET subtitle_style = :value WHERE id = :id"),
                             {"value": json.dumps(style, ensure_ascii=False), "id": row_id})
        if "sequence_operations" not in tables:
            return
        for row_id, sequence_id, raw in conn.execute(text(
            "SELECT id, sequence_id, payload FROM sequence_operations WHERE kind = 'set_subtitle_style'"
        )).fetchall():
            payload = _json_value(raw)
            if not isinstance(payload, dict):
                continue
            height = heights.get(sequence_id, 1080.0)
            changed = [_subtitle_style_becomes_text_look(payload.get(key), height) for key in ("style", "previous")]
            if any(changed):
                conn.execute(text("UPDATE sequence_operations SET payload = :value WHERE id = :id"),
                             {"value": json.dumps(payload, ensure_ascii=False), "id": row_id})


#: DeepSeek 偶发把工具调用写成正文里的 DSML 标记(`<｜｜​DSML｜｜ calls>…`)。2.13.0 起 sidecar 在流里把它们还原成真正的
#: 工具调用(agent-sidecar/src/dsml.ts),之前那几轮的标记原样落了库。这三条正则只给下面那条迁移用。
_DSML_BAR = "[｜|]"
_DSML_GAP = "[\\s​]*"
_DSML_OPEN = f"<{_DSML_GAP}{_DSML_BAR}{_DSML_GAP}{_DSML_BAR}?{_DSML_GAP}DSML"
_DSML_INVOKE = re.compile(f"{_DSML_OPEN}[^>]*?invoke[^>]*>[\\s\\S]*?</[^>]*DSML[^>]*?invoke{_DSML_GAP}>", re.IGNORECASE)
_DSML_BLOCK = re.compile(
    f"{_DSML_OPEN}[^>]*?(?:tool_calls|calls|function_calls){_DSML_GAP}>[\\s\\S]*?"
    f"</[^>]*DSML[^>]*?(?:tool_calls|calls|function_calls){_DSML_GAP}>",
    re.IGNORECASE,
)
_DSML_TAG = re.compile(r"<[^>]*DSML[^>]*>", re.IGNORECASE)
#: 被打断的草稿留下的半截开头(没有 `>` 就到了行尾)。
_DSML_UNCLOSED = re.compile(f"{_DSML_OPEN}[^>\\n]*$", re.IGNORECASE | re.MULTILINE)


def _without_dsml(text: str) -> str:
    """扣掉完整的调用块、孤立的标记、半截的开头和由此多出来的空行;没有标记的原样返回(不动别的空白)。"""
    if "dsml" not in text.lower():
        return text
    cleaned = _DSML_UNCLOSED.sub("", _DSML_TAG.sub("", _DSML_BLOCK.sub("", _DSML_INVOKE.sub("", text))))
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def _strip_dsml_parts(parts: Any, *, kind: str) -> bool:
    """一串内容块里 `type == kind` 的那些的 `text` 原地清掉 DSML;改了回 True。"""
    changed = False
    for part in parts if isinstance(parts, list) else []:
        if isinstance(part, dict) and part.get("type") == kind and isinstance(part.get("text"), str):
            cleaned = _without_dsml(part["text"])
            if cleaned != part["text"]:
                part["text"] = cleaned
                changed = True
    return changed


def _migrate_agent_history_drops_dsml_markup() -> None:
    """已经落库的助手回复里扣掉 DSML 标记:正文、时间线的文字块、pi 的运行快照(下一轮会原样发回给模型)。

    只动**助手**写的:用户自己贴进来的那段(抱怨模型乱码时)是他说的话,不改。此前前端和 iOS 各在展示时扣一遍,
    这条迁移跑过之后那两处兜底删掉 —— 新轮次 sidecar 不会再让标记落库。幂等。
    """
    with engine.begin() as conn:
        tables = {row[0] for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
        if "agent_messages" in tables:
            for row_id, content, raw in conn.execute(text(
                "SELECT id, content, payload FROM agent_messages "
                "WHERE role = 'assistant' AND (content LIKE '%DSML%' OR CAST(payload AS TEXT) LIKE '%DSML%')"
            )).fetchall():
                payload = _json_value(raw)
                timeline = payload.get("timeline") if isinstance(payload, dict) else None
                payload_changed = _strip_dsml_parts(timeline, kind="text")
                cleaned = _without_dsml(content or "")
                if cleaned != (content or "") or payload_changed:
                    conn.execute(
                        text("UPDATE agent_messages SET content = :content, payload = :payload WHERE id = :id"),
                        {"content": cleaned, "id": row_id,
                         "payload": json.dumps(payload, ensure_ascii=False) if payload_changed else raw},
                    )
        if "agent_sessions" in tables and "adapter_state" in _columns(conn, "agent_sessions"):
            for row_id, raw in conn.execute(text(
                "SELECT id, adapter_state FROM agent_sessions WHERE CAST(adapter_state AS TEXT) LIKE '%DSML%'"
            )).fetchall():
                state = _json_value(raw)
                messages = state if isinstance(state, list) else []
                changed = [
                    _strip_dsml_parts(message.get("content"), kind="text")
                    for message in messages
                    if isinstance(message, dict) and message.get("role") == "assistant"
                ]
                if any(changed):
                    conn.execute(text("UPDATE agent_sessions SET adapter_state = :state WHERE id = :id"),
                                 {"state": json.dumps(state, ensure_ascii=False), "id": row_id})


#: 3.0 的能力目录(ADR 0119)取代了这两个元工具;它们从工具登记、确认卡登记和会话白名单里一并退场。
_RETIRED_META_TOOLS = ("plugin_tools", "run_plugin_tool")


def _migrate_run_plugin_tool_cards_name_their_tool() -> None:
    """`run_plugin_tool` 替别的插件工具开的卡,改写成**以那个插件工具命名**的卡 —— 载荷本来就是那张卡的形状,只多一个
    `tool` 键指着它。会话白名单里残留的两个元工具名一并去掉(批准时记的本来就是插件工具名)。幂等。"""
    with engine.begin() as conn:
        tables = {row[0] for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
        if "tool_confirmations" in tables:
            for row_id, raw in conn.execute(text(
                "SELECT id, payload FROM tool_confirmations WHERE tool = 'run_plugin_tool'"
            )).fetchall():
                payload = _json_value(raw)
                name = payload.pop("tool", "") if isinstance(payload, dict) else ""
                if not isinstance(name, str) or not name.startswith("plugin__"):
                    continue
                conn.execute(text("UPDATE tool_confirmations SET tool = :tool, payload = :payload WHERE id = :id"),
                             {"tool": name, "payload": json.dumps(payload, ensure_ascii=False), "id": row_id})
        if "agent_sessions" in tables and "auto_allow_tools" in _columns(conn, "agent_sessions"):
            for row_id, raw in conn.execute(text(
                "SELECT id, auto_allow_tools FROM agent_sessions "
                "WHERE auto_allow_tools LIKE '%plugin_tools%' OR auto_allow_tools LIKE '%run_plugin_tool%'"
            )).fetchall():
                entries = _json_value(raw)
                if not isinstance(entries, list):
                    continue
                kept = [entry for entry in entries
                        if not (isinstance(entry, dict) and entry.get("tool") in _RETIRED_META_TOOLS)]
                if len(kept) != len(entries):
                    conn.execute(text("UPDATE agent_sessions SET auto_allow_tools = :value WHERE id = :id"),
                                 {"value": json.dumps(kept, ensure_ascii=False), "id": row_id})


#: 能力目录的转手入口(ADR 0119)。sidecar 起改为上报实际执行的工具(`agent-sidecar/src/capabilityCalls.ts`)。
_CAPABILITY_RUNNERS = ("run_capability", "run_read_capability")
_CAPABILITY_ENTRIES = (*_CAPABILITY_RUNNERS, "capability_search")


def _name_the_invoked_tool(card: Any) -> bool:
    """一张工具卡若是经能力目录转手的,改成被点名的工具与它的 `arguments`(与 sidecar 的 `invokedTool` 同一条规则);
    卡上带的子智能体存档里的步骤一并改。返回是否改过。"""
    if not isinstance(card, dict):
        return False
    changed = False
    args = card.get("args")
    target = args.get("name").strip() if isinstance(args, dict) and isinstance(args.get("name"), str) else ""
    if card.get("name") in _CAPABILITY_RUNNERS and target and target not in _CAPABILITY_ENTRIES:
        card["name"], card["args"] = target, args.get("arguments") or {}
        changed = True
    result = card.get("result")
    details = result.get("details") if isinstance(result, dict) else None
    archive = details.get("subagent") if isinstance(details, dict) else None
    trace = archive.get("trace") if isinstance(archive, dict) else None
    for step in trace if isinstance(trace, list) else []:
        if isinstance(step, dict) and step.get("type") == "tool":
            changed = _name_the_invoked_tool(step) or changed
    return changed


def _migrate_agent_timelines_name_the_invoked_tool() -> None:
    """时间线上经 `run_capability` / `run_read_capability` 转手的工具卡,改成**实际执行的那个工具**。

    此前卡上只写转手的名字,用户读不出这一步到底调了什么;后端认「这段对话用过哪些工具」也得再从参数里反解一次。
    sidecar 起上报实际工具,这条迁移把已落库的消息(时间线、老消息的 `tools`、子智能体存档)和进行中那一轮的
    过程快照改成同一形状。模型自己的历史(`adapter_state`)不动 —— 那里记的是它真正发出的调用。幂等。
    """
    with engine.begin() as conn:
        tables = {row[0] for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
        if "agent_messages" in tables:
            for row_id, raw in conn.execute(text(
                "SELECT id, payload FROM agent_messages "
                "WHERE role = 'assistant' AND CAST(payload AS TEXT) LIKE '%run\\_%capability%' ESCAPE '\\'"
            )).fetchall():
                payload = _json_value(raw)
                if not isinstance(payload, dict):
                    continue
                cards = [item.get("tool") for item in payload.get("timeline") or []
                         if isinstance(item, dict) and item.get("type") in ("tool", "subtool")]
                cards += list(payload.get("tools") or [])
                if any([_name_the_invoked_tool(card) for card in cards]):
                    conn.execute(text("UPDATE agent_messages SET payload = :payload WHERE id = :id"),
                                 {"payload": json.dumps(payload, ensure_ascii=False), "id": row_id})
        if "agent_turn_events" in tables:
            for row_id, raw in conn.execute(text(
                "SELECT id, payload FROM agent_turn_events "
                "WHERE CAST(payload AS TEXT) LIKE '%run\\_%capability%' ESCAPE '\\'"
            )).fetchall():
                snapshot = _json_value(raw)
                if isinstance(snapshot, dict) and _name_the_invoked_tool(snapshot.get("tool")):
                    conn.execute(text("UPDATE agent_turn_events SET payload = :payload WHERE id = :id"),
                                 {"payload": json.dumps(snapshot, ensure_ascii=False), "id": row_id})


def _steps(phase: MigrationPhase, *operations: Any) -> tuple[MigrationStep, ...]:
    """Give private Python operations stable, log-friendly migration identities.

    默认是**一次性**的:跑成功就记进 schema_migrations,下次启动跳过(见 migration_runner)。
    """

    return tuple(
        MigrationStep(operation.__name__.lstrip("_").replace("_", "-"), phase, operation)
        for operation in operations
    )


def _recurring(phase: MigrationPhase, *operations: Any) -> tuple[MigrationStep, ...]:
    """**对账**,不是迁移:每次启动都要跑,不记账。

    判据是「它处理的东西还会再出现」:孤儿共享记录会随新的删除再产生;job 的消息键要跟着
    文案表变;当前 schema 要为新表跑 create_all。而「把某列的旧形状转成新形状」只会有一次。
    """

    return tuple(
        MigrationStep(operation.__name__.lstrip("_").replace("_", "-"), phase, operation, once=False)
        for operation in operations
    )


def migration_plan() -> MigrationPlan:
    """Startup migration plan inside the rolling v2.10.2+ support window.

    Only migrations added after the oldest supported Release remain one-time steps; older
    shapes are already reached by upgrading through that Release. Recurring reconciliation
    stays. See ADR-0006 and CONTEXT.md for the eight-release support window.
    """
    return MigrationPlan((
        *_steps(
            MigrationPhase.BEFORE_SCHEMA,
            _migrate_agent_sessions_working_set,
            _migrate_update_feed_url,
            _migrate_publish_tasks_get_content_shape,
            _migrate_workflow_publish_nodes_get_content_kind,
            _migrate_browser_profiles_pin_identity,
            _migrate_tool_confirmations_make_tool_calls_idempotent,
            _migrate_tool_confirmations_feishu_message_id,
            _migrate_agent_questions_feishu_message_id,
            # ADR 0087:ORM 上 agent_voice_prefs / voice_default_config 两张表只有一列 `voice`(VoiceRef),排在 SCHEMA 之前。
            _migrate_agent_voice_prefs_store_a_voice_ref,
            _migrate_voice_default_stores_a_voice_ref,
            _migrate_character_voices_become_voice_refs,
            _migrate_speech_records_store_a_voice_ref,
            _migrate_dub_lines_use_the_voice_ref_identity,
            # ADR 0088:旧形状的 cloud_login 先删,SCHEMA 阶段按新形状建回。
            _migrate_cloud_login_keeps_a_device_token,
            # ADR 0093:ORM 上 assets 多了 voices 一列,排在 SCHEMA 之前。
            _migrate_assets_record_their_voices,
            # ADR 0058:ORM 上的 Entity / EntityReference 指望设定卡那三列在(关键词、配色、组里的名字)。
            _migrate_entities_carry_a_character_sheet,
            # ADR 0125:外部应用的凭据指回 agent_apps;确认卡记下是哪个应用代为确认的。
            _migrate_auth_sessions_name_their_app,
            _migrate_tool_confirmations_record_the_approving_app,
            # ADR 0125 决定 6:会话记下进「先计划」档之前的那一档。
            _migrate_agent_sessions_remember_the_mode_before_planning,
            # ADR 0126 决定 2:模型行记下提示缓存留多久。
            _migrate_provider_models_choose_a_prompt_cache,
            # ADR 0126 决定 1:默认行记下思考档(子智能体那格用)。
            _migrate_provider_defaults_remember_a_thinking_level,
            # ADR 0126 决定 5:部署设置记下编码沙箱用的镜像。
            _migrate_deployment_config_chooses_coding_sandbox_images,
        ),
        *_recurring(
            MigrationPhase.SCHEMA,
            _create_current_schema,
        ),
        *_recurring(
            MigrationPhase.AFTER_SCHEMA,
            _cleanup_orphan_resource_shares,
            _migrate_job_keys_are_keys,
            _upgrade_stored_plugin_manifests,
            _install_bundled_plugins,
            _rewrite_replaced_plugin_tools,
            _plugin_array_inputs_follow_their_declarations,
        ),
        *_steps(
            MigrationPhase.AFTER_SCHEMA,
            _migrate_jobs_list_recent_index,
            _migrate_bound_profiles_use_the_account_partition,
            # ADR 0091:「这一镜的机位」统一叫 shot_angle(3D 场景的镜头、生成记录)。
            _migrate_shot_angle_replaces_camera_angle,
            # ADR 0117:片段的旧滤镜预设换成滤镜库。
            _migrate_clip_filter_becomes_look,
            # ADR 0117 §3:字幕样式换成 TextLook + 锚点。
            _migrate_subtitle_style_becomes_text_look,
            # 2.13.0:历史助手回复里的 DSML 标记(新轮次由 sidecar 在流里还原)。
            _migrate_agent_history_drops_dsml_markup,
            # ADR 0119:能力目录取代 plugin_tools / run_plugin_tool。
            _migrate_run_plugin_tool_cards_name_their_tool,
            _migrate_agent_timelines_name_the_invoked_tool,
            # 2026-12:方舟、百炼旧代模型下线,能力档案指针改指接替的那份。
            _migrate_retired_capability_profiles_point_at_their_successor,
            # 2026-12:Veo 停服,Google 原生视频换成 Gemini Omni(模型名、引用、能力档案一起改)。
            _migrate_google_veo_becomes_gemini_omni,
            # 2026-12:OpenAI 念字的旧模型停服,改走 Realtime(模型行、音色选择一起改)。
            _migrate_openai_speech_moves_to_realtime,
            # 2026-12:文档解析的原件不算它的产出(任务结果与智能体回执)。
            _migrate_document_parse_results_name_their_source,
            # 2026-12:中转不再在内置目录里占行,已加过的 gpt-image-2 改指能力档案。
            _migrate_relay_gpt_image_2_names_its_profile,
            # 2026-12:圆角、投影不再把画面裁成画幅的比例(ADR 0128)。
            _migrate_framed_clips_keep_their_crop,
        ),
        *_recurring(
            MigrationPhase.AFTER_SCHEMA,
            _reindex_record_references,
        ),
        *_recurring(
            MigrationPhase.FILESYSTEM,
            _drop_venvs_built_on_another_python,
        ),
    ))
