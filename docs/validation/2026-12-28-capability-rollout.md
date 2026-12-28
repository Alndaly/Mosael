# 从能力核查到智能体与提供方接入

2026-12-28 · 主干验收记录

[原始核查](../analysis/2026-12-28-capability-providers-and-agent.md)及[逐项清单](../analysis/2026-12-28-agent-coverage.md)描述实施前的状态。本记录说明本次解决了哪些问题、怎样使用以及验证边界。下一阶段的本机安装体验见 [LocModel 对照分析](../analysis/2026-12-28-locmodel-and-ai-studio.md)。

## 选择是否真的生效

- 主体定位传 `local` 或 `builtin:local` 会固定本机处理。只有不传时才继承默认。测试把默认设为插件，检查显式本机没有调用该插件。
- 能力默认值区分「继承」与「固定」。对话翻译检查当前账号可执行的连接。配音目录与执行共用[连接和模型筛选](../../backend/app/domain/providers/speech_targets.py)，机器默认与个人账号分开。连接失效或被禁用时，指定连接的[会话](../../backend/tests/test_agent_pinned_chat.py)会要求重新选择。
- 生成参数说明保留时长、特殊值、张数和输入素材时长约束。工具发现、设置和[用户指南](../../website/content/docs/zh/guides/providers.mdx)补齐使用场景与服务选择说明。

## 智能体可执行范围

从应用注册完成后的静态表读取，内置工具由 186 项变为 203 项，其中 90 项读取、42 项写入、71 项走确认。按入口划分有 98 项仅限应用内。运行时仍由会话、用户、工作区、工具集和插件授权决定实际清单。读取型工具也可能使用外部服务和额度。不要把注册总量视为功能覆盖率。

| 任务 | 使用入口 | 核查重点 |
| --- | --- | --- |
| 查提供方、指定转写语言与引擎、批译字幕、按语速配音和导出 | [媒体工具](../../backend/app/agent_tools/media.py) | 保留空行和重复行，传递原声处理、模型、连接和导出格式等参数 |
| 指定配音账号与角色、逐轮播客、图像蒙版和参考图 | [生成工具](../../backend/app/agent_tools/generation.py) | 检查模型支持的角色与限制，按选定连接计费 |
| 查询、创建、修订、转写或删除音色，以及向指定账号注册远端音色 | [音色库测试](../../backend/tests/test_agent_voice_library.py) | 工作区隔离，涉及参考声音上传时要单独确认 |
| 多图按顺序发布、标签与平台选项 | [发布工具](../../backend/app/agent_tools/publish.py) | 账号选择、顺序与发布确认 |
| 创建、修改、暂停、运行、回读和删除定时任务，取消作业 | [定时任务测试](../../backend/tests/test_agent_scheduled_tasks.py) | 任务主人、工作区范围和确认，取消本地等待不能保证远端停止计费 |
| 查看插件与权限、管理本人连接 | [插件管理](../../backend/app/agent_tools/plugin_management.py) | 安装、授权、卸载、密钥和机器配置由用户在插件页完成，工具可引导到达相应页面 |
| 查询节点并判断当前会话能用什么 | [节点查询](../../backend/app/agent_tools/workflows.py)、[映射](../../backend/app/domain/agent/tools/workflow_mapping.py) | 98 种内置节点中 70 种有固定映射，另 28 种说明应通过工作流、动态插件或其他步骤完成的原因。可检索输入字段、模板与确认要求，运行仍经过工作流权限、预算和审批 |

[生成的工具清单](../MCP.md)与[带数据的工作区测试](../../backend/tests/test_mcp_read_tools_with_data.py)用于防止声明与可执行性脱节。没有将登录验证、支付、团队授权和数据清除开放为无人确认操作。本轮未对所有页面的每个按钮做逐项等价验证。

## 提供方如何启用

内置连接预设从 53 增至 55，媒体模型目录从 120 增至 123，设置中可选提供方的能力从 8 个增至 9 个。官方插件目录从 10 个增至 25 个，包含 19 个随应用交付的插件与 6 个独立包。一个厂商可以同时有多个插件、预设和模型，以上数字不能相加当作厂商数。

**连接与检索。** 对话增加 [Bedrock](https://docs.aws.amazon.com/bedrock/latest/userguide/api-keys-use.html) 和 [Vertex Express](https://docs.cloud.google.com/gemini-enterprise-agent-platform/reference/express-mode/api-reference)，使用当前用户的连接密钥。联网搜索可选 Brave、Tavily 和已授权的搜索插件。媒体支持 [fal 可灵 V3](https://fal.ai/models/fal-ai/kling-video/v3/standard/image-to-video/api) 标准与专业版首尾帧、FLUX.2 Pro 及 FLUX.3.1 的参考与蒙版输入。对象存储 1.1.0 增加 GCS HMAC 与 Azure Blob 服务 SAS，具体凭据及只读范围见[插件说明](../../plugins/bundled/object-storage/README.zh-CN.md)。

**随包插件。** 在插件页创建本人连接、检查配置、授予相应权限、启用，再到设置的能力提供方中选择。首次使用请用无敏感信息的样本检查结果。启用联网服务前确认接收内容的服务、区域和费用。

| 用途 | 新增选项与约束 |
| --- | --- |
| 转写 | 腾讯云 ASR、百炼 Filetrans、Deepgram、ElevenLabs。腾讯云按单次 40 分钟拆分输入，跨片段没有做人物身份合并。百炼使用北京临时文件上传，限低频用途。详见[临时文件说明](https://help.aliyun.com/zh/model-studio/get-temporary-file-url) |
| 翻译 | DeepL 支持分批、版本与可选术语表，另有 Azure Translator、Google Cloud Translation v3 |
| 配音 | Azure Speech、Google Cloud Text-to-Speech，按兼容音色和 PCM 音频处理 |
| 文档 | Azure Document Intelligence、Google Document AI，后者需要相应地区的处理器 |
| 降噪与分轨 | ElevenLabs 对白分离、人声和背景双轨，暂未接入六轨编辑 |
| 本机处理 | [PaddleOCR](../../plugins/bundled/paddleocr/README.zh-CN.md)、[Docling](../../plugins/bundled/docling/README.zh-CN.md)、[MediaPipe](../../plugins/bundled/mediapipe/README.zh-CN.md)、[Apple Vision](../../plugins/bundled/apple-vision/README.zh-CN.md)。运行前先在连接页检查环境，前三者需准备 Python 依赖及对应模型，Apple Vision 需要 macOS 和命令行开发工具 |

Google 翻译、配音和文档插件使用访问令牌，过期后需更新。云端任务提交后，停止本地等待不会撤销已经提交的请求。

## 验证边界

- 在 macOS 隔离环境以真实引擎走完 8 条宿主路径，包括 MediaPipe 与 Apple Vision 的图片和视频、Apple Vision 与 PaddleOCR 的 PDF、Docling 的 PDF 和 DOCX。未在其他系统复现同一批样本。
- [云端插件回归](../../backend/tests/test_cloud_capability_plugins.py)用模拟响应检查请求、词级时间、说话人、翻译保序、音频拼接、压缩包处理、文件下载与取消。另经应用接口创建、授权和调用真实插件子进程，在发出网络请求前验证配置错误。
- 对话、媒体生成、搜索和存储适配通过模拟传输、SDK 测试向量或隔离进程验证。没有用付费账号对所有厂商做线上生成，不据此比较质量、价格或真实时延。
