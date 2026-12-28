"""节点到智能体工具的单一映射。工具能实现相近目标，逐项复现节点行为仍要走工作流执行器。"""

from __future__ import annotations

#: 节点类型 → 对应的智能体工具名。
NODE_TO_TOOL: dict[str, str] = {
    "delay": "sleep",
    # 时间线:两侧同名同义。节点收的操作数组和 edit_timeline 工具收的是**同一份清单**
    # (domain/sequences/operations.EDIT_OP_KINDS)—— 不是抄的,是同一个常量。
    "edit_timeline": "edit_timeline",
    "inspect_sequence": "inspect_sequence",
    # 「素材」节点只是把一个 id 交给下游 —— 智能体本来就直接拿着 id 说话,
    # 不需要这层。list_assets 是它找素材的那条路。
    "asset": "list_assets",
    # 这三个是**同一件事的常用形状**:画布上让人填表比手写一条 insert_clip 好用得多,
    # 而智能体不需要这层 —— 它本来就是在写那条操作。都由 edit_timeline 承担。
    "timeline_append": "edit_timeline",
    "timeline_add_track": "edit_timeline",
    #: 铺配乐 = 加一条音轨、插一段、设音量 / 淡变 / 闪避,智能体用 edit_timeline 的这几条操作就写得出来。
    "timeline_background_music": "edit_timeline",
    "timeline_clear": "edit_timeline",
    "timeline_cut_ranges": "edit_timeline",
    # 同上:一条字幕就是一段文本片段(edit_timeline 的 insert_text_clip)。画布上"按逐字稿
    # 批量铺字幕"值得一个表单,而智能体本来就是在逐条写那个操作。
    "generate_subtitles": "edit_timeline",
    "dub_subtitles": "dub_subtitles",
    # 布景师要知道「有哪些道具能摆」。智能体那边是同一个问题,所以是同一份清单。
    "scene_props": "list_scene_models",
    "transcribe_asset": "transcribe_asset",
    "export_sequence": "render_sequence",
    "document_to_markdown": "read_document",
    "video_to_gif": "convert_video_to_gif",
    "media_clip": "clip_media",
    "video_frame": "grab_video_frame",
    # 清除元数据(ADR 0062):节点和工具是同一件事的两个入口 —— 工具开确认卡(会多出一份素材),
    # 节点在工作流里跑,两边都落在 domain/assets/scrub。
    "scrub_metadata": "scrub_video_metadata",
    "image_grid_split": "split_image_grid",
    #: 和素材库「从链接导入」同一个任务(assets.from_url)。
    "import_url": "import_from_url",
    #: 整理作品 / 评论、算发布频率和互动率:智能体读一份 JSON 自己会整理,真要算数(中位数、按小时分布)
    #: 就写一段代码算 —— 同一个目标,算术交给代码而不是心算。
    "social_metrics": "run_code",
    #: 核对引号里的话是不是原文:智能体写报告时要核对,同样是拿原文搜一遍 —— 交给代码,不靠记忆。
    "quote_check": "run_code",
    "ai_generate": "generate_image",  # 其余两种媒体见 GENERATION_TOOLS
    "publish": "publish_asset",
    "http_request": "http_request",
    "code": "run_code",
    "synthesize_speech": "generate_audio",
    "notify": "notify_workspace",
    "translate": "translate_text",
    #: 整轨一次翻完是同一件事的批量形状 —— 画布上一条字幕轨值得一个节点,
    #: 而智能体本来就是一句一句地调 translate_text。
    "translate_lines": "translate_text",
    "separate_audio": "separate_audio",
    #: 节点收一整份布景一次建好;智能体是先 create_scene、再逐步 edit_scene —— 同一个目标。
    "scene_create": "create_scene",
    #: 智能体自己就是写布景的那个模型:读剧本、写好布景,再 create_scene —— 同一个目标,不再套一层「调模型」的工具。
    "scene_from_text": "create_scene",
    "scene_render": "render_scene_references",
    "denoise_audio": "denoise_audio",
    "asset_query": "list_assets",
    "note_search": "search_notes",
    "note_read": "read_note",
    "note_create": "create_note",
    "asset_tag": "update_asset_tags",
    "asset_update": "update_asset",
    "entity_get": "get_entity",
    "entity_list": "list_entities",
    #: 智能体是先 create_entity、再逐张 attach_entity_reference;节点一次建好并挂上 —— 同一个目标。
    "entity_save": "create_entity",
    #: 资产格的两项能力。智能体那边是同一件事的两步:generate_image 点名这个资产(entity_ids)画,
    #: 再 attach_entity_reference 按角度挂回去 —— 提示词它自己会写。
    "entity_angles": "generate_image",
    "entity_expressions": "generate_image",
    #: 数字人:智能体是先配音(synthesize_speech)、再 generate_video 挂首帧 / 源视频 + 驱动音频 —— 同一件事的两步。
    "entity_speak": "generate_video",
    "image_speak": "generate_video",
    #: 重新打光(ADR 0108):智能体用 generate_image 带原图当参考图、一段打光的话就是同一件事;画板上它还是图片格的「灯光」,
    #: 智能体也能经 run_board_item 替人点它。
    "image_relight": "generate_image",
    #: 裁切 / 局部重绘(ADR 0110)。重绘在智能体那边是 create_mask 或画好的蒙版 + generate_image(带蒙版的模型交蒙版),
    #: 画板上它是图片格的「重绘」,智能体也能经 run_board_item 替人点它。
    "image_crop": "crop_image",
    "image_inpaint": "generate_image",
    "video_lipsync": "generate_video",
    #: 长稿分段配音:智能体逐句 generate_audio,按模型的音频上限自己分段(说明见 generate_video)。
    "talking_segments": "generate_audio",
    #: 译配对口型:智能体按块 generate_video(源视频 + 驱动音频),再 edit_timeline 放到最上面一条轨。
    "dub_lipsync": "generate_video",
    "project_create": "create_project",
    # 建项目 + 时间线(给了项目就建在它里面):智能体那边是同一个工具 —— create_project 的 timeline / project_id。
    "project_sequence_create": "create_project",
    "call_workflow": "run_workflow",
    "browser_open": "browser_open",
    "browser_navigate": "browser_navigate",
    "browser_click": "browser_click",
    "browser_input": "browser_type",
    "browser_upload": "browser_upload",
    "browser_extract": "browser_read",
    "browser_wait": "browser_wait",
    "browser_scroll": "browser_scroll",
    "browser_screenshot": "browser_screenshot",
    "browser_page": "browser_page",
    "browser_evaluate": "browser_evaluate",
    "browser_close": "browser_close",
}

