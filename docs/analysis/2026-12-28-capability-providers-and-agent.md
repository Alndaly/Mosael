# Mosael 能力提供方与智能体接入调研

2026-12-28 · 源码 `cb16f1474` · 对照 `v3.3.0`（`79fe9a22e`） · [完整清单](2026-12-28-agent-coverage.md)

**智能体已能完成主要创作流程，尚未完整接入应用的全部能力。** 它可以把转写、翻译、配音、编排时间线、预览和导出串起来。用户一旦指定某个转写引擎、第二个配音账号、语速或导出档位，直接调用就会遇到限制。部分操作可以交给工作流，部分操作缺少入口，还有一部分应继续由本人授权。

**最先应解决的是选择是否生效。** 在模拟环境中，主体定位明确指定本地仍可进入默认插件，降噪界面展示的自动选项可能与执行引擎不同，配音的两个入口也会给出相反的就绪判断。建议先统一选择和执行，再优先增加中文云转写、字幕批译、本地复杂文档解析与离线主体跟踪。

| 核查对象 | v3.3.0 | 当前源码 | 计数含义 |
| --- | ---: | ---: | --- |
| 宿主能力 / 出现在「能力提供方」的项目 | 13 / 8 | 13 / 8 | 一项能力可以有多个内置引擎或插件 |
| 这 8 项中的内置选项 | 20 | 23 | 增加 ElevenLabs、MiniMax、硅基流动配音 |
| 可添加的 AI 连接预设 | 22 | 53 | 包括协议、订阅、本机和路由平台，同一公司可以有多个预设 |
| 媒体生成路径 | 108 | 120 | 由预设、类型、模型标识共同确定。视频 65→66，图片 23→29，音乐音效 20→25 |
| 内置智能体工具 | 186 | 186 | 两版名称和顶层参数定义逐项相同。可用的模型、插件和执行实现仍会变 |

两版分别用相同依赖在隔离目录加载注册表。此处比较发布标签和源码，不能用源码中的新预设推断旧安装已经自动升级。[上次供应商评估](../validation/2026-12-28-provider-coverage.md)用中间提交 `14bb1dce4` 作基线，所以其中的媒体起点是 107。以下除特别注明均以当前源码为准。

## 一、能力提供方具体有哪些

