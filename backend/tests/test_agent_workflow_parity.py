"""工作流有的能力,智能体也要有。

**为什么这是结构约束而不是一句愿望**:同一个能力只在一个界面上存在,用户会撞上"工作流能做
而对话里做不到"。而模型撞上时**不会说"我没有这个工具"**,它会去凑一个 —— 实际发生过:用户
说「打开浏览器,过五秒后关闭」,而智能体没有 sleep,于是它用 browser_wait 去等一段不可能出现
的文本,靠超时充当等待。时间线上留下一条红色的失败,耗时 22 秒,最后模型还报了"完成"。

所以:节点注册表里每加一个类型,要么给它一个对应的智能体工具,要么在 NOT_A_TOOL 里写清楚
为什么它不需要 —— 只减不增,和数据归属那套棘轮同款。
"""

from __future__ import annotations

from app.domain.agent.tools import catalog

# 这条测试是一道**棘轮**:它进 docs/CONVENTIONS.md 的清单,由 scripts/sync-ratchet-docs.py 生成。
RATCHET = True


from app import agent_tools
from app.agent_tools import conversation
from app.domain.workflows.node_types import NODE_TYPES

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
    "llm": "",  # 见 NOT_A_TOOL
    "plugin_tool": "",  # 插件工具已展开成一等公民(plugin__<连接>__<工具>),不是固定的一个名字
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
    "ai_generate": "generate_image",  # 与 generate_video 同一节点的两种 kind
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

#: 不需要对应工具的节点 → 理由。这些是**图的结构**或**模型本身就会做的事**,
#: 给它们造一个工具只会多一层没人用的间接。
NOT_A_TOOL: dict[str, str] = {
    "start": "图的入口,不是一个动作 —— 对话里由用户开口就是开始。",
    "video_seam": "比两段画面的一步,产物只是一个时间点,给时间线节点用。智能体没有这种接力要接。",
    "chain_plan": "算几段的一步,产物只给同一张图里的循环用。",
    "entity_sheet_views": "整片 / 漫剧里画关键帧之前的一步(拼版参考图拆成单张视图挂回资产)。智能体出图时点名资产,"
                          "挂图顺序本来就先交单张视图(catalog.ATTACH_PRIORITY);要拆一张三视图用 split_image_grid 这类素材工具。",
    "tighten_pauses": "数字人链条里喂视频模型之前的一步(压掉会让它换镜头的长停顿);智能体做数字人跑官方模板(run_workflow)。",
    "video_join": "接续写的几段。智能体要拼片段用时间线(edit_timeline),不用这一步。",
    "video_cost_estimate": "运行里的闸门:超预算就在花钱之前停下。智能体的生成走确认卡,花多少由人当场看。",
    "output": "声明工作流的返回值。对话的返回值就是模型的回复。",
    "condition": "分支。模型自己会按结果决定下一步,这正是它比固定图强的地方。",
    "loop_foreach": "循环。同上 —— 模型自己会对一组东西逐个处理。",
    "loop_while": "循环。同上。",
    "subgraph": "把一组节点折叠起来,是画布上的组织手段,对话里没有对应物。",
    "template": "拼字符串。模型自己就在做这件事。",
    "json_extract": "从 JSON 里按路径取值。模型自己会读 JSON。",
    "text_transform": "去空白/大小写/正则。模型自己会做。",
    "list_chunk": "把一串拆成等长的几批。模型自己会拆(数组切片),同 json_extract。",
    "llm": "调模型生成文本 —— 智能体本身就是那个模型,再给它一个调模型的工具是套娃。",
    "fit_narration": "按时长把口播改短。智能体自己写口播时就能数字数、自己改,同 llm。",
    "plugin_tool": "插件工具已展开成一等公民(plugin__<连接>__<工具>),不是固定的一个工具名。",
    "social_link": "从链接、分享口令里认出平台和编号。模型自己会读链接。",
    #: 拆镜头三节点(ADR 0061 待拍板 1):智能体的工具定义预算几乎用满,而 analyze_asset 已经会读
    #: 镜头表、按镜头抽帧;要整条流程就跑官方模板 reference_video_shots(run_workflow),不单独开工具。
    "detect_shots": "拆镜头:analyze_asset 会读镜头表并按镜头抽帧;要整条流程用官方模板 reference_video_shots(run_workflow)。",
    "describe_shots": "逐镜看画面:拆镜头的后半段,同上 —— analyze_asset 读镜头表,官方模板 reference_video_shots 跑整条。",
    "shot_report": "镜头表报告:报告是镜头表的投影,analyze_asset 读表;官方模板 reference_video_shots 出报告。",
    #: 「等人确认」把一次**无人值守**的运行停下等人点:它存在的场景恰恰是"没人在跟这次运行对话"。
    #: 智能体那一侧本来就在跟人对话 —— 要等人点头,它直接问一句就行,不需要一个把自己的回合
    #: 停下来的工具(何况它的回合停了也没人替它唤醒)。
    "await_approval": "无人值守的运行停下来等人点;智能体自己在对话里,要等人点头直接问一句即可。",
    #: 飞书能力节点:它们在**工作流**里成立,是因为一次无人值守的运行没有"对话"可回 ——
    #: 而智能体那一边,回复本身就是发消息、就是回应。四个各说各的:
    "feishu_message": "智能体在飞书里的**回复本身就是那条消息**;工作流没有对话可回,才需要一个明确的"
                      "'发到某处'步骤。要站内通知它已经有 notify_workspace。",
    "feishu_take_resource": "飞书里发来的图片在入站那条路上已经落进素材库(analyze_asset 直接读它);"
                            "这个节点服务的是运行去取**某个会话**里的附件 —— 而智能体本来就站在那个会话里。",
    "feishu_reaction": "表情是聊天里最轻的一句'收到';智能体要回应就在回复里说。给工作流一个'回个表情',"
                       "是因为无人值守的运行没有嘴,只能用最轻的方式让人知道成了。",
    "feishu_chats": "列群是**配工作流时挑收件人**用的清单(检查器里「收件人」那一格问的就是同一份);"
                    "智能体要说给谁听直接在回复里说,不必先列一遍。",
}


