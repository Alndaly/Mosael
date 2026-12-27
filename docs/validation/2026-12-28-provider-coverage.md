# Mosael 供应商覆盖核查 · 2026-12-28

本次核查以 `14bb1dce4` 为基线。安装后可从「设置 → AI 对话 / AI 绘图 / AI 视频 / AI 音频 → 添加供应商」搜索，按账号或项目建立独立连接。操作步骤见[模型连接与配置](../../website/content/docs/zh/guides/providers.mdx)。依赖与平台验证见[后端升级记录](2026-12-28-backend-dependencies.md)。

## 范围和取舍

从现有创作流程出发，按对话与智能体、绘图与编辑、视频与数字人、配音、音乐音效、播客检查入口。对照[Hugging Face 的推理服务商目录](https://huggingface.co/docs/inference-providers/main/en/providers)、[Vercel AI Gateway](https://vercel.com/docs/ai-gateway) 和各厂商的 API 文档，选取国内外有公开协议的常见平台，也覆盖本地推理和企业自有部署。筛选依据是服务仍在提供、普通开发者或租户可配置、协议能落到现有工作流，以及是否有可验证的请求和输出。没有使用市场份额或主观音画质量排名。

- **连接预设从 22 个增至 53 个**。新增 26 个对话入口、ElevenLabs、fal.ai、Replicate、Black Forest Labs 和 Stability AI。一个厂商在不同地区、不同凭据体系下可能占多个预设。这里包括通用协议、授权入口和本地服务，不能据此计算厂商数量。
- **内置媒体生成选项从 107 增至 120 个**，其中视频 66、图片 29、音乐音效 25 个。按连接、类型和模型 ID 计数。相同上游模型经不同平台调用时，凭据、参数、价格和回执都有区别。账号的动态对话清单、语音型号、个人音色、插件和 Mosael Cloud 下发的模型不计入这 120 个。
- 新增的是用户自有连接。没有改动 Mosael Cloud 的转售目录、积分规则、套餐、用户密钥或线上部署。平台支持某种能力，不自动代表该平台所有产品、模型和操作都可用。
- **特定协议单独接入**。只支持 Chat Completions 的连接不显示为生图或配音。需要其他凭据体系、专用输入或尚未核实的协议暂不预填。例如未接入 AWS Bedrock 原生签名请求、Vertex AI 服务账号、第三方云转写、额外的数字人及播客服务。转写仍使用独立本机引擎。通用 API、ComfyUI 和插件入口继续保留。

| 设置内能力 | 覆盖预设数 | 对应范围 |
|---|---:|---|
| 对话 | 40 | 兼容接口、原生 Gemini、订阅、路由平台、本地服务。工具调用、结构化输出、多模态仍取决于具体型号 |
| 绘图 | 9 | 文生图，以及具备输入契约的图像编辑 |
| 视频 | 11 | 文生视频、图生视频和现有数字人入口，具体模式按型号开放 |
| 音乐与音效 | 8 | 单独的音频生成目录 |
| 配音 | 6 | 百炼拆为两个协议，另有无需供应商连接的 Edge，合计 8 款远程合成引擎 |
| 播客 | 1 | 火山引擎播客仍有独立请求和结果 |

## 对话端点如何选择

下表各行链接到相应厂商的接入资料。地址为基础地址，客户端追加 `/chat/completions`。云端使用 Bearer 密钥或令牌，租户地址必须由用户提供。本地运行服务时，回环地址指运行 Mosael 后端的机器。有模型目录的服务尝试读取 `/models`，仍允许手动录入。标注手填的连接不会向不确定的目录发送探测请求，模型名以账号能调用的 ID 为准。

| 新增入口与官方资料 | 默认地址或填写示例 | 型号与鉴权 |
|---|---|---|
| [硅基流动 (SiliconFlow)](https://docs.siliconflow.cn/docs/userguide/quickstart) | `https://api.siliconflow.cn/v1` | 读取目录 |
| [智谱开放平台 (GLM)](https://docs.bigmodel.cn/cn/guide/start/introduction) | `https://open.bigmodel.cn/api/paas/v4` | 手填 |
| [Z.ai (GLM)](https://docs.z.ai/guides/overview/quick-start) | `https://api.z.ai/api/paas/v4` | 手填 |
| [百度智能云千帆 (Qianfan)](https://cloud.baidu.com/doc/qianfan-api/s/wmwbl48n4) | `https://qianfan.baidubce.com/v2` | 读取目录 |
| [腾讯混元 (TokenHub)](https://cloud.tencent.com/document/product/1823/131382) | `https://tokenhub.tencentmaas.com/v1` | 手填 |
| [阶跃星辰 (StepFun)](https://platform.stepfun.com/docs/zh/api-reference/chat/chat-completion-create) | `https://api.stepfun.com/v1` | 读取目录 |
| [魔搭 (ModelScope)](https://www.modelscope.cn/posts/440261) | `https://api-inference.modelscope.cn/v1` | 读取目录 |
| [讯飞星火 (Spark X2)](https://www.xfyun.cn/doc/spark/X1http.html) | `https://spark-api-open.xf-yun.com/x2` | 手填 |
| [百川智能 (Baichuan)](https://platform.baichuan-ai.com/docs-v2/api) | `https://api.baichuan-ai.com/v1` | 手填 |
| [Groq](https://console.groq.com/docs/openai) | `https://api.groq.com/openai/v1` | 读取目录 |
| [Mistral AI](https://docs.mistral.ai/inference/conversations/chat-completion) | `https://api.mistral.ai/openai/v1` | 手填 |
| [Together AI](https://docs.together.ai/docs/quickstart) | `https://api.together.ai/v1` | 读取目录 |
| [Fireworks AI](https://docs.fireworks.ai/tools-sdks/openai-compatibility) | `https://api.fireworks.ai/inference/v1` | 读取目录 |
| [Cerebras](https://inference-docs.cerebras.ai/) | `https://api.cerebras.ai/v1` | 读取目录 |
| [NVIDIA NIM](https://docs.api.nvidia.com/nim/reference/llm-apis) | `https://integrate.api.nvidia.com/v1` | 读取目录 |
| [DeepInfra](https://docs.deepinfra.com/chat/overview) | `https://api.deepinfra.com/v1/openai` | 读取目录 |
| [Cohere](https://docs.cohere.com/docs/compatibility-api) | `https://api.cohere.ai/compatibility/v1` | 手填 |
| [Hugging Face Inference Providers](https://huggingface.co/docs/inference-providers/) | `https://router.huggingface.co/v1` | 读取目录 |
| [SambaNova](https://docs.sambanova.ai/docs/api-reference/chat-completions/create-chat-based-completion) | `https://api.sambanova.ai/v1` | 读取目录 |
| [Nebius Token Factory](https://docs.tokenfactory.nebius.com/quickstart) | `https://api.tokenfactory.nebius.com/v1` | 读取目录 |
| [Vercel AI Gateway](https://vercel.com/docs/ai-gateway) | `https://ai-gateway.vercel.sh/v1` | 读取目录 |
| [Azure OpenAI](https://learn.microsoft.com/en-us/azure/ai-foundry/openai/latest) | `https://<resource>.openai.azure.com/openai/v1` | 手填，填写租户端点 |
| [Cloudflare Workers AI](https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/) | `https://api.cloudflare.com/client/v4/accounts/<account_id>/ai/v1` | 手填，填写租户端点 |
| [Ollama](https://docs.ollama.com/api/openai-models) | `http://127.0.0.1:11434/v1` | 读取目录，密钥可选 |
| [LM Studio](https://lmstudio.ai/docs/developer/openai-compat) | `http://127.0.0.1:1234/v1` | 读取目录，密钥可选 |
| [vLLM](https://docs.vllm.ai/en/latest/serving/openai_compatible_server/) | `http://127.0.0.1:8000/v1` | 读取目录，密钥可选 |

- 腾讯混元采用[腾讯云 TokenHub 公告](https://cloud.tencent.com/document/product/1823/131382)中的新入口。智谱国内和国际站分开保存。Azure 使用部署名，Cloudflare 使用授权账号和模型标识。地址示例中的资源名、账号 ID 需要替换。
- 现有[火山方舟](https://docs.volcengine.com/docs/ark/compatible-with-openai-sdk?lang=en)连接可用对话模型或推理接入点，同时保留 Seedance、Seedream 及任务列表探活。火山语音、播客和即梦仍各用自己的凭据。MiniMax 新连接采用官方[对话](https://platform.minimax.cn/docs/api-reference/text-openai-api)、[视频](https://platform.minimax.cn/docs/api-reference/video-generation-t2v)及[语音](https://platform.minimax.cn/docs/api-reference/speech-t2a-http)文档中的 `api.minimax.cn`。已保存的旧域和自定义代理不迁移，不因为收到重定向就向另一个主机转发语音密钥。
- 只有 Ollama、LM Studio、vLLM 允许自己的连接不填密钥。保留用户隔离、连接启用状态和出站检查。选供应商时会重置原有的地址和凭据。密钥管理链接来自内置官方入口，不能从用户可编辑的端点推算。

## 新增媒体操作

| 入口与官方依据 | 具体选项 | 可用范围 |
|---|---|---|
| [Google AI Studio](https://ai.google.dev/gemini-api/docs/generate-content/image-generation) | `gemini-nano-banana-3`、`gemini-nano-banana-2.1`、`gemini-3.1-flash-lite-image` | 文生图或一张参考图编辑，每次一张。使用原生 `generateContent`，校验返回图片并忽略思考内容。只对标准官方地址选择稳定版路径 |
| [Black Forest Labs](https://api.bfl.ai/openapi.json) | `flux-3.1-image` | 直连 Quality 模式，文生图，1 / 2 / 4 MP。积分探活使用 `x-key`。按回执在原区域轮询，限定官方地址 |
| [fal.ai 队列](https://fal.ai/docs/documentation/model-apis/inference/queue) | [FLUX.2 Klein 9B](https://fal.ai/models/fal-ai/flux-2/klein/9b/api)、[可灵 3 Standard](https://fal.ai/models/fal-ai/kling-video/v3/standard/text-to-video/api)、[Stable Audio 2.5](https://fal.ai/models/fal-ai/stable-audio-25/text-to-audio/api)、[ElevenLabs 音效 v2](https://fal.ai/models/fal-ai/elevenlabs/sound-effects/v2/api) | 分别从文字生成图片、视频、音乐音频和音效，用 fal 密钥结算 |
| [Replicate Predictions](https://replicate.com/docs/reference/http) | [FLUX 3.1 Image](https://replicate.com/black-forest-labs/flux-3.1-image/api)、[可灵 v3](https://replicate.com/kwaivgi/kling-v3-video/api)、[Stable Audio 2.5](https://replicate.com/stability-ai/stable-audio-2.5/api) | 文生图、文生视频和文字生成音频。走 Replicate 的任务协议和账号 |
| Stability AI | [Stable Audio 2.5](https://docs.stability.ai/api-reference/stable-audio-2/text-to-audio) 与 [Stable Audio 3.0](https://docs.stability.ai/api-reference/stable-audio/text-to-audio) | 音乐、背景音乐和音效，可选 WAV 或 MP3，时长分别为 1–190 秒和 1–380 秒。3.0 支持[异步回读](https://docs.stability.ai/api-reference/audio-results/fetch-audio-result) |

[Stability AI 的停用公告](https://docs.stability.ai/release-notes)注明自 2026-12-10 起退役图片、3D 和旧版接口，所以只接音频。其他平台上有单独服务的同名模型按各自协议核查。

异步任务保存回执，重启后优先查询已有任务，不重复提交。临时下载地址与带凭据的 API 请求分开。停止等待不代表远端已经取消，例如 BFL 没有相应取消接口。费用以服务商账单为准。fal、Replicate 和 BFL 共补 12 条参考规则，覆盖 7 个选项。[BFL](https://bfl.ai/pricing?category=flux+3.1+image)记录常规价并备注限时优惠。可灵注明有声与静音档差异。fal 按像素计费的 Klein 没有按张估算。价格缺失保留未定价，不按免费处理。

## 配音和音色

在 AI 创作或字幕配音中选引擎、连接与型号、音色。只剩一个有效目标时可直接使用，有多个时需明确选择。切换后重读音色，已选账号失效不会自动改用其他账号。没有配置该族型号时允许引擎默认值，显式停用整族后不可用。云端复刻同意框和入队任务均保留确认时的连接与型号。

|供应商|支持的内置模型|音色与语速|
|---|---|---|
|[ElevenLabs](https://elevenlabs.io/docs/api-reference/text-to-speech/convert)|[eleven_multilingual_v2、eleven_flash_v2_5、eleven_v3、eleven_v4、eleven_v4_turbo](https://elevenlabs.io/docs/overview/models)|6 款 [Infinity 音色](https://elevenlabs.io/docs/help-center/product/voices/my-voices/what-are-default-voices)，避免采用 2026-12-31 将到期的旧默认音色。前两款模型原生语速 0.7–1.2，其余由宿主变速。某些账户需要先在 ElevenLabs 音色库添加所选音色。|
|[MiniMax 大陆站](https://platform.minimax.cn/docs/api-reference/speech-t2a-http)|Speech 2.8 和 2.6 的 HD、Turbo|6 款[系统音色](https://platform.minimax.cn/docs/guides/speech-voice-management)，原生语速 0.5–2.0。同步非流式调用，检查业务状态和十六进制音频。|
|[硅基流动](https://docs.siliconflow.cn/docs/api/audio-speech-post)|FunAudioLLM/CosyVoice2-0.5B|[8 款系统预置音色](https://docs.siliconflow.cn/docs/userguide/capabilities/text-to-speech)，原生语速 0.25–4.0。|

三个新增合成入口只使用预置音色，不会上传个人录音或替用户创建音色。输出 WAV，写入前核对格式与非空采样。ElevenLabs 通过 [`xi-api-key` 读取语音模型](https://elevenlabs.io/docs/api-reference/models/list)并过滤非合成项。超过原生语速范围时先让服务按原速生成，再由本机变速一次。按实际连接、模型和用户记录用量，和本地 Qwen3-TTS Base、F5-TTS 克隆分开。

## 验证与边界

- 对 53 个预设检查唯一性和能力归属，逐个检查 120 个生成选项的模型分类、参数模板、执行器。回归入口为 [test_provider_endpoints.py](../../backend/tests/test_provider_endpoints.py) 与 [test_generation_capability_contract.py](../../backend/tests/test_generation_capability_contract.py)。
- 26 个新增对话入口均通过模拟 HTTP 验证请求地址、鉴权、流式响应和模型 ID。媒体用模拟响应核验提交、轮询、失败、恢复、产物和记账，语音覆盖账号切换、模型筛选、速度边界、授权目标和停用。测试没有向第三方发送个人素材，未使用付费账号实跑，不能据此判断实际延迟、出片质量、可用地区、限额或最终账单。
- 使用仅监听回环地址的独立 HTTP 服务，在桌面模式下对 Ollama、LM Studio、vLLM、Groq、硅基流动、Azure OpenAI 和 Cloudflare 进行了真实网络收发。前五个预设通过两次 GET（探活与模型目录）和一次流式 POST，后两个仅发一次流式 POST。核对了 URL、鉴权头、返回内容和不填密钥时的行为。多人部署默认拒绝未授权的回环访问。此处上游为本机测试服务。
- 用 4 秒、24 kHz、440 Hz 的合成信号实跑本机变速，0.5、1.25、1.5、2 倍速分别输出 7.9771、3.2000、2.6675、1.9998 秒，主频在 439.89 至 440.11 Hz 之间。另以模拟合成响应确认超范围时只发一次原速请求。该实验不评价服务商的人声自然度。
- 前端测试覆盖添加连接时搜索与切换、清空旧密钥、按连接缓存音色、历史记录恢复和失效提示。API 契约同步到桌面端和 iOS，未在 iOS 设备上试运行。整体验证记录见[后端依赖及测试](2026-12-28-backend-dependencies.md)。
