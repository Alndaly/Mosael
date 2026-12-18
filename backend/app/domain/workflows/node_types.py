"""节点类型表(NODE_TYPES)与它的字段元数据:分组、字段标签、数据类型、编辑器。

这是节点的**元数据**接缝 —— 驱动校验、画布 UI 和智能体提示;行为接缝在 executors/registry.py。
此前它和图规则、增删改一起挤在包的 `__init__` 里(两千多行),改一个字段标签要在一个巨型文件里找位置。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.domain.workflows.node_spec import NodeSpec
from app.ai.providers.contracts.denoise import DEFAULT_STRENGTH, STRENGTHS
from app.domain.entities.catalog import KINDS as ENTITY_KINDS
from app.domain.entities.shot_angles import SHOT_ANGLES
from app.domain.export_presets import EXPORT_QUALITIES, EXPORT_RESOLUTIONS
from app.domain.generation_catalog.descriptors.builtin import BUILTIN_MODELS
from app.domain.generation_catalog.descriptors.shared import SOURCE_GROUPS, SOURCE_ROLE_LABELS
from app.domain.media_kinds import declared_media
from app.domain.scenes.operations import REFERENCE_RENDERS
from app.domain.sequences.operations import EDIT_OP_KINDS
from app.domain.shots.detect import DEFAULT_THRESHOLD as SHOT_DEFAULT_THRESHOLD
from app.core.i18n import fragment, get_current_locale, tr
from app.domain.plugins import nodes as plugins_nodes
from mosael_formats.i18n import pick_text


def _source_assets_help() -> dict[str, str]:
    """「AI 生成素材」节点里那句关于角色的说明所需的**参数**,从描述符生成。

    它此前是手写的一串,而 catalog 里的 SOURCE_ROLE_LABELS 才是这份知识的产地 ——
    那张表的注释已经预言了这件事:「此前这张表存在三份…新增角色时漏掉哪一份都不会报错,
    只是智能体不知道有这个东西,于是永远不会用它」。工作流节点这段就是仍然活着的第四份:
    今天八种角色恰好写全了,而加第九种时不会有任何东西提醒你回来补这句话。

    **它返回的是参数,不是句子。** 句子在出口按语言组装(见 core/i18n 里的
    wfNode_ai_generate_source_assets)—— 领域不该知道读它的人看哪种语言。角色**两种语言
    都跟着这张表走**:加第九种时,两句话同时变,而不是只有中文那句变。
    """
    return {
        #: 英文那句用逗号 —— 顿号是中文标点,混在英文句子里读起来是坏的。
        "roles": ", ".join(SOURCE_ROLE_LABELS),
        "roles_zh": "、".join(f"{role} {label}" for role, label in SOURCE_ROLE_LABELS.items()),
    }


def _generation_parameters_help() -> dict[str, str]:
    """同上:可用的生成参数按目录里**实际出现过的**键列出,不手抄。

    同样只返回参数:句子在出口按语言组装。末尾那句「查这个模型的 capabilities」在两种
    语言的模板里都有 —— 因为哪些键可用是**逐模型**的,这里能给的只是全集。
    """
    keys = sorted(
        key
        for model in BUILTIN_MODELS
        for key in model["capabilities"].get("parameter_keys", ())
        if key not in SOURCE_ROLE_LABELS
    )
    return {"keys": " / ".join(dict.fromkeys(keys))}


#: 节点面板的分组与**顺序**。节点类型注册表里每一项都必须落在其中一组(有测试钉着)。
#:
#: 顺序不是随手排的,它是一条搭工作流的动线:先有骨架(流程),再决定这一步做什么
#: (AI / 音频 / 素材 / 数据),然后是把结果送出去(发布),最后才是两类"需要额外准备"的能力 ——
#: 浏览器要登录态,插件要先装。列表顺序即面板顺序,前端不再排第二次。
#:
#: **「音频」单独一组**:转写、语音合成、字幕配音、人声/背景音分离是同一条流水线上的几步,
#: 此前前三个在「AI」、分离在「素材」(和十几个时间线操作挤在一起)—— 按"它是不是 AI"分组,
#: 用户按"我要处理声音"去找时找不到。
#: 分组名也存 key —— 它出现在节点面板的每一栏标题上,写死的话英文界面下那几栏还是中文。
NODE_CATEGORIES: tuple[str, ...] = (
    "wfCat_flow",
    "wfCat_ai",
    "wfCat_audio",
    "wfCat_asset",
    #: 3D 白模:搭场景、渲参考。跟在「素材」后面 —— 它产出的就是给生成用的参考素材。
    "wfCat_3d",
    "wfCat_knowledge",
    "wfCat_data",
    "wfCat_publish",
    "wfCat_browser",
    "wfCat_plugin",
)

#: **围着「一张图怎么跑」转的分组**:流程控制(开始、条件、循环、调子流程)、数据搬运(请求、模板、
#: 取 JSON、字符串处理)、知识库的查与写。它们交出的是给下游连线用的中间值 —— 一个状态码、一段拼好的
#: 字符串、一串检索结果 —— 不是一样「手里这东西接下来变成了什么」的新内容。
#:
#: 创意画板只放**内容变换**(见 boards.transforms,ADR 0021 修订):这几组的节点即使声明了
#: `surfaces: ["board"]` 也不上画板,棘轮钉着(test_board_producers)。按分组判而不是按输出类型判,
#: 因为 template / text_transform 的输出也是文字 —— 输出类型分不开「一段译文」和「一段拼好的请求体」。
WIRING_CATEGORIES: frozenset[str] = frozenset({"wfCat_flow", "wfCat_data", "wfCat_knowledge"})

#: 一个 object 字段该用**哪种编辑器**。
#:
#: 绝大多数 object 配置其实是「名字 → 值」的映射:入参映射、请求头、具名输出、启动参数……
#: 值往往还是上游节点的引用(`{{llm-1.text}}`)。让用户对着一个 `{}` 手写 JSON,要背键名、
#: 要记引号逗号,而**写错了直到运行才知道**。这类字段给一行一对的编辑器,值那格能从上游输出里挑。
#:
#: 只有真正是自由结构的才留原始 JSON —— 目前就 `json_schema` 一个(它是一份 schema,
#: 天然嵌套,拍平成键值对是错的)。所以默认给 map,例外自己声明 `"editor": "json"` ——
#: 这样新加的 object 字段自动就有友好编辑器,而不是等谁记得来补。
_RAW_JSON_FIELDS = {"json_schema"}


def config_editor(key: str, spec: dict[str, Any]) -> str:
    """这个字段用哪种编辑器:map(一行一对)/ json(原始 JSON)/ 某个专用控件(`asset_grid`、
    `publish_options` …)/ 空(按类型走)。

    **声明写了就听声明,不管是什么类型** —— 有些字段的值形状很普通(一串逗号分隔的 id),
    但挑它的过程不普通(要列出这个工作区里的 3D 模型、能多选)。此前这里只认 object,于是
    这种字段只能靠前端按「节点类型 + 字段名」认出来,而那正是这份注册表要消灭的那种手抄表。
    """
    explicit = str(spec.get("editor") or "").strip()
    if explicit:
        return explicit
    if str(spec.get("type") or "") != "object":
        return ""
    return "json" if key in _RAW_JSON_FIELDS else "map"


#: 配置字段在界面上**叫什么**。
#:
#: 这份知识此前是前端手抄的一张表(WorkflowsView 的 FIELD_LABEL_KEYS),81 个键里只覆盖了 28 个
#: —— 剩下 55 个在中文界面上直接显示英文键名:`session`、`selector`、`timeout_ms`、
#: `temperature`…… 而且**插件节点永远不可能被那张表覆盖**,它们是运行时才知道的。
#:
#: 今天这是第三次撞见同一个形状了(智能体的角色表、字段类型表、现在是标签表):一份该住在
#: 声明里的知识,被抄到了消费方那边,于是加东西时漏掉不报错,只是界面上默默露出一个英文单词。
#:
#: 配置字段和输出接点共享的**语义名字典**。连线和执行始终使用稳定的英文键,
#: 人机界面才把键映射成当前语言的显示名。按键名给、不按节点给,避免 `sequence_id`
#: 在每个时间线节点里各写一次后慢慢分叉。特殊语义可用节点自己的 label 覆盖。
_FIELD_LABELS = {
    "account_id": "wfField_account_id",
    "all": "wfField_all",
    "allow_missing": "wfField_allow_missing",
    "allow_error_page": "wfField_allow_error_page",
    "frame": "wfField_frame",
    "sources": "wfField_sources",
    "checked": "wfField_checked",
    "matched": "wfField_matched",
    "paraphrased": "wfField_paraphrased",
    "unmatched": "wfField_unmatched",
    "asset_id": "wfField_asset_id",
    "asset_ids": "wfField_asset_ids",
    "cover_asset_id": "wfNode_publish_cover_asset_id",
    "short_title": "wfNode_publish_short_title",
    "content_kind": "wfField_content_kind",
    "attribute": "wfField_attribute",
    "body": "wfField_body",
    "citation_url": "wfField_citation_url",
    "clip_id": "wfField_clip_id",
    "clip_ids": "wfField_clip_ids",
    "code": "wfField_code",
    "condition": "wfField_condition",
    "description": "wfField_description",
    "original_audio": "wfField_original_audio",
    "duration": "wfField_duration",
    "gain": "wfField_gain",
    "fade_in": "wfField_fade_in",
    "fade_out": "wfField_fade_out",
    "dy": "wfField_dy",
    "end": "wfField_end",
    "engine": "wfField_engine",
    "concurrency": "wfField_concurrency",
    "start_field": "wfField_start_field",
    "end_field": "wfField_end_field",
    "text_field": "wfField_text_field",
    "seconds_field": "wfField_seconds_field",
    "max_rewrites": "wfField_max_rewrites",
    "max_total_seconds": "wfField_max_total_seconds",
    "reserved_text": "wfField_reserved_text",
    "rewritten": "wfField_rewritten",
    "over": "wfField_over",
    "allow_empty": "wfField_allow_empty",
    "at": "wfField_at",
    "max_duration": "wfField_max_duration",
    "max_items": "wfField_max_items",
    "on_item_error": "wfField_on_item_error",
    "last_seconds": "wfField_last_seconds",
    "currency": "wfField_currency",
    "estimate": "wfField_estimate",
    "allowed_seconds": "wfField_allowed_seconds",
    "extra_items": "wfField_extra_items",
    "following": "wfField_following",
    "longest_seconds": "wfField_longest_seconds",
    "overlap_seconds": "wfField_overlap_seconds",
    "rounds": "wfField_rounds",
    "segment_seconds": "wfField_segment_seconds",
    "shortest_seconds": "wfField_shortest_seconds",
    "target_seconds": "wfField_target_seconds",
    "max_spend": "wfField_max_spend",
    "previous_asset_id": "wfField_previous_asset_id",
    "search_seconds": "wfField_search_seconds",
    "seconds_each": "wfField_seconds_each",
    "previous_initial": "wfField_previous_initial",
    "failure_note": "wfField_failure_note",
    "dropped": "wfField_dropped",
    "trim_overflow": "wfField_trim_overflow",
    "until": "wfField_until",
    "strength": "wfField_strength",
    "exact": "wfField_exact",
    "expression": "wfField_expression",
    "file_path": "wfField_file_path",
    "fail_on_error": "wfField_fail_on_error",
    "find": "wfField_find",
    "fps": "wfField_fps",
    "frequency_penalty": "wfField_frequency_penalty",
    "gone": "wfField_gone",
    "has_more": "wfField_has_more",
    "headers": "wfField_headers",
    "height": "wfField_height",
    "input": "wfField_input",
    "inputs": "wfField_inputs",
    "instance_id": "wfField_instance_id",
    "image_asset_ids": "wfField_image_asset_ids",
    "items": "wfField_items",
    "json_schema": "wfField_json_schema",
    "json_schema_name": "wfField_json_schema_name",
    "json_schema_strict": "wfField_json_schema_strict",
    "break_long_lines": "wfField_break_long_lines",
    "beats": "wfField_beats",
    "keep_original": "wfField_keep_original",
    "last_frame_asset_id": "wfField_last_frame_asset_id",
    "kind": "wfField_kind",
    "left": "wfField_left",
    "limit": "wfField_limit",
    "line": "wfField_line",
    "markdown": "wfField_markdown",
    "match_duration": "wfField_match_duration",
    "max_iterations": "wfField_max_iterations",
    "max_removal_ratio": "wfField_max_removal_ratio",
    "max_tokens": "wfField_max_tokens",
    "method": "wfField_method",
    "min_confidence": "wfField_min_confidence",
    "mode": "wfField_mode",
    "model": "wfField_model",
    "name": "wfField_name",
    "name_contains": "wfField_name_contains",
    "negative_prompt": "wfField_negative_prompt",
    "note_id": "wfField_note_id",
    "notes": "wfField_notes",
    "offset": "wfField_offset",
    "op": "wfField_op",
    "operations": "wfField_operations",
    "output": "wfField_output",
    "parameters": "wfField_parameters",
    "params": "wfField_params",
    "required_params": "wfField_required_params",
    "param_options": "wfField_param_options",
    "path": "wfField_path",
    "plugin_id": "wfField_plugin_id",
    "presence_penalty": "wfField_presence_penalty",
    "preset": "wfField_preset",
    "profile_id": "wfField_profile_id",
    #: 生成节点上随模型一起存的连接身份 —— 和 profile_id 是同一个东西,复用同一份翻译。
    "provider_profile_id": "wfField_profile_id",
    "project_id": "wfField_project_id",
    "prompt": "wfField_prompt",
    "provider": "wfField_provider",
    "query": "wfField_query",
    "ranges": "wfField_ranges",
    "replace": "wfField_replace",
    "response_format": "wfField_response_format",
    "right": "wfField_right",
    "seconds": "wfField_seconds",
    "seed": "wfField_seed",
    "selector": "wfField_selector",
    "sequence_id": "wfField_sequence_id",
    "session": "wfField_session",
    "session_mode": "wfField_session_mode",
    "session_name": "wfField_session_name",
    "source": "wfField_source",
    "source_assets": "wfField_source_assets",
    "speed": "wfField_speed",
    "start": "wfField_start",
    "stop": "wfField_stop",
    "system": "wfField_system",
    "tags": "wfField_tags",
    "target_lang": "wfField_target_lang",
    "temperature": "wfField_temperature",
    "template": "wfField_template",
    "text": "wfField_text",
    "texts": "wfField_texts",
    "timeout_ms": "wfField_timeout_ms",
    "table_limit": "wfField_table_limit",
    "size": "wfField_size",
    "batches": "wfField_batches",
    "total": "wfField_total",
    "title": "wfField_title",
    #: 「等人确认」的几个格:按钮文案、超时、超时之后怎么办 —— 以及它交出的那个决定。
    "approve_label": "wfField_approve_label",
    "reject_label": "wfField_reject_label",
    "allow_note": "wfField_allow_note",
    "timeout_hours": "wfField_timeout_hours",
    "on_timeout": "wfField_on_timeout",
    "on_reject": "wfField_on_reject",
    "decision": "wfField_decision",
    "decided_by": "wfField_decided_by",
    "decided_by_id": "wfField_decided_by_id",
    "decided_at": "wfField_decided_at",
    "note": "wfField_note",
    #: 飞书那一面(「等人确认」的三格,和 4 个飞书能力节点共用同一份名字)。
    "channel": "wfField_channel",
    "bot": "wfField_feishu_bot",
    "to": "wfField_feishu_to",
    "raw_id": "wfField_feishu_raw_id",
    "raw_type": "wfField_feishu_raw_type",
    "format": "wfField_feishu_format",
    "button_label": "wfField_feishu_button_label",
    "emoji_type": "wfField_emoji_type",
    "message_id": "wfField_feishu_message_id",
    "file_key": "wfField_file_key",
    "resource_type": "wfField_resource_type",
    "reaction_id": "wfField_reaction_id",
    "size_bytes": "wfField_size_bytes",
    "chats": "wfField_chats",
    "tool_name": "wfField_tool_name",
    "top_p": "wfField_top_p",
    "track_id": "wfField_track_id",
    "url": "wfField_url",
    "url_contains": "wfField_url_contains",
    "value": "wfField_value",
    "values": "wfField_values",
    "voice": "wfField_voice",
    "wait_ms": "wfField_wait_ms",
    "width": "wfField_width",
    "grid": "wfField_grid",
    "gutter": "wfField_gutter",
    "parser": "wfField_parser",
    "workflow_id": "wfField_workflow_id",
    # 下列主要出现在输出端,也可被同名配置字段复用。
    "applied": "wfField_applied",
    "assets": "wfField_assets",
    "audio_track_id": "wfField_audio_track_id",
    "columns": "wfField_columns",
    "count": "wfField_count",
    "done": "wfField_done",
    "failed": "wfField_failed",
    "generation_id": "wfField_generation_id",
    "ids": "wfField_ids",
    "iterations": "wfField_iterations",
    "json": "wfField_json",
    "language": "wfField_language",
    "length": "wfField_length",
    "removed": "wfField_removed",
    "removed_seconds": "wfField_removed_seconds",
    "result": "wfField_result",
    "results": "wfField_results",
    "revision": "wfField_revision",
    "segments": "wfField_segments",
    "sentences": "wfField_sentences",
    "sent": "wfField_sent",
    "source_asset_id": "wfField_source_asset_id",
    "status": "wfField_status",
    "timed_text": "wfField_timed_text",
    "timeline_end": "wfField_timeline_end",
    "timeline_start": "wfField_timeline_start",
    "trimmed": "wfField_trimmed",
    "tracks": "wfField_tracks",
    "transcript_id": "wfField_transcript_id",
    "updated": "wfField_updated",
    "video_track_id": "wfField_video_track_id",
    "waited": "wfField_waited",
    "layout": "wfField_layout",
    "scene_id": "wfField_scene_id",
    "model_ids": "wfField_model_ids",
    "shot_id": "wfField_shot_id",
    "shot_ids": "wfField_shot_ids",
    "shot_count": "wfField_shot_count",
    "render": "wfField_render",
    "resolution": "wfField_resolution",
    "quality": "wfField_quality",
    "ai_label": "wfField_ai_label",
    "source_group": "wfField_source_group",
    "source_overflow": "wfField_source_overflow",
    "entity_ids": "wfField_entity_ids",
    "shot_angle": "wfField_shot_angle",
    "frame_aspect": "wfField_frame_aspect",
    "pose_as_reference": "wfField_pose_as_reference",
    "entity_id": "wfField_entity_id",
    "entities": "wfField_entities",
    "max_shots": "wfField_max_shots",
    "shot_seconds": "wfField_shot_seconds",
    "aspect": "wfField_aspect",
    "tag": "wfField_tag",
    "expressions": "wfField_expressions",
    "consent": "wfField_consent",
    "for_speech": "wfField_for_speech",
    "audio_asset_id": "wfField_audio_asset_id",
    "scope": "wfField_scope",
    "found": "wfField_found",
    "voice_engine": "wfField_voice_engine",
    "voice_id": "wfField_voice_id",
    "created": "wfField_created",
    "added": "wfField_added",
    "role": "wfField_role",
    "views": "wfField_views",
    "if_exists": "wfField_if_exists",
    "cues": "wfField_cues",
    "chunk_count": "wfField_chunk_count",
    "generated_count": "wfField_generated_count",
    "reused_count": "wfField_reused_count",
    "skipped_ranges": "wfField_skipped_ranges",
    "skipped_note": "wfField_skipped_note",
    "kept_text": "wfField_kept_text",
    "source_lang": "wfField_source_lang",
    "max_seconds": "wfField_max_seconds",
    # 自媒体分析的几个节点。
    "link": "wfField_link",
    "platform": "wfField_platform",
    "expect": "wfField_expect",
    "data": "wfField_data",
    "profile": "wfField_profile",
    "duration_unit": "wfField_duration_unit",
    "utc_offset": "wfField_utc_offset",
    "unescape_html": "wfField_unescape_html",
    "max_height": "wfField_max_height",
    "error": "wfField_error",
    "id": "wfField_id",
    "account": "wfField_account",
    "stats": "wfField_stats",
    "summary": "wfField_summary",
    "threshold": "wfField_threshold",
    "save_sheets": "wfField_save_sheets",
    "table": "wfField_table",
}


def _humanize_field_key(key: str) -> str:
    """不认识的插件字段也不直接暴露 snake_case。

    内置语义都由 _FIELD_LABELS 翻译;这里只是第三方声明不完整时的可读降级。
    """
    words = key.removeprefix("*").replace("_", " ").strip()
    return words[:1].upper() + words[1:] if words else key


def config_label(key: str, spec: dict[str, Any]) -> str:
    """这个配置字段在界面上叫什么。"""
    explicit = str(spec.get("label") or "").strip()
    return explicit or _FIELD_LABELS.get(key, "") or _humanize_field_key(key)


def field_name(key: str, spec: dict[str, Any] | None = None) -> Any:
    """报错里提到一个配置字段时,填进参数的那个名字。

    和界面上那一格**同一个名字**(config_label),而且以文案片段的形状进参数(见
    core/i18n.fragment):失败原因落库之后,读的时候和外层句子一起按读的人的语言翻。
    当场写成字的话 —— 中文字段名嵌进英文句子,或者英文键名 `max_tokens` 嵌进中文句子。
    """

    return fragment(config_label(key, spec or {}))


def node_title(node: dict[str, Any], types: dict[str, dict[str, Any]] | None = None) -> str:
    """报错里提到一个节点时叫它什么:节点的标题;没起名就是节点类型的显示名(按这次请求的语言);类型认不出(插件没装)
    就是它的 id。和画布就绪清单的节点名同一个取法(analyze.ts 的 nodeName)—— 同一个问题两边说的是同一个名字。"""

    name = node.get("name")
    #: 官方模板的图在建图那一刻才定语言,之前节点名是 {zh, en}(见 templates.localised_names)。
    if isinstance(name, dict):
        name = pick_text(name, get_current_locale())
    if isinstance(name, str) and name.strip():
        return name.strip()
    meta = (types or NODE_TYPES).get(str(node.get("type") or ""))
    label = str((meta or {}).get("label") or "").strip()
    return tr(label) if label else str(node.get("id") or "")


def layer_titles(nodes: list[Any], types: dict[str, dict[str, Any]] | None = None) -> dict[str, str]:
    """一层图里每个节点在报错里叫什么(node_title);**同一层里撞名的**(两个都没起名的「文本模板」)后面带上 id ——
    「「文本模板」引用了…,可「文本模板」没接进流程」读不出说的是哪两个。和画布 analyze.ts 的 layerDisplayNames 同一条。"""
    base = {str(node.get("id", "")): node_title(node, types) for node in nodes if isinstance(node, dict)}
    counts: dict[str, int] = {}
    for title in base.values():
        counts[title] = counts.get(title, 0) + 1
    return {node_id: f"{title}({node_id})" if counts[title] > 1 else title for node_id, title in base.items()}


def reference_label(parts: list[str], nodes: dict[str, dict[str, Any]], types: dict[str, dict[str, Any]] | None = None) -> str:
    """一条引用(按点号拆开)在一句话里怎么说:「节点的名字 · 输出的显示名 · 子路径」;根不是这一层的节点(作用域名、
    不存在的节点)就按段说。和画布的 workflowRefCatalog.look / refLabel 同一个取法(节点没起名的用 id)—— 句子里不摆 `{{…}}`。"""

    node = nodes.get(parts[0]) if parts else None
    if node is None:
        return " · ".join(parts)
    name = node.get("name")
    head = [name.strip() if isinstance(name, str) and name.strip() else str(node.get("id") or "")]
    if len(parts) > 1:
        meta = (types or NODE_TYPES).get(str(node.get("type") or "")) or {}
        output = parts[1]
        #: 按配置逐项展开的输出(`port_maps`,「输出」节点的每一项具名输出):画布上每一项是一个口,名字就是那一项的键 ——
        #: 和画布 portNames.outputPortName 同一个取法,不在前面再垫一层「对外输出」。
        mapped = {str(m.get("output")) for m in (meta.get("port_maps") or {}).values() if isinstance(m, dict) and m.get("output")}
        if output in mapped and len(parts) > 2:
            return " · ".join([*head, *parts[2:]])
        head.append(tr(output_label(output, meta)) if output in (meta.get("outputs") or ()) else output)
    return " · ".join([*head, *parts[2:]])


def available_node_types(db: Session, *, user_id: str | None = None) -> dict[str, dict[str, Any]]:
    """**这台机器上此刻可用的全部节点类型** —— 内置的加上插件的。

    收敛成一个函数,是因为它此前被组装了两次:接口层一次(内置 + 插件 + 翻译 + 排序),
    AI 编排里一次(**只有内置,什么都没有**)。于是同一句"可用节点类型"在两条路上含义不同:

    - 模型不知道插件节点存在 —— 而 `plugin_node_types` 存在的全部意义就是让插件节点
      "和内置节点没有区别";
    - 更糟的是校验:AI 编排调 `validate_graph` 时不带 `extra_types`,而提示词又要求模型
      "保留用户没让你改的部分",于是图里原样留着的那个插件节点被判成未知类型,报出
      **「该插件未安装或未启用」** —— 插件明明装着、开着,画布上跑得好好的,而用户会照着
      这句话去插件页找问题。

    `db` 是必需的:装了什么插件是**用户机器上的事实**,不是这份代码的常量(见 plugins/nodes)。
    """

    return {**NODE_TYPES, **plugins_nodes.plugin_node_types(db, user_id)}


def output_label(key: str, node_spec: dict[str, Any]) -> str:
    """输出接点的显示名;英文 key 本身仍是连线与序列化契约。"""
    declared = node_spec.get("output_labels")
    explicit = str(declared.get(key) or "").strip() if isinstance(declared, dict) else ""
    canonical = key.removeprefix("*")
    return explicit or _FIELD_LABELS.get(canonical, "") or _humanize_field_key(key)


#: 一个配置字段**装的是什么东西** —— 素材?时间线?还是随便什么值。
#:
#: 界面靠它决定给不给素材选择器、画不画缩略图、连线时类型对不对得上。此前这张表是**前端
#: 自己抄的一份**(features/workflows/analyze.ts 的 INPUT_TYPES),于是:
#:
#:   · 「素材」节点本身就漏了 —— 它整个存在的意义就是指向一份素材,却拿不到素材选择器,
#:     用户只能手打一串十六进制;
#:   · 插件节点**永远**不可能被那张表覆盖,它们是运行时才知道的;
#:   · 新加一种节点,忘了改前端那张表不会报错,只是安静地少了选择器和校验。
#:
#: 所以改成**按字段名推**,而不是逐个登记:沿用 asset_id / sequence_id 这套既有命名的新节点
#: 自动就有这些能力,不需要谁记得去补一张表。要覆盖的话在 spec 里显式写 data_type。
_DATA_TYPE_BY_NAME = (
    ("asset_ids", "asset"),
    ("asset_id", "asset"),
    ("sequence_id", "sequence"),
    # 场景卡(分镜)。画板把上游的场景接进来时,靠它判断这一格能不能接到那个字段上。
    ("scene_id", "scene"),
)

#: 字段装的是**另一个系统里的编号**:ComfyUI 的任务号、网盘的 fs_id、对象存储的对象路径、翻页游标。
#: 它指向的东西不在这个工作区里,创作者既写不出也认不出 —— 值从上游接(列清单、跑工作流的那一步交出来的),
#: 或者由智能体从上一次调用里抄。命名推不出来(`prompt_id` 和 `project_id` 长得一样),所以只认声明:
#: 内置节点写 `"data_type": "external_id"`,插件在 input_schema 里写 `"format": "external_id"`(见 plugins.nodes)。
#: 画板据此判一个工具是不是「按编号去外面取东西」(boards.transforms 的 `external_id`);选择器棘轮据此知道
#: 这个 `*_id` 不是工作区里的实体(tests/test_entity_fields_have_a_picker)。
EXTERNAL_ID = "external_id"


def config_media(spec: Any) -> tuple[str, ...]:
    """这个素材字段收哪几种素材(`"media"`:一种写字符串,几种写列表);没声明就是空 —— 哪种都收。

    素材选择器只列这几种,画板上只有这几种格子接得上(boards.tools.bindable_kinds)。此前「素材转写」
    没声明,画板格子上写着「接图片、视频或音频」,而转写只吃有声音的那两种。
    """
    return declared_media(spec.get("media") if isinstance(spec, dict) else None)


def config_entity_kinds(spec: Any) -> tuple[str, ...]:
    """这个资产字段收哪几种资产:选项来源点名了种类(`entities.character`)就只收那一种;没点名是哪种都收。

    和素材字段的 `media` 同一个意思:下拉只列这一种,画板上也只有这一种资产格有这项能力(「生成表情」只挂在
    人物上,场景、道具没有表情 —— boards.transforms.host_entity_kinds)。
    """
    source = str(spec.get("options_from") or "") if isinstance(spec, dict) else ""
    prefix = "entities."
    return (source[len(prefix):],) if source.startswith(prefix) else ()


def config_data_type(key: str, spec: dict[str, Any]) -> str:
    """这个配置字段装的是什么。推不出来就返回空串(界面按"随便什么值"处理)。"""
    explicit = str(spec.get("data_type") or "").strip()
    if explicit:
        return explicit
    for name, data_type in _DATA_TYPE_BY_NAME:
        if key == name or key.endswith(f"_{name}"):
            return data_type
    return ""


_OUTPUT_DATA_TYPES = {
    "applied": "number",
    "count": "number",
    "dropped": "number",
    "duration": "number",
    "iterations": "number",
    "json": "json",
    "length": "number",
    "removed": "number",
    "revision": "number",
    "status": "number",
    "text": "text",
    "timeline_end": "number",
    "timeline_start": "number",
    "trimmed": "number",
    "waited": "number",
}
#: `scene`:一个 3D 场景的 id(「按文字搭 3D 场景」交出的那个)—— 画板据此把它落成一格 3D 场景格。
_WORKFLOW_DATA_TYPES = frozenset({"text", "asset", "sequence", "scene", "number", "json", "any"})


def output_data_type(key: str, node_spec: dict[str, Any]) -> str:
    """Return the declared semantic type for one node output, always with an ``any`` fallback."""

    declared = node_spec.get("output_types")
    if isinstance(declared, dict):
        explicit = str(declared.get(key) or "").strip()
        if explicit in _WORKFLOW_DATA_TYPES:
            return explicit
    if key == "asset_id" or key.endswith("_asset_id"):
        return "asset"
    if key == "sequence_id" or key.endswith("_sequence_id"):
        return "sequence"
    return _OUTPUT_DATA_TYPES.get(key, "any")


#: 节点能在哪些地方用:`"surfaces": ["workflow", "board"]` 的节点同时是创意画板上内容格的一项能力(吃素材 / 文字 /
#: 3D 场景的,挂在那几种格子上)或空格子的一种填法(凭空产出素材的)—— 见 boards.producers 和 boards.transforms,
#: 注册表**从这份声明里读**,挂在哪也按字段声明推,不在画板那边另列一张表。没写就只在工作流里。
#:
#: **声明了也要过一道规矩:画板上只有内容变换**(boards.transforms.content_transform_gap,ADR 0021 修订)——
#: 吃画板上的内容(素材 / 文字 / 3D 场景)或凭空产出素材,交出画板摆得下的内容(素材,或点名落板的文字),
#: 不在 WIRING_CATEGORIES 里,必填字段没有只有工程师看得懂的(映射、原始 JSON、代码)。声明了却过不了的,
#: 棘轮当场报出来,注册表也不收。不上画板的还有:llm / ai_generate / synthesize_speech 和画板内置的写字、
#: 生成、念重复;timeline_* / publish 副作用太大(ADR 0021 决定 3)。
#:
#: `"board_outputs"`:上了画板的节点,哪几个输出落成画布上的新格子(缺省是全部)。一个节点在工作流里
#: 交出的东西有一半是给下游连线用的(字数、状态码、引擎名、输入素材的 id),摊在画板上全是噪音 ——
#: 视频转 GIF 还会把**输入**那段视频原样再摆一格出来。文字输出只有在这里**点了名**才算这个节点的产出
#: (一段转写 vs 一行状态摘要,光看类型分不开)。
#:
#: `"board_group"` / `"board_description"`:它按吃的是什么内容归哪一组(词表见 boards.transforms.BOARD_GROUPS,
#: 能力图标认不出时的兜底)、一句给创作者看的说明(i18n key,能力面板上那一句)。工作流的节点说明是写给
#: 搭流程的人的(输出口、`{{…}}` 引用),画板上不照搬。
#:
#: **指向某样东西的字段给选择器,不给文本框**(棘轮 test_entity_fields_have_a_picker):场景、镜头、项目、
#: 时间线、轨道、账号、连接、工作流……值是一个 id,让人去别处抄一串十六进制回来是这张表的失职。
#: 清单从哪来写在声明里 —— `options_from`(后端 field_options 现查,`depends_on` 的值作为 parent 带上)、
#: `options`(闭集)、`editor`(专用控件),素材字段由 data_type 给素材选择器。模板字段挂了选择器仍然能写
#: `{{上游.输出}}`:表单在工作流里对模板字段收「选一项,或一段引用」(见 nodeForms/NodeConfigForm)。
#:
#: `"sole_option_default": True`:**留空 = 清单里只有一项时用那一项**,多于一项时运行时不猜、报出来。
#: 是默认而不是预选:表单不替人把它写进配置(父字段常常是上游接进来的,那一刻清单还不知道),只把它
#: 显示成当前值;真正做决定的是运行时的同一条规矩(插件连接的 resolve_instance、渲白模的镜头)。
#:
#: `"one_of": "<组名>"`:**同组的字段恰好填一个**(浏览器上传的素材 / 本机路径)。运行前校验在这里报
#: 「都填了」和「都没填」;表单里一格填了,同组其余的就收起来,从源头上填不出两个;就绪检查同一条规矩
#: (见 nodeForms/fieldActivation)。接了上游(数据边)或写了 `{{…}}` 引用都算填了。
#:
#: **前面是引用、后面是兜底**可以:同组按声明的顺序,最后一个填了的之前,填了的每一格都是整格一条引用
#: (`{{上游.值}}`)或接了数据边 —— 运行时按顺序取第一个非空的值(点击、等待、按名字找资产的执行器都这么取),
#: 上游给空就落到兜底那一格。执行器不按顺序取、两样都给就报错的组(浏览器上传的素材 / 路径,见
#: host_files.upload_source)在字段上写 `"one_of_strict": True`:那一组照旧恰好填一个。
#:
#: `"spends"`(必填,True/False,ADR 0047):这个节点会不会用到**某人的** AI 供应商连接或插件连接 —— 花他的钥匙和额度。
#: 运行前检查据此判「这一版要不要跑的人担保」(engine.start_workflow_job);判的是节点类型,所以是保守的:配音节点
#: 选了免费的内置引擎也算。执行时那道闸(domain/authority.ensure_vouched_to_spend)只在真解析到连接的那一刻拦,
#: 是兜底。插件节点(`plugin.` 开头)一律算。私有发布账号、浏览器档案、本机文件不归这一格管(那是 §3.8 的闸)。
NODE_TYPES: dict[str, NodeSpec] = {
    "start": {
        "external": False,
        "spends": False,
        "category": "wfCat_flow",
        "label": "wfNode_start",
        "description": "wfNode_start_desc",
        "config": {
            #: 一行一个参数:名字 → 默认值。面板上用开始节点专用的控件(名字、默认值、「必填」开关 —— 前端
            #: StartParamsField),它同时编辑 `required_list` 点名的那一格:必填是**那一行自己的**,改名、删行时跟着走。
            "params": {
                "type": "object",
                "editor": "start_params",
                "required_list": "required_params",
                "options_map": "param_options",
                "description": "wfNode_start_params",
            },
            #: 哪几个参数**跑之前必须有值**:params 里参数名的**列表**,按参数的顺序(保存时规范化,见
            #: normalization.canonicalize_start_params)。运行前校验按它查(连同这次运行传进来的值,见
            #: graph_rules.with_run_params):空着就当场拒,说清是哪一个。官方模板里要用户自己填的商品名、卖点、主题
            #: 都点名在这里 —— 空着跑的话,模型对着空白写脚本,后面的付费生成照样扣费。
            #: 此前是一格逗号分隔的字:同一个名字写两遍,参数改名、删行之后它不跟着变。旧形状由迁移和图升级改成列表
            #: (graph_upgrade.start_required_params_become_a_list)。`edited_by`:不单独出一格,由参数那一格的控件编辑。
            "required_params": {"type": "list", "edited_by": "params", "description": "wfNode_start_required_params"},
            #: 哪几个参数**只能从几项里选**:参数名 → 选项列表(值、标签、一句说明;选它要什么前置条件 `requires`,
            #: 和模板库前置条件同一个检查键,见 template_requirements.CHECKS)。面板上那一行的默认值栏是下拉;
            #: 运行前值不在选项里就拦,选中的那一项没备好也拦(engine._check_chosen_options)。没声明的参数照旧自由输入。
            "param_options": {"type": "object", "edited_by": "params", "description": "wfNode_start_param_options"},
        },
        "outputs": ["*params"],
    },
    "llm": {
        "external": False,
        "spends": True,
        "category": "wfCat_ai",
        "label": "wfNode_llm",
        "description": "wfNode_llm_desc",
        "config": {
            "prompt": {"type": "template", "required": True, "description": "wfNode_llm_prompt"},
            "system": {"type": "template"},
            "preset": {
                "type": "string",
                "description": "wfNode_llm_preset",
                "options": ["precise", "balanced", "creative"],
            },
            "profile_id": {"type": "string", "description": "wfNode_llm_profile_id", "options_from": "chat_connections"},
            "model": {"type": "string", "description": "wfNode_llm_model", "depends_on": "profile_id", "options_from": "chat_models", "allow_custom": True},
            "temperature": {"advanced": True, "type": "number", "description": "wfNode_llm_temperature"},
            "top_p": {"advanced": True, "type": "number", "description": "wfNode_llm_top_p"},
            "max_tokens": {"advanced": True, "type": "number", "description": "wfNode_llm_max_tokens"},
            "frequency_penalty": {"advanced": True, "type": "number", "description": "wfNode_llm_frequency_penalty"},
            "presence_penalty": {"advanced": True, "type": "number", "description": "wfNode_llm_presence_penalty"},
            "seed": {"advanced": True, "type": "number", "description": "wfNode_llm_seed"},
            "stop": {"advanced": True, "type": "template", "description": "wfNode_llm_stop"},
            #: 让模型**看着图**回答:这几张图和提示词一起发过去(多模态消息里的 image_url)。此前没有这一格,
            #: 在提示词里写 `{{画图.asset_id}}` 送过去的只是一串素材编号,模型从没见过那张图。
            #: `editor: "asset_grid"`:紧凑的图片格子(前端 AssetGridField)——挑、拖排序、直接传,不是手填引用;
            #: 值照旧是逗号分隔的素材 id 串,也能接上游(`{{…}}`)。顺序就是发给模型的顺序。
            #:
            #: `ref_assets_from`:这几格里 `{{…}}` **引用到的**图片素材自动并进这一格(见 binding.with_referenced_assets)
            #: ——「引用即发送」。提示词里点名要模型看的那张图,不因为没在这一格里再挑一遍就不发给它;
            #: 推导在运行时做,所以配置里从没同步过 id 的老图照旧看得到图。
            "image_asset_ids": {
                "type": "template",
                "media": ["image"],
                "editor": "asset_grid",
                "ref_assets_from": ["prompt", "system"],
                "description": "wfNode_llm_image_asset_ids",
            },
            #: 自动并进来的那几张图里,用户**点名不要**的:一条一个 —— 引用路径(`图.asset_id`)或素材 id。
            #: 上面那一格的格子上删掉一张自动来的图就写这里(前端 AssetGridField);运行时的取图认它,
            #: 所以「删掉」就是删掉,下一轮不会又塞回来。由 `image_asset_ids` 那一格的控件一起编辑
            #: (声明 `edited_by`:不单独出一格,也不能接上游 —— 它不是给模型看的东西,是一份记账)。
            #: 命名约定:排除清单永远是 `<那一格>_excluded`,前后端各推一次,不另立一张表。
            "image_asset_ids_excluded": {
                "type": "list",
                "edited_by": "image_asset_ids",
                "label": "wfField_image_asset_ids_excluded",
                "description": "wfNode_llm_image_asset_ids_excluded",
            },
            #: **输出格式和 Schema 不标 advanced。** 「要一份 JSON、下游按字段取」是这个节点在做的事,不是微调:
            #: 藏在高级里时维护者翻了一圈以为大模型节点没有 JSON 模式。Schema 的名字和严格与否才是微调。
            "response_format": {
                "type": "string",
                "description": "wfNode_llm_response_format",
                "options": ["text", "json_object", "json_schema"],
            },
            "json_schema_name": {"advanced": True, "type": "template", "description": "wfNode_llm_json_schema_name"},
            "json_schema": {"type": "object", "description": "wfNode_llm_json_schema"},
            "json_schema_strict": {"advanced": True,
                "type": "string",
                "description": "wfNode_llm_json_schema_strict",
                "options": ["true", "false"],
            },
            #: 交回的 JSON 里这个数组要和上游那个数组一样多(布景台对齐分镜的镜数),少了让模型补齐(见 executors/ai)。
            "json_match_field": {"advanced": True, "type": "template", "label": "wfField_json_match_field", "description": "wfNode_llm_json_match_field"},
            "json_match_items": {"advanced": True, "type": "template", "label": "wfField_json_match_items", "description": "wfNode_llm_json_match_items"},
        },
        #: `response_format_used`:这一轮**实际**跑在哪一档(json_schema / json_object / text)。
        #: 配置上写着 json_schema 不等于它生效了 —— 端点可能已查证不支持、可能当场 400、
        #: 也可能在这一档下返回空正文,三种情况都会降级。降级本身是对的,坏的是它一声不吭:
        #: 那时模型只是"看过一份贴在提示词里的 Schema",没有任何东西强制它遵守。
        "outputs": ["text", "json", "response_format_used"],
        "output_labels": {"response_format_used": "wfOut_response_format_used"},
        #: 输出的结构写在哪一格配置里(那一格是一份 JSON Schema):`json` 长什么样由 `json_schema` 说。
        #: 引用它的地方(具名输出、入参……)据此列出 `{{节点.json.字段}}` 让人挑,而不是只能挑整个 `json`、
        #: 再手敲子路径。界面只读这份声明,不按节点类型认(见前端 workflows/workflowRefCatalog)。
        "output_schema_from": {"json": "json_schema"},
    },
    #: 口播按时长收紧(见 executors/ai.fit_narration):脚本之后量一遍每段念出来要多久,超了的交回给模型改短。
    "fit_narration": {
        "external": False,
        "spends": True,
        "category": "wfCat_ai",
        "label": "wfNode_fit_narration",
        "description": "wfNode_fit_narration_desc",
        "config": {
            "items": {"type": "template", "required": True, "label": "wfField_fit_items", "description": "wfNode_fit_narration_items"},
            "text_field": {"advanced": True, "type": "template", "default": "narration", "description": "wfNode_fit_narration_text_field"},
            "seconds_field": {"advanced": True, "type": "template", "default": "seconds", "description": "wfNode_fit_narration_seconds_field"},
            #: 每一段一样长时直接给秒数(带货口播「每一拍动起来」:每拍就是视频模型一段的长度,脚本里不另写各拍的时长)。
            #: 填了就按它量每一段,不读 seconds_field。
            "seconds": {"advanced": True, "type": "number", "description": "wfNode_fit_narration_seconds"},
            "profile_id": {"type": "string", "description": "wfNode_llm_profile_id", "options_from": "chat_connections"},
            "model": {"type": "string", "description": "wfNode_llm_model", "depends_on": "profile_id", "options_from": "chat_models", "allow_custom": True},
            "max_rewrites": {"advanced": True, "type": "number", "default": 2, "description": "wfNode_fit_narration_max_rewrites"},
            #: 几段加起来最多多长:超了从中间去掉几段(第一段、最后一段留着)。段数就是付费次数(带货口播每拍一张图、
            #: 动起来再加一段视频),不能只写在提示词里(见 executors/ai.fit_narration)。
            "max_total_seconds": {"advanced": True, "type": "number", "description": "wfNode_fit_narration_max_total_seconds"},
            "reserved_text": {"advanced": True, "type": "template", "description": "wfNode_fit_narration_reserved_text"},
        },
        "outputs": ["items", "rewritten", "over", "dropped", "note"],
        "output_types": {"items": "json", "rewritten": "number", "over": "json", "dropped": "json", "note": "text"},
        "output_labels": {"note": "wfOut_fit_note", "dropped": "wfOut_fit_dropped"},
    },
    "plugin_tool": {
        "external": True,
        "spends": True,
        "category": "wfCat_plugin",
        "label": "wfNode_plugin_tool",
        "description": "wfNode_plugin_tool_desc",
        "config": {
            "plugin_id": {"type": "string", "required": True, "options_from": "plugin_packages"},
            "tool_name": {"type": "string", "required": True, "depends_on": "plugin_id", "options_from": "plugin_tools"},
            # 同一个插件可以接多个连接;留空且只有一个可用连接时自动用它(plugins.nodes.resolve_instance)。
            "instance_id": {"advanced": True, "type": "string", "description": "wfNode_plugin_tool_instance_id",
                            "depends_on": "plugin_id", "options_from": "plugin_instances", "sole_option_default": True},
            "input": {"type": "object", "description": "wfNode_plugin_tool_input"},
        },
        "outputs": ["output"],
    },
    "transcribe_asset": {
        "external": False,
        "spends": True,
        "surfaces": ["workflow", "board"],
        "board_outputs": ["text"],
        "board_group": "audio", "board_description": "wfNode_transcribe_asset_board",
        "category": "wfCat_audio",
        "label": "wfNode_transcribe_asset",
        "description": "wfNode_transcribe_asset_desc",
        "config": {
            "asset_id": {"type": "template", "required": True, "media": ["audio", "video"],
                         "description": "wfNode_transcribe_asset_asset_id"},
            #: 转写提供方(ADR 0032):本机引擎和插件连接并列,空 = 按运行者的默认。
            "engine": {
                "type": "string",
                "description": "wfNode_transcribe_asset_engine",
                "options_from": "providers.transcription",
            },
        },
        "outputs": ["text", "timed_text", "segments", "sentences", "language", "transcript_id", "duration"],
        "output_types": {"segments": "json", "sentences": "json", "duration": "number"},
    },
    #: 画板上的时间线格导出也跑这一个(内置产出者 `sequence_export`,见 boards.producers):时间线由格子给,
    #: 分辨率 / 画质 / 「AI 生成」标识读的是这同一份字段声明,和剪辑页导出同一组取值(render.EXPORT_*)。
    "export_sequence": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_export_sequence",
        "description": "wfNode_export_sequence_desc",
        "output_media": {"asset_id": "video"},
        "config": {
            "sequence_id": {"type": "template", "required": True, "options_from": "sequences"},
            "resolution": {"type": "string", "default": "original", "options": list(EXPORT_RESOLUTIONS),
                           "description": "wfNode_export_sequence_resolution"},
            "quality": {"type": "string", "default": "standard", "options": list(EXPORT_QUALITIES),
                        "description": "wfNode_export_sequence_quality"},
            "ai_label": {"type": "string", "default": "no", "options": ["yes", "no"],
                         "description": "wfNode_export_sequence_ai_label"},
        },
        "outputs": ["asset_id"],
    },
    "note_search": {
        "external": False,
        "spends": False,
        "category": "wfCat_knowledge", "label": "wfNode_note_search", "description": "wfNode_note_search_desc",
        "config": {"query": {"type": "template"}, "limit": {"type": "number", "default": 10},
                   "offset": {"type": "number", "default": 0, "advanced": True}},
        "outputs": ["notes", "ids", "count", "has_more", "text"],
        "output_types": {"notes": "json", "ids": "json", "count": "number", "has_more": "json", "text": "text"},
    },
    "note_read": {
        "external": False,
        "spends": False,
        "category": "wfCat_knowledge", "label": "wfNode_note_read", "description": "wfNode_note_read_desc",
        # 两个字段不分档(见 tests/test_advanced_split_is_sane.py):藏起唯一的可选项,
        # 省下的空间抵不上多出来的那一次点击。
        #: note_id 用笔记选择器挑(也能填上游的 `{{…}}`)—— 控件由声明点名,见 config_editor。
        "config": {"note_id": {"type": "template", "required": True, "editor": "note_ref"},
                   "revision": {"type": "number"}},
        "outputs": ["note_id", "title", "text", "markdown", "tags", "revision", "citation_url"],
        "output_types": {"note_id": "text", "text": "text", "markdown": "text", "tags": "json", "revision": "number"},
    },
    "note_create": {
        "external": False,
        "spends": False,
        "category": "wfCat_knowledge", "label": "wfNode_note_create", "description": "wfNode_note_create_desc",
        "config": {"title": {"type": "template", "required": True},
                   "markdown": {"type": "template", "required": True}, "tags": {"type": "template", "advanced": True}},
        "outputs": ["note_id", "title", "revision", "citation_url"],
        "output_types": {"note_id": "text", "revision": "number"},
    },
    "asset": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_asset",
        "description": "wfNode_asset_desc",
        "config": {"asset_id": {"type": "template", "required": True}},
        "outputs": ["asset_id", "name", "kind", "duration", "width", "height", "fps"],
        "output_types": {"duration": "number", "width": "number", "height": "number", "fps": "number"},
    },
    #: 从链接下载一条视频 / 音频进素材库 —— 和素材库「从链接导入」同一个任务(assets.from_url,yt-dlp)。
    #: 需要登录才下得到的(抖音、会员视频)借浏览器池档案的登录态;只借这一次,下完就关。
    "import_url": {
        "external": True,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_import_url",
        "description": "wfNode_import_url_desc",
        "config": {
            "url": {"type": "template", "required": True, "description": "wfNode_import_url_url"},
            "kind": {"type": "string", "options": ["video", "audio"], "default": "video",
                     "description": "wfNode_import_url_kind"},
            "profile_id": {"type": "string", "options_from": "browser_profiles", "label": "wfField_browser_profile",
                           "description": "wfNode_import_url_profile_id"},
            "max_height": {"advanced": True, "type": "number", "default": 1080, "description": "wfNode_import_url_max_height"},
            "fail_on_error": {"advanced": True, "type": "string", "options": ["yes", "no"], "default": "yes",
                              "label": "wfField_download_fail_on_error", "description": "wfNode_import_url_fail_on_error"},
        },
        "outputs": ["asset_id", "name", "error"],
        "output_types": {"name": "text", "error": "text"},
    },
    "inspect_sequence": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_inspect_sequence",
        "description": "wfNode_inspect_sequence_desc",
        "config": {"sequence_id": {"type": "template", "required": True, "options_from": "sequences"}},
        "outputs": ["sequence_id", "revision", "tracks", "duration", "video_track_id", "audio_track_id"],
    },
    "timeline_append": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_timeline_append",
        "description": "wfNode_timeline_append_desc",
        "config": {
            "sequence_id": {"type": "template", "required": True, "options_from": "sequences", "description": "wfNode_timeline_append_sequence_id"},
            "asset_id": {"type": "template", "required": True, "description": "wfNode_timeline_append_asset_id"},
            "track_id": {"advanced": True, "type": "template", "depends_on": "sequence_id", "options_from": "sequence_tracks",
                         "description": "wfNode_timeline_append_track_id"},
            "start": {"advanced": True, "type": "number", "description": "wfNode_timeline_append_start"},
            "end": {"advanced": True, "type": "number", "description": "wfNode_timeline_append_end"},
            "at": {"advanced": True, "type": "number", "description": "wfNode_timeline_append_at"},
            "max_duration": {"advanced": True, "type": "number", "description": "wfNode_timeline_append_max_duration"},
            #: 加速到上限仍放不下时:默认让它超出去(超出多少看 timeline_end);选 yes 就把尾巴裁掉,裁了几秒交在 trimmed。
            "trim_overflow": {
                "advanced": True,
                "type": "string",
                "default": "no",
                "options": ["yes", "no"],
                "description": "wfNode_timeline_append_trim_overflow",
            },
        },
        #: duration 是这一段在时间线上**实际**占几秒(timeline_end − timeline_start):素材比截取范围短时出点被夹到
        #: 素材末尾,比计划的短 —— 下游按它定旁白最长多久、字幕裁到哪,不按计划里写的秒数。
        "outputs": ["clip_id", "timeline_start", "timeline_end", "duration", "trimmed", "sequence_id"],
    },
    #: 铺一首配乐(sequences.background_music):一条「配乐」轨、从头铺到现有内容末尾、按出点截不加速、
    #: 整体压低 + 闪避 + 淡入淡出。再铺一次换掉原来那首。放在内容铺好之后、导出之前。
    "timeline_background_music": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_timeline_background_music",
        "description": "wfNode_timeline_background_music_desc",
        "config": {
            "sequence_id": {"type": "template", "required": True, "options_from": "sequences",
                            "description": "wfNode_timeline_background_music_sequence_id"},
            "asset_id": {"type": "template", "required": True, "description": "wfNode_timeline_background_music_asset_id"},
            "gain": {"advanced": True, "type": "number", "description": "wfNode_timeline_background_music_gain"},
            "fade_in": {"advanced": True, "type": "number", "description": "wfNode_timeline_background_music_fade_in"},
            "fade_out": {"advanced": True, "type": "number", "description": "wfNode_timeline_background_music_fade_out"},
        },
        "outputs": ["clip_ids", "track_id", "duration", "sequence_id"],
    },
    "timeline_add_track": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_timeline_add_track",
        "description": "wfNode_timeline_add_track_desc",
        "config": {
            "sequence_id": {"type": "template", "required": True, "options_from": "sequences"},
            "kind": {
                "type": "string",
                "required": True,
                "description": "wfNode_timeline_add_track_kind",
                "options": ["video", "audio", "subtitle"],
            },
        },
        "outputs": ["track_id", "sequence_id"],
    },
    "timeline_clear": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_timeline_clear",
        "description": "wfNode_timeline_clear_desc",
        "config": {"sequence_id": {"type": "template", "required": True, "options_from": "sequences"}},
        "outputs": ["removed", "sequence_id"],
    },
    "timeline_cut_ranges": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_timeline_cut_ranges",
        "description": "wfNode_timeline_cut_ranges_desc",
        "config": {
            "sequence_id": {"type": "template", "required": True, "options_from": "sequences"},
            #: 片段属于上面那条时间线:换了时间线,旧片段就该清掉(编辑器按 depends_on 清),否则跑到这一步才说
            #: 「片段不在这条时间线上」。没有选项源 —— 片段是同一次运行里上游刚放上去的,只该从上游接。
            "clip_id": {"type": "template", "required": True, "depends_on": "sequence_id",
                        "description": "wfNode_timeline_cut_ranges_clip_id"},
            "ranges": {
                "type": "template",
                "required": True,
                "description": "wfNode_timeline_cut_ranges_ranges",
            },
            "min_confidence": {
                "advanced": True,
                "type": "number",
                "description": "wfNode_timeline_cut_ranges_min_confidence",
            },
            "max_removal_ratio": {
                "advanced": True,
                "type": "number",
                "description": "wfNode_timeline_cut_ranges_max_removal_ratio",
            },
            #: 给了逐字稿段落(转写节点的 segments),就顺手交出删完之后剩下的原话(kept_text)。
            "segments": {
                "advanced": True,
                "type": "template",
                "description": "wfNode_timeline_cut_ranges_segments",
            },
        },
        "outputs": ["removed", "removed_seconds", "ranges", "skipped_ranges", "skipped_note", "kept_text",
                    "sequence_id", "revision"],
        "output_types": {"removed": "number", "removed_seconds": "number", "ranges": "json", "skipped_ranges": "json",
                         "revision": "number"},
    },
    "edit_timeline": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_edit_timeline",
        "description": "wfNode_edit_timeline_desc",
        "config": {
            "sequence_id": {"type": "template", "required": True, "options_from": "sequences"},
            "operations": {
                "type": "template",
                "required": True,
                #: 算子清单**现算**(EDIT_OP_KINDS 是序列域的产地),所以这里存 key + 参数,
                #: 出口按语言把句子组装出来 —— 加一种算子时两种语言同时跟着变。
                "description": "wfNode_edit_timeline_operations",
                "description_params": {"kinds": "、".join(EDIT_OP_KINDS)},
            },
        },
        "outputs": ["applied", "sequence_id", "revision"],
    },
    "ai_generate": {
        "external": False,
        "spends": True,
        "category": "wfCat_ai",
        "label": "wfNode_ai_generate",
        "description": "wfNode_ai_generate_desc",
        "config": {
            # 连接身份随模型一起存；同一 vendor/model 可以存在于多条端点，二元组不再唯一。
            "provider_profile_id": {"type": "string"},
            "provider": {"type": "string", "required": True},
            "model": {"type": "string", "required": True, "depends_on": "provider"},
            "kind": {"type": "string", "required": True, "description": "wfNode_ai_generate_kind", "options": ["image", "video", "audio"]},
            #: **不标必填。** 提示词要不要写是模型说的(描述符的 `prompt`:放大工作流不收、视频配声可以不写),
            #: 由生成漏斗按描述符判;这里标必填的话,不收提示词的模型永远过不了运行前校验。界面按选中的
            #: 模型把它标成必填 / 可选 / 藏起来(见前端 WorkflowsView 与 analyze)。
            "prompt": {"type": "template"},
            # 下面三项执行器一直支持,却没在这里声明 —— 于是编辑器渲染不出输入框、AI 助手也不知道
            # 它们存在,工作流里生成不出竖屏视频这类最常见的诉求。声明即接口。
            "negative_prompt": {"advanced": True, "type": "template", "description": "wfNode_ai_generate_negative_prompt"},
            #: `entry_labels`:这一格里**每一项叫什么**从哪里取。引用写在某一项里时,画布上那一项自己是一个输入口 ——
            #: 口的名字和检查器里那一格是同一个(「画面比例」),不是键名 `aspect_ratio`。名字按界面语言在前端取,
            #: 和检查器同一处(features/workflows/portNames 的 ENTRY_NAMES;声明了它不认识的来源,前端的棘轮会红)。
            "parameters": {
                "type": "object",
                "description": "wfNode_ai_generate_parameters",
                "description_params": _generation_parameters_help(),
                "entry_labels": "generation_parameters",
            },
            # **不标 advanced。** 它是图生视频/参考生视频的唯一入口 —— 藏进高级等于把一整类
            # 用法藏起来,而判据的第二条正是"它是不是这个节点在做的事"。
            #: 值是**行的列表**,每行 `素材:角色`;某一行可以是一整串引用(一组这样的行)。
            #: 每一行叫它的角色(「首帧」「参考图」),和检查器里按角色一行一格同一个名字 —— 不是行号 `0`。
            #:
            #: `ref_assets_from` / `ref_assets_role` / `ref_assets_gate`:**提示词里引用到的图以「参考图」
            #: 并进这一格**(ADR 0067 同一个语义,唯一实现在 binding.with_referenced_assets;
            #: 守着这句话的是 tests/test_ai_generate_sees_referenced_images.py)。
            #: 和大模型节点那一笔**形状相同、多一道闸**:那边并进 `image_asset_ids` 只是"多带一张图",
            #: 这一格是"以什么角色发",而角色由模型能力决定 —— 塞给一个不收参考图的模型,换来的是
            #: 一次提交期报错或者一次白花钱的生成。所以 `ref_assets_gate` 点名能力闸,不收就不并。
            #: 默认角色是「参考图」,但**删得掉、也改得动**(见 `source_assets_excluded` / `source_assets_roles`),
            #: 而且推导只在运行时、不写回库 —— 老图一个字节都不用改。
            "source_assets": {
                "type": "template",
                "lines": True,
                "ref_assets_from": ["prompt"],
                "ref_assets_role": "reference_image",
                "ref_assets_gate": "generation_source_role",
                "description": "wfNode_ai_generate_source_assets",
                "description_params": _source_assets_help(),
                "entry_labels": "source_roles",
                #: `editor: "asset_grid"`:和大模型节点的「要模型看的图片」是**同一个控件**
                #: (frontend/src/features/nodeForms/AssetGridField.tsx)—— 上传格 + 素材库格 + 一格一份缩略图,
                #: 引用来的那些单独一行。此前这一格是检查器自绘的「按角色一行两条下拉」:同一件事两套长相。
                #: **值编码由声明决定**:这里有 `lines` + `entry_labels: "source_roles"`,所以写回去的仍是一行
                #: 一条 `素材id:角色`;大模型那一格没有这两样,存的是逗号分隔的素材 id 串(见 AssetGridField)。
                "editor": "asset_grid",
            },
            #: 自动并进来的那几份素材里,用户**点名不要**的:一条一个引用路径(`图.asset_id`)或素材 id。
            #: 和上面那一格配的排除清单(命名约定照大模型节点那一笔:`<那一格>_excluded`,一条一个引用路径)。
            #: 由「输入素材」那一格的控件一起编辑(声明 `edited_by`:不单独出一格,也不能接上游 ——
            #: 它不是给模型看的东西,是一份记账)。
            "source_assets_excluded": {
                "type": "list",
                "edited_by": "source_assets",
                "label": "wfField_source_assets_excluded",
                "description": "wfNode_ai_generate_source_assets_excluded",
            },
            #: 自动并进来的那几份素材,用户把**角色**改成了什么:一条一个 `引用路径:角色`。
            #: 没记在这里的就是默认角色(「参考图」)。角色不同结果不同(首帧是"从这张图动起来"、
            #: 参考图是"照这个风格来"),所以用户改过的那个选择要留下来、下一轮照它发。
            #: 同样由「输入素材」那一格的控件一起编辑,不是给模型看的东西。
            "source_assets_roles": {
                "type": "list",
                "edited_by": "source_assets",
                "label": "wfField_source_assets_roles",
                "description": "wfNode_ai_generate_source_assets_roles",
            },
            #: 首尾帧组和参考素材组互斥时用哪一组(见 generation_catalog.SOURCE_GROUPS)。
            #: 允许手填:整片流程里是逐镜决定的,值来自上游(`{{…}}`)。
            #: 要几比几(ADR 0094):**画幅,不是某个模型的尺寸** —— 生成漏斗按选中的模型翻成它认的那一格(画幅选项、尺寸表、
            #: ComfyUI 工作流里的 aspect_ratio 输入),视频的首帧、尾帧也按它摆正。模板建图时写死在 `parameters` 里的尺寸
            #: 一换模型就清掉了,这一格是节点自己的,换模型不丢。参数里写明了尺寸 / 画幅的以写明的为准。
            "frame_aspect": {
                "type": "string", "options": ["16:9", "9:16", "1:1", "4:3", "3:4"], "allow_custom": True,
                "description": "wfNode_ai_generate_frame_aspect",
            },
            "source_group": {
                "advanced": True, "type": "string", "default": "all", "options": list(SOURCE_GROUPS),
                "allow_custom": True, "description": "wfNode_ai_generate_source_group",
            },
            #: 输入素材超过模型能收的张数时:缺省报错(丢哪张都是替人做主);`keep_first` = 素材是按先后排的,去掉重复、
            #: 只留前面收得下的那几张 —— 整片的首帧按「主角 → 地点 → 白模 → 其余」排,换个收两张 / 十六张的模型都对。
            "source_overflow": {
                "advanced": True, "type": "string", "default": "error", "options": ["error", "keep_first"],
                "description": "wfNode_ai_generate_source_overflow",
            },
            #: 点名资产库里的资产(ADR 0027 的 `@资产`):提示词描述拼进提示词,参考图按模型收得下的
            #: 张数挂上 —— 和 AI 工作台、画板、智能体同一条路(domain/entities/mentions)。挑几个就是一串 id;
            #: 也可以是上游给的一串(`{{…}}`)。
            "entity_ids": {
                "type": "template", "options_from": "entities", "editor": "id_list",
                "description": "wfNode_ai_generate_entity_ids",
            },
            #: 点名的姿势怎么发(ADR 0091 §5,和 AI 工作台、画板、智能体同一个形状 entities.mentions.PoseUse):
            #: 这一镜的机位 —— 姿势参考只发同机位那张,不填就不发;整片流程里逐镜不同,所以收上游的值(`{{…}}`)。
            "shot_angle": {
                "advanced": True, "type": "string", "options": list(SHOT_ANGLES), "allow_custom": True,
                "description": "wfNode_ai_generate_shot_angle",
            },
            #: 模型不收姿势参考时,用户明说「当普通参考图发」才降级。
            "pose_as_reference": {
                "advanced": True, "type": "string", "options": ["yes"], "description": "wfNode_ai_generate_pose_as_reference",
            },
            #: 挂了驱动音频(说话照片、对口型,即数字人)时必须选上,生成漏斗才放行(ADR 0028 §5)。别的生成用不上,
            #: 所以不标必填、收在高级里;挂了驱动音频时,检查器把它提到第一屏并标必填(见前端 NodeInspector 的 drivesDigitalHuman)。
            "consent": {"advanced": True, "type": "string", "options": ["yes"], "description": "wfNode_talking_consent"},
        },
        #: asset_id 是**封面**(下游多数节点只接一份),asset_ids 是这次出的全部 ——
        #: 图像接口的 n 能一次出好几张,不声明的话下游连不到它们(执行体一直在返回)。
        "outputs": ["asset_id", "asset_ids", "generation_id"],
    },
    #: 文档(ADR 0031):一份 PDF / Word / PPT / Excel 素材 → 解析出的 Markdown。用最新成功的那份解析;
    #: 还没解析过就先用本地解析解一遍再给。接写作、翻译、生成。
    "document_to_markdown": {
        "external": False,
        "spends": True,
        "category": "wfCat_knowledge",
        "label": "wfNode_document_to_markdown",
        "description": "wfNode_document_to_markdown_desc",
        "config": {
            "asset_id": {"type": "template", "required": True, "media": "document",
                         "description": "wfNode_document_to_markdown_asset_id"},
            #: 用哪一家的解析(本地 / MinerU 这类插件连接)。空 = 已有的最新一份,没有就本地解析一遍。
            "parser": {"type": "string", "options_from": "providers.document_parse", "description": "wfNode_document_to_markdown_parser"},
            "first": {"advanced": True, "type": "number", "label": "wfField_first_section", "description": "wfNode_document_to_markdown_first"},
            "last": {"advanced": True, "type": "number", "label": "wfField_last_section", "description": "wfNode_document_to_markdown_last"},
        },
        "outputs": ["markdown", "title", "sections", "total", "unit"],
        "output_labels": {"sections": "wfOut_document_sections", "total": "wfOut_document_total", "unit": "wfOut_document_unit"},
        "output_types": {"markdown": "text", "title": "text", "sections": "json", "total": "number", "unit": "text"},
    },
    "video_to_gif": {
        "external": False,
        "spends": False,
        "surfaces": ["workflow", "board"],
        "board_outputs": ["asset_id"],
        #: 落板的输出是哪种素材(见 boards.transforms.output_kinds):GIF 是一张动图,不是一段视频。
        "output_media": {"asset_id": "image"},
        "board_group": "video", "board_description": "wfNode_video_to_gif_board",
        "category": "wfCat_asset",
        "label": "wfNode_video_to_gif",
        "description": "wfNode_video_to_gif_desc",
        "config": {
            "asset_id": {"type": "template", "required": True, "media": "video", "description": "wfNode_video_to_gif_asset_id"},
            "fps": {"advanced": True, "type": "number", "description": "wfNode_video_to_gif_fps"},
            "width": {"advanced": True, "type": "number", "description": "wfNode_video_to_gif_width"},
            "start": {"advanced": True, "type": "number", "description": "wfNode_video_to_gif_start"},
            "duration": {"advanced": True, "type": "number", "description": "wfNode_video_to_gif_duration"},
        },
        "outputs": ["asset_id", "source_asset_id"],
    },
    #: 开跑前的闸门:这一批视频按价目大概花多少,超了上限就在花钱之前停下。
    "video_cost_estimate": {
        "external": False,
        "spends": False,
        "category": "wfCat_flow",
        "label": "wfNode_video_cost_estimate",
        "description": "wfNode_video_cost_estimate_desc",
        "config": {
            "provider_profile_id": {"type": "string"},
            "provider": {"type": "string", "required": True},
            "model": {"type": "string", "required": True, "depends_on": "provider"},
            "items": {"type": "template", "required": True, "description": "wfNode_video_cost_estimate_items"},
            "extra_items": {"advanced": True, "type": "number", "description": "wfNode_video_cost_estimate_extra_items"},
            "seconds_each": {"type": "number", "required": True, "description": "wfNode_video_cost_estimate_seconds_each"},
            "resolution": {"advanced": True, "type": "template", "description": "wfNode_video_cost_estimate_resolution"},
            "max_spend": {"type": "number", "description": "wfNode_loop_foreach_max_spend"},
        },
        "outputs": ["count", "seconds", "estimate", "currency", "text"],
        "output_types": {"count": "number", "seconds": "number", "estimate": "number", "currency": "text", "text": "text"},
    },
    #: 取一帧存成图片素材,不填时间就是最后一帧:只收首帧的模型靠它接着上一段往下拍。
    "video_frame": {
        "external": False,
        "spends": False,
        "surfaces": ["workflow", "board"],
        "board_outputs": ["asset_id"],
        "board_group": "video", "board_description": "wfNode_video_frame_board",
        "category": "wfCat_asset",
        "label": "wfNode_video_frame",
        "description": "wfNode_video_frame_desc",
        "config": {
            "asset_id": {"type": "template", "required": True, "media": "video", "description": "wfNode_video_frame_asset_id"},
            "at": {"type": "number", "description": "wfNode_video_frame_at"},
        },
        "outputs": ["asset_id", "source_asset_id", "at"],
        "output_media": {"asset_id": "image"},
        "output_types": {"at": "number"},
    },
    #: 一镜比模型一次能出的长时分几段:每段几秒、还要续写几次。
    "chain_plan": {
        "external": False,
        "spends": False,
        "category": "wfCat_flow",
        "label": "wfNode_chain_plan",
        "description": "wfNode_chain_plan_desc",
        "config": {
            "target_seconds": {"type": "number", "required": True, "description": "wfNode_chain_plan_target_seconds"},
            "longest_seconds": {"type": "number", "required": True, "description": "wfNode_chain_plan_longest_seconds"},
            "shortest_seconds": {"advanced": True, "type": "number", "description": "wfNode_chain_plan_shortest_seconds"},
            "allowed_seconds": {"advanced": True, "type": "template", "description": "wfNode_chain_plan_allowed_seconds"},
            "overlap_seconds": {"advanced": True, "type": "number", "description": "wfNode_chain_plan_overlap_seconds"},
            "last_frame_asset_id": {
                "advanced": True, "type": "template", "media": "image", "description": "wfNode_chain_plan_last_frame_asset_id",
            },
            "beats": {"advanced": True, "type": "template", "description": "wfNode_chain_plan_beats"},
            "fps": {"advanced": True, "type": "number", "description": "wfNode_chain_plan_fps"},
        },
        "outputs": ["segment_seconds", "opening_seconds", "opening_frames", "opening_last_frame", "rounds", "following", "count"],
        "output_labels": {"opening_seconds": "wfOut_chain_opening_seconds", "opening_frames": "wfOut_chain_opening_frames",
                          "opening_last_frame": "wfOut_chain_opening_last_frame",
                          "following": "wfOut_chain_following"},
        "output_types": {"segment_seconds": "number", "opening_seconds": "number", "opening_frames": "number", "rounds": "json",
                         "following": "number",
                         "count": "number"},
    },
    #: 把续写的几段接成一份素材。接缝在画面里找,见 assets/joining。
    "video_join": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_video_join",
        "description": "wfNode_video_join_desc",
        "config": {
            "asset_id": {"type": "template", "required": True, "media": "video", "description": "wfNode_video_join_asset_id"},
            "following": {"type": "template", "description": "wfNode_video_join_following"},
            "search_seconds": {"type": "number", "description": "wfNode_video_join_search_seconds"},
            "name": {"advanced": True, "type": "template", "description": "wfNode_video_join_name"},
        },
        "outputs": ["asset_id", "count"],
        "output_types": {"count": "number"},
        "output_media": {"asset_id": "video"},
    },
    #: 续写的成片以上一段的尾巴开头,但这段尾巴不一定还是原来的长度(万相压缩了约 7%):在画面里找接缝,不按秒数算。
    "video_seam": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_video_seam",
        "description": "wfNode_video_seam_desc",
        "config": {
            "previous_asset_id": {"type": "template", "required": True, "media": "video", "description": "wfNode_video_seam_previous_asset_id"},
            "asset_id": {"type": "template", "required": True, "media": "video", "description": "wfNode_video_seam_asset_id"},
            "search_seconds": {"type": "number", "required": True, "description": "wfNode_video_seam_search_seconds"},
        },
        "outputs": ["start"],
        "output_types": {"start": "number"},
    },
    #: 截一段出来存成新素材。`last_seconds` 取末尾几秒:逐段续写时把上一段的尾巴交给下一段。
    #: **只在工作流里。** 画板上截一段是视频格自己的「剪一段」(带时间轴的截取面板,TrimComposer):这个节点此前也声明了
    #: 画板,于是视频格操作条上出现两把剪刀做同一件事(维护者:「第二个和第七个本质上是一样的能力」)。
    "media_clip": {
        "external": False,
        "spends": False,
        "output_media": {"asset_id": "video"},
        "category": "wfCat_asset",
        "label": "wfNode_media_clip",
        "description": "wfNode_media_clip_desc",
        "config": {
            "asset_id": {"type": "template", "required": True, "media": "video", "description": "wfNode_media_clip_asset_id"},
            "last_seconds": {"type": "number", "description": "wfNode_media_clip_last_seconds"},
            "start": {"advanced": True, "type": "number", "description": "wfNode_media_clip_start"},
            "end": {"advanced": True, "type": "number", "description": "wfNode_media_clip_end"},
        },
        "outputs": ["asset_id", "source_asset_id", "start", "end", "duration"],
        "output_types": {"start": "number", "end": "number"},
    },
    #: 把一段话里过长的停顿压到上限(domain/assets/pauses):视频模型拿音频驱动口型时,一秒多的静音会被读成「换镜头」。
    #: 数字人模板在配音之后过一遍;本机 ffmpeg,不花钱。只收音频 —— 视频压停顿画面也得跟着剪,那是剪辑台的「删静音」。
    "tighten_pauses": {
        "external": False,
        "spends": False,
        "output_media": {"asset_id": "audio"},
        "category": "wfCat_audio",
        "label": "wfNode_tighten_pauses",
        "description": "wfNode_tighten_pauses_desc",
        "config": {
            "asset_id": {"type": "template", "required": True, "media": "audio", "description": "wfNode_tighten_pauses_asset_id"},
            "max_pause": {"type": "number", "default": 0.6, "label": "wfField_max_pause",
                          "description": "wfNode_tighten_pauses_max_pause"},
        },
        "outputs": ["asset_id", "source_asset_id", "removed_seconds", "duration"],
        "output_types": {"removed_seconds": "number", "duration": "number"},
        "output_labels": {"removed_seconds": "wfOut_tighten_pauses_removed_seconds"},
    },
    #: 图片格的一项能力:把一张宫格拼图(九宫格表情包、四格分镜、多角度设定图)等分切成几张单图。本机处理、不花钱;
    #: 画板上切出来的几格照原来的宫格排在右边(`board_columns` 点名交出列数的那个输出,见 boards.canvas._derive)。
    "image_grid_split": {
        "external": False,
        "spends": False,
        "surfaces": ["workflow", "board"],
        "board_outputs": ["asset_ids"],
        "board_columns": "columns",
        "output_media": {"asset_ids": "image"},
        "board_group": "image", "board_description": "wfNode_image_grid_split_board",
        "category": "wfCat_asset",
        "label": "wfNode_image_grid_split",
        "description": "wfNode_image_grid_split_desc",
        "config": {
            "asset_id": {"type": "template", "required": True, "media": "image", "description": "wfNode_image_grid_split_asset_id"},
            "grid": {"type": "string", "default": "3x3",
                     "options": ["2x2", "3x3", "1x2", "2x1", "1x3", "3x1", "2x3", "3x2", "3x4", "4x3"],
                     "description": "wfNode_image_grid_split_grid"},
            "gutter": {"type": "string", "default": "keep", "options": ["keep", "trim"],
                       "description": "wfNode_image_grid_split_gutter"},
        },
        "outputs": ["asset_ids", "asset_id", "count", "columns", "source_asset_id"],
        "output_types": {"asset_ids": "asset", "count": "number", "columns": "number"},
        "wiring_outputs": ["count", "columns", "source_asset_id"],
    },
    #: 拆镜头三节点(ADR 0061):刀口 / 动静 / 帧由代码量,景别 / 运镜由视觉模型判,一份视频一份镜头表。
    #: 分析(analyze_asset)和素材详情页读的是同一张表 —— 节点拆完,分析那边立刻按镜头抽帧、带镜头表。
    "detect_shots": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_detect_shots",
        "description": "wfNode_detect_shots_desc",
        "config": {
            "asset_id": {"type": "template", "required": True, "media": "video",
                         "description": "wfNode_detect_shots_asset_id"},
            "threshold": {"advanced": True, "type": "number", "default": SHOT_DEFAULT_THRESHOLD,
                          "description": "wfNode_detect_shots_threshold"},
            "save_sheets": {"advanced": True, "type": "string", "default": "no", "options": ["yes", "no"],
                            "description": "wfNode_detect_shots_save_sheets"},
        },
        "outputs": ["shot_count", "sheets", "asset_ids"],
        "output_types": {"shot_count": "number", "sheets": "json", "asset_ids": "json"},
        "output_labels": {"sheets": "wfOut_shot_sheets"},
    },
    #: 清除元数据(ADR 0062):画面和声音逐字节不动,去掉容器标签 / GPS / 设备 / 账号 / 封面 /
    #: 数据轨,以及 ffprobe 看不见的三层(SEI、AAC 帧内元素、compressorname)。产出是一份新素材,
    #: 对账文本随输出交出去(清前发现了什么、清了什么、哪些清不掉)。
    "scrub_metadata": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_scrub_metadata",
        "description": "wfNode_scrub_metadata_desc",
        "config": {
            "asset_id": {"type": "template", "required": True, "media": "video",
                         "description": "wfNode_scrub_metadata_asset_id"},
            "provenance": {"type": "string", "default": "no", "options": ["no", "yes"],
                           "label": "wfNode_scrub_metadata_provenance_label",
                           "description": "wfNode_scrub_metadata_provenance"},
        },
        "outputs": ["asset_id", "source_asset_id", "report", "removed", "gates", "gates_ok", "warnings"],
        "output_types": {
            "asset_id": "asset", "source_asset_id": "asset", "report": "string",
            "removed": "json", "gates": "json", "gates_ok": "boolean", "warnings": "json",
        },
        "output_labels": {
            "report": "wfOut_scrub_report", "removed": "wfOut_scrub_removed",
            "gates": "wfOut_scrub_gates", "gates_ok": "wfOut_scrub_gates_ok",
            "warnings": "wfOut_scrub_warnings",
        },
    },
    "describe_shots": {
        "external": False,
        "spends": True,
        "category": "wfCat_ai",
        "label": "wfNode_describe_shots",
        "description": "wfNode_describe_shots_desc",
        "config": {
            "asset_id": {"type": "template", "required": True, "media": "video",
                         "description": "wfNode_describe_shots_asset_id"},
            "profile_id": {"type": "string", "description": "wfNode_llm_profile_id", "options_from": "chat_connections"},
            "model": {"type": "string", "description": "wfNode_llm_model", "depends_on": "profile_id",
                      "options_from": "chat_models", "allow_custom": True},
        },
        "outputs": ["judged", "batches", "hints", "shots"],
        "output_types": {"judged": "number", "batches": "number", "hints": "json", "shots": "json"},
        "output_labels": {"judged": "wfOut_described_shots", "hints": "wfOut_shot_hints", "shots": "wfOut_shots_list"},
    },
    "shot_report": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_shot_report",
        "description": "wfNode_shot_report_desc",
        "config": {
            "asset_id": {"type": "template", "required": True, "media": "video",
                         "description": "wfNode_shot_report_asset_id"},
        },
        "outputs": ["report_markdown", "storyboard_markdown", "stats", "shot_count"],
        "output_types": {"report_markdown": "text", "storyboard_markdown": "text", "stats": "json",
                         "shot_count": "number"},
        "output_labels": {"report_markdown": "wfOut_shot_report", "storyboard_markdown": "wfOut_storyboard_prompts"},
    },
    "publish": {
        "external": True,
        "spends": False,
        "category": "wfCat_publish",
        "label": "wfNode_publish",
        "description": "wfNode_publish_desc",
        #: **字段与发布页那张表单一一对应**(维护者 2026-10-23:「实际填写应该和发布页面的表单类似」)。
        #:
        #: 顺序就是人做决定的顺序:发到哪 → 发什么形状 → 交什么素材 → 写什么 → 谁能看。
        #: 内容形状切换时,素材与文案那两格跟着换(`active_when`):视频是一份成片 + 简介,
        #: 图文 / 文章是一组图片 + 正文 —— 和发布页完全一致,不在这里发明第三套语义。
        "config": {
            #: ① 发布目标
            "account_id": {
                "type": "string",
                "required": True,
                "options_from": "publish_accounts",
                "description": "wfNode_publish_account_id",
            },
            #: ② 内容类型。平台认哪几种由后端声明(`implemented_kinds`),这里给全集,
            #: 运行前由 `start_publish` 按平台校验 —— 发不了的形状当场拒,不会白跑一趟。
            "content_kind": {
                "type": "string",
                "default": "video",
                "options_from": "publish_kinds",
                "depends_on": "account_id",
                "description": "wfNode_publish_content_kind",
            },
            #: ③ 素材:视频一份成片,图文 / 文章一组图片。
            #: 视频这一格和**发布页的「成片素材」是同一个控件**(按钮点开挑素材的弹窗),
            #: 不是一个把素材都塞进去的长下拉 —— 工作区素材一多,下拉里翻半天还容易点错。
            "asset_id": {
                "type": "template",
                "required": True,
                "media": ["video"],
                "editor": "asset_picker",
                "active_when": {"content_kind": "video"},
                "description": "wfNode_publish_asset_id",
            },
            "asset_ids": {
                "type": "template",
                "required": True,
                "media": ["image"],
                "editor": "asset_grid",
                "active_when": {"content_kind": "image-text"},
                "description": "wfNode_publish_asset_ids",
            },
            "cover_asset_id": {
                "type": "template",
                "media": ["image"],
                "editor": "asset_picker",
                "active_when": {"content_kind": "article"},
                "active_when_account_capability": {
                    "field": "account_id",
                    "path": "article.cover",
                    "not_in": ["none"],
                    "required_when": ["required"],
                },
                "description": "wfNode_publish_cover_asset_id",
            },
            "short_title": {
                "type": "template",
                "active_when": {"content_kind": ["video", "image-text"]},
                "active_when_account_capability": {
                    "field": "account_id",
                    "path": "short_title",
                    "equals": True,
                },
                "description": "wfNode_publish_short_title",
            },
            #: ④ 文案:标题两边都有;视频写「简介」,图文 / 文章写「正文」。
            "title": {
                "type": "template",
                "description": "wfNode_publish_title",
                "active_when_account_capability": {
                    "field": "account_id",
                    "path": "{content_kind}.title_enabled",
                    "not_in": [False],
                },
            },
            "description": {
                "type": "template",
                "active_when": {"content_kind": "video"},
                "description": "wfNode_publish_caption",
            },
            "body": {
                "type": "template",
                #: `body` 在共用名字表里是循环体那一格(「子图」),这里说的是**正文** ——
                #: 同一个键两种意思时必须自己写 label(见 test_共用表的名字只给同一个意思的字段)。
                "label": "wfNode_publish_body_label",
                "active_when": {"content_kind": ["image-text", "article"]},
                "description": "wfNode_publish_body",
            },
            #: ⑤ 标签:和发布页那一栏同一种写法(逗号分隔),运行时按平台规则加 `#`。
            "tags": {
                "type": "template",
                "active_when_account_capability": {
                    "field": "account_id",
                    "path": "{content_kind}.tags",
                    "not_in": [False],
                },
                "description": "wfNode_publish_tags",
            },
            #: ⑥ 平台选项(**跟着账号走**):发布页那一排「原创声明 / 可见性 / …」是后端按平台声明的,
            #: 这里用专用控件按所选账号的平台把同一批控件画出来,值按原样存成一个对象。
            "options": {
                #: 这一格**不是**「名字 → 值」的映射(那种走 map 编辑器),而是按所选账号的平台把
                #: 发布页那一排控件画出来 —— 值仍是一个对象,只是编辑方式由平台声明决定。
                "type": "object",
                "label": "wfNode_publish_options_label",
                "editor": "publish_options",
                "description": "wfNode_publish_options",
            },
        },
        # post_id / post_url:发出去的那条作品在平台上的 ID 与链接(见 domain/publish/post.py),
        # 下游拿它去查这条作品的数据。平台接口没读到时是空串。
        "outputs": ["post_id", "post_url", "result"],
        "output_types": {"result": "json"},
        "output_labels": {"post_id": "wfOut_post_id", "post_url": "wfOut_post_url"},
    },
    "condition": {
        "external": False,
        "spends": False,
        "category": "wfCat_flow",
        "label": "wfNode_condition",
        "description": "wfNode_condition_desc",
        "config": {
            "left": {"type": "template", "required": True, "description": "wfNode_condition_left"},
            "op": {
                "type": "string",
                "required": True,
                "description": "wfNode_condition_op",
                "options": ["equals", "not_equals", "contains", "not_contains", "empty", "not_empty", "gt", "lt", "every"],
            },
            "right": {"type": "template", "description": "wfNode_condition_right"},
        },
        "outputs": ["result"],
        "output_types": {"result": "text"},
        "branches": ["true", "false"],
    },
    "http_request": {
        "external": True,
        "spends": False,
        "category": "wfCat_data",
        "label": "wfNode_http_request",
        "description": "wfNode_http_request_desc",
        "config": {
            "method": {"type": "string", "description": "wfNode_http_request_method", "options": ["GET", "POST", "PUT", "DELETE"]},
            "url": {"type": "template", "required": True},
            "headers": {"type": "object"},
            #: `"interpolate": "json"`:请求体是一段 JSON 时,引用按 JSON 的规矩填进去 —— 引号里的
            #: 转义成字符串内容,引号外的写成 JSON 字面量(见 graph_rules.interpolate_json_text)。
            #: 此前原样拼接,一段带引号或换行的 LLM 回答就把请求体弄成了坏的 JSON。
            "body": {"type": "template", "interpolate": "json", "label": "wfField_request_body",
                     "description": "wfNode_http_request_body"},
            "fail_on_error": {
                "advanced": True,
                "type": "string",
                "default": "yes",
                "options": ["yes", "no"],
                "description": "wfNode_http_request_fail_on_error",
            },
        },
        "outputs": ["status", "text", "json"],
    },
    "code": {
        "external": True,
        "spends": False,
        "category": "wfCat_data",
        "label": "wfNode_code",
        "description": "wfNode_code_desc",
        "config": {
            "code": {"type": "code", "required": True, "description": "wfNode_code_code"},
            "input": {"type": "object"},
        },
        "outputs": ["output"],
    },
    "template": {
        "external": False,
        "spends": False,
        "category": "wfCat_data",
        "label": "wfNode_template",
        "description": "wfNode_template_desc",
        "config": {"template": {"type": "template", "required": True}},
        "outputs": ["text"],
    },
    "json_extract": {
        "external": False,
        "spends": False,
        "category": "wfCat_data",
        "label": "wfNode_json_extract",
        "description": "wfNode_json_extract_desc",
        "config": {
            "source": {"type": "template", "required": True, "description": "wfNode_json_extract_source"},
            "path": {"type": "template", "description": "wfNode_json_extract_path"},
        },
        "outputs": ["value", "text"],
        #: value 是什么由路径决定(对象、列表、文字都可能),不声明;text 永远是文字。
        "output_types": {"text": "text"},
    },
    #: 把一串拆成等长的几批 —— 全量分析、分批拉取的公共积木。此前「分批」只有手写循环一条
    #: 路,而循环体拿不到「第几批的内容」;拆批之后 loop_foreach 直接逐批跑。
    "list_chunk": {
        "external": False,
        "spends": False,
        "category": "wfCat_data",
        "label": "wfNode_list_chunk",
        "description": "wfNode_list_chunk_desc",
        "config": {
            "items": {"type": "template", "required": True, "description": "wfNode_list_chunk_items"},
            "size": {"type": "number", "default": 100, "description": "wfNode_list_chunk_size"},
        },
        "outputs": ["batches", "count", "total"],
        "output_types": {"batches": "json", "count": "number", "total": "number"},
    },
    "text_transform": {
        "external": False,
        "spends": False,
        "category": "wfCat_data",
        "label": "wfNode_text_transform",
        "description": "wfNode_text_transform_desc",
        "config": {
            "text": {"type": "template", "required": True},
            "op": {
                "type": "string",
                "required": True,
                "description": "wfNode_text_transform_op",
                "options": ["trim", "upper", "lower", "replace", "regex_extract", "length"],
            },
            # 查找串为空时 replace 会在每个字符之间插一遍替换串 —— 只在用得上它的两种处理里出现、必填。
            "find": {"type": "template", "required": True, "active_when": {"op": ["replace", "regex_extract"]},
                     "description": "wfNode_text_transform_find"},
            "replace": {"type": "template", "active_when": {"op": "replace"}, "description": "wfNode_text_transform_replace"},
        },
        "outputs": ["text", "length"],
    },
    #: 自媒体分析(见 domain/social_media、templates/analysis):认链接、把作品 / 评论整理成同一个形状并算指标。
    #: 不取数 —— 取数是 TikHub 插件节点、浏览器节点的事;这两个节点让两条取数路交出同一份东西。
    #: 认链接要跟短链的跳转(v.douyin.com、xhslink.com、b23.tv),所以算外部节点。
    "social_link": {
        "external": True,
        "spends": False,
        "category": "wfCat_data",
        "label": "wfNode_social_link",
        "description": "wfNode_social_link_desc",
        "config": {
            "link": {"type": "template", "required": True, "description": "wfNode_social_link_link"},
            "platform": {"type": "template", "description": "wfNode_social_link_platform"},
            "expect": {"type": "string", "options": ["account", "video"], "default": "account",
                       "description": "wfNode_social_link_expect"},
        },
        "outputs": ["platform", "kind", "id", "url"],
        "output_types": {"platform": "text", "kind": "text", "id": "text", "url": "text"},
    },
    "social_metrics": {
        "external": False,
        "spends": False,
        "category": "wfCat_data",
        "label": "wfNode_social_metrics",
        "description": "wfNode_social_metrics_desc",
        "config": {
            "data": {"type": "template", "required": True, "description": "wfNode_social_metrics_data"},
            "kind": {"type": "string", "options": ["posts", "comments"], "default": "posts",
                     "description": "wfNode_social_metrics_kind"},
            "profile": {"type": "template", "active_when": {"kind": "posts"},
                        "description": "wfNode_social_metrics_profile"},
            "limit": {"type": "number", "default": 30, "description": "wfNode_social_metrics_limit"},
            "table_limit": {"advanced": True, "type": "number", "description": "wfNode_social_metrics_table_limit"},
            "duration_unit": {"advanced": True, "type": "string", "options": ["auto", "seconds", "milliseconds"],
                              "default": "auto", "active_when": {"kind": "posts"},
                              "description": "wfNode_social_metrics_duration_unit"},
            "utc_offset": {"advanced": True, "type": "number", "default": 8, "description": "wfNode_social_metrics_utc_offset"},
            #: 评论原文做过 HTML 转义的来源(B 站评论接口)才选 yes;没转义的来源解了反而改掉用户的原文。
            "unescape_html": {"advanced": True, "type": "string", "options": ["no", "yes"], "default": "no",
                              "active_when": {"kind": "comments"}, "description": "wfNode_social_metrics_unescape_html"},
        },
        "outputs": ["items", "count", "account", "stats", "summary", "table"],
        "output_types": {"items": "json", "count": "number", "account": "json", "stats": "json",
                         "summary": "text", "table": "text"},
    },
    #: 模型写的报告里加了引号的话,逐条核对是不是取回来的原文;找不到的去掉引号、标为转述(见 domain/quotes)。
    #: 分析类模板在存笔记之前都过它 —— 提示词里写了「只引用原文」,模型仍会把归纳的话放进引号。
    "quote_check": {
        "external": False,
        "spends": False,
        "category": "wfCat_data",
        "label": "wfNode_quote_check",
        "description": "wfNode_quote_check_desc",
        "config": {
            #: 「texts」在别的节点上是「逐条文本」;这里是要核对的那几段,名字单独给。
            "texts": {"type": "object", "label": "wfField_quote_texts", "description": "wfNode_quote_check_texts"},
            "sources": {"type": "object", "description": "wfNode_quote_check_sources"},
        },
        "outputs": ["texts", "checked", "matched", "paraphrased", "unmatched", "summary"],
        "output_labels": {"texts": "wfOut_quote_texts"},
        "output_types": {"texts": "json", "checked": "number", "matched": "number", "paraphrased": "number",
                         "unmatched": "json", "summary": "text"},
    },
    "delay": {
        "external": False,
        "spends": False,
        "category": "wfCat_flow",
        "label": "wfNode_delay",
        "description": "wfNode_delay_desc",
        "config": {"seconds": {"type": "number", "description": "wfNode_delay_seconds"}},
        "outputs": ["waited"],
    },
    #: 「等人确认」:跑到这里**落库停下**,等一个人点确认 / 拒绝;飞书卡片和应用内那两处点都行。
    #:
    #: 它和 delay 不是一回事:delay 等的是**一段时间**,它等的是**一个决定**。所以它不占线程、
    #: 不占连接、也不占派发名额(见 domain/workflows/approvals 与 engine.GraphResume)——暂停是
    #: **持久化**的,重启之后仍在等;决定下来之后从**暂停的那一个节点**接着跑,前面已经跑完的
    #: 节点不重跑(它们可能已经烧了钱、落了素材)。
    #:
    #: 超时默认 24 小时,默认**中止**(abort):一个门禁的用处就是拦住"没人看着就往下走",超时
    #: 还继续等于这个门没装。要别的语义(继续 / 只提醒)在节点上明说。
    #: 拒绝默认也**中止**(abort),和超时同一个失败口径;要"拒绝了当作一个决定交下去"就写 on_reject=branch。
    "await_approval": {
        "external": False,
        "spends": False,
        "category": "wfCat_flow",
        "label": "wfNode_await_approval",
        "description": "wfNode_await_approval_desc",
        "config": {
            "title": {"type": "template", "required": True, "description": "wfNode_await_approval_title"},
            "body": {"type": "template", "label": "wfField_notify_body", "description": "wfNode_await_approval_body"},
            #: **飞书那一面显式写在节点上。** 此前它是自动猜的:这次运行从飞书会话来就发回那个会话,
            #: 否则看发起人绑没绑 —— 节点上既看不见会发卡、也看不见发给谁,更没有一个"就是不发飞书"
            #: 的档。`origin`(缺省)逐字沿用那套自动路由,所以旧的图行为不变。
            "channel": {
                "type": "string",
                "default": "origin",
                "options": ["origin", "user", "chat", "none"],
                "description": "wfNode_await_approval_channel",
            },
            #: 收件人跟着 `channel` 走:私聊时是一个已绑定的人,发群时是一个群。
            #: 两个档合用一个值格(而不是两个字段)是因为它俩**互斥** —— 分成两格就会出现"两格都填了"。
            "to": {
                "type": "string",
                "required": True,
                "active_when": {"channel": ["user", "chat"]},
                "depends_on": "channel",
                "options_from": "feishu_targets",
                "allow_custom": True,
                "description": "wfNode_await_approval_to",
            },
            #: 按钮文案:飞书卡片和应用内那两处读的是同一份 —— 两处各写一句的话,同一个门在两处叫两个名字。
            "approve_label": {"advanced": True, "type": "template", "description": "wfNode_await_approval_approve_label"},
            "reject_label": {"advanced": True, "type": "template", "description": "wfNode_await_approval_reject_label"},
            #: 飞书卡片上要不要留一格输入框(批准 / 拒绝时带一句备注)。应用内那边同一格也收。
            "allow_note": {
                "advanced": True,
                "type": "string",
                "default": "yes",
                "options": ["yes", "no"],
                "description": "wfNode_await_approval_allow_note",
            },
            "timeout_hours": {"advanced": True, "type": "number", "default": 24, "description": "wfNode_await_approval_timeout"},
            #: 超时之后:continue 当 timeout 继续往下 / abort 中止这一次运行 / remind 只再提醒一次,继续等。
            "on_timeout": {
                "advanced": True,
                "type": "string",
                "default": "abort",
                "options": ["abort", "continue", "remind"],
                "description": "wfNode_await_approval_on_timeout",
            },
            #: 拒绝之后:abort 中止这一次运行 / branch 当成决定交给下游(condition 接 decision="rejected")。
            #: 默认 abort:拒绝和超时同一个口径 —— 一个门禁的用处就是拦住"没人点通过就往下走"。
            "on_reject": {
                "advanced": True,
                "type": "string",
                "default": "abort",
                "options": ["abort", "branch"],
                "description": "wfNode_await_approval_on_reject",
            },
            "bot": {"advanced": True, "type": "string", "options_from": "feishu_bots", "description": "wfNode_feishu_bot"},
        },
        #: 「下游用 condition 接这个决定」:`decision` 是三值文字(approved / rejected / timeout),
        #: 不用布尔 —— 布尔插值出来是 "True" / "False",条件节点里手填的那一格跟着它的写法走,
        #: 而三值文字一条 `equals` 就说清了,也不受大小写影响。
        "outputs": ["decision", "decided_by", "decided_by_id", "note", "decided_at"],
        "output_types": {
            "decision": "text", "decided_by": "text", "decided_by_id": "text", "note": "text", "decided_at": "text",
        },
    },
    "synthesize_speech": {
        "external": False,
        "spends": True,
        "category": "wfCat_audio",
        "label": "wfNode_synthesize_speech",
        "description": "wfNode_synthesize_speech_desc",
        # **一对「引擎 + 音色」,音色只有一格。** 引擎先说嗓子从哪来(克隆 / 某个引擎),音色
        # 那一格的清单跟着引擎变:克隆时是工作区音色库,选了引擎就是那个引擎的目录。
        # 此前存成两个键(voice_id / engine_voice)再由前端按引擎只显示其一 —— 两个键的顺序
        # 一前一后,于是换引擎时音色那一格上下跳,看起来就是两个音色框;而"显示哪一个"
        # "顺手填资源号"都是前端按节点类型写死的特例。现在清单来源由 options_from 声明,
        # 资源号由执行体自己查,前端不认识这个节点。
        "config": {
            "text": {"type": "template", "required": True},
            "engine": {
                "type": "string",
                # 留空 = 克隆,和执行体一致。
                "default": "builtin:clone",
                "options_from": "speech_engines",
                "description": "wfNode_speech_engine",
            },
            # 换引擎就换了一整套音色 id —— depends_on 让前端清掉旧值,也把引擎的值带给选项来源。
            "voice": {
                "type": "string",
                "required": True,
                "depends_on": "engine",
                "options_from": "speech_voices",
                "description": "wfNode_speech_voice",
            },
            "speed": {"advanced": True, "type": "number", "description": "wfNode_synthesize_speech_speed"},
        },
        #: `voice_note`:按实际念的那一把说的一句「用的是哪把嗓子」(见 voices.engine_catalog.voice_note)。
        "outputs": ["asset_id", "voice_note"],
        "output_types": {"voice_note": "text"},
        "output_labels": {"voice_note": "wfOut_voice_note"},
    },
    "notify": {
        "external": False,
        "spends": False,
        "category": "wfCat_publish",
        "label": "wfNode_notify",
        "description": "wfNode_notify_desc",
        "config": {
            "title": {"type": "template", "required": True},
            "body": {"type": "template", "label": "wfField_notify_body", "description": "wfNode_notify_body"},
        },
        "outputs": ["sent"],
    },
    #: ---- 飞书能力节点 ----
    #:
    #: 四个都归在「发布」那一组:它们是同一条"把结果送出去、跟飞书打交道"的动线,拆到三组去反而
    #: 找不齐(用户找的是"飞书",不是"这个动作算读取还是算写入")。
    #:
    #: 「发到哪」四处同源(见 domain/feishu/routing):`channel` 的取值表、「收件人」那一格的选择器、
    #: 运行时解目标、以及「等人确认」那三格 —— 同一个写法在哪儿都解到同一个地方。
    "feishu_message": {
        "external": False,
        "spends": False,
        "category": "wfCat_publish",
        "label": "wfNode_feishu_message",
        "description": "wfNode_feishu_message_desc",
        "config": {
            "channel": {
                "type": "string",
                "default": "origin",
                "options": ["origin", "user", "chat", "raw"],
                "description": "wfNode_feishu_message_channel",
            },
            #: 收件人跟着 `channel`:私聊是一个已绑定的人,发群是一个群。`raw` 那两格手填。
            "to": {
                "type": "string",
                "required": True,
                "active_when": {"channel": ["user", "chat"]},
                "depends_on": "channel",
                "options_from": "feishu_targets",
                "allow_custom": True,
                "description": "wfNode_await_approval_to",
            },
            "raw_id": {
                "type": "template",
                "required": True,
                "active_when": {"channel": "raw"},
                #: 它是**飞书那个系统里的编号**,不是这个工作区里的一种东西 —— 没有选择器可给
                #: (清单只在飞书那边)。见 EXTERNAL_ID 与 test_entity_fields_have_a_picker。
                "data_type": EXTERNAL_ID,
                "description": "wfNode_feishu_message_raw_id",
            },
            "raw_type": {
                "type": "string",
                "default": "chat_id",
                "options": ["chat_id", "open_id"],
                "active_when": {"channel": "raw"},
                "description": "wfNode_feishu_message_raw_type",
            },
            "format": {
                "type": "string",
                "default": "text",
                "options": ["text", "card"],
                "description": "wfNode_feishu_message_format",
            },
            "text": {
                "type": "template",
                "required": True,
                "active_when": {"format": "text"},
                "description": "wfNode_feishu_message_text",
            },
            "title": {
                "type": "template",
                "required": True,
                "active_when": {"format": "card"},
                "description": "wfNode_feishu_message_title",
            },
            "body": {
                "type": "template",
                "label": "wfField_notify_body",
                "active_when": {"format": "card"},
                "description": "wfNode_feishu_message_body",
            },
            "link": {"advanced": True, "type": "template", "active_when": {"format": "card"},
                     "description": "wfNode_feishu_message_link"},
            "button_label": {"advanced": True, "type": "template", "active_when": {"format": "card"},
                             "description": "wfNode_feishu_message_button_label"},
            "bot": {"advanced": True, "type": "string", "options_from": "feishu_bots", "description": "wfNode_feishu_bot"},
        },
        "outputs": ["sent", "message_id"],
        "output_types": {"message_id": "text"},
    },
    "feishu_take_resource": {
        "external": False,
        "spends": False,
        "category": "wfCat_publish",
        "label": "wfNode_feishu_take_resource",
        "description": "wfNode_feishu_take_resource_desc",
        "config": {
            "message_id": {"type": "template", "required": True, "data_type": EXTERNAL_ID,
                           "description": "wfNode_feishu_take_resource_message_id"},
            "file_key": {"type": "template", "required": True, "description": "wfNode_feishu_take_resource_file_key"},
            #: 飞书按这个决定从哪个桶里拿(image / file),填错了会说找不到 —— 所以它是**选项**不是自由文本。
            "resource_type": {
                "type": "string",
                "default": "image",
                "options": ["image", "file"],
                "description": "wfNode_feishu_take_resource_resource_type",
            },
            "bot": {"advanced": True, "type": "string", "options_from": "feishu_bots", "description": "wfNode_feishu_bot"},
        },
        "outputs": ["asset_id", "name", "size_bytes"],
        "output_types": {"size_bytes": "number", "name": "text"},
    },
    "feishu_reaction": {
        "external": False,
        "spends": False,
        "category": "wfCat_publish",
        "label": "wfNode_feishu_reaction",
        "description": "wfNode_feishu_reaction_desc",
        "config": {
            "message_id": {"type": "template", "required": True, "data_type": EXTERNAL_ID,
                           "description": "wfNode_feishu_reaction_message_id"},
            #: 表情名是飞书那一侧的词表,给一份常用的当选项;**下拉之外的名字填得进去**
            #: (飞书加新表情不需要等这里改),所以是 allow_custom 而不是闭集。
            "emoji_type": {
                "type": "string",
                "default": "THUMBSUP",
                "options": ["THUMBSUP", "OK", "DONE", "HEART", "SMILE", "LOL", "APPLAUSE", "FIRE", "THINKING", "SOB"],
                "allow_custom": True,
                "description": "wfNode_feishu_reaction_emoji_type",
            },
            "bot": {"advanced": True, "type": "string", "options_from": "feishu_bots", "description": "wfNode_feishu_bot"},
        },
        "outputs": ["reaction_id"],
        "output_types": {"reaction_id": "text"},
    },
    "feishu_chats": {
        "external": False,
        "spends": False,
        "category": "wfCat_publish",
        "label": "wfNode_feishu_chats",
        "description": "wfNode_feishu_chats_desc",
        "config": {
            "bot": {"type": "string", "options_from": "feishu_bots", "description": "wfNode_feishu_bot"},
            "limit": {"type": "number", "default": 200, "description": "wfNode_feishu_chats_limit"},
        },
        "outputs": ["chats", "ids", "count"],
        "output_labels": {"chats": "wfOut_feishu_chats", "ids": "wfOut_feishu_chat_ids"},
        "output_types": {"chats": "json", "ids": "json", "count": "number"},
    },
    "translate": {
        "external": False,
        "spends": True,
        "surfaces": ["workflow", "board"],
        "board_outputs": ["text"],
        "board_group": "text", "board_description": "wfNode_translate_board",
        "category": "wfCat_ai",
        "label": "wfNode_translate",
        "description": "wfNode_translate_desc",
        "config": {
            "text": {"type": "template", "required": True},
            "target_lang": {
                "type": "string",
                "required": True,
                "options": ["en", "zh-CN", "zh-TW", "ja", "ko", "fr", "de", "es", "ru"],
            },
            #: 翻译提供方(ADR 0032):Google 免费、对话模型、插件连接并列;空 = 按运行者的默认。
            "engine": {"type": "string", "description": "wfNode_translate_engine", "options_from": "providers.translation"},
            "profile_id": {"type": "string", "description": "wfNode_translate_profile_id", "depends_on": "engine", "options_from": "chat_connections", "active_when": {"engine": "builtin:chat"}},
            # 一条连接上常常挂着好几个模型 —— 「用哪条连接」和「用哪个模型」是两个问题。
            # 留空按这条连接的 chat 能力解析(和 llm 节点同一条路)。
            "model": {"type": "string", "description": "wfNode_translate_model", "depends_on": "profile_id", "options_from": "chat_models", "allow_custom": True, "active_when": {"engine": "builtin:chat"}},
        },
        "outputs": ["text"],
    },
    #: 整轨一次翻完。逐句循环也能得到同样的结果,但那是 N 次**串行**节点调用,每次一个
    #: 新连接;而免费端点按 IP 限流,串起来正好踩在它的节流上。这里走 translate_many:
    #: 8 路并发 + 共用一条连接,顺带共用重试。
    "translate_lines": {
        "external": False,
        "spends": True,
        "category": "wfCat_ai",
        "label": "wfNode_translate_lines",
        "description": "wfNode_translate_lines_desc",
        "config": {
            "texts": {"type": "template", "required": True, "description": "wfNode_translate_lines_texts"},
            "target_lang": {
                "type": "string",
                "required": True,
                "options": ["en", "zh-CN", "zh-TW", "ja", "ko", "fr", "de", "es", "ru"],
            },
            #: 原文是什么语言(接转写节点的 language)。和目标语言相同时直接拒:译成同一种语言只是白花钱。空 = 不比。
            "source_lang": {"advanced": True, "type": "template", "description": "wfNode_translate_lines_source_lang"},
            #: 译文是不是要拿去配音:是的话简繁算同一种语言(念出来一样),原文中文时译成另一种中文字形也拦。
            "for_speech": {"advanced": True, "type": "string", "default": "no", "options": ["yes", "no"],
                           "description": "wfNode_translate_lines_for_speech"},
            #: 翻译提供方(ADR 0032):Google 免费、对话模型、插件连接并列;空 = 按运行者的默认。
            "engine": {"type": "string", "description": "wfNode_translate_engine", "options_from": "providers.translation"},
            # 选了 ai 之后「用哪条连接」立刻变成要紧事,所以它不在高级里。
            # depends_on:换引擎就换了这一格的意义(google 下它没用),声明出来界面才会跟着变。
            "profile_id": {"type": "string", "description": "wfNode_translate_profile_id", "depends_on": "engine", "options_from": "chat_connections", "active_when": {"engine": "builtin:chat"}},
            # 一条连接上常常挂着好几个模型 —— 「用哪条连接」和「用哪个模型」是两个问题。
            # 留空按这条连接的 chat 能力解析(和 llm 节点同一条路)。
            "model": {"type": "string", "description": "wfNode_translate_model", "depends_on": "profile_id", "options_from": "chat_models", "allow_custom": True, "active_when": {"engine": "builtin:chat"}},
        },
        "outputs": ["texts", "count"],
        "output_types": {"texts": "json", "count": "number"},
    },
    #: 人声/背景音分离(ADR-0016)。**产出两份新素材,原素材一个字节不动。**
    #: 3D 白模(见 executors/scenes.py 与 domain/scenes/render)。
    #: 交给布景师的**道具清单**:这个工作区里(通常是在 Blender 里建好再收进来的)哪些模型
    #: 可以摆进布景,各自多大。没有它的话,设计布景的那个 LLM 不可能凭空写出一串模型 id ——
    #: 于是自动流程里的布景永远只能是基本体拼的。
    "scene_props": {
        "external": False,
        "spends": False,
        "category": "wfCat_3d",
        "label": "wfNode_scene_props",
        "description": "wfNode_scene_props_desc",
        "config": {
            #: 值是一串逗号分隔的模型 id。挑的过程要列出这个工作区的模型、能多选,
            #: 所以给它一个专用控件(见 config_editor 的说明)。
            "model_ids": {"type": "template", "editor": "scene_models",
                          "description": "wfNode_scene_props_model_ids"},
        },
        "outputs": ["catalog", "model_ids", "count"],
        "output_labels": {
            "catalog": "wfOut_props_catalog",
            "model_ids": "wfOut_props_model_ids",
            "count": "wfOut_props_count",
        },
        "output_types": {"model_ids": "json", "count": "number"},
    },
    "scene_create": {
        "external": False,
        "spends": False,
        "category": "wfCat_3d",
        "label": "wfNode_scene_create",
        "description": "wfNode_scene_create_desc",
        "config": {
            "name": {"type": "template", "description": "wfNode_scene_create_name"},
            #: 布景就是 SceneContent 的形状 —— 物体、机位轨迹、镜头、打光。通常接一个 LLM 的结构化输出。
            "layout": {"type": "template", "required": True, "data_type": "json", "description": "wfNode_scene_create_layout"},
        },
        "outputs": ["scene_id", "shot_ids", "shot_count"],
        "output_types": {"shot_ids": "json", "shot_count": "number"},
    },
    #: 画板上是 **3D 场景格的一种填法**(和「渲白模」一起出现在场景格面板的切换里):剧本 / 分镜从连进来的文档、便签接,
    #: 搭出的场景落进这一格(有场景的格子换成新搭的,旧的还在「3D 场景」里)。它交出的是一个场景,文字是参数不是原料
    #: (boards.transforms 的判法),所以不挂在文档、便签上。
    "scene_from_text": {
        "external": False,
        "spends": True,
        "surfaces": ["workflow", "board"],
        "board_outputs": ["scene_id"],
        "board_group": "scene", "board_description": "wfNode_scene_from_text_board",
        "category": "wfCat_3d",
        "label": "wfNode_scene_from_text",
        "description": "wfNode_scene_from_text_desc",
        "config": {
            "text": {"type": "template", "required": True, "description": "wfNode_scene_from_text_text"},
            #: 一格挑模型(跨连接列,值里带着连接)—— 和「让 AI 写」同一份清单,不是「先挑连接再挑模型」两格。
            "model": {"type": "string", "options_from": "automation_chat_models", "description": "wfNode_scene_from_text_model"},
            "max_shots": {"type": "number", "default": 6, "description": "wfNode_scene_from_text_max_shots"},
            "shot_seconds": {"advanced": True, "type": "number", "default": 5, "description": "wfNode_scene_from_text_shot_seconds"},
            "aspect": {"type": "string", "default": "16:9", "options": ["16:9", "9:16", "1:1"], "description": "wfNode_scene_from_text_aspect"},
            "name": {"advanced": True, "type": "template", "description": "wfNode_scene_from_text_name"},
        },
        "outputs": ["scene_id", "shot_ids", "shot_count", "name"],
        "output_types": {"scene_id": "scene", "shot_ids": "json", "shot_count": "number", "name": "text"},
    },
    #: 不单独上画板:画板上渲白模是 **3D 场景格自己会做的事**(内置产出者 `scene_render`,见
    #: boards.producers),跑的是这同一个执行器、读的是这同一份字段声明 —— 此前一格工具格引用一格场景格,
    #: 同一件事分成两半摆在桌上。
    "scene_render": {
        "external": False,
        "spends": False,
        "surfaces": ["workflow"],
        "output_media": {"first_frame_asset_id": "image", "last_frame_asset_id": "image", "video_asset_id": "video"},
        "category": "wfCat_3d",
        "label": "wfNode_scene_render",
        "description": "wfNode_scene_render_desc",
        "config": {
            "scene_id": {"type": "template", "required": True, "options_from": "scenes",
                         "description": "wfNode_scene_render_scene_id"},
            #: 挑的是**这个场景的**镜头:换场景就换了一整套镜头 id(depends_on 清掉旧值、把场景带给选项来源)。
            #: 留空 = 场景只有一个镜头时用它 —— 运行时同一条规矩(scenes.render_shot_references),
            #: 所以不必替人把那唯一的一项写进配置;有好几个时不猜,报出来让人挑。
            "shot_id": {"type": "template", "depends_on": "scene_id", "options_from": "scene_shots",
                        "sole_option_default": True, "description": "wfNode_scene_render_shot_id"},
            #: 允许手填:整片流程里"这一镜要不要运镜视频"是逐镜决定的,值来自上游(`{{…}}`)。
            "render": {
                "type": "string", "default": "stills", "options": list(REFERENCE_RENDERS),
                "allow_custom": True, "description": "wfNode_scene_render_render",
            },
            "project_id": {"advanced": True, "type": "template", "options_from": "projects", "description": "wfNode_scene_render_project_id"},
        },
        "outputs": ["first_frame_asset_id", "last_frame_asset_id", "video_asset_id", "camera_move",
                    "skipped_models", "model_warnings"],
        "output_labels": {
            "first_frame_asset_id": "wfOut_graybox_first_frame",
            "last_frame_asset_id": "wfOut_graybox_last_frame",
            "video_asset_id": "wfOut_graybox_video",
            "camera_move": "wfOut_camera_move",
            "skipped_models": "wfOut_skipped_models",
            "model_warnings": "wfOut_model_warnings",
        },
        "output_types": {
            "first_frame_asset_id": "asset",
            "last_frame_asset_id": "asset",
            "video_asset_id": "asset",
            "skipped_models": "number",
            "model_warnings": "json",
        },
    },
    "separate_audio": {
        "external": False,
        "spends": True,
        "surfaces": ["workflow", "board"],
        "board_outputs": ["vocals_asset_id", "background_asset_id"],
        "output_media": {"vocals_asset_id": "audio", "background_asset_id": "audio"},
        "board_group": "audio", "board_description": "wfNode_separate_audio_board",
        "category": "wfCat_audio",
        "label": "wfNode_separate_audio",
        "description": "wfNode_separate_audio_desc",
        "config": {
            "asset_id": {"type": "template", "required": True, "media": ["audio", "video"],
                         "description": "wfNode_separate_audio_asset_id"},
            # auto = 用现在跑得起来的那个。点名一个引擎是给"装了好几个"的人用的。
            # **选项从注册表读** —— 在这里再写一遍引擎名,加一个引擎就得改两处,
            # 漏改的那处表现为"装好了却选不到"。
            "engine": {
                "type": "string",
                #: 提供方(ADR 0032):内置引擎、配好的分离插件;留空 = 按运行者的默认。
                "description": "wfNode_separate_audio_engine",
                "options_from": "providers.audio_separation",
            },
        },
        "outputs": ["vocals_asset_id", "background_asset_id", "engine"],
        "output_labels": {
            "vocals_asset_id": "wfOut_vocals_asset_id",
            "background_asset_id": "wfOut_background_asset_id",
        },
        "output_types": {"vocals_asset_id": "asset", "background_asset_id": "asset"},
    },
    #: 降噪(ADR-0017)。**产出一份新素材**:音频进音频出,视频进视频出(画面原样拷贝)。
    "denoise_audio": {
        "external": False,
        "spends": True,
        "surfaces": ["workflow", "board"],
        "board_outputs": ["asset_id"],
        #: 进什么出什么:视频进视频出(画面原样、只换声音),音频进音频出。此前声明成只出音频,
        #: 而整理模板正是拿它的产出(一段视频)放上视频轨。两种都列上;画板上说不清是哪一种时按
        #: board_group 画(它首先是一个音频工具,格子按音频画,见 boards.transforms.output_kinds)。
        "output_media": {"asset_id": ["audio", "video"]},
        "board_group": "audio", "board_description": "wfNode_denoise_audio_board",
        "category": "wfCat_audio",
        "label": "wfNode_denoise_audio",
        "description": "wfNode_denoise_audio_desc",
        "config": {
            "asset_id": {"type": "template", "required": True, "media": ["audio", "video"],
                         "description": "wfNode_denoise_audio_asset_id"},
            # 选项从注册表读(同分离节点)。auto = 内置的那个,它不会顺手去掉音乐。
            "engine": {
                "type": "string",
                #: 提供方(ADR 0032):内置引擎、配好的降噪插件;留空 = 按运行者的默认(不动配乐的第一个)。
                "description": "wfNode_denoise_audio_engine",
                "options_from": "providers.audio_denoise",
            },
            "strength": {
                "type": "string",
                "default": DEFAULT_STRENGTH,
                "description": "wfNode_denoise_audio_strength",
                "options": list(STRENGTHS),
            },
        },
        "outputs": ["asset_id", "engine"],
        "output_labels": {"asset_id": "wfOut_denoised_asset_id"},
        "output_types": {"asset_id": "asset"},
    },
    "generate_subtitles": {
        "external": False,
        "spends": True,
        "category": "wfCat_asset",
        "label": "wfNode_generate_subtitles",
        "description": "wfNode_generate_subtitles_desc",
        "config": {
            "sequence_id": {"type": "template", "required": True, "options_from": "sequences", "description": "wfNode_generate_subtitles_sequence_id"},
            "segments": {"type": "template", "required": True, "description": "wfNode_generate_subtitles_segments"},
            "texts": {"type": "template", "description": "wfNode_generate_subtitles_texts"},
            "keep_original": {
                "type": "string",
                "default": "no",
                "options": ["yes", "no"],
                "description": "wfNode_generate_subtitles_keep_original",
            },
            "break_long_lines": {
                "advanced": True,
                "type": "string",
                "default": "no",
                "options": ["yes", "no"],
                "description": "wfNode_generate_subtitles_break_long_lines",
            },
            "offset": {"advanced": True, "type": "number", "description": "wfNode_generate_subtitles_offset"},
            #: 段落是哪个片段的素材转出来的:给了就按片段的入点和倍速映射到时间线(offset 不再用)。
            "clip_id": {"advanced": True, "type": "template", "description": "wfNode_generate_subtitles_clip_id"},
            #: 字幕最晚到时间线上的第几秒(一般接上游那一段的 timeline_end):超出的那一截裁掉、整条落在它之后的不上屏 ——
            #: 素材比计划短时,字幕不会盖到下一段上。
            "until": {"advanced": True, "type": "number", "description": "wfNode_generate_subtitles_until"},
            "track_id": {"advanced": True, "type": "template", "depends_on": "sequence_id", "options_from": "sequence_tracks",
                         "description": "wfNode_generate_subtitles_track_id"},
            # 段落不是逐字稿、而是别的对象列表时(比如循环每一项的产物),起止和文本各在哪个字段。
            "start_field": {"advanced": True, "type": "template", "default": "start", "description": "wfNode_generate_subtitles_start_field"},
            "end_field": {"advanced": True, "type": "template", "default": "end", "description": "wfNode_generate_subtitles_end_field"},
            "text_field": {"advanced": True, "type": "template", "default": "text", "description": "wfNode_generate_subtitles_text_field"},
            # 一条能用的段落都没有时:默认报错(翻译配字幕时那意味着上游出了问题);
            # 口播字幕这种"可能整片都没有口播"的场合选 yes,交出 0 条而不是让整条流程失败。
            "allow_empty": {
                "advanced": True,
                "type": "string",
                "default": "no",
                "options": ["yes", "no"],
                "description": "wfNode_generate_subtitles_allow_empty",
            },
        },
        "outputs": ["track_id", "clip_ids", "count", "sequence_id"],
        "output_types": {"clip_ids": "json", "count": "number"},
    },
    "dub_subtitles": {
        "external": False,
        "spends": True,
        "category": "wfCat_audio",
        "label": "wfNode_dub_subtitles",
        "description": "wfNode_dub_subtitles_desc",
        "config": {
            "sequence_id": {"type": "template", "required": True, "options_from": "sequences", "description": "wfNode_dub_subtitles_sequence_id"},
            #: 同上:字幕条属于上面那条时间线,换了时间线就清掉。
            "clip_ids": {"type": "template", "required": True, "depends_on": "sequence_id",
                         "description": "wfNode_dub_subtitles_clip_ids"},
            "match_duration": {
                "type": "string",
                "default": "yes",
                "options": ["yes", "no"],
                "description": "wfNode_dub_subtitles_match_duration",
            },
            "line": {
                "type": "string",
                "default": "all",
                "options": ["all", "first", "last"],
                "description": "wfNode_dub_subtitles_line",
            },
            # 配音落轨之后原声怎么办。**「压低」不等于「听不见」** —— 闪避是 30%(≈ −10.5 dB),
            # 那是给"旁白盖在环境音之上"准备的;译配是用说话声替换说话声,压到 30% 的结果是
            # 观众同时听见两个人说话,只是一个小声点。所以给得出"静音"这一档。
            "original_audio": {
                "type": "string",
                "default": "duck",
                "options": ["duck", "mute", "keep", "separate"],
                "description": "wfNode_dub_subtitles_original_audio",
            },

            # 和「语音合成」同一对字段、同一份声明(见那里的说明)。
            "engine": {
                "type": "string",
                "default": "builtin:clone",
                "options_from": "speech_engines",
                "description": "wfNode_speech_engine",
            },
            "voice": {
                "type": "string",
                "required": True,
                "depends_on": "engine",
                "options_from": "speech_voices",
                "description": "wfNode_speech_voice",
            },
            "speed": {"advanced": True, "type": "number", "description": "wfNode_synthesize_speech_speed"},
        },
        "outputs": ["track_id", "done", "failed", "original_audio", "original_audio_note", "overlaps", "overlap_seconds",
                    "overlap_note"],
        "output_labels": {
            "original_audio": "wfOut_original_audio",
            "original_audio_note": "wfOut_original_audio_note",
            "overlaps": "wfOut_overlaps",
            "overlap_seconds": "wfOut_overlap_seconds",
            "overlap_note": "wfOut_overlap_note",
        },
        "output_types": {"done": "number", "failed": "number", "overlaps": "number", "overlap_seconds": "number"},
    },
    "loop_foreach": {
        "external": False,
        "spends": False,
        "category": "wfCat_flow",
        "label": "wfNode_loop_foreach",
        "description": "wfNode_loop_foreach_desc",
        "config": {
            "items": {
                "type": "template",
                "required": True,
                "description": "wfNode_loop_foreach_items",
            },
            "inputs": {
                "type": "object",
                "description": "wfNode_loop_foreach_inputs",
            },
            "body": {"type": "graph", "description": "wfNode_loop_foreach_body"},
            "output": {
                "type": "template",
                "description": "wfNode_loop_foreach_output",
            },
            "concurrency": {
                "advanced": True,
                "type": "number",
                "default": 1,
                "description": "wfNode_loop_foreach_concurrency",
            },
            "max_items": {"advanced": True, "type": "number", "description": "wfNode_loop_foreach_max_items"},
            "previous_initial": {"advanced": True, "type": "template", "description": "wfNode_loop_previous_initial"},
            "max_spend": {"advanced": True, "type": "number", "description": "wfNode_loop_foreach_max_spend"},
            "on_item_error": {
                "advanced": True,
                "type": "string",
                "default": "stop",
                "options": ["stop", "skip"],
                "description": "wfNode_loop_foreach_on_item_error",
            },
        },
        "outputs": ["results", "count", "dropped", "failed", "failure_note"],
        "output_types": {"failed": "json", "failure_note": "text"},
        "output_labels": {"failed": "wfOut_loop_failed"},
        #: 体内看得见什么 —— 执行器给体播种的正是这些(见 executors/loops)。
        #: 校验、画布就绪检查、引用选择器都读这一格,见 NESTED_BODY_TYPES 上那段。
        "body_scope": {"loop": ["item", "index", "previous"], "input": ["*inputs"]},
    },
    "loop_while": {
        "external": False,
        "spends": False,
        "category": "wfCat_flow",
        "label": "wfNode_loop_while",
        "description": "wfNode_loop_while_desc",
        "config": {
            "body": {"type": "graph", "description": "wfNode_loop_while_body"},
            "condition": {
                "type": "template",
                "description": "wfNode_loop_while_condition",
            },
            "max_iterations": {"advanced": True, "type": "number", "description": "wfNode_loop_while_max_iterations"},
            "output": {"type": "template", "description": "wfNode_loop_while_output"},
            "previous_initial": {"advanced": True, "type": "template", "description": "wfNode_loop_previous_initial"},
        },
        "outputs": ["results", "count", "iterations"],
        #: 没有 `input`,`loop` 底下也没有 `item`:条件循环没有「逐项」这回事,执行器只播 `loop.index` 和 `loop.previous`。
        "body_scope": {"loop": ["index", "previous"]},
    },
    "asset_query": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_asset_query",
        "description": "wfNode_asset_query_desc",
        "config": {
            "kind": {"type": "string", "description": "wfNode_asset_query_kind", "options": ["all", "video", "image", "audio"]},
            "name_contains": {"type": "template", "description": "wfNode_asset_query_name_contains"},
            "tags": {"type": "template", "description": "wfNode_asset_query_tags"},
            "limit": {"advanced": True, "type": "number", "description": "wfNode_asset_query_limit"},
        },
        "outputs": ["assets", "ids", "count"],
    },
    #: 资产库(ADR 0027 阶段 4):取一个人物 / 场景 / 道具交给下游,或把画好的图存回去。「从主题到完整视频」
    #: 先按名字取(取不到 found = 0 再去画),画完存 —— 下一部片子里同一个角色是同一张脸。
    "entity_get": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_entity_get",
        "description": "wfNode_entity_get_desc",
        "config": {
            #: 点名和按名字找**恰好用一种**(执行体两样都没有就报 wfErr_entityGetNeedsTarget)。写成 one_of,
            #: 两样都空在运行前就拦住 —— 数字人出镜带货里「挑一位主播」空着的话,此前要等脚本那次对话计完费才失败。
            "entity_id": {"type": "template", "one_of": "target", "options_from": "entities",
                          "description": "wfNode_entity_get_entity_id"},
            "kind": {"type": "string", "options": list(ENTITY_KINDS), "description": "wfNode_entity_get_kind"},
            "name": {"type": "template", "one_of": "target", "description": "wfNode_entity_get_name"},
            #: 只要这种角度的图(场景的「设计稿」这类):给了就只从这种图里挑,封面也不算 —— 老资产封面是全景时,
            #: 整片要的设计稿不会被封面顶掉;一张都没有时 asset_ids 为空,正好走「去画」那一支。
            "role": {"advanced": True, "type": "string", "options_from": "entity_roles", "depends_on": "kind",
                     "description": "wfNode_entity_get_role"},
            #: 只要单张视图(人物正 / 侧 / 背,场景俯视 / 反打 / 细节),不要三视图、设计稿这类拼版图:拼版图交给出图模型,
            #: 它会把版式一起照搬,画出几宫格(见 entities.sheet_views)。
            "views": {"advanced": True, "type": "string", "default": "no", "options": ["no", "yes"],
                      "description": "wfNode_entity_get_views"},
            "limit": {"advanced": True, "type": "number", "description": "wfNode_entity_get_limit"},
        },
        "outputs": ["entity_id", "found", "name", "description", "prompt", "asset_ids", "asset_id", "voice_engine", "voice_id"],
        "output_types": {"found": "number", "name": "text", "description": "text", "prompt": "text"},
    },
    #: 拼版参考图拆成单张视图挂回资产(entities.sheet_views):三视图 → 正 / 侧 / 背,设计稿 → 俯视 / 反打 / 细节。
    #: 拆过的不再拆。整片 / 漫剧在认出或画完每个角色、场景之后跑它,逐镜画关键帧时只交单张视图。
    "entity_sheet_views": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_entity_sheet_views",
        "description": "wfNode_entity_sheet_views_desc",
        "config": {
            "entity_id": {"type": "template", "one_of": "target", "options_from": "entities",
                          "description": "wfNode_entity_get_entity_id"},
            "kind": {"type": "string", "options": list(ENTITY_KINDS), "description": "wfNode_entity_get_kind"},
            "name": {"type": "template", "one_of": "target", "description": "wfNode_entity_get_name"},
        },
        "outputs": ["entity_id", "asset_ids", "count"],
        "output_types": {"count": "number"},
    },
    "entity_list": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_entity_list",
        "description": "wfNode_entity_list_desc",
        "config": {
            "kind": {"type": "string", "options": list(ENTITY_KINDS), "description": "wfNode_entity_list_kind"},
            "tag": {"type": "template", "description": "wfNode_entity_list_tag"},
            "query": {"type": "template", "description": "wfNode_entity_list_query"},
            "limit": {"advanced": True, "type": "number", "description": "wfNode_entity_list_limit"},
        },
        "outputs": ["entities", "count", "text"],
        "output_types": {"entities": "json", "count": "number", "text": "text"},
    },
    "entity_save": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_entity_save",
        "description": "wfNode_entity_save_desc",
        "config": {
            "kind": {"type": "string", "required": True, "options": list(ENTITY_KINDS), "description": "wfNode_entity_save_kind"},
            "name": {"type": "template", "required": True, "description": "wfNode_entity_save_name"},
            "prompt": {"type": "template", "description": "wfNode_entity_save_prompt"},
            "description": {"type": "template", "description": "wfNode_entity_save_description"},
            #: `editor: "asset_grid"`:一起挑好几份素材,和「要模型看的图片」同一个控件(见 AssetGridField)。
            #: 只写 `editor`,`lines` / `entry_labels` 都不声明 —— 所以值照旧是逗号分隔的素材 id 串,也没有角色角标。
            #: `media`:这一格挂的是参考图,**图片和视频都收**(视频当参考在这一格是合法的),所以两种都列。
            "asset_ids": {
                "type": "template", "description": "wfNode_entity_save_asset_ids",
                "media": ["image", "video"], "editor": "asset_grid",
            },
            "role": {"type": "string", "options_from": "entity_roles", "depends_on": "kind", "description": "wfNode_entity_save_role"},
            "tags": {"advanced": True, "type": "template", "description": "wfNode_entity_save_tags"},
            "if_exists": {"advanced": True, "type": "string", "default": "merge", "options": ["merge", "new"], "description": "wfNode_entity_save_if_exists"},
            #: 人物的嗓子(人物资产的 `voice`,ADR 0087):「引擎 + 音色」一对,和念稿节点同一个控件。音色空着 = 不设;
            #: 合并时只在它还没有嗓子时填(同提示词描述:人手选过的不被一次运行覆盖)。整片按说话的角色配音读的就是它(ADR 0096)。
            "engine": {"advanced": True, "type": "string", "options_from": "speech_engines", "description": "wfNode_speech_engine"},
            "voice": {"advanced": True, "type": "template", "depends_on": "engine", "options_from": "speech_voices",
                      "description": "wfNode_entity_save_voice"},
        },
        "outputs": ["entity_id", "created", "added", "name"],
        "output_types": {"created": "number", "added": "number", "name": "text"},
    },
    #: 资产格的两项能力(ADR 0027 §3「画板」):拿这个资产现有的参考图再画几张「同一个」,画成的按角度挂回去。
    #: 画板上宿主就是那一格资产(`entity_id` 字段装的是资产,boards.tools 的 entity 接口),产出新建在右边;
    #: 工作流里点名一个资产,或接上游「取资产」「存成资产」给的 id。每一张是一次付费的生成。
    "entity_angles": {
        "external": False,
        "spends": True,
        "effects": "paid",
        "surfaces": ["workflow", "board"],
        "board_outputs": ["asset_ids"],
        "output_media": {"asset_ids": "image"},
        "board_group": "entity", "board_description": "wfNode_entity_angles_board",
        "category": "wfCat_ai",
        "label": "wfNode_entity_angles",
        "description": "wfNode_entity_angles_desc",
        "config": {
            "entity_id": {"type": "template", "required": True, "data_type": "entity", "options_from": "entities",
                          "description": "wfNode_entity_angles_entity_id"},
            "model": {"type": "string", "options_from": "reference_image_models", "description": "wfNode_entity_model"},
            "scope": {"type": "string", "default": "missing", "options": ["missing", "all"],
                      "description": "wfNode_entity_angles_scope"},
        },
        "outputs": ["asset_ids", "asset_id", "entity_id", "added", "failed"],
        "output_types": {"asset_ids": "asset", "added": "number", "failed": "number"},
    },
    "entity_expressions": {
        "external": False,
        "spends": True,
        "effects": "paid",
        "surfaces": ["workflow", "board"],
        "board_outputs": ["asset_ids"],
        "output_media": {"asset_ids": "image"},
        "board_group": "entity", "board_description": "wfNode_entity_expressions_board",
        "category": "wfCat_ai",
        "label": "wfNode_entity_expressions",
        "description": "wfNode_entity_expressions_desc",
        "config": {
            "entity_id": {"type": "template", "required": True, "data_type": "entity",
                          "options_from": "entities.character", "description": "wfNode_entity_expressions_entity_id"},
            "model": {"type": "string", "options_from": "reference_image_models", "description": "wfNode_entity_model"},
            "expressions": {"type": "template", "description": "wfNode_entity_expressions_expressions"},
        },
        "outputs": ["asset_ids", "asset_id", "entity_id", "added", "failed"],
        "output_types": {"asset_ids": "asset", "added": "number", "failed": "number"},
    },
    #: 数字人(ADR 0028 §4):配音 → 说话照片 / 改口型。画板上分别是人物资产格、图片格、视频格的能力。每一次都是付费生成。
    "entity_speak": {
        "external": False,
        "spends": True,
        "effects": "paid",
        "surfaces": ["workflow", "board"],
        "board_outputs": ["asset_id", "audio_asset_id"],
        "output_media": {"asset_id": "video", "audio_asset_id": "audio"},
        "board_group": "entity", "board_description": "wfNode_entity_speak_board",
        "category": "wfCat_ai",
        "label": "wfNode_entity_speak",
        "description": "wfNode_entity_speak_desc",
        "config": {
            "entity_id": {"type": "template", "required": True, "data_type": "entity", "options_from": "entities.character",
                          "description": "wfNode_entity_speak_entity_id"},
            "text": {"type": "template", "required": True, "description": "wfNode_talking_text"},
            "model": {"type": "string", "options_from": "speech_video_models", "description": "wfNode_talking_model"},
            "resolution": {"advanced": True, "type": "string", "depends_on": "model", "options_from": "speech_video_resolutions",
                           "description": "wfNode_talking_resolution"},
        },
        #: `cues`:这段话的字幕(时间是这段视频里的,铺上时间线时交给「生成字幕」按片段映射,见 executors/talking)。
        "outputs": ["asset_id", "asset_ids", "audio_asset_id", "cues"],
        "output_types": {"cues": "json"},
    },
    #: 只在工作流和智能体里(维护者 2026-11-25:「图片节点不需要这个让它说话能力吧」)。画板上要让一个人说话,用人物资产格的
    #: 「让它说话」(entity_speak):嗓子、正面图都是这个人物自己的。
    "image_speak": {
        "external": False,
        "spends": True,
        "effects": "paid",
        "surfaces": ["workflow"],
        "output_media": {"asset_id": "video", "audio_asset_id": "audio"},
        "category": "wfCat_ai",
        "label": "wfNode_image_speak",
        "description": "wfNode_image_speak_desc",
        "config": {
            "asset_id": {"type": "template", "required": True, "media": "image", "description": "wfNode_image_speak_asset_id"},
            #: 音频接上游的(长稿分段配好的一段)。
            "audio_asset_id": {"type": "template", "media": "audio", "description": "wfNode_image_speak_audio"},
            "text": {"type": "template", "description": "wfNode_image_speak_text"},
            "engine": {"type": "string", "default": "builtin:clone", "options_from": "speech_engines", "description": "wfNode_speech_engine"},
            "voice": {"type": "string", "depends_on": "engine", "options_from": "speech_voices", "description": "wfNode_speech_voice"},
            "model": {"type": "string", "options_from": "speech_video_models", "description": "wfNode_talking_model"},
            "resolution": {"advanced": True, "type": "string", "depends_on": "model", "options_from": "speech_video_resolutions",
                           "description": "wfNode_talking_resolution"},
            "consent": {"type": "string", "required": True, "options": ["yes"], "description": "wfNode_talking_consent"},
            #: 这一句怎么说(表情、动作、情绪),拼进说话照片的提示词;只交给收提示词的模型(ComfyUI 上的 H3 数字人这类)。
            "prompt": {"advanced": True, "type": "template", "description": "wfNode_image_speak_prompt"},
        },
        "outputs": ["asset_id", "asset_ids", "audio_asset_id"],
    },
    #: 给一张图重新打光(ADR 0108):原图当参考图交给一个收参考图的图片模型,灯位(几个数)由执行器翻成一段打光指令。
    #: 灯位相对**画面**:方位 0 = 从镜头这边(顺光)、90 = 画面右侧、180 = 背后(逆光)、270 = 左侧;高度 0 = 与视线齐平、90 = 正顶光。
    #: 方向球、预设和三个滑杆是**一个控件**(`editor: "light_rig"`,前端 nodeForms/LightRigField):另外四格 `edited_by` 它。
    "image_relight": {
        "external": False,
        "spends": True,
        "effects": "paid",
        "surfaces": ["workflow", "board"],
        "board_outputs": ["asset_id"],
        "output_media": {"asset_id": "image"},
        "board_group": "image", "board_description": "wfNode_image_relight_board",
        "category": "wfCat_ai",
        "label": "wfNode_image_relight",
        "description": "wfNode_image_relight_desc",
        "config": {
            "asset_id": {"type": "template", "required": True, "media": "image", "description": "wfNode_image_relight_asset_id"},
            "light_azimuth": {"type": "number", "label": "wfField_light_azimuth", "default": 315, "editor": "light_rig",
                              "description": "wfNode_image_relight_azimuth"},
            "light_elevation": {"type": "number", "label": "wfField_light_elevation", "default": 45, "edited_by": "light_azimuth",
                                "description": "wfNode_image_relight_elevation"},
            "light_temperature": {"type": "number", "label": "wfField_light_temperature", "default": 5500, "edited_by": "light_azimuth",
                                  "description": "wfNode_image_relight_temperature"},
            "light_softness": {"type": "number", "label": "wfField_light_softness", "default": 0.5, "edited_by": "light_azimuth",
                               "description": "wfNode_image_relight_softness"},
            "light_intensity": {"type": "number", "label": "wfField_light_intensity", "default": 60, "edited_by": "light_azimuth",
                                "description": "wfNode_image_relight_intensity"},
            "model": {"type": "string", "options_from": "reference_image_models", "description": "wfNode_image_relight_model"},
            #: 补一句是什么光(「霓虹灯」「黄昏的窗光」),接在打光指令后面。可空。
            "prompt": {"type": "template", "description": "wfNode_image_relight_prompt"},
        },
        "outputs": ["asset_id", "asset_ids"],
    },
    #: 从一张图里框一块留下来(ADR 0110):框是四个比例(占摆正后原图宽 / 高的几分之几),本机切、不花钱。
    #: 框是**一个控件**(`editor: "crop_frame"`,前端 nodeForms/CropFrameField):另外三格 `edited_by` 它。
    "image_crop": {
        "external": False,
        "spends": False,
        "surfaces": ["workflow", "board"],
        "board_outputs": ["asset_id"],
        "output_media": {"asset_id": "image"},
        "board_group": "image", "board_description": "wfNode_image_crop_board",
        "category": "wfCat_asset",
        "label": "wfNode_image_crop",
        "description": "wfNode_image_crop_desc",
        "config": {
            "asset_id": {"type": "template", "required": True, "media": "image", "description": "wfNode_image_crop_asset_id"},
            "crop_x": {"type": "number", "label": "wfField_crop_x", "default": 0, "editor": "crop_frame",
                       "description": "wfNode_image_crop_x"},
            "crop_y": {"type": "number", "label": "wfField_crop_y", "default": 0, "edited_by": "crop_x",
                       "description": "wfNode_image_crop_y"},
            "crop_width": {"type": "number", "label": "wfField_crop_width", "default": 1, "edited_by": "crop_x",
                           "description": "wfNode_image_crop_width"},
            "crop_height": {"type": "number", "label": "wfField_crop_height", "default": 1, "edited_by": "crop_x",
                            "description": "wfNode_image_crop_height"},
        },
        "outputs": ["asset_id", "source_asset_id"],
        "wiring_outputs": ["source_asset_id"],
    },
    #: 局部重绘(ADR 0110):画出要改的地方、写一句改成什么;任选能改图的模型(收蒙版的排前面),结果按蒙版贴回原图 ——
    #: 蒙版外逐像素是原图。蒙版是主控件(`editor: "mask_paint"`):就地打开蒙版编辑器,底图是这一张。
    "image_inpaint": {
        "external": False,
        "spends": True,
        "effects": "paid",
        "surfaces": ["workflow", "board"],
        "board_outputs": ["asset_id"],
        "output_media": {"asset_id": "image"},
        "board_group": "image", "board_description": "wfNode_image_inpaint_board",
        "category": "wfCat_ai",
        "label": "wfNode_image_inpaint",
        "description": "wfNode_image_inpaint_desc",
        "config": {
            "asset_id": {"type": "template", "required": True, "media": "image", "description": "wfNode_image_inpaint_asset_id"},
            #: 蒙版是参数,不是宿主:这一项只挂在图片格上一次(boards.transforms 的 `board_host`)。
            "mask_asset_id": {"type": "template", "required": True, "media": "image", "board_host": False,
                              "label": "wfField_mask_asset_id", "editor": "mask_paint",
                              "description": "wfNode_image_inpaint_mask"},
            "prompt": {"type": "template", "required": True, "description": "wfNode_image_inpaint_prompt"},
            "model": {"type": "string", "options_from": "inpaint_models", "description": "wfNode_image_inpaint_model"},
        },
        "outputs": ["asset_id", "asset_ids"],
    },
    #: 只在工作流和智能体里(维护者 2026-11-25:画板上「这个节点对口型能力去掉」)。
    "video_lipsync": {
        "external": False,
        "spends": True,
        "effects": "paid",
        "surfaces": ["workflow"],
        "category": "wfCat_ai",
        "label": "wfNode_video_lipsync",
        "description": "wfNode_video_lipsync_desc",
        "config": {
            "asset_id": {"type": "template", "required": True, "media": "video", "description": "wfNode_video_lipsync_asset_id"},
            "audio_asset_id": {"type": "template", "media": "audio", "description": "wfNode_video_lipsync_audio"},
            "text": {"type": "template", "description": "wfNode_video_lipsync_text"},
            "engine": {"type": "string", "default": "builtin:clone", "options_from": "speech_engines", "description": "wfNode_speech_engine"},
            "voice": {"type": "string", "depends_on": "engine", "options_from": "speech_voices", "description": "wfNode_speech_voice"},
            "model": {"type": "string", "options_from": "lipsync_models", "description": "wfNode_talking_model"},
            "consent": {"type": "string", "required": True, "options": ["yes"], "description": "wfNode_talking_consent"},
        },
        "outputs": ["asset_id", "asset_ids", "audio_asset_id"],
    },
    "dub_lipsync": {
        "external": False,
        "spends": True,
        #: 每一块有配音的原片是一次付费的改口型。
        "effects": "paid",
        "category": "wfCat_ai",
        "label": "wfNode_dub_lipsync",
        "description": "wfNode_dub_lipsync_desc",
        "config": {
            "sequence_id": {"type": "template", "required": True, "options_from": "sequences", "description": "wfNode_dub_lipsync_sequence_id"},
            #: 同上:原片那一段属于上面那条时间线,换了时间线就清掉(否则跑起来是 wfErr_dubLipsyncNeedsClip)。
            "clip_id": {"type": "template", "required": True, "depends_on": "sequence_id",
                        "description": "wfNode_dub_lipsync_clip_id"},
            "track_id": {"type": "template", "required": True, "depends_on": "sequence_id", "options_from": "sequence_tracks",
                         "description": "wfNode_dub_lipsync_track_id"},
            "model": {"type": "string", "options_from": "lipsync_models", "description": "wfNode_talking_model"},
            "consent": {"type": "string", "required": True, "options": ["yes"], "description": "wfNode_talking_consent"},
        },
        "outputs": ["asset_id", "clip_id", "track_id", "chunk_count", "generated_count", "reused_count"],
        "output_types": {"chunk_count": "number", "generated_count": "number", "reused_count": "number"},
    },
    "talking_segments": {
        "external": False,
        "spends": True,
        #: 逐句配音:走 TTS,云端引擎按字计费。
        "effects": "paid",
        "category": "wfCat_ai",
        "label": "wfNode_talking_segments",
        "description": "wfNode_talking_segments_desc",
        "config": {
            "text": {"type": "template", "required": True, "description": "wfNode_talking_segments_text"},
            "engine": {"type": "string", "default": "builtin:clone", "options_from": "speech_engines", "description": "wfNode_speech_engine"},
            #: 必填,和「语音合成」同一条:执行体空着就报 wfErr_talkingNeedsVoice —— 声明成必填,运行前就拦住。
            "voice": {"type": "string", "required": True, "depends_on": "engine", "options_from": "speech_voices",
                      "description": "wfNode_speech_voice"},
            "model": {"type": "string", "options_from": "speech_video_models", "description": "wfNode_talking_segments_model"},
            "max_seconds": {"advanced": True, "type": "number", "description": "wfNode_talking_segments_max_seconds"},
        },
        #: `model`:按哪个说话照片模型的上限切的段 —— 下游「让它说话」的模型接它,两步用的是同一个。
        "outputs": ["segments", "cues", "count", "duration", "model"],
        "output_types": {"segments": "json", "cues": "json", "count": "number", "duration": "number"},
    },
    "asset_tag": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_asset_tag",
        "description": "wfNode_asset_tag_desc",
        "config": {
            #: 挑一组要打标签的素材:`editor` 点名共用格子控件(见 AssetGridField)。
            #: **没声明 `media`** = 什么素材都收 —— 打标签本来就不限种类(图片、视频、音频、文档都能打),
            #: 所以这里的格子比「要模型看的图片」宽:列出来的、能传的都不止图片。
            "asset_ids": {
                "type": "template",
                "required": True,
                "description": "wfNode_asset_tag_asset_ids",
                "editor": "asset_grid",
            },
            "tags": {"type": "template", "required": True, "description": "wfNode_asset_tag_tags"},
            "mode": {
                "type": "string",
                "description": "wfNode_asset_tag_mode",
                "options": ["add", "remove", "replace"],
            },
        },
        "outputs": ["updated", "count"],
    },
    "asset_update": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_asset_update",
        "description": "wfNode_asset_update_desc",
        "config": {
            #: 同上:一次改好几份素材,走共用格子控件;没声明 `media` = 什么素材都能进来改。
            "asset_ids": {
                "type": "template", "required": True, "description": "wfNode_asset_update_asset_ids",
                "editor": "asset_grid",
            },
            "name": {"type": "template", "description": "wfNode_asset_update_name"},
            "project_id": {"type": "template", "options_from": "projects", "description": "wfNode_asset_update_project_id"},
        },
        "outputs": ["updated", "count"],
    },
    "project_create": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_project_create",
        "description": "wfNode_project_create_desc",
        "config": {
            "name": {"type": "template", "required": True, "description": "wfNode_project_create_name"},
        },
        "outputs": ["project_id", "name"],
    },
    "project_sequence_create": {
        "external": False,
        "spends": False,
        "category": "wfCat_asset",
        "label": "wfNode_project_sequence_create",
        "description": "wfNode_project_sequence_create_desc",
        "config": {
            "name": {"type": "template", "required": True, "description": "wfNode_project_sequence_create_name"},
            "project_id": {"advanced": True, "type": "template", "options_from": "projects",
                           "description": "wfNode_project_sequence_create_project_id"},
            "width": {"type": "number", "description": "wfNode_project_sequence_create_width"},
            "height": {"type": "number", "description": "wfNode_project_sequence_create_height"},
            "fps": {"type": "number", "description": "wfNode_project_sequence_create_fps"},
        },
        "outputs": ["project_id", "sequence_id", "video_track_id", "audio_track_id", "name"],
    },
    # 组合/嵌套:把工作流当子流程调用,声明工作流的输出契约。
    "call_workflow": {
        "external": True,
        "spends": False,
        "category": "wfCat_flow",
        "label": "wfNode_call_workflow",
        "description": "wfNode_call_workflow_desc",
        "config": {
            "workflow_id": {"type": "string", "required": True, "description": "wfNode_call_workflow_workflow_id", "options_from": "callable_workflows"},
            "inputs": {"type": "object", "description": "wfNode_call_workflow_inputs"},
        },
        "outputs": ["output"],
    },
    "output": {
        "external": False,
        "spends": False,
        "category": "wfCat_flow",
        "label": "wfNode_output",
        "description": "wfNode_output_desc",
        "config": {
            "values": {"type": "object", "description": "wfNode_output_values"},
        },
        "outputs": ["output"],
        # 一张动态映射同时扮演两侧契约:左边逐项接收要交付的值，右边逐项暴露给下游。
        # 路径写的是执行上下文里的真实位置，画布和数据边都不需要认识 output 节点。
        "port_maps": {"values": {"input": "values", "output": "output"}},
    },
    "subgraph": {
        "external": False,
        "spends": False,
        "category": "wfCat_flow",
        "label": "wfNode_subgraph",
        "description": "wfNode_subgraph_desc",
        "config": {
            "inputs": {"type": "object", "description": "wfNode_subgraph_inputs"},
            "body": {"type": "graph", "description": "wfNode_subgraph_body"},
            "output": {"type": "template", "description": "wfNode_subgraph_output"},
        },
        "outputs": ["output"],
        "body_scope": {"input": ["*inputs"]},
    },
    # 浏览器自动化(RPA):在隔离浏览器会话里自动化操作网页,与发布登录完全隔离。
    # 典型链路:打开浏览器 → 导航/点击/输入/等待 → 提取 → 关闭。session 输出串起整条链。
    "browser_open": {
        "external": True,
        "spends": False,
        "category": "wfCat_browser",
        "label": "wfNode_browser_open",
        "description": "wfNode_browser_open_desc",
        "config": {
            "url": {"type": "template", "description": "wfNode_browser_open_url"},
            "session_mode": {
                "type": "string", "options": ["ephemeral", "named", "pool"], "default": "ephemeral",
                "description": "wfNode_browser_open_session_mode",
            },
            #: 只在对应的模式下出现、也只在那时必填(active_when + required,表单和运行前校验读同一条声明)。
            "session_name": {
                "type": "template", "required": True, "active_when": {"session_mode": "named"},
                "description": "wfNode_browser_open_session_name",
            },
            "profile_id": {
                "type": "string", "required": True, "active_when": {"session_mode": "pool"},
                "label": "wfField_browser_profile",
                "description": "wfNode_browser_open_profile_id", "options_from": "browser_profiles",
            },
            "allow_error_page": {
                "advanced": True, "type": "string", "options": ["false", "true"], "default": "false",
                "description": "wfNode_browser_allow_error_page",
            },
        },
        "outputs": ["session", "notice", "status"],
        "output_labels": {"notice": "wfOut_browser_open_notice", "status": "wfOut_browser_http_status"},
    },
    "browser_navigate": {
        "external": True,
        "spends": False,
        "category": "wfCat_browser",
        "label": "wfNode_browser_navigate",
        "description": "wfNode_browser_navigate_desc",
        "config": {
            "session": {"type": "string", "required": True, "description": "wfNode_browser_navigate_session"},
            "url": {"type": "template", "required": True, "description": "wfNode_browser_navigate_url"},
            "allow_error_page": {
                "advanced": True, "type": "string", "options": ["false", "true"], "default": "false",
                "description": "wfNode_browser_allow_error_page",
            },
        },
        #: 状态码见「允许错误页」;打开的地址本身是个文件时(PDF、mp4 直链……)浏览器会下载它:不弹框,直接进
        #: 素材库,交出素材 id(没下载是空串)。
        "outputs": ["session", "status", "asset_id"],
        "output_labels": {"status": "wfOut_browser_http_status", "asset_id": "wfOut_browser_downloaded_asset"},
    },
    "browser_click": {
        "external": True,
        "spends": False,
        "category": "wfCat_browser",
        "label": "wfNode_browser_click",
        "description": "wfNode_browser_click_desc",
        "config": {
            "session": {"type": "string", "required": True, "description": "wfNode_browser_click_session"},
            #: 按选择器还是按文字点,恰好一个(one_of):两个都填时执行器只认选择器,文字那格静悄悄地不起作用。
            "selector": {"type": "template", "one_of": "target", "description": "wfNode_browser_click_selector"},
            "text": {"type": "template", "one_of": "target", "description": "wfNode_browser_click_text"},
            "exact": {"advanced": True, "type": "string", "options": ["false", "true"], "description": "wfNode_browser_click_exact"},
            "wait_ms": {"advanced": True, "type": "number", "description": "wfNode_browser_click_wait_ms"},
            "frame": {"advanced": True, "type": "template", "description": "wfNode_browser_frame"},
        },
        #: 点的是下载链接时,文件不弹框、直接进素材库,交出素材 id(没下载就是空串)。
        "outputs": ["session", "asset_id"],
        "output_labels": {"asset_id": "wfOut_browser_downloaded_asset"},
    },
    "browser_input": {
        "external": True,
        "spends": False,
        "category": "wfCat_browser",
        "label": "wfNode_browser_input",
        "description": "wfNode_browser_input_desc",
        "config": {
            "session": {"type": "string", "required": True, "description": "wfNode_browser_input_session"},
            "selector": {"type": "template", "required": True, "description": "wfNode_browser_input_selector"},
            "value": {"type": "template", "description": "wfNode_browser_input_value"},
            "wait_ms": {"advanced": True, "type": "number", "description": "wfNode_browser_input_wait_ms"},
            "frame": {"advanced": True, "type": "template", "description": "wfNode_browser_frame"},
        },
        "outputs": ["session"],
    },
    "browser_upload": {
        "external": True,
        "spends": False,
        "category": "wfCat_browser",
        "label": "wfNode_browser_upload",
        "description": "wfNode_browser_upload_desc",
        "config": {
            "session": {"type": "string", "required": True, "description": "wfNode_browser_upload_session"},
            "selector": {"advanced": True, "type": "template", "description": "wfNode_browser_upload_selector"},
            #: 两样都给时上传会报错(不替人挑,见 host_files.upload_source),所以没有「引用在前、兜底在后」。
            "asset_id": {"type": "template", "one_of": "source", "one_of_strict": True,
                         "description": "wfNode_browser_upload_asset_id"},
            "file_path": {"type": "template", "one_of": "source", "one_of_strict": True,
                          "description": "wfNode_browser_upload_file_path"},
            "timeout_ms": {"advanced": True, "type": "number", "description": "wfNode_browser_upload_timeout_ms"},
            "frame": {"advanced": True, "type": "template", "description": "wfNode_browser_frame"},
        },
        "outputs": ["session"],
    },
    "browser_extract": {
        "external": True,
        "spends": False,
        "category": "wfCat_browser",
        "label": "wfNode_browser_extract",
        "description": "wfNode_browser_extract_desc",
        "config": {
            "session": {"type": "string", "required": True, "description": "wfNode_browser_extract_session"},
            "selector": {"type": "template", "required": True, "description": "wfNode_browser_extract_selector"},
            "attribute": {"advanced": True, "type": "template", "description": "wfNode_browser_extract_attribute"},
            "all": {"advanced": True, "type": "string", "options": ["false", "true"], "description": "wfNode_browser_extract_all"},
            "allow_missing": {
                "advanced": True, "type": "string", "options": ["false", "true"],
                "description": "wfNode_browser_extract_allow_missing",
            },
            "frame": {"advanced": True, "type": "template", "description": "wfNode_browser_frame"},
        },
        "outputs": ["session", "value"],
    },
    "browser_wait": {
        "external": True,
        "spends": False,
        "category": "wfCat_browser",
        "label": "wfNode_browser_wait",
        "description": "wfNode_browser_wait_desc",
        "config": {
            "session": {"type": "string", "required": True, "description": "wfNode_browser_wait_session"},
            #: 等什么,三选一(one_of),三个都在第一屏:此前网址和文字收在高级里,只看第一屏的人以为只能等元素。
            "selector": {"type": "template", "one_of": "condition", "description": "wfNode_browser_wait_selector"},
            "url_contains": {"type": "template", "one_of": "condition", "description": "wfNode_browser_wait_url_contains"},
            "text": {"type": "template", "one_of": "condition", "description": "wfNode_browser_wait_text"},
            "gone": {"advanced": True, "type": "string", "options": ["false", "true"], "description": "wfNode_browser_wait_gone"},
            "timeout_ms": {"advanced": True, "type": "number", "description": "wfNode_browser_wait_timeout_ms"},
            "frame": {"advanced": True, "type": "template", "description": "wfNode_browser_frame"},
        },
        "outputs": ["session"],
    },
    "browser_scroll": {
        "external": True,
        "spends": False,
        "category": "wfCat_browser",
        "label": "wfNode_browser_scroll",
        "description": "wfNode_browser_scroll_desc",
        "config": {
            "session": {"type": "string", "required": True, "description": "wfNode_browser_scroll_session"},
            "selector": {"type": "template", "description": "wfNode_browser_scroll_selector"},
            "dy": {"advanced": True, "type": "number", "description": "wfNode_browser_scroll_dy"},
            "allow_missing": {
                "advanced": True, "type": "string", "options": ["false", "true"],
                "description": "wfNode_browser_scroll_allow_missing",
            },
            "frame": {"advanced": True, "type": "template", "description": "wfNode_browser_frame"},
        },
        "outputs": ["session"],
    },
    "browser_evaluate": {
        "external": True,
        "spends": False,
        "category": "wfCat_browser",
        "label": "wfNode_browser_evaluate",
        "description": "wfNode_browser_evaluate_desc",
        "config": {
            "session": {"type": "string", "required": True, "description": "wfNode_browser_evaluate_session"},
            #: 脚本本身**不插值**(code 字段一律不插,见 binding.interpolate_node_config);要用上游的值放进 input,
            #: 脚本里按 `input.名字` 读 —— 值作为 JSON 数据交进去,拼不进代码。
            "expression": {"type": "code", "required": True, "description": "wfNode_browser_evaluate_expression"},
            "input": {"type": "object", "description": "wfNode_browser_evaluate_input"},
            # 长读脚本(分页拉评论这种)声明自己的预算;缺省 20s,上限三分钟。
            "timeout_ms": {"advanced": True, "type": "number", "description": "wfNode_browser_evaluate_timeout"},
        },
        "outputs": ["session", "value"],
    },
    #: 会话里开着几个页面时(新窗口、target=_blank 会进会话的页面列表并自动切过去):切到某一页,或关掉
    #: 当前页。单独一个节点而不是并进「打开网址」:那个节点的意思是「当前页去这个地址」,再塞进「换一页」
    #: 「关一页」,同一个表单就有三种互不相干的填法,输出也说不清是哪一页的。
    "browser_page": {
        "external": True,
        "spends": False,
        "category": "wfCat_browser",
        "label": "wfNode_browser_page",
        "description": "wfNode_browser_page_desc",
        "config": {
            "session": {"type": "string", "required": True, "description": "wfNode_browser_page_session"},
            "operation": {
                "type": "string", "options": ["switch", "close"], "default": "switch",
                "label": "wfField_browser_page_operation", "description": "wfNode_browser_page_operation",
            },
            "by": {
                "type": "string", "options": ["index", "title", "url"], "default": "index",
                "active_when": {"operation": "switch"},
                "label": "wfField_browser_page_by", "description": "wfNode_browser_page_by",
            },
            "value": {
                "type": "template", "required": True, "active_when": {"operation": "switch"},
                "description": "wfNode_browser_page_value",
            },
        },
        "outputs": ["session", "url", "title", "count"],
        "output_labels": {
            "url": "wfOut_browser_page_url", "title": "wfOut_browser_page_title", "count": "wfOut_browser_page_count",
        },
    },
    #: 截这一页存进素材库。截图本身和浏览器会话顶栏的「截屏」是同一份实现(electron/browser/page/pageCapture);
    #: 框选要人拖,节点里换成「某个元素」。
    "browser_screenshot": {
        "external": True,
        "spends": False,
        "category": "wfCat_browser",
        "label": "wfNode_browser_screenshot",
        "description": "wfNode_browser_screenshot_desc",
        "config": {
            "session": {"type": "string", "required": True, "description": "wfNode_browser_screenshot_session"},
            "mode": {
                "type": "string", "options": ["visible", "full", "element"], "default": "visible",
                "description": "wfNode_browser_screenshot_mode",
            },
            "selector": {
                "type": "template", "required": True, "active_when": {"mode": "element"},
                "description": "wfNode_browser_screenshot_selector",
            },
            "name": {"advanced": True, "type": "template", "description": "wfNode_browser_screenshot_name"},
            #: 截会话里的哪一页(新窗口会进会话的页面列表):不在前台、甚至从没显示过的页面也截得到。
            "page_by": {
                "advanced": True, "type": "string", "options": ["current", "index", "title", "url"], "default": "current",
                "label": "wfField_browser_screenshot_page_by", "description": "wfNode_browser_screenshot_page_by",
            },
            "page_value": {
                "advanced": True, "type": "template", "required": True,
                "active_when": {"page_by": ["index", "title", "url"]},
                "label": "wfField_browser_screenshot_page_value", "description": "wfNode_browser_page_value",
            },
            "wait_ms": {
                "advanced": True, "type": "number", "active_when": {"mode": "element"},
                "description": "wfNode_browser_screenshot_wait_ms",
            },
        },
        "outputs": ["session", "asset_id"],
        "output_labels": {"asset_id": "wfOut_browser_screenshot_asset"},
    },
    "browser_close": {
        "external": True,
        "spends": False,
        "category": "wfCat_browser",
        "label": "wfNode_browser_close",
        "description": "wfNode_browser_close_desc",
        "config": {
            "session": {"type": "string", "required": True, "description": "wfNode_browser_close_session"},
        },
        "outputs": [],
    },
}