[宿主注册处](../../backend/app/main.py#L374)定义 13 种可接入的能力。[设置页接口](../../backend/app/api/routes/settings/capabilities.py#L20)只列可选项。[默认选择](../../backend/app/domain/capabilities/__init__.py#L290)通常按顺序考虑允许自动使用且就绪的内置项。以下只写内置 ID 的 `builtin:` 后半段。是否已下载模型、是否有可用账号、特定用途或部署的默认值仍会影响实际执行。

| 能力 | 当前提供方和结果 | 选择规则与智能体入口 |
| --- | --- | --- |
| [素材外链](../../backend/app/domain/generation/public_links.py) `public_url` | 无内置。对象存储插件支持阿里 OSS、腾讯 COS、火山 TOS、Amazon S3 和 S3 兼容服务，给只收 URL 的模型提供临时可访问地址 | 只看当前用户配好的实例。仅一家时可自动用，多家需定默认。生成时可间接触发并复用有效链接，内置生成工具没有逐次选桶参数 |
| [文档解析](../../backend/app/domain/documents) `document_parse` | `local` 提取文档内容，MinerU 插件可处理扫描件和复杂排版 | 默认本地。`read_document` 读结果，`reparse_document(parser)` 点名重跑，`analyze_document_pages` 另做页面理解，可能消耗 AI 额度 |
| [主体定位](../../backend/app/domain/analysis/detectors.py#L126) `subject_detect` | `local` 依次尝试 YuNet 人脸、视频运动和显著区域，返回归一化框与构图焦点。未输出像素级抠图蒙版 | `list_subject_detectors`、模型查询和下载、`locate_subjects(provider, method, times, count)`。显式本地选择存在缺陷，见下文 |
| [降噪](../../backend/app/domain/audio_capabilities.py) `audio_denoise` | `ffmpeg`、`deepfilternet`、`rnnoise`，对素材音轨做降噪 | 基础自动候选为 FFmpeg。后两种面向语音，有削弱配乐的风险。`denoise_audio(engine, strength)` 支持点名，另有部署默认 |
| [人声分离](../../backend/app/domain/audio_capabilities.py) `audio_separation` | `roformer`、`demucs`，从音视频分出人声和背景，供原声替换、配音和混音使用 | 按 Roformer、Demucs 顺序考虑。`separate_audio(engine)` 可指定。运行环境就绪和权重已缓存需分别检查 |
| [转写](../../backend/app/domain/voices/transcription.py) `transcription` | `qwen3-asr`、`funasr`、`sherpa-onnx`、`whisperx`，用于逐字稿、字幕及语音输入 | 上述为基础顺序，允许[单次、用途、个人和部署选择](../../backend/app/domain/asr/__init__.py#L118)。`transcribe_asset` 仅收素材 ID，可用 `get_job`、`get_transcript` 回读。工作流可点名引擎 |
| [翻译](../../backend/app/domain/translate.py) `translation` | `google` 走公共翻译入口，`chat` 使用对话连接。两者都可能发送字幕文本 | 自动候选为 Google。对话翻译需显式选择且可能计费。`translate_text(text, target, engine)` 可选引擎，`translate_lines` 节点适合批量保序 |
| [配音](../../backend/app/domain/voices/speech.py#L100) `speech` | 10 个引擎，输出朗读音频，可用于字幕、画板、工作流和说话人物 | 使用引擎与音色组合，区分个人连接、工作区音色和部署默认。`list_speech_engines`、`generate_audio`、`dub_subtitles`、`set_entity_voice` 的参数范围不同 |

### 配音的 10 个选项

| 类别 | 引擎 ID | 用途与边界 |
| --- | --- | --- |
| 本机克隆 | `clone` | 使用音色库中的参考声音。Qwen3-TTS Base 0.6B、1.7B 与 F5-TTS 属于同一提供方下的模型选择 |
| 本机预置音色 | `qwentts` | Qwen3-TTS CustomVoice，不依赖个人参考声音 |
| 在线免填密钥 | `edge` | Edge 朗读，仍然联网 |
| 接入个人账号 | `openai`、`alibaba`、`alibaba-cosyvoice`、`volcano`、`elevenlabs`、`minimax`、`siliconflow` | 6 个连接预设提供 7 个引擎。百炼的 Qwen TTS 和 CosyVoice 分开。使用云端音色副本还要校验授权和账号归属 |

[智能体语音对话](../../backend/app/domain/voices/agent_voice.py)有独立的输入和回复偏好。[火山播客](../../backend/app/domain/agent/confirmable/generation.py#L235)使用单独的双人生成流程。字幕配音的原声压低、去人声等属于剪辑策略。以上均不增加配音提供方计数。

### 其余 5 项如何接入

| 宿主能力 | 现有官方提供方 | 应用和智能体怎么用 |
| --- | --- | --- |
| `generation` 生成 | ComfyUI | 有表单的工作流可作为模型出现，`list_generation_models` 查看当前连接与可用输入，按图片、视频或声音类型生成 |
| `tools` 工具清单 | ComfyUI 声明动态清单 | 启用的插件按连接提供工具，工作流和智能体各有授权。固定工具和 MCP 工具也能独立提供操作 |
| `model_library` 模型库 | ComfyUI | 插件页管理模型，工作台有 `comfy_model_search`、`comfy_model_resolve`、`comfy_model_download`，其他插件实现同一接口不自动获得这些专用工具 |
| `reference_library` 参考库 | PoseAtlas | 在资产页查看姿势和服装，`search_references`、`use_reference` 按需取用 |
| `workflow_library` 服务端工作流库 | ComfyUI | 插件页管理远端工作流，工作台可检查、改图、运行。与 Mosael 内部 `list_workflows` 等本地工作流操作分开 |

[插件协议](../../packages/mosael-formats/src/mosael_formats/plugin_manifest.py#L762)允许插件声明自己实现的能力。[仓库市场索引](../../website/public/plugins/registry.json)、[官网插件目录](https://mosael.com/zh/plugins)和[发布索引](https://github.com/Alndaly/Mosael/releases/latest/download/registry.json)核到 10 个官方包。其中 [ComfyUI、MinerU、对象存储、PoseAtlas](../../plugins/bundled) 随包交付，合计声明 7 种能力。其余 6 种能力已有内置实现，官方目录还没有声明主体定位、降噪、分离、转写、翻译或配音的插件。

[另 6 个可选包](../../plugins/examples)提供独立工具。10 个包里，8 个以进程方式运行，索引合计列出 32 个静态工具，另 2 个通过 MCP 连接发现工具。下表的版本来自上述两个索引。三个包在仓库里有更新，不能推断已经发到用户机器上。静态条目中还包括宿主调用的工具，不能直接加到 186 个智能体工具上。

| 插件 | 发布版 / 仓库版 | 目录中的操作 |
| --- | --- | --- |
| ComfyUI | 1.30.3 / 1.30.4 | 8 项，生成、列工作流、导入产物、查服务状态与模型、中断、清队列、释放显存。另有动态工作流 |
| MinerU | 1.3.1 / 1.3.1 | 1 项，解析文档 |
| 对象存储 | 1.0.5 / 1.0.5 | 4 项，上传、生成临时链接、取回、列文件 |
| PoseAtlas | 0.2.0 / 0.2.0 | 1 项，接入姿势和服装参考库 |
| Manim | 0.4.2 / 0.4.2 | 4 项，准备环境、教学讲解、动画和静帧 |
| Remotion | 0.4.2 / 0.4.3 | 3 项，准备环境、讲解和代码动画 |
| Blender | 0.4.1 / 0.4.2 | MCP，查看、修改模型材质和交换 3D 场景 |
| 百度网盘 | 0.7.5 / 0.7.5 | 4 项，列目录、搜索、导入和上传文件 |
| Text Toolkit | 0.3.3 / 0.3.3 | 7 项，计数、提取话题或链接、断行、截短、清理文本和移除 Markdown |
| TikHub | 1.0.5 / 1.0.5 | MCP，读取社交平台公开数据 |

安装、建连接、授权给工作流、授权给智能体是分开的步骤。这里统计官方目录，不推断用户自建插件的范围。

## 二、供应商、素材、检索和发布

[53 个预设逐项清单](2026-12-28-agent-coverage.md#1-连接预设)覆盖 40 个对话、9 个图片、11 个视频、8 个音乐音效、6 个配音和 1 个播客入口。一个预设能做多件事。登录创建的 [MosaelCloud 中转](../../backend/app/domain/providers/cloud_vendor.py)和[插件生成连接](../../backend/app/domain/providers/plugin_vendor.py)另外计算。账号权限、区域、模型启停、付费状态和供应商临时调整都会改变实际可用集合。

| 创作环节 | 覆盖范围 | 需要关注的限制 |
| --- | --- | --- |
| 对话、视觉理解、智能体 | 有国内外直连、订阅、聚合和本地推理。`list_provider_models` 可查询配置 | 能对话不保证支持工具调用、图片、结构化输出或字幕直连。按模型做探测，标明工具失败时的降级策略 |
| 图片 | 29 条文生图路径，其中 24 条也声明图生图 | 局部重绘还依赖蒙版输入。当前内置路由无独立蒙版槽，插件工作流可另外声明 |
| 视频 | 66 条，含文生、首图、关键帧、参考生视频、人物驱动、口型同步、编辑和续写 | 仅 2 条声明编辑、2 条声明续写。数字人需要人物授权，不能仅凭支持图生视频就开放 |
| 音乐音效 | 25 条，覆盖音乐、配乐、歌词成歌、音效、图片或视频驱动的声音等 | 仅 1 条声明视频生成音轨。使用 `generate_sound`，与朗读工具 `generate_audio` 分开 |
| 真实素材 | [Openverse、Pexels、Pixabay](../../backend/app/domain/stock/service.py#L19) | Openverse 支持图片、音频，后两者支持图片、视频且需要密钥。`search_stock_media` 搜、`import_stock_media` 取，保留来源与许可字段 |
| 网页与社交资料 | [DuckDuckGo HTML 搜索和网页正文读取](../../backend/app/domain/websearch.py)，可另装 TikHub | `web_search`、`fetch_url` 和插件公开数据检索各有范围。页面结构变化可能导致空结果 |
| 账号与发布 | [抖音、小红书、微信视频号、微信公众号、哔哩哔哩、TikTok、X、YouTube](../../backend/app/domain/publish/__init__.py#L317) | 按平台限制视频、图文、文章、草稿和发布选项。`list_publish_accounts`、`list_publish_tasks` 可查询，直接发布要确认。平台登记不代表现有登录态有效 |

[120 条媒体路径](2026-12-28-agent-coverage.md#2-媒体生成)涉及 15 个预设、117 个不同模型标识、17 种可重叠的模式。不同标识也可能指向同一上游。Evolink 占 56 条，聚合平台的可用性会同时影响多个创作入口。新接入的 fal.ai、Replicate、Black Forest Labs 和 Stability AI 共 10 条路径，目前均只声明文本输入。建议先补已有厂商的参考图、首尾帧、音频输入、编辑与续写，再比较新增厂商能带来的独有模式。

## 三、智能体实际上能做到什么

判断一次完整接入，应能在当前会话**发现可用选项、指定与界面一致的参数、按同一规则授权执行、取得可验证结果**。以下结论针对内置结构化工具。电脑操作、浏览器和运行代码可以帮助完成个别任务，但不保证数据范围、复现性或结果回读，未计作原生覆盖。

### 会话里到底能看到多少

- [186 个工具，14 个模块](2026-12-28-agent-coverage.md#3-智能体工具)。83 个登记为读、42 个登记为写、61 个走确认卡。后者有 23 个编辑、14 个外部操作、10 个渲染、8 个 AI 和 6 个破坏性操作。读操作仍可能计费，例如 `analyze_asset`、`translate_text` 和 `analyze_document_pages`。
- [会话筛选](../../backend/app/domain/agent/tools/manifest.py#L346)中，151 个通用，19 个属画板与时间线组，16 个属 ComfyUI 组。18 个还依赖插件提供的能力，7 个检查运行环境。它们互有重叠。28 个属于常驻集合，余下 158 个按需查找。通常 AI Studio 和 ComfyUI 工作台拿到的工具不同，从工作台延续到 Studio 的会话会保留工作台组。
- [对话运行器](../../agent-sidecar/src/tools.ts#L501)另有能力查找、调用、只读调用和[子智能体派发与等待](../../agent-sidecar/src/pi.ts#L925)。`capability_search` 找当前会话的工具，`list_generation_models` 才查询生成模型。子智能体受只读、费用、插件和交互限制。不能将这 5 个编排入口重复计为业务能力。
- [动态插件](../../backend/app/domain/agent/tools/manifest.py#L283)每轮合计最多直接放入 12 个，符合条件的其余工具可按需检索。未开放给智能体的工具不能靠检索补回。外部应用另按[作用域](../../backend/app/domain/agent/tools/exposure.py#L32)授权，`tools:call` 从 103 个可对外的内置候选中再筛，另 83 个仅限应用内。`agent:run` 是委托整轮任务。
- **隔离实测**。运行真实的会话清单构造逻辑，模拟无插件能力或同时提供参考库与工作流库两组条件。在 7 个依赖 Docker 的工具都不可用时，普通 Studio 分别得到 161 和 163 个内置候选，ComfyUI 工作台分别为 142 和 160 个。四组常驻均为 28。这里未叠加动态插件与运行器工具，数字不能代替某个用户的实时会话清单。

### 按用户任务检查

| 用户要做的事 | 智能体已有入口 | 仍缺什么，哪些可通过工作流完成 |
| --- | --- | --- |
| 制作字幕并指定转写服务 | [转写、翻译、配音](../../backend/app/agent_tools/media.py#L854)、获取逐字稿、时间线生成字幕 | 直接转写只收 `asset_id`。指定引擎可用工作流。逐条翻译不能替代严格保序、逐行失败处理的批量接口 |
| 选择第二个配音账号，按指定型号和语速朗读 | [生成朗读](../../backend/app/agent_tools/generation.py#L449)收引擎、音色、模型，[字幕配音](../../backend/app/agent_tools/media.py#L883)可调时长匹配和原声策略 | [创作界面](../../frontend/src/features/voice/useSpeechVoice.ts#L61)可选连接，[智能体目录](../../backend/app/domain/voices/engine_catalog.py#L410)未返回连接目标。朗读缺连接、语速，字幕配音还缺模型。角色绑定也只提供引擎与音色。未发现直接新建、训练和同意上传克隆音色的完整工具链 |
| 逐句编排双人播客 | `generate_podcast` 可传文本、主题、模式、讲话人 | [界面](../../frontend/src/features/ai-studio/voicedCreation.tsx#L344)能逐句编排。[确认请求](../../backend/app/domain/agent/confirmable/generation.py#L353)未暴露逐轮内容、语速和连接选择 |
| 参考图生成、蒙版重绘、视频和音乐生成 | [生成工具](../../backend/app/agent_tools/generation.py#L21)可选账号、模型、参数，视频支持素材角色，数字人有授权校验 | `create_mask` 能建蒙版，但 `generate_image` 将传入图片统一标为 `reference_image`，无法像[界面](../../frontend/src/features/ai-studio/GenerateWorkspace.tsx#L760)那样单独标蒙版。具备对应输入的 ComfyUI 工作流可走插件工具 |
| 精细编辑、预览、审核、导出 | `inspect_sequence`、`edit_timeline` 支持 [36 种操作](2026-12-28-agent-coverage.md#5-时间线操作)，另有 `preview_frames`、`render_proxy`、`review_export` | [直接导出](../../backend/app/domain/agent/confirmable/media.py#L188)只传序列和执行人。[工作流](../../backend/app/domain/workflows/executors/subjobs.py#L145)可以指定分辨率、质量、AI 标记。不能由有导出工具推断画质已核验 |
| 图文按顺序发布到指定账号 | [直接发布](../../backend/app/agent_tools/publish.py#L15)支持正文、标题、单一素材和动作 | [确认执行](../../backend/app/domain/agent/confirmable/external.py#L61)只处理 0 或 1 份素材，标签为空。授权后可通过[工作流发布节点](../../backend/app/domain/workflows/executors/subjobs.py#L697)传有序素材列表、标签和平台选项 |
| 画板、工作流、3D、参考库和插件 | 能读写画板、执行画板条目、新建和运行流程、续跑、编辑场景、交换 Blender 场景、检索和使用参考图 | ComfyUI 需对应工作台与连接。安装或删除插件、授权和所有远端库的完整管理没有统一的智能体入口 |
| 素材、笔记、记忆、技能 | 可导入、检索、分析、改标签，读写笔记、管理记忆与技能 | 笔记工具主要为检索、读取、新建、追加和编辑，不能推断分享权限、社区操作和全部管理动作均可用 |
| 定时、取消任务、跨渠道操作 | `list_jobs`、`get_job`、`continue_workflow_run`、会话通知和工作区通知 | [定时任务](../../backend/app/api/routes/scheduler.py#L25)和[取消作业](../../backend/app/api/routes/jobs.py#L84)已有应用接口，缺少内置专用工具。[工具集说明](../../backend/app/domain/agent/tools/toolsets.py#L58)里的接口名不代表对话能直接调用。飞书回复、列群、取其他会话附件也应分别授权 |
| 系统与管理 | 有浏览器、主机文件、命令、隔离编码和电脑操作工具 | 账号密钥、登录验证、团队授权、订阅支付、远程访问、全机设置、数据清除应保留人工边界。适合补只读检查、说明与跳转，避免用通用工具绕过确认 |

### 为什么回归测试全过仍有缺口

[核心覆盖测试](../../backend/tests/test_agent_covers_everything.py#L20)核对剪辑 3 个和工作流 5 个关键工具名，另有时间线操作检查。[节点对照测试](../../backend/tests/test_agent_workflow_parity.py#L21)要求每种节点能找到映射或例外说明。98 种节点中 70 种指向 50 个不同工具，另 28 种详见[逐项说明](2026-12-28-agent-coverage.md#4-工作流节点)。例如 `image_inpaint` 指向 `generate_image`，`translate_lines` 指向 `translate_text`，`export_sequence` 指向 `render_sequence`。这些测试无法证明输入角色、批处理、费用和输出选项相同。

工作流节点中有分支、循环和中间数据处理，应用还有无法用节点表示的功能。因此 **70/98 不能当作应用覆盖率**。真正需要追踪的是每项用户任务在相同身份、同一份输入下能否执行且结果一致。

## 四、优先处理的实际问题

| 优先级与证据 | 现场条件和后果 | 修复后应通过的验证 |
| --- | --- | --- |
| P0 · 主体定位，隔离复现 | 个人默认设为模拟插件，分别传 `builtin:local`、`local`、空值，三次都调用同一模拟插件。[定位实现](../../backend/app/domain/analysis/detectors.py#L126)把三种值都变成未指定，[选择器](../../backend/app/domain/capabilities/__init__.py#L382)继承默认并向插件交付文件。[工具说明](../../backend/app/agent_tools/media.py#L739)却称本地免费。发布标签中该选择逻辑相同 | 只有省略时才继承。指定本地时对插件调用次数为零，本地不可用就报错。插件模式显示处理方、是否上传、费用与授权。实验只用了虚构路径，不能据此断定真实素材曾被外传 |
| P1 · 默认引擎，降噪已复现 | 部署默认 DeepFilterNet，个人选择自动候选 FFmpeg 后[记录被清空](../../backend/app/domain/capabilities/__init__.py#L406)。[界面](../../frontend/src/features/settings/CapabilityProvidersSection.tsx#L464)显示 FFmpeg，[任务](../../backend/app/domain/denoise_defaults.py#L131)仍取 DeepFilterNet，可能损伤音乐。[转写解析](../../backend/app/domain/asr/__init__.py#L118)也有部署层，属同类待验证风险 | 把“继承”和“固定为某一款”分开。选择器、确认卡、任务记录都显示同一最终引擎及来源。删除连接、禁用、模型未下载时再测 |
| P1 · 配音可用性，隔离复现 | 模拟 ElevenLabs 两个连接，第一个没有密钥、第二个有效，[能力页判断](../../backend/app/domain/voices/speech.py#L187)不可用，[创作页判断](../../backend/app/domain/voices/engine_catalog.py#L78)可用。只有一个带密钥的连接且全部配音模型停用时结果反转。单连接、有效密钥、启用模型时两边均可用 | 所有入口共用按用户、连接、启用模型和音色算出的目标集合。若指定目标失效，应在执行前提示重新选择，尤其不能擅自切换计费账号 |
| P1 · 部署默认与个人权限，代码核查 | [管理员界面](../../frontend/src/features/settings/CapabilityProvidersSection.tsx#L269)取当前用户可用的引擎，而[保存全机默认](../../backend/app/domain/voices/engine_catalog.py#L274)按无个人身份校验。个人凭据可用不保证全机可用，播客也不应混到单人默认里 | 只显示全机可以独立使用的候选。两个用户隔离测试，不能借用管理员个人凭据 |
| P1 · 模型参数提示，逐条复现 | 120 条路径中，50 条视频、12 条音乐音效有时长上限，另有 18 条图片有张数上限。[界面读取上下限](../../frontend/src/lib/generationCapabilities.ts#L493)，[智能体参数帮助](../../backend/app/agent_tools/generation.py#L263)在这些字段上却返回“自由取值”。受影响的是参数说明，不能由此认定实际请求必然失败 | 将连续范围、离散值、默认值、参考素材条件和单位一起传给智能体。在上下界与越界各跑一次，用同一校验器验证 UI、工作流和智能体 |
| P1 · 对话翻译，代码核查 | [候选判断](../../backend/app/domain/translate.py#L95)看是否有已启用的对话模型，[实际翻译](../../backend/app/domain/translate.py#L159)还要解析连接、凭据与可直连的调用方式。只有特定网关连接时可能选得上却调不通 | 在只配订阅、仅网关、无凭据、模型停用、直连正常五种状态下校验。不可用时说明原因，避免把文本静默发往另一家 |
| P2 · 说明与发现，登记核查 | [现有指南](../../website/content/docs/zh/guides/providers.mdx#L256)缺主体定位、Roformer 和 Qwen3-ASR。`used_by` 把主体定位工具归为应用，转写和翻译少了智能体标签，配音只列部分用法 | 从入口声明产生使用位置和文档校验。保证在设置页能查清某一选择会影响哪些操作 |

## 五、可以扩充哪些提供方

以下按现有缺口、输入输出能否复用、是否必须上传原文或音视频、账号部署成本、能否可靠校验产物进行筛选。官方文档说明了接口可行性，表中是建议的接入和验收方式。未用用户额度做跨厂商质量、时延或价格排名。

| 场景 | 候选与依据 | 建议的接法及限制 |
| --- | --- | --- |
| 中文素材转写，优先 | [腾讯云录音识别极速版](https://cloud.tencent.com/document/api/1093/52097)支持直传及 `word_info=3` 句词时间戳 | 先接短片字幕，毫秒转秒，校验断句和标点。单次 100 MB 以内且不超过 2 小时。宿主交付 16 kHz 单声道 WAV，16 位 PCM 时约 52 分钟就可能触及体积限制，应先按字节与时长分片再校准重叠 |
| 长访谈、多人转写，优先 | [百炼 Filetrans](https://help.aliyun.com/zh/model-studio/qwen-audio-asr-filetrans-http-api)支持文件 URL 与异步结果，部分型号支持说话人 | 可对接已有外链能力。用户明确许可上传后再建短期链接。记录远端任务号，成功后及时取回 24 小时有效的结果文件，保留词时标和说话人 |
| 多语言转写 | [Deepgram](https://developers.deepgram.com/reference/speech-to-text/listen-pre-recorded)及[说话人标记](https://developers.deepgram.com/docs/diarization)、[ElevenLabs Scribe](https://elevenlabs.io/docs/api-reference/speech-to-text/convert) | 对齐词、说话人、静音段和分句。Deepgram 选 `diarize_model`。现有转写是文件处理协议，低延迟流式听写需单独评估中间结果与打断能力 |
| 字幕保序翻译，优先 | [DeepL Translate](https://developers.deepl.com/api-reference/translate/request-translation)支持保序文本批次和术语表，单请求限 128 KiB | 按实际编码后字节数切批，保留行 ID 和时间码。空行、专名、多行样式、部分失败重试单独验证 |
| 多语种与企业翻译 | [Google Cloud Translation v3](https://cloud.google.com/translate/docs/reference/rest/v3/projects.locations/translateText)、[Azure Translator](https://learn.microsoft.com/en-us/azure/ai-services/translator/text-translation/reference/v3/translate) | 分开配置云项目或区域。Google Cloud 独立于现有公共入口。Azure 可请求对齐信息，需核对语对可用性 |
| 离线文档与表格，优先 | [PaddleOCR PP-StructureV3](https://www.paddleocr.ai/main/en/version3.x/pipeline_usage/PP-StructureV3.html)、[Docling 表格导出](https://docling-project.github.io/docling/_generated/examples/export_tables/) | 先做独立本地解析插件，保留页码、表格、阅读顺序和 Markdown。以中文扫描件、双栏 PDF、跨页表格评测，单独计首次下载与峰值内存 |
| 云文档解析 | [Azure Document Intelligence Layout](https://learn.microsoft.com/en-us/azure/ai-services/document-intelligence/prebuilt/layout)、[Google Document AI Layout Parser](https://cloud.google.com/document-ai/docs/layout-parse-chunk) | 对表格、标题、图注做结构化映射。确认页数和上传范围，区分全文 Markdown 与检索分块，避免丢页或重复计费 |
| 本地主体定位，优先 | [MediaPipe Object Detector](https://ai.google.dev/edge/mediapipe/solutions/vision/object_detector/python)、[Face Detector](https://ai.google.dev/edge/mediapipe/solutions/vision/face_detector/python)、[Apple Vision 跟踪](https://developer.apple.com/documentation/vision/tracking-multiple-objects-or-rectangles-in-video) | 检测框映射到宿主坐标，跨帧跟踪需另做目标关联。先测横转竖、多人遮挡和镜头切换。Apple 作为可选平台实现，分割蒙版需独立输出协议 |
| 配音 | [Azure Speech](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/rest-text-to-speech)、[Google Cloud TTS](https://cloud.google.com/text-to-speech/docs/reference/rest/v1/text/synthesize) | 统一音色、语言、SSML、输出采样率和变速能力。Azure 同步接口超过 10 分钟会截断，需预拆。Azure OpenAI 连接不能直接当作 Speech 凭据 |
| 人声降噪 | [ElevenLabs Audio Isolation](https://elevenlabs.io/docs/api-reference/audio-isolation/convert) | 作为明确选择的语音清理选项，先做对白与原配乐对照。需要保留背景音乐时不自动选用 |
| 人声分离 | [ElevenLabs Stem Separation](https://elevenlabs.io/docs/api-reference/music/separate-stems)提供双轨和六轨 | 先用 `two_stems_v1`，验证归档中文件身份、时长与同步。六轨需要扩展轨道命名、混音和结果展示，不建议把它硬塞进双轨输出 |
| 素材外链 | [AWS S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html)、[Cloudflare R2](https://developers.cloudflare.com/r2/api/s3/presigned-urls/)、[GCS](https://cloud.google.com/storage/docs/access-control/signed-urls)、[Azure Blob SAS](https://learn.microsoft.com/en-us/azure/storage/common/storage-sas-overview) | [现有对象存储包](../../plugins/bundled/object-storage/mosael.plugin.json#L85)已给 R2、MinIO 留出 S3 兼容入口，先测区域、路径、临时读取和过期。GCS、Azure 独立适配凭据与临时链接。避免长期公开素材 |
| 补齐已有生成通道 | [fal 的 Kling 图生视频](https://fal.ai/models/fal-ai/kling-video/v3/standard/image-to-video/api)、[BFL FLUX.2 编辑](https://docs.bfl.ai/flux_2/flux2_image_editing) | 增加有依据的图生视频、参考图编辑路径，明确输入角色、张数、首尾帧和输出。新接口单独建描述符，不能直接给已有纯文本型号打上编辑标记 |
| 检索与企业模型 | [Brave Search API](https://api-dashboard.search.brave.com/app/documentation/web-search/get-started)、[Tavily Search](https://docs.tavily.com/documentation/api-reference/endpoint/search)、[Amazon Bedrock Converse](https://docs.aws.amazon.com/bedrock/latest/userguide/conversation-inference.html)、[Google Cloud 凭据](https://cloud.google.com/vertex-ai/generative-ai/docs/start/gcp-auth) | 给网页搜索补可配置、可回读来源的接口。企业模型按身份、项目和区域单独适配，先验证工具回合和用量，再决定是否进入默认目录 |

通用扩展可复用 [MCP 工具发现与调用](https://modelcontextprotocol.io/specification/latest/server/tools)、[资源读取](https://modelcontextprotocol.io/specification/latest/server/resources)和[进度通知](https://modelcontextprotocol.io/specification/latest/basic/utilities/progress)。要出现在某项宿主能力的下拉框中，仍需声明对应能力并验证输入、输出、取消和权限。仅能通过聊天调用的工具不能自动充当转写或配音提供方。

## 六、建议的实现顺序和验收

1. **先校正选择和权限。** 保留现有能力注册表，在同一处解析用户、工作区、用途、提供方、连接、型号、音色和是否允许联网。返回选中的目标、选择来源、缺少的条件和需要确认的费用。未指定才走默认。用户指定本机或指定账号时，失败就说明缺口。确认后目标改变要重新核准。
2. **让现有能力对智能体可查、可选、可验。** 增加按用途查询候选和预检本次选择的只读入口，只返回用户有权使用的连接标识、可用范围和限制。让设置页、创作页、智能体参数、工作流节点和确认卡从同一声明读取。优先补齐转写、配音、播客、图像角色、导出参数和发布列表。重要写入沿用确认卡，回执保留实际执行目标与产物 ID，避免记录密钥和临时下载地址。
3. **按缺口增加插件。** 第一批可做腾讯云转写、百炼长音频、DeepL、PaddleOCR 和 MediaPipe 验证样例。第二批按实际业务量决定是否增加企业云、更多音频服务和编辑模型。区分单次文件、远端异步作业、实时流。共享进度、取消、重试和结果归档，避免重复付费提交。
4. **按任务维护覆盖清单。** 给每个公开动作记录“直接工具、工作流、插件、仅人工、缺口”之一，同时保留参数差异。新增公开操作需给出路径或限制理由。分别统计发现候选、显式选择、确认一致和结果回读的通过率。只把可安全委托的动作放入待补齐范围。

| 回归场景 | 验收条件 |
| --- | --- |
| 默认插件 + 只许本机，个人指定 + 部署默认 | 跨设置、素材页、工作流、智能体比较最终执行方。显式本机时插件调用为零。个人选择失效时不得换账号提交 |
| 双账号、第二个账号启用不同型号，音色模型 0.6B / 1.7B | 模拟两份凭据，只核对目标 ID。确认卡、请求和任务记录的连接、型号、语速一致。历史任务按原目标回读 |
| 复杂 PDF、访谈、字幕 | 检查阅读顺序、表格结构、字符错误率、时间戳偏差、说话人和译文行数。静音、重复行、跨片段词和异常中断能定位到原条目 |
| 嘈杂对白、有配乐片段与多人构图 | 降噪同时检查对白可懂度与背景保留，分轨检查两轨身份和同步。主体定位检查遮挡、误跟踪、归一化边界和切镜后的重置 |
| 参考图、蒙版、字幕配音、导出 | 相同输入走界面、工作流和智能体，比对规范化请求。核验蒙版角色、音轨对齐、输出分辨率、质量档、标记和关键帧差异，保留预览与成片对照 |
| 多图发布、定时、取消、拒绝授权 | 用测试接收端检查顺序、标签、幂等与任务状态。拒绝或目标变化后不得发布。使用隔离账号开展自动化验证 |
| 供应商选型 | 相同语料分别记录冷启动、预热后中位数与 P95、失败重试、单位分钟或单位页成本、上传范围和人工盲评。先定各场景的质量底线，再比较通过者的成本与耗时 |

## 七、证据和复核范围

- 以临时数据目录分别加载 `v3.3.0` 的后端与格式包、`cb16f1474` 的当前实现。读取 `app.main` 注册后的能力表、`provider_definitions()`、`BUILTIN_MODELS`、`catalog.definitions()`、确认卡登记、`NODE_TYPES` 和 `EDIT_OP_KINDS`。逐项比对参数声明、效果、条件、工作流映射及例外，见[附表](2026-12-28-agent-coverage.md)。这是代码快照，未直接提取签名安装包的内置资源。
- 对主体定位、降噪和配音使用模拟执行端或内存数据库。参数提示巡检走真实描述符转换，未提交媒体生成。会话可见性测试控制了插件依赖。没有用真实账号发起付费模型评测、上传用户素材、操作发布平台或修改应用配置。
- 当前源码的 47 个后端测试文件分两组运行，621 + 179 项通过。5 个前端测试文件共 79 项通过。智能体运行器 9 个测试脚本均成功退出。后端有依赖弃用提示，部分脚本的模拟服务未提供钩子和确认结果图片接口，出现 404 日志，未导致断言失败。仅覆盖本次调研相关范围，未运行整个仓库或全部模型的端到端验收。

<details>
<summary>复核用例清单</summary>

在独立测试环境中从对应目录运行，花括号由支持展开的 shell 处理。不要指向正式数据目录。

```sh
# backend
.venv/bin/python -m pytest -q -n 6 \
  tests/test_{capabilities,capability_uses,capabilities_match_reality,declared_capabilities_have_an_implementation}.py \
  tests/test_{agent_covers_everything,agent_workflow_parity,agent_tools_manifest,agent_tool_schemas}.py \
  tests/test_{agent_tool_effect_contract,agent_tool_channel_runs_only_registered_tools,agent_picks_a_speech_engine,agent_can_see_the_configured_models}.py \
  tests/test_{agent_timeline_ops,agent_manifest_paths_exist,workbench_agent,workbench_workflow_tools}.py \
  tests/test_{plugin_reachability,bundled_plugins,subject_detector_plugin,audio_plugins}.py \
  tests/test_{speech_plugins,transcription_plugins,translation_plugins,translation_uses_the_chat_default}.py \
  tests/test_{voice_default_pair,hosted_speech_adapters,provider_endpoints,denoise_default_engine}.py \
  tests/test_{generation_capability_contract,speech_paths_are_both_reachable,voice_catalog_contract}.py
.venv/bin/python -m pytest -q -n 5 \
  tests/test_{agent_apps,agent_session_access,agent_tools_use_the_conversations_workspace,asr_default_model}.py \
  tests/test_{board_agent_tools,entity_agent_tools,platform_contracts,plugin_dynamic_tools}.py \
  tests/test_{stock_credits,stock_media,publish_content_kinds,publish_platform_options}.py \
  tests/test_{publish_static_contract,comfyui_plugin_workflow_tools,plugin_tools_stream_and_many_files,speed_is_an_engine_capability}.py

# frontend
./node_modules/.bin/vitest run \
  src/lib/generationCapabilities.test.ts \
  src/features/settings/CapabilityProvidersSection.dom.test.tsx \
  src/features/voice/speechEngines.test.ts \
  src/features/admin/localSpeechEngines.dom.test.tsx \
  src/features/admin/localSpeechEnginesCopy.test.ts

# agent-sidecar
for name in on-demand-tools capability-calls unknown-tool skill-tools tool-hooks card-lifecycle card-names-its-call await-user-cards subagent-report
do
  node "test/$name.test.mjs" || exit 1
done
```

</details>