def _agent_tools() -> set[str]:
    return {tool.name for tool in catalog.definitions()}


def test_每个工作流节点要么有对应工具_要么写明为什么不需要() -> None:
    tools = _agent_tools()
    missing: list[str] = []
    for node_type in NODE_TYPES:
        if node_type in NOT_A_TOOL:
            continue
        tool = NODE_TO_TOOL.get(node_type, "")
        if not tool:
            missing.append(f"{node_type}(既没登记工具,也没写在 NOT_A_TOOL 里)")
        elif tool not in tools:
            missing.append(f"{node_type} → {tool}(工具不存在)")
    assert not missing, "工作流有、智能体没有的能力:\n  " + "\n  ".join(missing)


def test_登记表里没有已经删掉的节点或工具() -> None:
    """映射只减不增。留一条指向已删节点的登记,下一个人会以为那个能力还在。"""
    tools = _agent_tools()
    stale_nodes = sorted(set(NODE_TO_TOOL) - set(NODE_TYPES))
    stale_exempt = sorted(set(NOT_A_TOOL) - set(NODE_TYPES))
    stale_tools = sorted({t for t in NODE_TO_TOOL.values() if t and t not in tools})
    assert stale_nodes == [], f"登记了不存在的节点: {stale_nodes}"
    assert stale_exempt == [], f"豁免了不存在的节点: {stale_exempt}"
    assert stale_tools == [], f"登记了不存在的工具: {stale_tools}"


def test_两份确认清单必须一致() -> None:
    """确认门控写在两个地方:mcp_server 的 CONFIRMATION_TOOLS(工具这一侧,决定要不要开卡)
    和后端的确认卡工具登记表(领域这一侧,决定权限档次和批准后干什么)。

    只加一边不会报错,只会在**用户点批准的那一刻**才炸 —— 而那时智能体已经告诉他"正在做了"。
    (这次就是:三个新工具只加进了 CONFIRMATION_TOOLS,开卡直接 422 Unknown mutating tool。)
    """
    from app.domain.agent.confirmable.registry import tool_specs

    assert set(agent_tools.CONFIRMATION_TOOLS) == set(tool_specs())


def test_确认卡的权限档次前端都有文案() -> None:
    """权限档次是用户点批准前唯一会看的那行字。前端按查表取文案,漏掉的档次会原样显示成
    机器名(如 "external"),所以这里守住:每一档都要有 messages.ts 里的键。

    档次 → 文案键那张表**从 PermissionBadge.tsx 里读出来**,不在这里再抄一遍 —— 抄一遍的话
    前端改了键名、这里照旧全绿,而守的就是这两者一致。
    """
    import re
    from pathlib import Path

    from app.domain.agent.confirmable.registry import PERMISSIONS, tool_specs

    frontend = Path(__file__).resolve().parents[2] / "frontend/src"
    badge = (frontend / "features/agent/PermissionBadge.tsx").read_text("utf-8")
    table = re.search(r"export const PERMISSION_LABEL_KEYS = \{(.*?)\} as const;", badge, re.S)
    assert table is not None, "PermissionBadge.tsx 里找不到 PERMISSION_LABEL_KEYS —— 改了形状就回来改这条"
    keys = dict(re.findall(r'"?([\w-]+)"?:\s*"(\w+)"', table.group(1)))
    # 文案表:入口 app/messages.ts,正文按分区放在 app/messages/<语言>/*.ts
    tables = [frontend / "app/messages.ts", *sorted((frontend / "app/messages").rglob("*.ts"))]
    messages = "\n".join(path.read_text("utf-8") for path in tables)
    # 每一档都要有键,**不管现在有没有工具挂在上面** —— 新加的档往往先落在 PERMISSIONS 里,
    # 等第一个工具挂上去才发现文案没写,而那时它已经出现在用户面前了。
    for permission in {*PERMISSIONS, *(one.permission for one in tool_specs().values())}:
        assert permission in keys, f"新权限档次 {permission} 没有前端文案键"
        assert f"{keys[permission]}:" in messages, f"messages.ts 里缺 {keys[permission]}"


def test_改动外面世界的工具都走确认卡() -> None:
    """公开发布、在本机跑代码、向外部发写请求 —— 这三件的后果都不在这个应用里,
    撤不回来。它们必须等用户点头,而不是"跑完了再说"。"""
    assert {"publish_asset", "run_code", "http_request"} <= set(agent_tools.CONFIRMATION_TOOLS)


def test_sleep_有上限() -> None:
    """没有上限的话,模型可以在一轮里睡到用户以为应用挂了 —— 而它并不知道那一端有人在等。

    (这里不真睡满上限:断言的是那个数字本身,以及超限会被夹到上限。)
    """
    assert conversation.SLEEP_CAP_SECONDS == 60.0
    assert conversation.sleep(0)["slept_seconds"] == 0.0
    assert conversation.sleep(-5)["slept_seconds"] == 0.0