GENERATION_TOOLS = {"image": NODE_TO_TOOL["ai_generate"], "video": "generate_video", "audio": "generate_sound"}

# 以工作流执行精确语义，尤其不能把确认、授权、限额降级为模型自行决定。
NOT_A_TOOL: dict[str, str] = {
    "start": "Declare the workflow inputs and supply their values in run_workflow.params.",
    "output": "Return values from upstream nodes as workflow outputs.",
    "condition": "Connect the true and false branches in the graph.",
    "loop_foreach": "Use the nested body and its loop scope to process each item.",
    "loop_while": "Keep the loop condition, iteration limit and state inside the workflow.",
    "subgraph": "Define a nested graph, map its inputs and expose its output.",
    "template": "Use this node for repeatable template substitution.",
    "json_extract": "Use this node to apply an exact JSON path to each input.",
    "text_transform": "Use this node to preserve the specified text or regex transformation.",
    "list_chunk": "Use this node to split a list into fixed-size batches.",
    "llm": "Use this node for a fixed model, prompt, schema or repeated model call.",
    "fit_narration": "Use the workflow to fit the narration to the target duration.",
    "social_link": "Use the workflow to parse the supported platforms and identifiers consistently.",
    "plugin_tool": "Inspect a concrete plugin node. Connection-specific tools depend on caller and session access.",
    "video_seam": "Use the workflow to find the seam between clips and pass the cut time downstream.",
    "chain_plan": "Plan segment count and timing before running the generation loop.",
    "entity_sheet_views": "The workflow extracts individual views and attaches them to the entity.",
    "tighten_pauses": "Keep the workflow's pause thresholds and timing rules.",
    "video_join": "Run this node to join generated segments using their seam information.",
    "detect_shots": "Run the workflow to detect shot boundaries.",
    "describe_shots": "Run the workflow to describe individual shots from a shot table.",
    "shot_report": "Use the workflow to generate a report from the shot table.",
    "await_approval": "The workflow must suspend for human approval and apply the configured timeout and rejection rules.",
    "video_cost_estimate": "Keep max_spend in the workflow before generation. Run approval does not replace this budget check.",
    "feishu_message": "Use the authorized Feishu bot and confirm the destination before sending.",
    "feishu_take_resource": "The configured bot must have access to the source chat and attachment.",
    "feishu_reaction": "Use the authorized bot and message identifier through the workflow.",
    "feishu_chats": "Only list chats available to the configured Feishu bot.",
}

WORKFLOW_STEPS = (
    "list_workflows", "get_workflow", "list_workflow_templates", "create_workflow",
    "edit_workflow", "run_workflow", "get_workflow_run",
)
