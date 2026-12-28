"""能力目录:这一轮没进工具表的工具,模型还能搜到、拿到完整定义并调用。

**为什么不是第二份工具清单**:条目全部由 `manifest.all_agent_tool_specs` 派生 —— 也就是同一份工具注册表 +
同一个插件暴露规则。这里只把完整定义压成一张轻卡(名字、一句话、来源、是否已在工具表),并负责搜索与按名取详情。
工具表的预算与作用域仍在 manifest;目录不绕过它,只把被预算挡下的那些留在可发现的位置。
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel

from app.domain.agent import plugin_lookup
from app.domain.agent.plugin_schema import compact_property
from app.domain.agent.tools.workflow_mapping import NODE_TO_TOOL, NOT_A_TOOL
from app.domain.agent.tools.manifest import (
    PLUGIN_TOOL_PREFIX,
    ToolSpec,
    agent_tool_specs,
    all_agent_tool_specs,
    visible_tool_specs,
)

_SUMMARY_CHARS = 180
#: 内置工具的描述多是英文;中文用户说「截图」「工作流」「转写」时也要搜得到。目录是唯一搜索入口,检索词只留在这里。
_SEARCH_HINTS = {
    "browser_pool_": "浏览器池 浏览器 登录 身份 账号 档案 profile pool login",
    "browser_": "浏览器 网页 页面 链接 点击 输入 截图 打开 网址 访问 导航 刷新 滚动 按键 等待 上传 下载 标签页 返回 前进 关闭 browser web page link click type screenshot",
    "host_": "本机 宿主机 信任目录 文件 目录 搜索 读取 编辑 写入 运行 命令 后台 输出 删除 移动 folder file read edit write run command",
    "sandbox_": "编码沙箱 沙箱 副本 依赖 测试 差异 落回 网络 项目 code sandbox diff apply",
    "blender_": "Blender 建模 3D 场景 物体 模型 检查",
    "comfy_": "ComfyUI 工作台 节点 连线 模型 工作流 模板 安装 检查",
    "computer_": "电脑 桌面 屏幕 应用 窗口 点击 输入 截图 操作 控件 OCR",
    "list_board": "画板 无限画布 格子 空槽 能力 生成",
    "get_board": "画板 无限画布 格子 空槽 读出",
    "edit_board": "画板 无限画布 格子 空槽 连线 分组 修改 删除",
    "run_board_item": "画板 格子 能力 空槽 生成 运行 导出",
    "list_workflow": "工作流 节点 连线 画布 模板 列表",
    "list_workflow_node_types": (
        "工作流 节点 模板 能力 参数 输入 规则 配置 执行 路径 工具 拆镜头 镜头报告 飞书 审批 预算 暂停 循环 分支 "
        + " ".join([*NODE_TO_TOOL, *NOT_A_TOOL])
    ),
    "get_workflow": "工作流 节点 连线 读取",
    "create_workflow": "工作流 新建 创建 节点 连线",
    "edit_workflow": "工作流 节点 连线 修改 删除 编辑",
    "update_workflow": "工作流 重命名 更新 替换",
    "run_workflow": "工作流 运行 执行 跑",
    "continue_workflow_run": "工作流 继续 重试 中断 失败",
    "get_workflow_run": "工作流 进度 状态 运行",
    "list_scene": "3D 场景 镜头 列表 模型",
    "create_scene": "3D 场景 新建 创建",
    "get_scene": "3D 场景 读取 物体 材质 灯光 镜头",
    "edit_scene": "3D 场景 修改 物体 材质 灯光 镜头",
    "view_scene": "3D 场景 查看 渲染 预览",
    "delete_scene": "3D 场景 删除",
    "render_scene_references": "3D 场景 镜头 参考 渲染 首尾帧",
    "list_scene_models": "3D 模型 导入 Blender",
    "memory": "记忆 记住 忘记 列表 长期",
    "skill": "技能 使用 调用 列表 创建 删除 复制 导入 获取 安装 更新 修改 启用 关闭 文件 脚本 执行",
    "publish": "发布 平台 账号 任务 上传",
    "document": "文档 PDF Word PPT Excel 表格 页面 解析 读取",
    "reparse_document": "文档 重新解析 解析器 PDF Word",
    "analyze_document_pages": "文档 页面 版式 图表 截图 视觉",
    "read_document": "文档 PDF Word PPT Excel 读取",
    "transcribe_asset": "转写 语音 字幕 文本 视频 音频",
    "get_transcript": "转写 字幕 文本 时间轴",
    "dub_subtitles": "配音 字幕 朗读 语音",
    "generate_audio": "配音 语音 朗读 生成 说话",
    "generate_podcast": "播客 对话 双人 音频 生成",
    "generate_sound": "音乐 歌曲 音效 BGM 生成",
    "generate_image": "生成 图片 图像 绘画 生图",
    "generate_video": "生成 视频 文生视频 图生视频",
    "import_from_url": "下载 链接 网页 视频 音频 导入",
    "import_media_from_url": "下载 链接 视频 音频 导入",
    "import_stock_media": "库存 素材 导入 商用",
    "search_stock_media": "库存 素材 搜索 商用 免费",
    "web_search": "联网 搜索 网页 资料 最新",
    "fetch_url": "网页 抓取 读取 链接 URL",
    "http_request": "HTTP API 请求 接口 POST PUT DELETE",
    "entity": "资产库 角色 人物 场景 道具 姿势 服装 数字人 声音",
    "attach_entity_reference": "资产库 参考图 角色 道具",
    "publish_asset": "发布 平台 账号 作品 文章 公众号 草稿",
    "reference": "参考库 参考 素材",
    "subject": "主体 定位 检测器 人脸 显著 SAM 模型",
    "detector": "检测器 主体 人脸 模型 下载",
    "locate_subjects": "主体 定位 人脸 坐标 聚焦",
    "media_script": "脚本 媒体 沙箱 Python 自定义 ffmpeg",
    "run_code": "代码 沙箱 运行",
    "run_host_code": "代码 本机 宿主机 运行",
    "clip_media": "剪辑 裁剪 截取 片段 视频 音频",
    "convert_video_to_gif": "GIF 动图 转换 视频",
    "crop_image": "裁剪 图片 裁切",
    "create_mask": "蒙版 遮罩 重绘 局部",
    "split_image_grid": "拼图 切图 九宫格 四宫格 宫格",
    "grab_video_frame": "抽帧 截帧 保存 图片",
    "beautify_video": "美颜 磨皮 视频",
    "denoise_audio": "降噪 噪音 音频",
    "separate_audio": "分离 人声 伴奏 背景音 音频",
    "extract_audio": "提取 音轨 音频",
    "scrub_video_metadata": "元数据 清理 视频",
    "note": "笔记 记录 搜索 读取 创建 编辑 追加 引用",
    "job": "任务 进度 后台 状态",
    "delete_": "删除 永久 清理",
}
_QUERY_PART = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]+")


def _hint_for(name: str) -> str:
    matches = [(len(prefix), words) for prefix, words in _SEARCH_HINTS.items() if name.startswith(prefix)]
    return max(matches, key=lambda pair: pair[0])[1] if matches else ""


def _query_terms(query: str) -> list[str]:
    terms: list[str] = []
    for piece in _QUERY_PART.findall(query.strip().lower()):
        if piece.isascii() or len(piece) <= 2:
            terms.append(piece)
        else:
            terms.extend(piece[index : index + 2] for index in range(len(piece) - 1))
    return list(dict.fromkeys(terms))


class CapabilityCard(BaseModel):
    """目录里的一行。完整 JSON Schema 只在按名取详情时给 —— 100 个工具的入参不能每轮都背。"""

    name: str
    #: 给人看的名字(插件工具的 `label`);内置工具没有,空着。
    title: str = ""
    summary: str
    source: str
    connection: str = ""
    #: 这一轮已经在工具表里(有完整定义),不需要再搜。
    exposed: bool
    confirmation: bool = False
    read_only: bool = False
    awaits_answer: bool = False


def _summary(description: str) -> str:
    line = description.split("\n", 1)[0].strip()
    if line.startswith("[插件·") and "]" in line:
        line = line.split("]", 1)[1].strip()
    return line[:_SUMMARY_CHARS]


def _connection(spec: ToolSpec) -> str:
    if not spec.name.startswith(PLUGIN_TOOL_PREFIX):
        return ""
    match = re.match(r"\[插件·([^\]]+)\]", spec.description)
    return match.group(1) if match else ""


def _cards(db: Any, user_id: str | None, session: Any) -> tuple[list[CapabilityCard], list[ToolSpec]]:
    all_specs = all_agent_tool_specs(db, user_id, session)
    exposed = {spec.name for spec in visible_tool_specs(agent_tool_specs(db, user_id, session))}
    cards = [
        CapabilityCard(
            name=spec.name,
            title=spec.title,
            summary=_summary(spec.description),
            source="plugin" if spec.name.startswith(PLUGIN_TOOL_PREFIX) else "builtin",
            connection=_connection(spec),
            exposed=spec.name in exposed,
            confirmation=spec.confirmation,
            read_only=spec.read_only,
            awaits_answer=spec.awaits_answer,
        )
        for spec in all_specs
    ]
    return cards, all_specs


def capability_cards(db: Any, user_id: str | None, session: Any) -> list[CapabilityCard]:
    """这一处够得着的全部能力(含未暴露);按名字排序,给目录接口与「还有多少可以搜」。"""
    return sorted(_cards(db, user_id, session)[0], key=lambda card: card.name)


def search_capabilities(
    db: Any, user_id: str | None, session: Any, query: str, *, limit: int = 8, connection: str = ""
) -> list[CapabilityCard]:
    """按关键词/连接名搜目录。空 query 列出前 `limit` 条 —— 模型还没想好具体词时的入口。"""
    words = _query_terms(query)
    cards, _ = _cards(db, user_id, session)
    scored: list[tuple[int, CapabilityCard]] = []
    for card in cards:
        if connection and connection.lower() not in f"{card.connection} {card.name}".lower():
            continue
        hint = _hint_for(card.name)
        named = f"{card.name} {card.title}".lower()
        haystack = f"{named} {card.summary} {card.connection} {hint}".lower()
        score = 0
        for word in words:
            if word in named:
                score += 2
            elif word in haystack:
                score += 1
        if words and score == 0:
            continue
        scored.append((score, card))
    scored.sort(key=lambda item: (-item[0], item[1].exposed, item[1].name))
    return [card for _, card in scored[: max(1, min(50, limit))]]


def capability_spec(db: Any, user: Any, session: Any, name: str) -> ToolSpec | None:
    """按名字取完整定义(含被预算挡下的插件工具 / 桌面与浏览器工具)。

    插件工具和 `capability_inputs` 一样认三种写法:完整名字、插件里的工具名(`list_workflows` 回的就是它)、工作流路径 ——
    回的总是规范的那一份,sidecar 据此按完整名字去调。认不出的回 None。
    """
    specs = _cards(db, user.id if user is not None else None, session)[1]
    exact = next((spec for spec in specs if spec.name == name), None)
    if exact is not None or user is None:
        return exact
    try:
        _tool, canonical = plugin_lookup.resolve(db, user, name, session.id if session is not None else "")
    except plugin_lookup.PluginLookupError:
        return None
    return next((spec for spec in specs if spec.name == canonical), None)


def capability_inputs(
    db: Any, user: Any, session: Any, name: str, *, input_name: str = "", query: str = ""
) -> dict[str, Any]:
    """能力的完整说明 / 全部入参 / 某一格的可选值 —— 目录按名取详情之外的深一层。"""
    spec = capability_spec(db, user, session, name)
    if spec is not None and not spec.name.startswith(PLUGIN_TOOL_PREFIX):
        return _builtin_inputs(spec, input_name=input_name, query=query)
    return plugin_lookup.tool_details(
        db, user, name, input=input_name, query=query, session_id=session.id if session is not None else ""
    )


def _builtin_inputs(spec: ToolSpec, *, input_name: str, query: str) -> dict[str, Any]:
    """内置工具入参详情，形状与插件工具那一份一致，供 capability_search(name, input) 使用。"""
    schema = spec.parameters if isinstance(spec.parameters, dict) else {}
    properties = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    required = [key for key in schema.get("required") or [] if key in properties]
    needle = query.strip().lower()
    if input_name:
        one = properties.get(input_name)
        if not isinstance(one, dict):
            raise plugin_lookup.PluginLookupError("pluginToolErr_noInput", input=input_name, tool=spec.name)
        options = list(one.get("enum") or [])
        matched = [option for option in options if needle in str(option).lower()] if needle else options
        return {
            "tool": spec.name,
            "input": input_name,
            "title": one.get("title") or input_name,
            **({"default": one["default"]} if "default" in one else {}),
            **({"description": one["description"]} if one.get("description") else {}),
            "total": len(options),
            "matched": len(matched),
            "options": matched[: plugin_lookup.MAX_OPTIONS],
        }
    listed = {
        key: compact_property(one)
        for key, one in properties.items()
        if not needle
        or needle in key.lower()
        or needle in str((one or {}).get("title") or "").lower()
    }
    about = spec.description.strip().splitlines()
    return {
        "tool": spec.name,
        "label": spec.title or spec.name,
        "connection": "",
        "about": about[0][:160] if about else "",
        "asks": spec.confirmation,
        "description": spec.description,
        "inputs": listed,
        "required": required,
    }
