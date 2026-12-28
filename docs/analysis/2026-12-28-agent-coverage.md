# Mosael 能力与智能体核查清单

[返回调研与优先级](2026-12-28-capability-providers-and-agent.md) · 2026-12-28 · 代码快照 `cb16f1474`。本表由隔离启动后读到的注册信息、媒体描述符和工作流对照测试整理。搜索工具名可以跳到对应的函数，行号以快照为准。

- [连接预设](#1-连接预设)可查每种连接能做什么，以及哪些类别需要独立账号。
- [媒体生成](#2-媒体生成)列出每条模型路径的输入模式及智能体参数说明缺口。
- [智能体工具](#3-智能体工具)列出 14 个模块、每个工具的顶层参数、影响和可见条件。
- [工作流节点](#4-工作流节点)列出映射和例外。[时间线操作](#5-时间线操作)另按操作类型核对。

## 1. 连接预设

依据 [provider_definitions](../../backend/app/domain/providers/presets.py)。数字是该预设在内置媒体目录中的条数，勾号表示协议类别。空白用短横线表示。配音与音乐音效分开计，对话能否调用工具还取决于实际模型。

| 连接 | 标识 | 对话 | 图片 | 视频 | 音乐音效 | 配音 | 播客 | 鉴权种类 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 阿里云百炼 (DashScope) | `alibaba` | ✓ | 1 | 15 | 3 | ✓ | — | `api_key` |
| 火山方舟 ARK | `bytedance` | ✓ | 3 | 4 | — | — | — | `api_key` |
| Kimi (Moonshot) | `moonshot` | ✓ | — | — | — | — | — | `api_key` |
| DeepSeek | `deepseek` | ✓ | — | — | — | — | — | `api_key` |
| MiniMax | `minimax` | ✓ | — | 1 | — | ✓ | — | `api_key` |
| OpenAI | `openai` | ✓ | 2 | — | — | ✓ | — | `api_key` |
| 火山引擎语音合成(豆包 TTS) | `volcano` | — | — | — | — | ✓ | — | `api_key` |
| 火山引擎播客(双人对话) | `volcano-podcast` | — | — | — | — | — | ✓ | `api_key` |
| 火山引擎 AI 音乐生成 | `volcano-music` | — | — | — | 4 | — | — | `api_key` |
| 火山引擎 即梦 AI(视觉) | `volcano-visual` | — | — | 1 | — | — | — | `api_key` |
| HeyGen | `heygen` | — | — | 2 | — | — | — | `api_key` |
| Hedra | `hedra` | — | — | 1 | — | — | — | `api_key` |
| OpenAI 兼容端点 | `openai-compatible` | ✓ | ✓ | — | — | — | — | `api_key` |
| Google AI Studio(Gemini / Omni / Lyria) | `google` | ✓ | 3 | 1 | 3 | — | — | `api_key` |
| ElevenLabs | `elevenlabs` | — | — | — | — | ✓ | — | `api_key` |
| Replicate | `replicate` | — | 1 | 1 | 1 | — | — | `api_key` |
| Black Forest Labs (BFL) | `bfl` | — | 1 | — | — | — | — | `api_key` |
| Stability AI | `stability` | — | — | — | 2 | — | — | `api_key` |
| fal.ai | `fal` | — | 1 | 1 | 2 | — | — | `api_key` |
| Evolink AI | `evolink` | — | 17 | 31 | 8 | — | — | `api_key` |
| Anthropic Claude(Pro/Max 订阅或 API Key) | `anthropic` | ✓ | — | — | — | — | — | `oauth`、`api_key` |
| Kimi Code(订阅) | `kimi-coding` | ✓ | — | — | — | — | — | `oauth`、`api_key` |
| OpenAI Codex(ChatGPT Plus/Pro 订阅) | `openai-codex` | ✓ | — | — | — | — | — | `oauth` |
| GitHub Copilot | `github-copilot` | ✓ | — | — | — | — | — | `oauth`、`api_key` |
| xAI Grok(SuperGrok / X Premium 或 API Key) | `xai` | ✓ | — | — | — | — | — | `oauth`、`api_key` |
| OpenRouter | `openrouter` | ✓ | — | — | — | — | — | `oauth`、`api_key` |
| 快手 (Kling) | `kuaishou` | — | — | 8 | 2 | — | — | `api_key` |
| 硅基流动 (SiliconFlow) | `siliconflow` | ✓ | — | — | — | ✓ | — | `api_key` |
| 智谱开放平台 (GLM) | `zhipu` | ✓ | — | — | — | — | — | `api_key` |
| Z.ai (GLM) | `zai` | ✓ | — | — | — | — | — | `api_key` |
| 百度智能云千帆 (Qianfan) | `baidu` | ✓ | — | — | — | — | — | `api_key` |
| 腾讯混元 (TokenHub) | `hunyuan` | ✓ | — | — | — | — | — | `api_key` |
| 阶跃星辰 (StepFun) | `stepfun` | ✓ | — | — | — | — | — | `api_key` |
| 魔搭 (ModelScope) | `modelscope` | ✓ | — | — | — | — | — | `api_key` |
| 讯飞星火 (Spark X2) | `iflytek` | ✓ | — | — | — | — | — | `api_key` |
| 百川智能 (Baichuan) | `baichuan` | ✓ | — | — | — | — | — | `api_key` |
| Groq | `groq` | ✓ | — | — | — | — | — | `api_key` |
| Mistral AI | `mistral` | ✓ | — | — | — | — | — | `api_key` |
| Together AI | `together` | ✓ | — | — | — | — | — | `api_key` |
| Fireworks AI | `fireworks` | ✓ | — | — | — | — | — | `api_key` |
| Cerebras | `cerebras` | ✓ | — | — | — | — | — | `api_key` |
| NVIDIA NIM | `nvidia` | ✓ | — | — | — | — | — | `api_key` |
| DeepInfra | `deepinfra` | ✓ | — | — | — | — | — | `api_key` |
| Cohere | `cohere` | ✓ | — | — | — | — | — | `api_key` |
| Hugging Face Inference Providers | `huggingface` | ✓ | — | — | — | — | — | `api_key` |
| SambaNova | `sambanova` | ✓ | — | — | — | — | — | `api_key` |
| Nebius Token Factory | `nebius` | ✓ | — | — | — | — | — | `api_key` |
| Vercel AI Gateway | `vercel` | ✓ | — | — | — | — | — | `api_key` |
| Azure OpenAI | `azure-openai` | ✓ | — | — | — | — | — | `api_key` |
| Cloudflare Workers AI | `cloudflare` | ✓ | — | — | — | — | — | `api_key` |
| Ollama | `ollama` | ✓ | — | — | — | — | — | `api_key` |
| LM Studio | `lmstudio` | ✓ | — | — | — | — | — | `api_key` |
| vLLM | `vllm` | ✓ | — | — | — | — | — | `api_key` |
| 含此能力的预设数 | 共 53 种 | 40 | 9 | 11 | 8 | 6 | 1 | 可重叠 |

## 2. 媒体生成

读取 [BUILTIN_MODELS](../../backend/app/domain/generation_catalog/descriptors/builtin.py) 并逐项调用 [_for_reader](../../backend/app/domain/generation/resolution.py#L259) 和 [_parameter_help](../../backend/app/agent_tools/generation.py#L263)。表中只标出目录有明确上限、这一步却返回“自由取值”的两类字段。“—”表示未命中这两种情况，其他约束未据此判定。数字为目录上限，实际还可能受输入、分辨率或账号限制。

17 种模式可重叠。同一条路径支持多种模式时会多次计入模式合计。

文生视频 38、图生视频 34、文生图 29、图生图 24、关键帧生视频 22、文生音乐 19、文生配乐 19、参考生视频 16、歌词成歌 14、文生音效 6、语音驱动 5、图生音乐 3、视频对口型 3、视频编辑 2、视频续写 2、视频配音轨 1、文生音频 1。

### 视频 · 66 条

| 预设 | 模型标识 | 声明的模式 | 工具说明漏掉的上限 |
| --- | --- | --- | --- |
| `alibaba` | `happyhorse-1.1-i2v` | 图生视频 | 15 秒 |
| `alibaba` | `happyhorse-1.1-r2v` | 参考生视频 | 15 秒 |
| `alibaba` | `happyhorse-1.1-t2v` | 文生视频 | 15 秒 |
| `alibaba` | `videoretalk` | 视频对口型 | — |
| `alibaba` | `wan2.2-s2v` | 语音驱动 | — |
| `alibaba` | `wan2.2-t2v-plus` | 文生视频、图生视频 | — |
| `alibaba` | `wan2.5-i2v-preview` | 文生视频、图生视频 | — |
| `alibaba` | `wan2.5-t2v-preview` | 文生视频、图生视频 | — |
| `alibaba` | `wan2.6-i2v-flash` | 文生视频、图生视频 | — |
| `alibaba` | `wan2.7-i2v` | 图生视频、关键帧生视频、视频续写 | 15 秒 |
| `alibaba` | `wan2.7-r2v` | 参考生视频 | 15 秒 |
| `alibaba` | `wan2.7-t2v` | 文生视频 | 15 秒 |
| `alibaba` | `wan2.7-videoedit` | 视频编辑 | 10 秒 |
| `alibaba` | `wan3.0-video` | 文生视频、图生视频、关键帧生视频、参考生视频 | 30 秒 |
| `alibaba` | `wan3.0-video-prime` | 文生视频、图生视频、关键帧生视频、参考生视频 | 30 秒 |
| `bytedance` | `doubao-seedance-2-0-260128` | 文生视频、图生视频、关键帧生视频、参考生视频 | 15 秒 |
| `bytedance` | `doubao-seedance-2-0-fast-260128` | 文生视频、图生视频、关键帧生视频、参考生视频 | 15 秒 |
| `bytedance` | `doubao-seedance-2-0-mini-260615` | 文生视频、图生视频、关键帧生视频、参考生视频 | 15 秒 |
| `bytedance` | `doubao-seedance-2-5-260628` | 文生视频、图生视频、关键帧生视频、参考生视频 | 30 秒 |
| `evolink` | `MiniMax-Hailuo-2.3` | 文生视频、图生视频 | — |
| `evolink` | `gemini-omni-1.2-flash-image-to-video` | 图生视频、关键帧生视频 | 15 秒 |
| `evolink` | `gemini-omni-1.2-flash-text-to-video` | 文生视频 | 15 秒 |
| `evolink` | `grok-imagine-image-to-video` | 文生视频、图生视频 | 15 秒 |
| `evolink` | `grok-imagine-text-to-video` | 文生视频 | 15 秒 |
| `evolink` | `happyhorse-1.1-image-to-video` | 图生视频 | 15 秒 |
| `evolink` | `happyhorse-1.1-text-to-video` | 文生视频 | 15 秒 |
| `evolink` | `kling-o3-image-to-video` | 文生视频、图生视频 | 15 秒 |
| `evolink` | `kling-o3-text-to-video` | 文生视频 | 15 秒 |
| `evolink` | `kling-v4-flash-image-to-video` | 图生视频 | 20 秒 |
| `evolink` | `kling-v4-flash-text-to-video` | 文生视频 | 20 秒 |
| `evolink` | `kling-v4-image-to-video` | 图生视频、关键帧生视频 | 30 秒 |
| `evolink` | `kling-v4-text-to-video` | 文生视频 | 30 秒 |
| `evolink` | `minimax-h3-image-to-video` | 图生视频、关键帧生视频 | 15 秒 |
| `evolink` | `minimax-h3-text-to-video` | 文生视频 | 15 秒 |
| `evolink` | `seedance-1.5-pro` | 文生视频、图生视频、关键帧生视频 | 12 秒 |
| `evolink` | `seedance-2.0-fast-image-to-video` | 图生视频、关键帧生视频 | 15 秒 |
| `evolink` | `seedance-2.0-fast-reference-to-video` | 参考生视频 | 15 秒 |
| `evolink` | `seedance-2.0-fast-text-to-video` | 文生视频 | 15 秒 |
| `evolink` | `seedance-2.0-image-to-video` | 图生视频、关键帧生视频 | 15 秒 |
| `evolink` | `seedance-2.0-reference-to-video` | 参考生视频 | 15 秒 |
| `evolink` | `seedance-2.0-text-to-video` | 文生视频 | 15 秒 |
| `evolink` | `seedance-2.5-image-to-video` | 图生视频、关键帧生视频 | 30 秒 |
| `evolink` | `seedance-2.5-reference-to-video` | 参考生视频 | 30 秒 |
| `evolink` | `seedance-2.5-text-to-video` | 文生视频 | 30 秒 |
| `evolink` | `seedance-2.5-video-edit` | 视频编辑 | — |
| `evolink` | `seedance-2.5-video-extend` | 视频续写 | 30 秒 |
| `evolink` | `wan2.6-image-to-video` | 图生视频 | 15 秒 |
| `evolink` | `wan2.6-text-to-video` | 文生视频 | 15 秒 |
| `evolink` | `wan3.0-image-to-video` | 图生视频、关键帧生视频 | 30 秒 |
| `evolink` | `wan3.0-text-to-video` | 文生视频 | 30 秒 |
| `fal` | `fal-ai/kling-video/v3/standard/text-to-video` | 文生视频 | 15 秒 |
| `google` | `gemini-omni-1.2-flash` | 文生视频、图生视频、关键帧生视频、参考生视频 | 15 秒 |
| `hedra` | `hedra-character-3` | 语音驱动 | — |
| `heygen` | `heygen-avatar-iv` | 语音驱动 | — |
| `heygen` | `heygen-lipsync` | 视频对口型 | — |
| `kuaishou` | `kling` | 文生视频、图生视频、关键帧生视频 | — |
| `kuaishou` | `kling-3.0-turbo` | 文生视频、图生视频、关键帧生视频 | 15 秒 |
| `kuaishou` | `kling-4.0` | 文生视频、图生视频、关键帧生视频、参考生视频 | 30 秒 |
| `kuaishou` | `kling-4.0-flash` | 文生视频、图生视频、参考生视频 | 20 秒 |
| `kuaishou` | `kling-avatar` | 语音驱动 | — |
| `kuaishou` | `kling-lipsync` | 视频对口型 | — |
| `kuaishou` | `kling-v3` | 文生视频、图生视频、关键帧生视频 | 15 秒 |
| `kuaishou` | `kling-v3-omni` | 文生视频、图生视频、关键帧生视频、参考生视频 | 15 秒 |
| `minimax` | `MiniMax-H3` | 文生视频、图生视频、关键帧生视频、参考生视频 | — |
| `replicate` | `kwaivgi/kling-v3-video` | 文生视频 | 15 秒 |
| `volcano-visual` | `omnihuman-1.5` | 语音驱动 | — |

### 图片 · 29 条

| 预设 | 模型标识 | 声明的模式 | 工具说明漏掉的上限 |
| --- | --- | --- | --- |
| `alibaba` | `qwen-image-2.0-pro` | 文生图、图生图 | 4 张 |
| `bfl` | `flux-3.1-image` | 文生图 | 1 张 |
| `bytedance` | `doubao-seedream-5-0-flash-260915` | 文生图、图生图 | — |
| `bytedance` | `doubao-seedream-5-0-pro-260628` | 文生图、图生图 | — |
| `bytedance` | `doubao-seedream-5-5-261028` | 文生图、图生图 | — |
| `evolink` | `doubao-seedream-5.5` | 文生图、图生图 | — |
| `evolink` | `gemini-3.1-flash-image-preview` | 文生图、图生图 | — |
| `evolink` | `gemini-nano-banana-2.1` | 文生图、图生图 | — |
| `evolink` | `gpt-image-1.5` | 文生图、图生图 | — |
| `evolink` | `gpt-image-2` | 文生图、图生图 | 10 张 |
| `evolink` | `gpt-image-2-beta` | 文生图、图生图 | — |
| `evolink` | `gpt-image-2.5-flare` | 文生图、图生图 | 10 张 |
| `evolink` | `gpt-image-2.5-sunburst` | 文生图、图生图 | 10 张 |
| `evolink` | `gpt-image-2.6-flare` | 文生图、图生图 | 10 张 |
| `evolink` | `gpt-image-2.6-sunburst` | 文生图、图生图 | 10 张 |
| `evolink` | `minimax-h3-image` | 文生图、图生图 | 10 张 |
| `evolink` | `qwen-image-3.0` | 文生图、图生图 | 6 张 |
| `evolink` | `qwen-image-3.0-pro` | 文生图、图生图 | 6 张 |
| `evolink` | `qwen-image-edit` | 文生图、图生图 | 4 张 |
| `evolink` | `wan2.5-image-to-image` | 文生图、图生图 | 4 张 |
| `evolink` | `wan2.5-text-to-image` | 文生图 | 4 张 |
| `evolink` | `z-image-turbo` | 文生图 | 4 张 |
| `fal` | `fal-ai/flux-2/klein/9b` | 文生图 | 4 张 |
| `google` | `gemini-3.1-flash-lite-image` | 文生图、图生图 | — |
| `google` | `gemini-nano-banana-2.1` | 文生图、图生图 | — |
| `google` | `gemini-nano-banana-3` | 文生图、图生图 | — |
| `openai` | `gpt-image-2.6-flare` | 文生图、图生图 | 4 张 |
| `openai` | `gpt-image-2.6-sunburst` | 文生图、图生图 | 4 张 |
| `replicate` | `black-forest-labs/flux-3.1-image` | 文生图 | 1 张 |

### 音乐音效 · 25 条

| 预设 | 模型标识 | 声明的模式 | 工具说明漏掉的上限 |
| --- | --- | --- | --- |
| `alibaba` | `fun-music-preview` | 文生音乐、文生配乐 | — |
| `alibaba` | `fun-music-v1` | 文生音乐、歌词成歌、文生配乐 | — |
| `alibaba` | `qwen-audio-3.1-tts-next` | 文生音效、文生音频 | — |
| `evolink` | `suno-v4-beta` | 文生音乐、歌词成歌、文生配乐 | — |
| `evolink` | `suno-v4.5-beta` | 文生音乐、歌词成歌、文生配乐 | — |
| `evolink` | `suno-v4.5all-beta` | 文生音乐、歌词成歌、文生配乐 | — |
| `evolink` | `suno-v4.5plus-beta` | 文生音乐、歌词成歌、文生配乐 | — |
| `evolink` | `suno-v5-beta` | 文生音乐、歌词成歌、文生配乐 | — |
| `evolink` | `suno-v5.5-beta` | 文生音乐、歌词成歌、文生配乐 | 360 秒 |
| `evolink` | `suno-v6-beta` | 文生音乐、歌词成歌、文生配乐 | 360 秒 |
| `evolink` | `suno-v6-mini-beta` | 文生音乐、歌词成歌、文生配乐 | — |
| `fal` | `fal-ai/elevenlabs/sound-effects/v2` | 文生音效 | 22 秒 |
| `fal` | `fal-ai/stable-audio-25/text-to-audio` | 文生音乐、文生配乐 | 190 秒 |
| `google` | `lyria-3-clip-preview` | 文生音乐、歌词成歌、文生配乐、图生音乐 | — |
| `google` | `lyria-3-pro-preview` | 文生音乐、歌词成歌、文生配乐、图生音乐 | — |
| `google` | `lyria-3.5` | 文生音乐、歌词成歌、文生配乐、图生音乐 | — |
| `kuaishou` | `kling-text-to-audio` | 文生音效 | 10 秒 |
| `kuaishou` | `kling-video-to-audio` | 视频配音轨 | — |
| `replicate` | `stability-ai/stable-audio-2.5` | 文生音乐、文生配乐、文生音效 | 190 秒 |
| `stability` | `stable-audio-2.5` | 文生音乐、文生配乐、文生音效 | 190 秒 |
| `stability` | `stable-audio-3` | 文生音乐、文生配乐、文生音效 | 380 秒 |
| `volcano-music` | `GenBGM` | 文生配乐 | 120 秒 |
| `volcano-music` | `GenBGMForTime` | 文生配乐 | 120 秒 |
| `volcano-music` | `GenSongForTime` | 歌词成歌、文生音乐 | 240 秒 |
| `volcano-music` | `GenSongV4` | 歌词成歌、文生音乐 | 240 秒 |

## 3. 智能体工具

依据 [catalog.definitions](../../backend/app/domain/agent/tools/catalog.py)、[确认卡](../../backend/app/domain/agent/confirmable/registry.py) 与 [会话筛选](../../backend/app/domain/agent/tools/manifest.py#L346)。不包含动态插件名、对话运行器自带的搜索、调用和子智能体控制。表中标为必填的字段以顶层参数声明为准，嵌套对象和条件校验以对应源码为准。

- “读”和“写”是登记的行为。“确认”表示接入确认卡，实际交互还要看授权规则。AI 或渲染来自费用标记，未标费用不能推断离线、免费或无外部操作。
- 条件栏中“应用内”对应 `in_app`，“常驻”对应常驻集合。其余默认按需查找。“运行检查”表示有环境条件。“画板组”包括剪辑等创作工具。“依赖”列的是插件能力。未标条件仍须遵守用户、工作区及会话授权。

| 模块 | 总计 | 读 | 写 | 确认 | 常驻 |
| --- | --- | --- | --- | --- | --- |
| 剪辑、素材与处理 | 44 | 17 | 7 | 20 | 16 |
| 生成与模型目录 | 8 | 3 | 0 | 5 | 5 |
| 工作流和画板 | 15 | 8 | 0 | 7 | 0 |
| 3D 场景与 Blender | 13 | 6 | 5 | 2 | 0 |
| 资产与参考库 | 8 | 3 | 3 | 2 | 0 |
| 文档、记忆、笔记与网络 | 13 | 7 | 4 | 2 | 2 |
| 发布 | 3 | 2 | 0 | 1 | 0 |
| ComfyUI 工作台 | 16 | 11 | 1 | 4 | 0 |
| 计划、会话与任务 | 15 | 11 | 3 | 1 | 4 |
| 技能管理 | 9 | 3 | 0 | 6 | 1 |
| 浏览器 | 17 | 3 | 12 | 2 | 0 |
| 电脑操作 | 3 | 2 | 0 | 1 | 0 |
| 主机、代码与网络请求 | 16 | 6 | 4 | 6 | 0 |
| 隔离编码环境 | 6 | 1 | 3 | 2 | 0 |
| 合计 | 186 | 83 | 42 | 61 | 28 |

### 剪辑、素材与处理 · 44 个

| 工具与源码 | 顶层参数（* 必填） | 行为与费用标记 | 额外条件 |
| --- | --- | --- | --- |
| [`analyze_asset`](../../backend/app/agent_tools/media.py#L616) | `asset_id*`、`question`、`mode` | 读 · AI | 常驻 |
| [`beautify_video`](../../backend/app/agent_tools/media.py#L358) | `asset_id*`、`strength`、`workspace_id` | 确认 · 渲染 | — |
| [`clip_media`](../../backend/app/agent_tools/media.py#L402) | `asset_id*`、`last_seconds`、`start`、`end`、`workspace_id` | 确认 · 渲染 | — |
| [`convert_video_to_gif`](../../backend/app/agent_tools/media.py#L427) | `asset_id*`、`fps`、`width`、`start`、`duration`、`workspace_id` | 确认 · 渲染 | — |
| [`create_mask`](../../backend/app/agent_tools/media.py#L580) | `asset_id*`、`source`、`threshold`、`invert`、`grow`、`feather`、`workspace_id` | 确认 · 编辑 | — |
| [`create_project`](../../backend/app/agent_tools/media.py#L934) | `name*`、`workspace_id`、`project_id`、`timeline`、`width`、`height`、`fps` | 写 | 常驻 |
| [`crop_image`](../../backend/app/agent_tools/media.py#L554) | `asset_id*`、`x`、`y`、`width`、`height`、`workspace_id` | 确认 · 编辑 | — |
| [`delete_assets`](../../backend/app/agent_tools/media.py#L997) | `asset_ids*`、`workspace_id` | 确认 · 破坏性操作 | — |
| [`delete_projects`](../../backend/app/agent_tools/media.py#L1022) | `project_ids*`、`workspace_id` | 确认 · 破坏性操作 | — |
| [`denoise_audio`](../../backend/app/agent_tools/media.py#L330) | `asset_id*`、`strength`、`engine`、`workspace_id` | 确认 · 渲染 | — |
| [`download_subject_detector_model`](../../backend/app/agent_tools/media.py#L717) | `provider_id*`、`url*`、`folder*`、`filename*`、`sha256`、`workspace_id` | 确认 · 外部操作 | — |
| [`dub_subtitles`](../../backend/app/agent_tools/media.py#L882) | `sequence_id*`、`clip_ids`、`track_id`、`match_duration`、`line`、`voice_id`、`engine`、`engine_voice`、`original_audio`、`workspace_id` | 确认 · AI | — |
| [`edit_project`](../../backend/app/agent_tools/media.py#L967) | `project_id*`、`name*` | 写 | 常驻 |
| [`edit_timeline`](../../backend/app/agent_tools/media.py#L204) | `sequence_id*`、`operations*`、`workspace_id` | 确认 · 编辑 | 常驻 |
| [`extract_audio`](../../backend/app/agent_tools/media.py#L508) | `asset_id*`、`workspace_id` | 确认 · 渲染 | — |
| [`get_project`](../../backend/app/agent_tools/media.py#L146) | `project_id*` | 读 | 常驻 |
| [`get_transcript`](../../backend/app/agent_tools/media.py#L1182) | `asset_id*`、`start_seconds`、`end_seconds`、`max_segments` | 读 | — |
| [`grab_video_frame`](../../backend/app/agent_tools/media.py#L385) | `asset_id*`、`at`、`workspace_id` | 确认 · 渲染 | — |
| [`import_from_url`](../../backend/app/agent_tools/media.py#L488) | `url*`、`kind`、`profile_id`、`workspace_id` | 确认 · 外部操作 | — |
| [`import_media_from_url`](../../backend/app/agent_tools/media.py#L1044) | `url*`、`kind`、`max_height`、`workspace_id`、`project_id` | 写 | — |
| [`import_stock_media`](../../backend/app/agent_tools/media.py#L1140) | `provider*`、`item_id*`、`kind`、`project_id`、`workspace_id` | 写 | — |
| [`inspect_sequence`](../../backend/app/agent_tools/media.py#L96) | `sequence_id`、`project_id` | 读 | 常驻 |
| [`list_assets`](../../backend/app/agent_tools/media.py#L51) | `workspace_id`、`kind`、`name_contains`、`limit`、`cursor`、`intermediate` | 读 | 常驻 |
| [`list_fonts`](../../backend/app/agent_tools/media.py#L757) | `workspace_id` | 读 | — |
| [`list_projects`](../../backend/app/agent_tools/media.py#L115) | `workspace_id` | 读 | 常驻 |
| [`list_sequences`](../../backend/app/agent_tools/media.py#L169) | `project_id*` | 读 | — |
| [`list_subject_detector_models`](../../backend/app/agent_tools/media.py#L710) | `provider_id*` | 读 | — |
| [`list_subject_detectors`](../../backend/app/agent_tools/media.py#L702) | — | 读 | — |
| [`listen_to_audio`](../../backend/app/agent_tools/media.py#L654) | `asset_ids*`、`start`、`end`、`expect` | 读 | 常驻 |
| [`locate_subjects`](../../backend/app/agent_tools/media.py#L738) | `asset_id*`、`times`、`count`、`method`、`provider` | 读 | — |
| [`media_script`](../../backend/app/agent_tools/media.py#L270) | `script*`、`asset_ids`、`sequence_id`、`output_names`、`timeout_seconds`、`name` | 确认 · 外部操作 | 运行检查 |
| [`preview_frames`](../../backend/app/agent_tools/media.py#L774) | `asset_id`、`sequence_id`、`times`、`count`、`width`、`grid` | 读 | 常驻 |
| [`probe_media`](../../backend/app/agent_tools/media.py#L689) | `asset_id*`、`loudness` | 读 | 常驻 |
| [`render_proxy`](../../backend/app/agent_tools/media.py#L249) | `sequence_id*`、`workspace_id` | 确认 · 渲染 | 常驻 |
| [`render_sequence`](../../backend/app/agent_tools/media.py#L228) | `sequence_id*`、`workspace_id` | 确认 · 渲染 | 常驻 |
| [`review_export`](../../backend/app/agent_tools/media.py#L808) | `asset_id*`、`count`、`width` | 读 | 常驻 |
| [`scrub_video_metadata`](../../backend/app/agent_tools/media.py#L460) | `asset_id*`、`provenance`、`workspace_id` | 确认 · 编辑 | — |
| [`search_stock_media`](../../backend/app/agent_tools/media.py#L1102) | `query*`、`kind`、`orientation`、`provider`、`page`、`workspace_id` | 读 | — |
| [`separate_audio`](../../backend/app/agent_tools/media.py#L307) | `asset_id*`、`engine`、`workspace_id` | 确认 · 渲染 | — |
| [`split_image_grid`](../../backend/app/agent_tools/media.py#L530) | `asset_id*`、`grid`、`trim_gutter`、`workspace_id` | 确认 · 编辑 | — |
| [`transcribe_asset`](../../backend/app/agent_tools/media.py#L870) | `asset_id*` | 写 · AI | — |
| [`translate_text`](../../backend/app/agent_tools/media.py#L853) | `text*`、`target*`、`engine`、`workspace_id` | 读 · AI | — |
| [`update_asset`](../../backend/app/agent_tools/media.py#L977) | `asset_id*`、`name`、`project_id` | 写 | 常驻 |
| [`update_asset_tags`](../../backend/app/agent_tools/media.py#L839) | `asset_id*`、`tags*` | 写 | 常驻 |

### 生成与模型目录 · 8 个

| 工具与源码 | 顶层参数（* 必填） | 行为与费用标记 | 额外条件 |
| --- | --- | --- | --- |
| [`generate_audio`](../../backend/app/agent_tools/generation.py#L448) | `text*`、`engine`、`voice`、`model`、`workspace_id` | 确认 · AI | 常驻 |
| [`generate_image`](../../backend/app/agent_tools/generation.py#L20) | `prompt`、`model`、`provider`、`provider_profile_id`、`workspace_id`、`source_asset_ids`、`parameters`、`entity_ids`、`shot_angle`、`pose_as_reference` | 确认 · AI | 常驻 |
| [`generate_podcast`](../../backend/app/agent_tools/generation.py#L504) | `text`、`topic`、`mode`、`speakers`、`workspace_id` | 确认 · AI | — |
| [`generate_sound`](../../backend/app/agent_tools/generation.py#L396) | `prompt`、`lyrics`、`model`、`provider`、`provider_profile_id`、`workspace_id`、`parameters`、`source_assets` | 确认 · AI | 常驻 |
| [`generate_video`](../../backend/app/agent_tools/generation.py#L312) | `prompt`、`model`、`provider`、`provider_profile_id`、`workspace_id`、`parameters`、`source_assets`、`entity_ids`、`digital_human_consent`、`shot_angle`、`pose_as_reference` | 确认 · AI | 常驻 |
| [`list_generation_models`](../../backend/app/agent_tools/generation.py#L178) | `kind` | 读 | 常驻 |
| [`list_provider_models`](../../backend/app/agent_tools/generation.py#L110) | `capability`、`surface` | 读 | — |
| [`list_speech_engines`](../../backend/app/agent_tools/generation.py#L489) | `workspace_id` | 读 | — |

### 工作流和画板 · 15 个

| 工具与源码 | 顶层参数（* 必填） | 行为与费用标记 | 额外条件 |
| --- | --- | --- | --- |
| [`continue_workflow_run`](../../backend/app/agent_tools/workflows.py#L455) | `job_id*`、`params` | 确认 · AI | 画板组 |
| [`create_workflow`](../../backend/app/agent_tools/workflows.py#L111) | `name*`、`graph`、`description`、`workspace_id`、`template_id` | 确认 · 编辑 | — |
| [`edit_board`](../../backend/app/agent_tools/workflows.py#L273) | `board_id*`、`operations*`、`workspace_id` | 确认 · 编辑 | 画板组 |
| [`edit_workflow`](../../backend/app/agent_tools/workflows.py#L147) | `workflow_id*`、`operations*`、`workspace_id` | 确认 · 编辑 | 画板组 |
| [`get_board`](../../backend/app/agent_tools/workflows.py#L250) | `board_id*`、`workspace_id` | 读 | 画板组 |
| [`get_workflow`](../../backend/app/agent_tools/workflows.py#L66) | `workflow_id*` | 读 | — |
| [`get_workflow_run`](../../backend/app/agent_tools/workflows.py#L476) | `job_id*` | 读 | 画板组 |
| [`list_board_producers`](../../backend/app/agent_tools/workflows.py#L373) | `workspace_id` | 读 | 画板组 |
| [`list_boards`](../../backend/app/agent_tools/workflows.py#L234) | `workspace_id` | 读 | — |
| [`list_workflow_node_types`](../../backend/app/agent_tools/workflows.py#L78) | `node_type` | 读 | 画板组 |
| [`list_workflow_templates`](../../backend/app/agent_tools/workflows.py#L491) | — | 读 | 画板组 |
| [`list_workflows`](../../backend/app/agent_tools/workflows.py#L45) | `workspace_id` | 读 | — |
| [`run_board_item`](../../backend/app/agent_tools/workflows.py#L402) | `board_id*`、`item_id*`、`producer`、`workspace_id` | 确认 · 编辑 | 画板组 |
| [`run_workflow`](../../backend/app/agent_tools/workflows.py#L430) | `workflow_id*`、`params`、`workspace_id`、`runs` | 确认 · AI | — |
| [`update_workflow`](../../backend/app/agent_tools/workflows.py#L206) | `workflow_id*`、`graph`、`name`、`description`、`workspace_id` | 确认 · 编辑 | 画板组 |

### 3D 场景与 Blender · 13 个

| 工具与源码 | 顶层参数（* 必填） | 行为与费用标记 | 额外条件 |
| --- | --- | --- | --- |
| [`blender_execute`](../../backend/app/agent_tools/scenes.py#L178) | `code*`、`purpose`、`instance_id` | 确认 · 外部操作 | 应用内、画板组 |
| [`blender_import_to_scene`](../../backend/app/agent_tools/scenes.py#L230) | `scene_id*`、`base_revision*`、`name`、`objects`、`position`、`instance_id`、`workspace_id` | 写 | 应用内、画板组 |
| [`blender_inspect`](../../backend/app/agent_tools/scenes.py#L139) | `instance_id`、`workspace_id` | 读 | 应用内、画板组 |
| [`blender_look`](../../backend/app/agent_tools/scenes.py#L149) | `views`、`objects`、`shading`、`zoom`、`instance_id`、`workspace_id` | 读 | 应用内、画板组 |
| [`blender_send_scene`](../../backend/app/agent_tools/scenes.py#L203) | `scene_id*`、`shot_id`、`instance_id`、`workspace_id` | 写 | 应用内、画板组 |
| [`create_scene`](../../backend/app/agent_tools/scenes.py#L41) | `name*`、`workspace_id` | 写 | — |
| [`delete_scenes`](../../backend/app/agent_tools/scenes.py#L85) | `scene_ids*`、`workspace_id` | 确认 · 破坏性操作 | — |
| [`edit_scene`](../../backend/app/agent_tools/scenes.py#L51) | `scene_id*`、`base_revision*`、`objects`、`remove_ids`、`shots`、`name`、`workspace_id` | 写 | 画板组 |
| [`get_scene`](../../backend/app/agent_tools/scenes.py#L32) | `scene_id*`、`workspace_id` | 读 | — |
| [`list_scene_models`](../../backend/app/agent_tools/scenes.py#L102) | `workspace_id` | 读 | 画板组 |
| [`list_scenes`](../../backend/app/agent_tools/scenes.py#L25) | `workspace_id` | 读 | — |
| [`render_scene_references`](../../backend/app/agent_tools/scenes.py#L251) | `scene_id*`、`shot_id*`、`render`、`project_id`、`workspace_id` | 写 · 渲染 | 应用内、画板组 |
| [`view_scene`](../../backend/app/agent_tools/scenes.py#L114) | `scene_id*`、`views`、`shot_id`、`time`、`workspace_id` | 读 | 画板组 |

### 资产与参考库 · 8 个

| 工具与源码 | 顶层参数（* 必填） | 行为与费用标记 | 额外条件 |
| --- | --- | --- | --- |
| [`attach_entity_reference`](../../backend/app/agent_tools/entities.py#L111) | `entity_id*`、`asset_id*`、`role`、`label`、`cover` | 写 | — |
| [`create_entity`](../../backend/app/agent_tools/entities.py#L54) | `kind*`、`name*`、`description`、`prompt`、`tags`、`parent_id`、`workspace_id` | 写 | — |
| [`delete_entities`](../../backend/app/agent_tools/entities.py#L141) | `entity_ids*`、`with_variants`、`workspace_id` | 确认 · 破坏性操作 | — |
| [`get_entity`](../../backend/app/agent_tools/entities.py#L42) | `entity_id*` | 读 | — |
| [`list_entities`](../../backend/app/agent_tools/entities.py#L18) | `kind`、`query`、`tag`、`workspace_id` | 读 | — |
| [`search_references`](../../backend/app/agent_tools/entities.py#L159) | `query`、`kind`、`connection_id`、`limit` | 读 | 依赖 `reference_library` |
| [`set_entity_voice`](../../backend/app/agent_tools/entities.py#L92) | `entity_id*`、`engine*`、`voice*` | 写 | — |
| [`use_reference`](../../backend/app/agent_tools/entities.py#L181) | `connection_id*`、`item_id*`、`collection`、`save_as_asset`、`angle`、`workspace_id` | 确认 · 编辑 | 依赖 `reference_library` |

### 文档、记忆、笔记与网络 · 13 个

| 工具与源码 | 顶层参数（* 必填） | 行为与费用标记 | 额外条件 |
| --- | --- | --- | --- |
| [`analyze_document_pages`](../../backend/app/agent_tools/knowledge.py#L61) | `asset_id*`、`pages*`、`question` | 读 · AI | — |
| [`append_note`](../../backend/app/agent_tools/knowledge.py#L194) | `note_id*`、`base_revision*`、`markdown*`、`workspace_id`、`sources` | 写 | — |
| [`create_note`](../../backend/app/agent_tools/knowledge.py#L182) | `title*`、`markdown*`、`workspace_id`、`sources` | 写 | — |
| [`edit_note`](../../backend/app/agent_tools/knowledge.py#L209) | `note_id*`、`operations*`、`workspace_id` | 确认 · 编辑 | — |
| [`fetch_url`](../../backend/app/agent_tools/knowledge.py#L243) | `url*` | 读 | — |
| [`forget`](../../backend/app/agent_tools/knowledge.py#L133) | `memory_id*` | 写 | 应用内 |
| [`list_memories`](../../backend/app/agent_tools/knowledge.py#L113) | `workspace_id`、`project_id` | 读 | 应用内 |
| [`read_document`](../../backend/app/agent_tools/knowledge.py#L19) | `asset_id*`、`first`、`last`、`offset` | 读 | 常驻 |
| [`read_note`](../../backend/app/agent_tools/knowledge.py#L158) | `note_id*`、`workspace_id`、`revision`、`offset`、`length` | 读 | — |
| [`remember`](../../backend/app/agent_tools/knowledge.py#L85) | `content*`、`workspace_id`、`project_id` | 写 | 常驻、应用内 |
| [`reparse_document`](../../backend/app/agent_tools/knowledge.py#L39) | `asset_id*`、`parser*`、`workspace_id` | 确认 · 编辑 | — |
| [`search_notes`](../../backend/app/agent_tools/knowledge.py#L146) | `query`、`workspace_id` | 读 | — |
| [`web_search`](../../backend/app/agent_tools/knowledge.py#L230) | `query*`、`count` | 读 | — |

### 发布 · 3 个

| 工具与源码 | 顶层参数（* 必填） | 行为与费用标记 | 额外条件 |
| --- | --- | --- | --- |
| [`list_publish_accounts`](../../backend/app/agent_tools/publish.py#L53) | `workspace_id` | 读 | — |
| [`list_publish_tasks`](../../backend/app/agent_tools/publish.py#L61) | `status`、`limit`、`workspace_id` | 读 | — |
| [`publish_asset`](../../backend/app/agent_tools/publish.py#L14) | `account_id*`、`asset_id`、`title`、`description`、`body`、`content_kind`、`action`、`workspace_id` | 确认 · 外部操作 | — |

### ComfyUI 工作台 · 16 个

| 工具与源码 | 顶层参数（* 必填） | 行为与费用标记 | 额外条件 |
| --- | --- | --- | --- |
| [`comfy_canvas_edit`](../../backend/app/agent_tools/plugins.py#L66) | `ops*`、`instance_id`、`workspace_id` | 确认 · 编辑 | 应用内、ComfyUI 组、依赖 `workflow_library` |
| [`comfy_canvas_new`](../../backend/app/agent_tools/plugins.py#L91) | `template`、`pack`、`ops`、`name`、`path`、`instance_id`、`workspace_id` | 写 | 应用内、ComfyUI 组、依赖 `workflow_library` |
| [`comfy_canvas_read`](../../backend/app/agent_tools/plugins.py#L35) | `instance_id`、`workspace_id` | 读 | 应用内、ComfyUI 组、依赖 `workflow_library` |
| [`comfy_canvas_run`](../../backend/app/agent_tools/plugins.py#L212) | `instance_id`、`workspace_id`、`node_id` | 确认 · 渲染 | 应用内、ComfyUI 组、依赖 `workflow_library` |
| [`comfy_check`](../../backend/app/agent_tools/plugins.py#L54) | `instance_id`、`job_id`、`last_error`、`workspace_id` | 读 | 应用内、ComfyUI 组、依赖 `workflow_library` |
| [`comfy_locate`](../../backend/app/agent_tools/plugins.py#L46) | `node*`、`subgraph`、`instance_id`、`workspace_id` | 读 | 应用内、ComfyUI 组、依赖 `workflow_library` |
| [`comfy_model_download`](../../backend/app/agent_tools/plugins.py#L175) | `url*`、`folder*`、`filename*`、`sha256`、`instance_id`、`workspace_id` | 确认 · 外部操作 | 应用内、ComfyUI 组、依赖 `workflow_library` |
| [`comfy_model_resolve`](../../backend/app/agent_tools/plugins.py#L166) | `url*`、`instance_id` | 读 | 应用内、ComfyUI 组、依赖 `workflow_library` |
| [`comfy_model_search`](../../backend/app/agent_tools/plugins.py#L155) | `filename*`、`folder`、`hash`、`hash_type`、`instance_id` | 读 | 应用内、ComfyUI 组、依赖 `workflow_library` |
| [`comfy_node_pack_info`](../../backend/app/agent_tools/plugins.py#L145) | `pack_id*`、`instance_id`、`workspace_id` | 读 | 应用内、ComfyUI 组、依赖 `workflow_library` |
| [`comfy_node_pack_install`](../../backend/app/agent_tools/plugins.py#L193) | `pack_id*`、`version`、`instance_id`、`workspace_id` | 确认 · 外部操作 | 应用内、ComfyUI 组、依赖 `workflow_library` |
| [`comfy_node_pack_search`](../../backend/app/agent_tools/plugins.py#L137) | `query`、`node_types`、`instance_id` | 读 | 应用内、ComfyUI 组、依赖 `workflow_library` |
| [`comfy_node_packs`](../../backend/app/agent_tools/plugins.py#L129) | `instance_id`、`workspace_id` | 读 | 应用内、ComfyUI 组、依赖 `workflow_library` |
| [`comfy_node_types`](../../backend/app/agent_tools/plugins.py#L121) | `query`、`classes`、`limit`、`instance_id` | 读 | 应用内、ComfyUI 组、依赖 `workflow_library` |
| [`comfy_template`](../../backend/app/agent_tools/plugins.py#L112) | `name*`、`pack`、`instance_id` | 读 | 应用内、ComfyUI 组、依赖 `workflow_library` |
| [`comfy_templates`](../../backend/app/agent_tools/plugins.py#L103) | `query`、`task`、`model`、`limit`、`instance_id` | 读 | 应用内、ComfyUI 组、依赖 `workflow_library` |

### 计划、会话与任务 · 15 个

| 工具与源码 | 顶层参数（* 必填） | 行为与费用标记 | 额外条件 |
| --- | --- | --- | --- |
| [`ask_user`](../../backend/app/agent_tools/conversation.py#L240) | `questions*` | 读 | 常驻、应用内 |
| [`get_answer`](../../backend/app/agent_tools/conversation.py#L282) | `question_id*` | 读 | 应用内 |
| [`get_confirmation`](../../backend/app/agent_tools/conversation.py#L100) | `confirmation_id*` | 读 | — |
| [`get_current_time`](../../backend/app/agent_tools/conversation.py#L346) | `timezone` | 读 | — |
| [`get_job`](../../backend/app/agent_tools/conversation.py#L155) | `job_id*` | 读 | 常驻 |
| [`list_agent_sessions`](../../backend/app/agent_tools/conversation.py#L210) | `workspace_id` | 读 | 应用内 |
| [`list_jobs`](../../backend/app/agent_tools/conversation.py#L388) | `workspace_id`、`kind`、`limit` | 读 | — |
| [`list_workspaces`](../../backend/app/agent_tools/conversation.py#L473) | — | 读 | — |
| [`notify_agent_session`](../../backend/app/agent_tools/conversation.py#L317) | `session_id*`、`message*` | 写 · AI | 应用内 |
| [`notify_workspace`](../../backend/app/agent_tools/conversation.py#L195) | `title*`、`body`、`workspace_id` | 写 | — |
| [`propose_plan`](../../backend/app/agent_tools/conversation.py#L173) | `plan*` | 确认 · 编辑 | 应用内 |
| [`read_tool_result`](../../backend/app/agent_tools/conversation.py#L295) | `result_id*`、`offset`、`limit`、`pattern` | 读 | 应用内 |
| [`show_widget`](../../backend/app/agent_tools/conversation.py#L69) | `title*`、`html*` | 读 | 常驻、应用内 |
| [`sleep`](../../backend/app/agent_tools/conversation.py#L139) | `seconds*` | 读 | 应用内 |
| [`update_plan`](../../backend/app/agent_tools/conversation.py#L43) | `steps*`、`new_plan` | 写 | 常驻、应用内 |

### 技能管理 · 9 个

| 工具与源码 | 顶层参数（* 必填） | 行为与费用标记 | 额外条件 |
| --- | --- | --- | --- |
| [`copy_skill`](../../backend/app/agent_tools/skills.py#L151) | `name*`、`new_name*`、`title`、`description`、`body`、`files`、`enable`、`argument_hint`、`invocation`、`workspace_id` | 确认 · 编辑 | 应用内 |
| [`create_skill`](../../backend/app/agent_tools/skills.py#L103) | `name*`、`description*`、`body*`、`title`、`files`、`enable`、`argument_hint`、`invocation`、`workspace_id` | 确认 · 编辑 | 应用内 |
| [`delete_skill`](../../backend/app/agent_tools/skills.py#L179) | `name*`、`workspace_id` | 确认 · 破坏性操作 | 应用内 |
| [`import_skill`](../../backend/app/agent_tools/skills.py#L185) | `url*`、`skills`、`replace`、`workspace_id` | 确认 · 编辑 | 应用内 |
| [`list_skills`](../../backend/app/agent_tools/skills.py#L88) | `name`、`workspace_id` | 读 | 应用内 |
| [`read_skill_file`](../../backend/app/agent_tools/skills.py#L47) | `name*`、`path*`、`offset`、`workspace_id` | 读 | 应用内 |
| [`set_skill_enabled`](../../backend/app/agent_tools/skills.py#L173) | `name*`、`enabled*`、`workspace_id` | 确认 · 编辑 | 应用内 |
| [`update_skill`](../../backend/app/agent_tools/skills.py#L129) | `name*`、`title`、`description`、`body`、`files`、`argument_hint`、`invocation`、`workspace_id` | 确认 · 编辑 | 应用内 |
| [`use_skill`](../../backend/app/agent_tools/skills.py#L31) | `name*`、`arguments`、`workspace_id` | 读 | 常驻、应用内 |

### 浏览器 · 17 个

| 工具与源码 | 顶层参数（* 必填） | 行为与费用标记 | 额外条件 |
| --- | --- | --- | --- |
| [`browser_click`](../../backend/app/agent_tools/browser.py#L120) | `session_id*`、`selector`、`text`、`frame`、`workspace_id` | 写 | 应用内 |
| [`browser_click_at`](../../backend/app/agent_tools/browser.py#L132) | `session_id*`、`x*`、`y*`、`workspace_id` | 写 | 应用内 |
| [`browser_close`](../../backend/app/agent_tools/browser.py#L212) | `session_id*`、`workspace_id` | 写 | 应用内 |
| [`browser_evaluate`](../../backend/app/agent_tools/browser.py#L268) | `session_id*`、`expression*`、`workspace_id` | 写 | 应用内 |
| [`browser_navigate`](../../backend/app/agent_tools/browser.py#L111) | `session_id*`、`url*`、`workspace_id` | 写 | 应用内 |
| [`browser_open`](../../backend/app/agent_tools/browser.py#L41) | `url`、`persistent`、`session_name`、`workspace_id` | 确认 · 编辑 | 应用内 |
| [`browser_page`](../../backend/app/agent_tools/browser.py#L232) | `session_id*`、`operation`、`by`、`value`、`workspace_id` | 写 | 应用内 |
| [`browser_pool_list`](../../backend/app/agent_tools/browser.py#L67) | `workspace_id` | 读 | 应用内 |
| [`browser_pool_open`](../../backend/app/agent_tools/browser.py#L91) | `profile_id*`、`url`、`workspace_id` | 确认 · 外部操作 | 应用内 |
| [`browser_press`](../../backend/app/agent_tools/browser.py#L155) | `session_id*`、`key*`、`workspace_id` | 写 | 应用内 |
| [`browser_read`](../../backend/app/agent_tools/browser.py#L183) | `session_id*`、`selector`、`frame`、`workspace_id` | 读 | 应用内 |
| [`browser_screenshot`](../../backend/app/agent_tools/browser.py#L244) | `session_id*`、`mode`、`selector`、`page_by`、`page_value`、`workspace_id` | 写 | 应用内 |
| [`browser_scroll`](../../backend/app/agent_tools/browser.py#L221) | `session_id*`、`selector`、`dy`、`frame`、`workspace_id` | 写 | 应用内 |
| [`browser_type`](../../backend/app/agent_tools/browser.py#L148) | `session_id*`、`selector*`、`value*`、`frame`、`workspace_id` | 写 | 应用内 |
| [`browser_type_focused`](../../backend/app/agent_tools/browser.py#L169) | `session_id*`、`value*`、`workspace_id` | 写 | 应用内 |
| [`browser_upload`](../../backend/app/agent_tools/browser.py#L258) | `session_id*`、`selector*`、`asset_id*`、`frame`、`workspace_id` | 写 | 应用内 |
| [`browser_wait`](../../backend/app/agent_tools/browser.py#L195) | `session_id*`、`selector`、`url_contains`、`text`、`timeout_ms`、`frame`、`workspace_id` | 读 | 应用内 |

### 电脑操作 · 3 个

| 工具与源码 | 顶层参数（* 必填） | 行为与费用标记 | 额外条件 |
| --- | --- | --- | --- |
| [`computer_act`](../../backend/app/agent_tools/computer.py#L84) | `target*`、`frame_id`、`steps`、`consequential` | 确认 · 编辑 | 应用内 |
| [`computer_apps`](../../backend/app/agent_tools/computer.py#L37) | — | 读 | 应用内 |
| [`computer_observe`](../../backend/app/agent_tools/computer.py#L52) | `target*`、`include` | 读 | 应用内 |

### 主机、代码与网络请求 · 16 个

| 工具与源码 | 顶层参数（* 必填） | 行为与费用标记 | 额外条件 |
| --- | --- | --- | --- |
| [`host_command_output`](../../backend/app/agent_tools/host.py#L381) | `job_id*`、`offset`、`length` | 读 | 应用内 |
| [`host_delete_file`](../../backend/app/agent_tools/host.py#L244) | `path*`、`workspace_id` | 确认 · 破坏性操作 | 应用内 |
| [`host_edit_file`](../../backend/app/agent_tools/host.py#L199) | `path*`、`edits*` | 写 | 应用内 |
| [`host_grep`](../../backend/app/agent_tools/host.py#L177) | `path*`、`pattern*`、`glob`、`context`、`max_results` | 读 | 应用内 |
| [`host_import_asset`](../../backend/app/agent_tools/host.py#L262) | `path*`、`workspace_id`、`project_id` | 写 | 应用内 |
| [`host_list_dir`](../../backend/app/agent_tools/host.py#L64) | `path*` | 读 | 应用内 |
| [`host_move_file`](../../backend/app/agent_tools/host.py#L218) | `source*`、`destination*`、`overwrite` | 写 | 应用内 |
| [`host_read_file`](../../backend/app/agent_tools/host.py#L92) | `path*`、`offset`、`length` | 读 | 应用内 |
| [`host_run_command`](../../backend/app/agent_tools/host.py#L287) | `command*`、`args`、`cwd`、`timeout_seconds`、`background`、`workspace_id` | 确认 · 外部操作 | 应用内 |
| [`host_search_files`](../../backend/app/agent_tools/host.py#L139) | `path*`、`pattern`、`max_results` | 读 | 应用内 |
| [`host_trusted_dirs`](../../backend/app/agent_tools/host.py#L44) | — | 读 | 应用内 |
| [`host_write_file`](../../backend/app/agent_tools/host.py#L117) | `path*`、`content*`、`overwrite` | 写 | 应用内 |
| [`http_request`](../../backend/app/agent_tools/host.py#L399) | `url*`、`method`、`headers`、`body` | 确认 · 外部操作 | — |
| [`run_code`](../../backend/app/agent_tools/host.py#L422) | `code*`、`inputs` | 确认 · 外部操作 | — |
| [`run_host_code`](../../backend/app/agent_tools/host.py#L442) | `code*`、`inputs` | 确认 · 外部操作 | 应用内 |
| [`run_script`](../../backend/app/agent_tools/host.py#L325) | `script*`、`from`、`args`、`cwd`、`interpreter`、`timeout_seconds`、`background`、`workspace_id` | 确认 · 外部操作 | 应用内 |

### 隔离编码环境 · 6 个

| 工具与源码 | 顶层参数（* 必填） | 行为与费用标记 | 额外条件 |
| --- | --- | --- | --- |
| [`sandbox_allow_network`](../../backend/app/agent_tools/coding_sandbox.py#L142) | `sandbox_id*`、`reason*` | 确认 · 外部操作 | 应用内、运行检查 |
| [`sandbox_apply`](../../backend/app/agent_tools/coding_sandbox.py#L124) | `sandbox_id*`、`paths` | 确认 · 编辑 | 应用内、运行检查 |
| [`sandbox_close`](../../backend/app/agent_tools/coding_sandbox.py#L158) | `sandbox_id*`、`discard_changes` | 写 | 应用内、运行检查 |
| [`sandbox_diff`](../../backend/app/agent_tools/coding_sandbox.py#L107) | `sandbox_id*`、`paths` | 读 | 应用内、运行检查 |
| [`sandbox_open`](../../backend/app/agent_tools/coding_sandbox.py#L51) | `path*`、`image` | 写 | 应用内、运行检查 |
| [`sandbox_run`](../../backend/app/agent_tools/coding_sandbox.py#L80) | `sandbox_id*`、`command*`、`timeout_seconds`、`network` | 写 | 应用内、运行检查 |

## 4. 工作流节点

取自 [test_agent_workflow_parity.py](../../backend/tests/test_agent_workflow_parity.py)。该测试确保每种节点有说明、映射的工具名存在。这里按非空映射统计，`llm` 和 `plugin_tool` 的空映射只在例外里各列一次。

### 70 个有工具名的节点

多种工作流节点可以使用同一个通用工具。备注列提示有代表性的差异，不能依据空白推断所有参数等价。

| 节点 | 测试映射到的工具 | 核对提示 |
| --- | --- | --- |
| `ai_generate` | [`generate_image`](../../backend/app/agent_tools/generation.py#L20) | 图片示例，视频和音乐音效另有工具 |
| `asset` | [`list_assets`](../../backend/app/agent_tools/media.py#L51) | — |
| `asset_query` | [`list_assets`](../../backend/app/agent_tools/media.py#L51) | — |
| `asset_tag` | [`update_asset_tags`](../../backend/app/agent_tools/media.py#L839) | — |
| `asset_update` | [`update_asset`](../../backend/app/agent_tools/media.py#L977) | — |
| `browser_click` | [`browser_click`](../../backend/app/agent_tools/browser.py#L120) | — |
| `browser_close` | [`browser_close`](../../backend/app/agent_tools/browser.py#L212) | — |
| `browser_evaluate` | [`browser_evaluate`](../../backend/app/agent_tools/browser.py#L268) | — |
| `browser_extract` | [`browser_read`](../../backend/app/agent_tools/browser.py#L183) | — |
| `browser_input` | [`browser_type`](../../backend/app/agent_tools/browser.py#L148) | — |
| `browser_navigate` | [`browser_navigate`](../../backend/app/agent_tools/browser.py#L111) | — |
| `browser_open` | [`browser_open`](../../backend/app/agent_tools/browser.py#L41) | — |
| `browser_page` | [`browser_page`](../../backend/app/agent_tools/browser.py#L232) | — |
| `browser_screenshot` | [`browser_screenshot`](../../backend/app/agent_tools/browser.py#L244) | — |
| `browser_scroll` | [`browser_scroll`](../../backend/app/agent_tools/browser.py#L221) | — |
| `browser_upload` | [`browser_upload`](../../backend/app/agent_tools/browser.py#L258) | — |
| `browser_wait` | [`browser_wait`](../../backend/app/agent_tools/browser.py#L195) | — |
| `call_workflow` | [`run_workflow`](../../backend/app/agent_tools/workflows.py#L430) | — |
| `code` | [`run_code`](../../backend/app/agent_tools/host.py#L422) | — |
| `delay` | [`sleep`](../../backend/app/agent_tools/conversation.py#L139) | — |
| `denoise_audio` | [`denoise_audio`](../../backend/app/agent_tools/media.py#L330) | — |
| `document_to_markdown` | [`read_document`](../../backend/app/agent_tools/knowledge.py#L19) | 读取现有内容与指定解析器重跑分开，后者见 reparse_document |
| `dub_lipsync` | [`generate_video`](../../backend/app/agent_tools/generation.py#L312) | 配音和视频生成可能需要组合调用 |
| `dub_subtitles` | [`dub_subtitles`](../../backend/app/agent_tools/media.py#L882) | 不能显式指定配音连接、模型和语速 |
| `edit_timeline` | [`edit_timeline`](../../backend/app/agent_tools/media.py#L204) | — |
| `entity_angles` | [`generate_image`](../../backend/app/agent_tools/generation.py#L20) | — |
| `entity_expressions` | [`generate_image`](../../backend/app/agent_tools/generation.py#L20) | — |
| `entity_get` | [`get_entity`](../../backend/app/agent_tools/entities.py#L42) | — |
| `entity_list` | [`list_entities`](../../backend/app/agent_tools/entities.py#L18) | — |
| `entity_save` | [`create_entity`](../../backend/app/agent_tools/entities.py#L54) | — |
| `entity_speak` | [`generate_video`](../../backend/app/agent_tools/generation.py#L312) | 检查配音、素材和人物授权前置条件 |
| `export_sequence` | [`render_sequence`](../../backend/app/agent_tools/media.py#L228) | 直调使用默认导出参数 |
| `generate_subtitles` | [`edit_timeline`](../../backend/app/agent_tools/media.py#L204) | — |
| `http_request` | [`http_request`](../../backend/app/agent_tools/host.py#L399) | — |
| `image_crop` | [`crop_image`](../../backend/app/agent_tools/media.py#L554) | — |
| `image_grid_split` | [`split_image_grid`](../../backend/app/agent_tools/media.py#L530) | — |
| `image_inpaint` | [`generate_image`](../../backend/app/agent_tools/generation.py#L20) | 直调图片工具没有独立蒙版角色 |
| `image_relight` | [`generate_image`](../../backend/app/agent_tools/generation.py#L20) | — |
| `image_speak` | [`generate_video`](../../backend/app/agent_tools/generation.py#L312) | — |
| `import_url` | [`import_from_url`](../../backend/app/agent_tools/media.py#L488) | — |
| `inspect_sequence` | [`inspect_sequence`](../../backend/app/agent_tools/media.py#L96) | — |
| `media_clip` | [`clip_media`](../../backend/app/agent_tools/media.py#L402) | — |
| `note_create` | [`create_note`](../../backend/app/agent_tools/knowledge.py#L182) | — |
| `note_read` | [`read_note`](../../backend/app/agent_tools/knowledge.py#L158) | — |
| `note_search` | [`search_notes`](../../backend/app/agent_tools/knowledge.py#L146) | — |
| `notify` | [`notify_workspace`](../../backend/app/agent_tools/conversation.py#L195) | — |
| `project_create` | [`create_project`](../../backend/app/agent_tools/media.py#L934) | — |
| `project_sequence_create` | [`create_project`](../../backend/app/agent_tools/media.py#L934) | — |
| `publish` | [`publish_asset`](../../backend/app/agent_tools/publish.py#L14) | 直调只接一个 asset_id |
| `quote_check` | [`run_code`](../../backend/app/agent_tools/host.py#L422) | 通用代码执行，需自备实现 |
| `scene_create` | [`create_scene`](../../backend/app/agent_tools/scenes.py#L41) | — |
| `scene_from_text` | [`create_scene`](../../backend/app/agent_tools/scenes.py#L41) | — |
| `scene_props` | [`list_scene_models`](../../backend/app/agent_tools/scenes.py#L102) | — |
| `scene_render` | [`render_scene_references`](../../backend/app/agent_tools/scenes.py#L251) | — |
| `scrub_metadata` | [`scrub_video_metadata`](../../backend/app/agent_tools/media.py#L460) | — |
| `separate_audio` | [`separate_audio`](../../backend/app/agent_tools/media.py#L307) | — |
| `social_metrics` | [`run_code`](../../backend/app/agent_tools/host.py#L422) | 通用代码执行，需自备实现 |
| `synthesize_speech` | [`generate_audio`](../../backend/app/agent_tools/generation.py#L448) | 不能显式指定配音连接和语速 |
| `talking_segments` | [`generate_audio`](../../backend/app/agent_tools/generation.py#L448) | 长稿分段与拼接需编排 |
| `timeline_add_track` | [`edit_timeline`](../../backend/app/agent_tools/media.py#L204) | — |
| `timeline_append` | [`edit_timeline`](../../backend/app/agent_tools/media.py#L204) | — |
| `timeline_background_music` | [`edit_timeline`](../../backend/app/agent_tools/media.py#L204) | — |
| `timeline_clear` | [`edit_timeline`](../../backend/app/agent_tools/media.py#L204) | — |
| `timeline_cut_ranges` | [`edit_timeline`](../../backend/app/agent_tools/media.py#L204) | — |
| `transcribe_asset` | [`transcribe_asset`](../../backend/app/agent_tools/media.py#L870) | 工具只有素材 ID，无法单次指定引擎 |
| `translate` | [`translate_text`](../../backend/app/agent_tools/media.py#L853) | — |
| `translate_lines` | [`translate_text`](../../backend/app/agent_tools/media.py#L853) | 直调只接单段文本 |
| `video_frame` | [`grab_video_frame`](../../backend/app/agent_tools/media.py#L385) | — |
| `video_lipsync` | [`generate_video`](../../backend/app/agent_tools/generation.py#L312) | — |
| `video_to_gif` | [`convert_video_to_gif`](../../backend/app/agent_tools/media.py#L427) | — |

### 28 个没有固定工具名的节点

| 类别 | 节点 | 推荐路径和限制 |
| --- | --- | --- |
| 流程结构 | `start`、`output`、`condition`、`loop_foreach`、`loop_while`、`subgraph` | 可由工作流执行，直接对话有自己的入口、分支和结束方式。 |
| 文本与模型 | `template`、`json_extract`、`text_transform`、`list_chunk`、`llm`、`fit_narration`、`social_link` | 对话可以推理或编写代码。要精确复用规则、固定模型或批次时运行工作流。 |
| 插件 | `plugin_tool` | 由连接动态展开工具名，取决于授权与会话。 |
| 多步媒体处理 | `video_seam`、`chain_plan`、`entity_sheet_views`、`tighten_pauses`、`video_join` | 可组合时间线、切图和官方模板。不能由此推断切点和停顿处理完全一致。 |
| 镜头分析 | `detect_shots`、`describe_shots`、`shot_report` | 已有分析工具和 reference_video_shots 模板，拆镜、逐镜描述与出报告是不同步骤。 |
| 人工与预算 | `await_approval`、`video_cost_estimate` | 对话可请求确认。工作流的无人值守挂起或预算上限需要保留在执行器。 |
| 飞书 | `feishu_message`、`feishu_take_resource`、`feishu_reaction`、`feishu_chats` | 已有会话回复和入站附件处理。跨会话取资源、列群和表情需要对应的授权工作流。 |

## 5. 时间线操作

以下是 [EDIT_OP_KINDS](../../backend/app/domain/sequences/operations.py) 的 36 种操作。多种操作共用 [`edit_timeline`](../../backend/app/agent_tools/media.py#L204)，下表按用途分组。登记操作只说明有编辑协议，效果参数、画面和最终导出仍需分开验证。

| 用途 | 可提交的操作 |
| --- | --- |
| 片段编辑 | `insert_clip`、`move_clip`、`move_clips_batch`、`trim_clip`、`split_clip`、`delete_clip`、`ripple_delete_clip`、`cut_clip_range`、`cut_clip_ranges_batch`、`duplicate_clips` |
| 轨道 | `add_track`、`remove_track`、`set_track_state` |
| 分离与替换素材 | `detach_clip_audio`、`replace_clip_media` |
| 效果、动画、速度、音量与构图 | `set_clip_effects`、`apply_look`、`clear_look`、`set_clip_transform`、`apply_motion_preset`、`animate_group`、`set_clip_speed`、`set_clip_gain`、`set_sequence_reframe` |
| 文字、字幕与标记 | `insert_text_clip`、`insert_title`、`set_text_style`、`set_text_animation`、`generate_subtitles`、`set_clip_text`、`set_clip_texts_batch`、`set_subtitle_style`、`subtitles_to_titles`、`mark_illustration` |
| 历史 | `undo`、`redo` |
