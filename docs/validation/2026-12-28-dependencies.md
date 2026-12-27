# 双规格音色复刻、能力核查与依赖升级

2026-12-28 · 基线 `09a1899af` · macOS 27.3.1 · Apple M4 Max，64 GiB

> 同日后续完成了[后端依赖与引擎安装升级](2026-12-28-backend-dependencies.md)和[供应商目录扩展](2026-12-28-provider-coverage.md)。本文保留当时的测试基线和目录快照。

## 如何选本机音色复刻模型

在「管理 → 引擎 → 本地语音合成引擎」下载 [Qwen3-TTS Base 0.6B](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-Base) 或 [1.7B](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base)。允许同时安装。安装完成后可设置默认克隆引擎。到「设置 → 我的音色」加入有权使用的参考音频及对应原文，在剪辑台「配音」或创作页「语音」选择「本地音色克隆」。这一次改选引擎不会改动部署默认值。

| 本机 Base | 权重 | 热运行总耗时 / 音频 | 每 10 秒音频耗时 | 进程峰值 RSS | 没有识别对的字 | 声纹余弦均值 |
|---|---:|---:|---:|---:|---:|---:|
| 0.6B | 2.52 GB | 31.32 / 58.96 秒 | 5.31 秒 | 3.36 GiB | 0 / 240 | 0.759 |
| 1.7B | 4.54 GB | 38.89 / 60.64 秒 | 6.41 秒 | 5.31 GiB | 0 / 240 | 0.785 |

- 0.6B 适合希望节省时间或内存的项目。1.7B 在这两段参考音上的平均声纹相似度较高。声纹余弦衡量说话人相似程度，无法概括情绪、韵律和自然度。只测普通话，两个参考音的结果不能预测所有声音。
- 两轮共 28 段，第二轮调换顺序。每个型号每轮运行 7 条，计时排除各轮第一条，用其余 12 条的总耗时除以总音频时长。首句含加载，0.6B 为 10.90 / 4.83 秒，1.7B 为 19.48 / 5.26 秒。两轮的热实时率分别为 0.538 / 0.525 和 0.644 / 0.639。质量统计包含首条，使用 SenseVoice int8 离线转写，忽略标点、空白，CAM++ 计算与对应参考声的余弦相似度。未做听众盲评。
- 复现沿用[首轮测评的样本和命令](2026-12-28-voice-clone.md)，运行 [voice_clone.py](../../scripts/bench/voice_clone.py) 的 `short` 组。将 `--engine` 分别设为 `qwen-clone` 和 `qwen-clone-1.7b`，对应替换解释器、Base 权重目录和输出目录。反序再测一次。用 [voice_score.py](../../scripts/bench/voice_score.py) 评分。引擎环境为随包 Python 3.13.18、[qwen-tts 0.1.1](https://pypi.org/project/qwen-tts/0.1.1/)、[torch 2.16.0](https://pypi.org/project/torch/2.16.0/) 和 [torchaudio 2.11.1](https://pypi.org/project/torchaudio/2.11.1/)，后两个包分别固定。保留引擎之间的 Python 环境隔离，用户现有环境未被重装。与首轮选型时的系统负载和环境有差异，不能将两次测速的差值全归因于依赖升级。

### 应用内核验

1. 校验两个 ModelScope 固定版本的真实文件和权重散列。在独立目录新建数据库、用户、工作区和参考音色。先单独装入 1.7B，确认 0.6B 仍为未安装。加入 0.6B 后两者均可选。权重之外还需为各自的运行环境留空间。
2. 通过应用接口提交同一句话，依次走默认 1.7B、单次指定 0.6B、更改默认为 0.6B 后单次指定 1.7B、使用默认 0.6B。核对数据库中的实际引擎、默认值和入库音频。4 段 WAV 分别为 4.24、4.16、4.48、4.32 秒，共 68 个字，转写一致。全量测试并发期间，首次使用新复制的环境到任务完成分别约 149 秒和 87 秒，包含环境检查与加载。此项用于功能验证，不计入上表热运行速度。
3. 旧项目显式保存的 `qwen-clone` 继续指向 0.6B。两种 Base 与 1.7B CustomVoice 分离，预置音色仍用 `builtin:qwentts`，已验证实际合成。F5-TTS 的多语种权重和自动识别路径保留。没有迁移既有项目或替换已生成的音频。

## 能力检查和时效风险

先从注册表读取型号、运行方式和能力声明，再核对上游公告、依赖和本地测试。基线 108 个内置生成型号，本次从新建菜单去掉 1 个过时标识。当前 107 个唯一的厂商、型号、媒体类型组合全部能解析出参数档案和生成适配器，其中视频 64、图像 23、音频 20。这个检查不证明供应商在所有地区都可调用。没有向外部生成服务提交素材或消耗付费额度。

| 优先级 | 受影响能力 | 判断与处理 |
|---|---|---|
| 优先安排迁移 | 百炼语音、数字人、视频和音乐 | [百炼下线清单](https://help.aliyun.com/zh/model-studio/model-depreciation)中有 **11 个**直接对应下表的型号，另有数字人人像预检 `wan2.2-s2v-detect` 及云端语音默认 `qwen3-tts-flash`。2026-12-30 停止新购，计划 2027-03-01 下线。该日期不影响本地 Qwen。 |
| 先核对账号 | 对话、云端复刻 | 同一公告中 `qwen3.5-plus` 等计划 2027-01-19 下线。用户自填型号、动态目录、价目表不计入内置生成型号。`cosyvoice-v3-plus` 出现在 3 月名单中，不等于所有 CosyVoice 都下线。 |
| 已处理 | EvoLink、Google 和 MiniMax 视频 | [EvoLink 当前 Veo 型号表](https://evolink.ai/veo-3-1?model=veo-3-1-pro)没有精确的 `veo3.1-pro`。新建模型与参数组不再推荐，原项目按模型或档案仍能读取。未把它改成收费和参数不同的 Pro 或 Beta。[Sora 2 已停止提供](https://evolink.ai/changelog/2026-11)。官网与使用说明改按当前直连 Gemini Omni 1.2 Flash 和 MiniMax H3 介绍。 |
| 已有替代路径 | OpenAI 直连 | [官方弃用表](https://developers.openai.com/api/docs/deprecations/)给出 2027-01-06 旧 TTS 和 2027-02-10 GPT Image 2 的停用时间。直连语音已用 `gpt-realtime-2.1-mini`，直连图像已使用 2.6。通过其他网关提供的同名模型要按网关公告判断。 |
| 跟踪 | 音乐和第三方转发 | [Lyria 3.5](https://ai.google.dev/gemini-api/docs/models/lyria-3.5) 已有后继版本，3 系列预览型号和 EvoLink 的 Suno 测试版需复查供给。版本较早本身不足以证明接口已停。 |
| 跟踪 | 本机扩展和上游库 | ComfyUI 已提示部分无 `/api` 前缀的 HTTP 路由将弃用，当前实测可用。五个间接 npm 依赖仍被上游标为废弃。pypinyin 使用已弃用的 `codecs.open`。详见下文。 |

建议先给百炼语音增加独立的新协议路径，按[官方替代建议](https://www.aliyun.com/notice/118917)验证 `qwen-audio-3.1-tts-flash` 的音色、流式音频与费用。数字人需连同预检、口型和失败计费一起验收。万相要按文生视频、图生视频、参考视频、编辑分别确认输入和时长。两款 Fun Music 没有公告指定的一对一替代。此次保留仍在服务的付费型号和用户设置。公告指定的日期快照和地域限制按原文精确匹配。

### 产品覆盖范围

| 入口 | 核查内容 |
|---|---|
| 生成、工作流和创意画板 | 原生 21 组厂商和媒体接口，含兼容入口和云端代理。检查新建参数、历史读取、模型目录和适配器。自定义连接随用户配置变化。 |
| 语音、配音、翻译 | 本地克隆、预置、Edge、OpenAI、百炼两种引擎、火山，另核对 CosyVoice 注册及火山播客。翻译含 Google 与对话引擎。 |
| 音视频处理 | 四个识别引擎，FFmpeg、DeepFilterNet、RNNoise 降噪，RoFormer 与 Demucs 分离。回归覆盖字幕、剪辑、撤销、预览和成片。保留音频处理、编码封装等环节对 FFmpeg 的依赖。 |
| 智能体、笔记、素材、资产 | 检查 Pi 模型数据、工具调用、任务回执、队列、知识和资产相关自动化用例。Pi 表里的 1264 项是图像输入能力参考，未逐一请求模型。 |
| 插件、文档、检测和外链 | 8 类能力合计 20 项内置实现，另核对 10 份插件清单。文档解析及主体检测各有本地实现，公开外链由插件提供。集成服务的在线状态取决于配置。 |
| 浏览器、发布与外部连接 | 桌面和扩展构建、浏览器测试、发布脚本、授权与容器工作流回归。未向社交平台、网盘或生产环境发布。 |
| 账号、团队、计量、云端、移动端 | 检查 557 个后端 API 路径对应的 OpenAPI 快照、Cloud 测试、格式库、iOS 生成客户端和模拟器用例。没有使用生产账号联调。 |

### 生成型号明细

来自 [BUILTIN_MODELS](../../backend/app/domain/generation_catalog/descriptors/builtin.py)，逐行检查 `profile_id_for(provider, model, kind)` 和 `get_generation_adapter(provider, kind)`。粗体仅标出百炼该批公告的精确匹配。

| 连接 | 类别 | 型号数 | 实际型号 |
|---|---|---:|---|
| alibaba | 音频 | 3 | **`fun-music-preview`**、**`fun-music-v1`**、`qwen-audio-3.1-tts-next` |
| alibaba | 图片 | 1 | `qwen-image-2.0-pro` |
| alibaba | 视频 | 15 | `happyhorse-1.1-i2v`、`happyhorse-1.1-r2v`、`happyhorse-1.1-t2v`、**`videoretalk`**、**`wan2.2-s2v`**、**`wan2.2-t2v-plus`**、**`wan2.5-i2v-preview`**、**`wan2.5-t2v-preview`**、**`wan2.6-i2v-flash`**、`wan2.7-i2v`、**`wan2.7-r2v`**、**`wan2.7-t2v`**、**`wan2.7-videoedit`**、`wan3.0-video`、`wan3.0-video-prime` |
| bytedance | 图片 | 3 | `doubao-seedream-5-0-flash-260915`、`doubao-seedream-5-0-pro-260628`、`doubao-seedream-5-5-261028` |
| bytedance | 视频 | 4 | `doubao-seedance-2-0-260128`、`doubao-seedance-2-0-fast-260128`、`doubao-seedance-2-0-mini-260615`、`doubao-seedance-2-5-260628` |
| evolink | 音频 | 8 | `suno-v4-beta`、`suno-v4.5-beta`、`suno-v4.5all-beta`、`suno-v4.5plus-beta`、`suno-v5-beta`、`suno-v5.5-beta`、`suno-v6-beta`、`suno-v6-mini-beta` |
| evolink | 图片 | 17 | `doubao-seedream-5.5`、`gemini-3.1-flash-image-preview`、`gemini-nano-banana-2.1`、`gpt-image-1.5`、`gpt-image-2`、`gpt-image-2-beta`、`gpt-image-2.5-flare`、`gpt-image-2.5-sunburst`、`gpt-image-2.6-flare`、`gpt-image-2.6-sunburst`、`minimax-h3-image`、`qwen-image-3.0`、`qwen-image-3.0-pro`、`qwen-image-edit`、`wan2.5-image-to-image`、`wan2.5-text-to-image`、`z-image-turbo` |
| evolink | 视频 | 31 | `MiniMax-Hailuo-2.3`、`gemini-omni-1.2-flash-image-to-video`、`gemini-omni-1.2-flash-text-to-video`、`grok-imagine-image-to-video`、`grok-imagine-text-to-video`、`happyhorse-1.1-image-to-video`、`happyhorse-1.1-text-to-video`、`kling-o3-image-to-video`、`kling-o3-text-to-video`、`kling-v4-flash-image-to-video`、`kling-v4-flash-text-to-video`、`kling-v4-image-to-video`、`kling-v4-text-to-video`、`minimax-h3-image-to-video`、`minimax-h3-text-to-video`、`seedance-1.5-pro`、`seedance-2.0-fast-image-to-video`、`seedance-2.0-fast-reference-to-video`、`seedance-2.0-fast-text-to-video`、`seedance-2.0-image-to-video`、`seedance-2.0-reference-to-video`、`seedance-2.0-text-to-video`、`seedance-2.5-image-to-video`、`seedance-2.5-reference-to-video`、`seedance-2.5-text-to-video`、`seedance-2.5-video-edit`、`seedance-2.5-video-extend`、`wan2.6-image-to-video`、`wan2.6-text-to-video`、`wan3.0-image-to-video`、`wan3.0-text-to-video` |
| google | 音频 | 3 | `lyria-3-clip-preview`、`lyria-3-pro-preview`、`lyria-3.5` |
| google | 视频 | 1 | `gemini-omni-1.2-flash` |
| hedra | 视频 | 1 | `hedra-character-3` |
| heygen | 视频 | 2 | `heygen-avatar-iv`、`heygen-lipsync` |
| kuaishou | 音频 | 2 | `kling-text-to-audio`、`kling-video-to-audio` |
| kuaishou | 视频 | 8 | `kling`、`kling-3.0-turbo`、`kling-4.0`、`kling-4.0-flash`、`kling-avatar`、`kling-lipsync`、`kling-v3`、`kling-v3-omni` |
| minimax | 视频 | 1 | `MiniMax-H3` |
| openai | 图片 | 2 | `gpt-image-2.6-flare`、`gpt-image-2.6-sunburst` |
| volcano-music | 音频 | 4 | `GenBGM`、`GenBGMForTime`、`GenSongForTime`、`GenSongV4` |
| volcano-visual | 视频 | 1 | `omnihuman-1.5` |

## 回归与验证范围

- 桌面后端启用 Docker 和配套 Chromium，8 个进程全量运行 12,981 项。12,979 项首轮通过，2 项因当时插件清单已经升级、官网索引尚未同步而失败。用 `python3 scripts/sync-plugin-registry.py` 同步后，两份相关测试文件共 21 项全部通过。后续变更按受影响模块复跑，未从头重复整个套件。
- 升级期间从 SQLAlchemy 提示定位两处问题。空闲会话的回执需等入库取得主键再加入待确认列表，避免重启重复投递。撤销分离音频时，删除空轨前要让关联集合反映已经删除的片段，避免重复删除。将 SAWarning 视为错误后，18 个测试文件共 152 项通过。移除测试中 Pillow 和 SQLite 已弃用的接口后，相关 11 项也通过。
- 目录、连接和回读相关 212 项后端、41 项前端通过。最后将所有有改动的后端测试与插件索引、Remotion 一起运行，314 项通过，只有 pypinyin 弃用提示。各组有重叠，不合计。全仓 lint、模型参考表、OpenAPI、生成类型、文档与空白检查通过。
- [依赖锁](../../pnpm-lock.yaml)和各子项目的锁记录可复现版本。所有结果针对本次工作区。没有重新签名桌面应用、发版、升级用户已有 Python 环境或写入线上服务。

## JavaScript 主工作区

根目录、桌面、前端、智能体和扩展共 120 条依赖声明，去重后 100 个直接依赖。核对了 [npm 注册表](https://registry.npmjs.org/) 的版本、发布时间与废弃标记，升级其中 68 个包、79 处声明，另将 pnpm 从 12.5.1 升到 12.30.1。根目录 5/8，智能体 5/6，扩展 10/19，前端 59/87。保留 [pnpm 最小发布时长](https://pnpm.io/settings#minimumreleaseage) 4320 分钟，按此规则运行 `pnpm -r outdated --format json` 结果为空。包括 Pi 1.12、Fontsource 6 等在内的更新尚未满三天，未加例外。

- [Electron 45.8.2](https://releases.electronjs.org/release/v45.8.2)、[electron-builder 26.18.1](https://github.com/electron-userland/electron-builder/releases/tag/electron-builder%4026.18.1)（稳定 v26 标签）、TypeScript 7.1.2、Vite 8.4.6、Three.js 0.188.0、Tiptap 3.35.3、jsdom 31.3.0。tw-animate-css 1.4.0 已标记不维护，升级至 1.5.0。
- [Pi 1.11.0](https://github.com/earendil-works/pi/releases/tag/v1.11.0) 已提供 `missingToolError`。删除旧版第三方源码补丁，改用官方回调，只列出本轮可用工具。同步图像输入参考表，型号数 1221 → 1264，新增 176、移除 133、5 个型号变更能力标记。
- 用 [pnpm audit](https://pnpm.io/cli/audit) 对接 npm 官方接口，升级前有 27 条公告（1 严重、21 高、5 中），升级后 933 个依赖的审计结果为 0。处理了 [pnpm](https://github.com/advisories/GHSA-jg5c-8mvg-5wph)、[tar](https://github.com/advisories/GHSA-7c32-79xj-j3jp)、[minimatch](https://github.com/advisories/GHSA-c859-jr93-m5j4)、[semver](https://github.com/advisories/GHSA-rfgr-cjwv-66j6) 和 [Axios](https://github.com/advisories/GHSA-26pv-57r2-4g6r) 的相关公告。tar 8 变更了流式解包接口，为此将 Electron 重建工具使用的 [node-gyp 升至 13.2.0](https://github.com/nodejs/node-gyp/releases/tag/v13.2.0)。该工具要求 Node 22.22.2 以上的 22.x、24.15.0 以上的 24.x 或 26+，本机用 24.21.0。
- `pnpm audit deprecations` 仍列出五个间接废弃包。Windows 打包工具链带入 glob 7.2.3、inflight 1.0.6、rimraf 2.6.3，electron-updater 带入 lodash.isequal 4.5.0，Google 认证链带入 node-domexception 1.0.0。上游已到当前可用版本，强改这些包会涉及旧回调或内置模块替换，保留上游组合并跟踪其更新。

新版 jsdom 的媒体查询固定使用 1024×768，测试显式设置默认桌面布局，窄屏用例单独覆盖。补齐 ProseMirror 点击坐标查询在无布局环境下的空结果，用同一虚拟时钟驱动画板的动画帧与延迟操作，并单独核对原生视图恢复后的通知投送。

已验证冻结安装、前端全量 1076 个测试文件 7984 项（97.23 秒，退出码 0）、后端模型目录与打包回归 16 项、前端 lint 和构建、前端/Electron/智能体/扩展类型检查、42 个智能体测试脚本、模型表检查、浏览器扩展 73 项与构建、发布脚本 30 项、preload/浏览器/系统/视频导出页构建。Electron 差分更新实测使用四次 Range 请求，成品校验一致。另用本机最小 macOS 打包样例验证 ASAR 打包和过滤、tar 8 解包以及 node-gyp 从本机 HTTP 服务下载示例头文件、流式提取和校验。没有签名、发布或验证 Windows 打包。

<details>
<summary>主工作区 68 个升级的直接依赖</summary>

| 依赖 | 升级前 | 本次 |
|---|---|---|
| `@aws-sdk/client-s3` | 3.1183.0 | 3.1197.0 |
| `@earendil-works/pi-agent-core` | 1.7.0 | 1.11.0 |
| `@earendil-works/pi-ai` | 1.7.0 | 1.11.0 |
| `@electron/osx-sign` | 2.7.2 | 2.7.3 |
| `@floating-ui/dom` | 1.8.0 | 1.8.1 |
| `@fontsource-variable/caveat` | 5.3.0 | 5.3.1 |
| `@fontsource-variable/inter` | 5.3.0 | 5.3.2 |
| `@fontsource-variable/jetbrains-mono` | 5.3.0 | 5.3.1 |
| `@fontsource-variable/newsreader` | 5.3.0 | 5.3.1 |
| `@fontsource-variable/noto-sans-sc` | 5.3.1 | 5.3.2 |
| `@fontsource-variable/noto-serif-sc` | 5.3.1 | 5.3.2 |
| `@fontsource-variable/space-grotesk` | 5.3.0 | 5.3.1 |
| `@fontsource/kalam` | 5.3.0 | 5.3.1 |
| `@hookform/resolvers` | 7.0.10 | 7.0.27 |
| `@radix-ui/react-accordion` | 1.3.1 | 1.3.6 |
| `@radix-ui/react-alert-dialog` | 1.2.1 | 1.2.6 |
| `@radix-ui/react-checkbox` | 1.4.1 | 1.4.6 |
| `@radix-ui/react-collapsible` | 1.2.1 | 1.2.6 |
| `@radix-ui/react-context-menu` | 2.4.1 | 2.5.1 |
| `@radix-ui/react-dialog` | 1.3.1 | 1.3.6 |
| `@radix-ui/react-label` | 2.1.17 | 2.1.21 |
| `@radix-ui/react-popover` | 1.3.1 | 1.4.1 |
| `@radix-ui/react-progress` | 1.2.1 | 1.2.5 |
| `@radix-ui/react-select` | 2.4.1 | 2.5.1 |
| `@radix-ui/react-separator` | 1.2.0 | 1.2.4 |
| `@radix-ui/react-slider` | 1.6.1 | 1.7.1 |
| `@radix-ui/react-slot` | 1.5.0 | 1.5.4 |
| `@radix-ui/react-switch` | 1.4.1 | 1.4.6 |
| `@radix-ui/react-tabs` | 1.2.1 | 1.2.6 |
| `@radix-ui/react-tooltip` | 1.4.1 | 1.5.1 |
| `@tanstack/react-query` | 5.108.4 | 5.108.9 |
| `@testing-library/user-event` | 14.6.13 | 14.6.15 |
| `@tiptap/extension-code-block` | 3.35.1 | 3.35.3 |
| `@tiptap/extension-image` | 3.35.1 | 3.35.3 |
| `@tiptap/extension-placeholder` | 3.35.1 | 3.35.3 |
| `@tiptap/extension-table` | 3.35.1 | 3.35.3 |
| `@tiptap/extension-task-item` | 3.35.1 | 3.35.3 |
| `@tiptap/extension-task-list` | 3.35.1 | 3.35.3 |
| `@tiptap/markdown` | 3.35.1 | 3.35.3 |
| `@tiptap/pm` | 3.35.1 | 3.35.3 |
| `@tiptap/react` | 3.35.1 | 3.35.3 |
| `@tiptap/starter-kit` | 3.35.1 | 3.35.3 |
| `@tiptap/suggestion` | 3.35.1 | 3.35.3 |
| `@types/chrome` | 0.3.9 | 0.3.10 |
| `@types/node` | 26.6.11 | 26.6.12 |
| `@types/react` | 19.3.3 | 19.3.4 |
| `@types/three` | 0.187.0 | 0.188.0 |
| `@uiw/react-codemirror` | 4.25.14 | 4.25.15 |
| `@vitejs/plugin-react` | 6.3.0 | 6.4.0 |
| `@xyflow/react` | 13.0.3 | 13.1.0 |
| `concurrently` | 10.0.7 | 10.1.0 |
| `electron` | 45.5.0 | 45.8.2 |
| `electron-builder` | 26.18.0 | 26.18.1 |
| `fflate` | 0.8.3 | 0.8.4 |
| `jsdom` | 31.0.1 | 31.3.0 |
| `lucide-react` | 1.85.0 | 1.96.0 |
| `oxlint` | 1.96.0 | 1.99.0 |
| `postcss` | 8.5.34 | 8.5.35 |
| `react-hook-form` | 7.92.0 | 7.94.0 |
| `shiki` | 4.6.0 | 4.8.2 |
| `streamdown` | 2.8.1 | 2.8.4 |
| `tailwind-merge` | 3.7.2 | 3.7.3 |
| `three` | 0.187.0 | 0.188.0 |
| `tw-animate-css` | 1.4.0 | 1.5.0 |
| `typescript` | 7.0.2 | 7.1.2 |
| `undici` | 8.14.0 | 8.14.1 |
| `vite` | 8.4.0 | 8.4.6 |
| `zustand` | 5.1.0 | 5.1.1 |

</details>

## 官网、移动端和独立渲染插件

- 官网有独立锁，37 个直接依赖中升级 19 个，Next.js 16.4.6 → 16.5.3，部署脚本对齐 pnpm 12.30.1。冻结安装、192 项测试、类型检查、lint、生产构建均通过。当前策略下 `pnpm outdated` 结果为空，npm 官方源的安全审计为 0 条。
- MosaelKit 更新 Swift Collections 1.7.7 → 1.7.8、Swift HTTP Types 1.8.0 → 1.9.0、Yams 6.2.2 → 6.4.1。同步 API 快照后在 iPhone 17 Pro 模拟器运行 MosaelKit-Package，三个测试组 9、6、75 项均通过。未做真机或上架验证。
- Remotion 插件独立安装的 remotion、bundler 和 renderer 从 4.0.543 同步升级到 4.0.551，KaTeX 从 0.19.1 升到 0.19.4，React 及 React DOM 保持 19.3.1。临时安装后 npm 审计为 0。用插件实渲含公式的 448 × 252 H.264 片段，10 fps，93 帧，时长 9.3 秒。
- 核对引擎解释器四个目标的上游 SHA-256，在 macOS arm64 实际下载核验并使用。Cloud 构建镜像的 uv 对齐 0.14.0。未构建部署镜像。

<details>
<summary>官网 19 项变更</summary>

| 官网依赖 | 旧声明 | 新声明 |
|---|---|---|
| `@fontsource-variable/geist` | ^5.3.0 | ^5.3.1 |
| `@fontsource-variable/geist-mono` | ^5.3.0 | ^5.3.1 |
| `@fontsource-variable/noto-sans-sc` | ^5.3.1 | ^5.3.2 |
| `@fontsource-variable/syne` | ^5.3.0 | ^5.3.1 |
| `@next/third-parties` | ^16.4.6 | ^16.5.3 |
| `@tanstack/react-query` | ^5.108.4 | ^5.108.9 |
| `@uiw/react-codemirror` | ^4.25.14 | ^4.25.15 |
| `@xyflow/react` | ^13.0.3 | ^13.1.0 |
| `lucide-react` | ^1.85.0 | ^1.96.0 |
| `next` | 16.4.6 | 16.5.3 |
| `radix-ui` | ^1.8.1 | ^1.9.1 |
| `shadcn` | ^4.23.1 | ^4.24.1 |
| `shiki` | ^4.6.0 | ^4.8.2 |
| `tailwind-merge` | ^3.7.2 | ^3.7.3 |
| `tw-animate-css` | ^1.4.0 | ^1.5.0 |
| `@types/node` | ^26.6.11 | ^26.6.12 |
| `@types/react` | ^19.3.3 | ^19.3.4 |
| `oxlint` | ^1.96.0 | ^1.99.0 |
| `typescript` | ^7.0.2 | ^7.1.2 |

</details>

## Python 依赖

以 `09a1899af` 为基线，在独立目录使用 CPython 3.14.7 按 [uv 的升级流程](https://docs.astral.sh/uv/concepts/projects/sync/)对三个项目分别运行 `uv lock --upgrade`。按包名去重，共有 44 个锁定包升级，其中 21 个是当前清单直接声明的运行或开发依赖。清单里仍适用的最低版本保留，由对应的 `uv.lock` 固定可复现的安装版本。

| 项目 | 直接依赖升级 | 间接依赖升级 | 主要变化 |
|---|---:|---:|---|
| 桌面后端 | 18 | 17 | FastAPI 0.165.1 → 0.169.0，MCP 2.3.0 → 2.4.1，Playwright 1.65.3 → 1.66.1，Lark 1.9.0 → 1.10.0，yt-dlp 2026.11.23 → 2026.12.12 |
| MosaelCloud | 8 | 15 | FastAPI 0.169.0，SQLAlchemy 2.1.10，boto3 1.45.8，psycopg 3.3.11。依赖树不再需要 six |
| mosael-formats | 1 | 1 | Ruff 0.17.8，Pygments 2.21.1。保持零运行时依赖 |

- [OpenTelemetry 1.46.2](https://github.com/open-telemetry/opentelemetry-python/releases/tag/v1.46.2) 已恢复旧调用参数兼容，因而移除两份清单临时添加的 `opentelemetry-api<1.46`。由 [FastAPI 0.169.0](https://pypi.org/project/fastapi/0.169.0/) 引入，实际锁定 1.46.2。
- Cloud 与格式库的构建后端更新至 [uv_build 0.14](https://pypi.org/project/uv-build/0.14.0/)，已在独立副本构建两份 wheel。三个项目的锁同时通过 uv 0.12.18 和 0.14.0 的一致性检查。
- 三个项目均执行 `uv tree --locked --outdated`。仅桌面后端的 websockets 保持 15.0.1。[飞书官方 SDK 1.10.0 的发布元数据](https://pypi.org/pypi/lark-oapi/1.10.0/json) 要求 `websockets>=11,<16`，强制升级到 17.4 会造成冲突。Cloud 没有这项约束，已使用 17.4。
- `scripts/agent-eval.py`、`backend/evals` 与记账模块均复用后端的依赖和锁。该组测试没有另行安装模型或调用付费评测。按需安装的深度学习运行环境另行核查，与上述 uv 项目分开统计。
- [Playwright 的浏览器版本与 Python 包配套](https://playwright.dev/python/docs/browsers)。本轮实测使用 Chromium Headless Shell 161.0.8219.4（修订号 1260）。开发机切换版本后在 backend 下运行 `uv run --frozen playwright install --only-shell chromium`，打包使用仓库现有的浏览器准备流程。

### 隔离验证

- 三个项目 `uv sync --frozen`、`uv pip check`、Ruff 均通过。桌面、iOS、Cloud API 快照与实际路由一致。
- Cloud 全量 443 项通过，格式库全量 208 项通过。智能体评测和计量相关 26 个测试文件共 174 项通过，成片相关 13 份测试文件共 214 项通过。
- 后端首轮 207 个相关测试文件 3825 项通过、1 项跳过，另有 1 项在新浏览器下载完成前失败。装好浏览器后重跑该文件 10 项全部通过。各组覆盖重叠，不重复累加。
- 另行使用不含 Docker 的环境定位需要容器的工作流与授权用例。该组无法证明容器功能正常，完整结果以主工作区启用 Docker 的集成测试为准。

<details>
<summary>Python 各锁文件的版本变化</summary>

| 项目 | 锁定包 | 旧版本 | 当前版本 |
|---|---|---|---|
| backend | `aioquic` | 1.9.2 | 1.10.0 |
| backend | `edge-tts` | 7.4.2 | 7.4.3 |
| backend | `fastapi` | 0.165.1 | 0.169.0 |
| backend | `httpcore2` | 2.18.0 | 2.18.2 |
| backend | `httpx2` | 2.18.0 | 2.18.2 |
| backend | `idna` | 3.21 | 3.22 |
| backend | `lark-oapi` | 1.9.0 | 1.10.0 |
| backend | `mammoth` | 1.13.0 | 1.13.1 |
| backend | `mcp` | 2.3.0 | 2.4.1 |
| backend | `mcp-types` | 2.3.0 | 2.4.1 |
| backend | `multidict` | 7.2.1 | 7.3.0 |
| backend | `opentelemetry-api` | 1.45.3 | 1.46.2 |
| backend | `playwright` | 1.65.3 | 1.66.1 |
| backend | `pycryptodome` | 4.7.0 | 4.8.1 |
| backend | `pygments` | 2.21.0 | 2.21.1 |
| backend | `pyinstaller-hooks-contrib` | 2026.10 | 2026.11 |
| backend | `pylsqpack` | 1.1.3 | 1.2.1 |
| backend | `pypdfium2` | 5.15.2 | 5.16.1 |
| backend | `pypinyin` | 0.55.0 | 0.56.0 |
| backend | `pytest-xdist` | 3.8.0 | 3.9.0 |
| backend | `python-dotenv` | 1.2.4 | 1.2.5 |
| backend | `python-multipart` | 0.0.34 | 0.0.37 |
| backend | `pyyaml` | 6.0.4 | 6.0.5 |
| backend | `rpds-py` | 2026.9.1 | 2026.12.2 |
| backend | `ruff` | 0.17.6 | 0.17.8 |
| backend | `soupsieve` | 4.1.4 | 4.1.6 |
| backend | `sqlalchemy` | 2.1.9 | 2.1.10 |
| backend | `sse-starlette` | 3.7.1 | 5.0.0 |
| backend | `starlette` | 1.10.0 | 1.11.2 |
| backend | `urllib3` | 2.8.0 | 2.8.1 |
| backend | `uvicorn` | 0.55.0 | 0.58.0 |
| backend | `uvloop` | 0.23.0 | 0.24.0 |
| backend | `xlsxwriter` | 3.3.5 | 3.3.7 |
| backend | `yt-dlp` | 2026.11.23 | 2026.12.12 |
| backend | `zeroconf` | 0.154.0 | 0.154.1 |
| cloud | `boto3` | 1.44.18 | 1.45.8 |
| cloud | `botocore` | 1.44.18 | 1.45.8 |
| cloud | `fastapi` | 0.165.1 | 0.169.0 |
| cloud | `httpcore2` | 2.18.0 | 2.18.2 |
| cloud | `httpx2` | 2.18.0 | 2.18.2 |
| cloud | `hyperframe` | 6.1.0 | 6.2.1 |
| cloud | `idna` | 3.21 | 3.22 |
| cloud | `opentelemetry-api` | 1.45.3 | 1.46.2 |
| cloud | `psycopg` | 3.3.9 | 3.3.11 |
| cloud | `psycopg-binary` | 3.3.9 | 3.3.11 |
| cloud | `pygments` | 2.21.0 | 2.21.1 |
| cloud | `python-dateutil` | 2.9.0.post0 | 4.0.0 |
| cloud | `python-dotenv` | 1.2.4 | 1.2.5 |
| cloud | `pyyaml` | 6.0.4 | 6.0.5 |
| cloud | `ruff` | 0.17.6 | 0.17.8 |
| cloud | `s3transfer` | 0.19.3 | 0.19.5 |
| cloud | `six` | 1.17.0 | 已移除 |
| cloud | `sqlalchemy` | 2.1.9 | 2.1.10 |
| cloud | `starlette` | 1.10.0 | 1.11.2 |
| cloud | `tencentcloud-sdk-python-common` | 3.1.221 | 3.1.234 |
| cloud | `tencentcloud-sdk-python-sms` | 3.1.216 | 3.1.226 |
| cloud | `urllib3` | 2.8.0 | 2.8.1 |
| cloud | `uvicorn` | 0.55.0 | 0.58.0 |
| cloud | `uvloop` | 0.23.0 | 0.24.0 |
| packages/mosael-formats | `pygments` | 2.21.0 | 2.21.1 |
| packages/mosael-formats | `ruff` | 0.17.6 | 0.17.8 |

</details>

## 按需安装的引擎与插件

2026-12-28，macOS arm64。核查覆盖四类语音识别引擎、两类音轨分离工具、降噪、内容审核本地模型，以及 Blender、Manim、MinerU 等插件。ComfyUI、Remotion、Swift、JavaScript 工作区和三个 Python 项目锁文件单列说明。

### 已升级的版本

- Blender 插件从 0.4.1 升到 0.4.2，服务端从 2.2.9 升到 [mcp-for-blender 2.7.0](https://pypi.org/project/mcp-for-blender/2.7.0/)。用户安装的 Blender 扩展有自己的版本号。安装脚本与连接配置现共用一处服务端版本，减少升级后装错扩展的风险。相关测试共 68 项通过。
- 在临时用户目录装入该服务器自带的 2.11.0 扩展，真实 Blender 5.3 以离线、后台和出厂设置启动，成功启用和停用扩展。核对了服务器的 19 个工具与插件的推荐、配置项，服务端与扩展的协议版本均为 23。未进行交互场景编辑测试。
- 随包解释器已从 3.13.16 调至 [3.13.18，构建 20261215](https://github.com/astral-sh/python-build-standalone/releases/tag/20261215)。[WhisperX 的 Python 上限](https://pypi.org/project/whisperx/3.8.6/) 为 3.14（不含），引擎解释器需继续用 3.13 系列。此限制只影响对应的运行环境。

### 实际解析结果

按项目当前的安装要求，用本机 CPython 3.13.7 在独立临时目录模拟全新安装，7 组均解析成功。包数包含间接依赖。以下结果反映核查日可安装的组合。已有用户环境没有被修改，其他平台的解析结果可能不同。

| 引擎 | 解析出的核心依赖 | 包数 | 建议 |
| --- | --- | ---: | --- |
| [FunASR 1.5.0](https://pypi.org/project/funasr/1.5.0/) | ModelScope 1.40.3、Transformers 5.27.1、Torch 2.16.0、torchaudio 2.11.1 | 90 | 现有要求可选到新版，升级后需重点复查模型加载。 |
| [sherpa-onnx 2.0.4](https://pypi.org/project/sherpa-onnx/2.0.4/) | sherpa-onnx-core 2.0.4 | 2 | 实装后核对了 SenseVoice 初始化及 Silero VAD 接口，可继续使用。 |
| [WhisperX 3.8.6](https://pypi.org/project/whisperx/3.8.6/) | Torch 与 torchaudio 2.8.0、torchvision 0.23.0、torchcodec 0.7.0、Transformers 4.57.6 | 102 | 保留独立环境，遵守上游对 Torch 2.8 系列的要求。 |
| [Qwen-ASR 0.0.6](https://pypi.org/project/qwen-asr/0.0.6/) | Transformers 4.57.6、Accelerate 1.12.0、Torch 2.16.0 | 95 | 上游固定的 Transformers 版本与 [Qwen-TTS 0.1.1](https://pypi.org/project/qwen-tts/0.1.1/) 要求的 4.57.3 冲突，继续分开安装。 |
| [audio-separator 0.49.2](https://pypi.org/project/audio-separator/0.49.2/) CPU | audioread 3.1.0、Torch 2.16.0、torchvision 0.29.2 | 63 | 现有安装要求可选到新版。 |
| [Demucs 4.1.0](https://pypi.org/project/demucs/4.1.0/) | NumPy 2.5.5、Torch 2.16.0、torchaudio 2.11.1 | 30 | 现有下限 4.0.1 允许安装 4.1.0。[旧仓库](https://github.com/facebookresearch/demucs) 已归档，PyPI 仍有新版本，项目地址转至[作者仓库](https://github.com/adefossez/demucs)。 |
| [Manim 0.22.1](https://pypi.org/project/manim/0.22.1/) | NumPy 2.5.5 | 36 | 插件固定版本已经最新，实际渲染还需检查系统 Cairo 和 Pango 等组件。 |

解析只检验依赖声明是否能共同满足，不能保证每个本地扩展都能实际加载。除上文说明的 Blender 与 sherpa-onnx 接口验证外，此组依赖解析未运行大模型，也未用真实用户文件验证推理质量。

### 无需升级本地库的能力

- 降噪使用 [DeepFilterNet v0.5.6](https://github.com/Rikorose/DeepFilterNet/releases/tag/v0.5.6) 的预编译程序。上游最新正式发行仍为此版，建议继续监测平台兼容性。
- [MinerU 的批量解析接口](https://mineru.net/doc/docs/index_en/)仍列有 v4 申请上传、文件上传和轮询解析结果的流程。插件直接用 Python 标准库调用这些接口，默认 vlm，另支持 pipeline，没有本地 MinerU 包要升级。未上传文件。
- 对象存储、PoseAtlas、百度网盘示例和文本工具使用 Python 标准库。核对了 [PoseAtlas](https://hruiccc.github.io/RuiC-PoseAtlas/) 的姿势、服装、服装标签三条公开资源地址，均返回 HTTP 200。[TikHub](https://tikhub.io/mcp) 使用上游文档所列的远端 MCP 地址。没有使用任何用户凭据，也未操作网盘或发起付费调用。
- 核对了 [SenseVoice](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17)、[Silero VAD](https://huggingface.co/csukuangfj/vad)、[Marqo 内容审核](https://huggingface.co/Marqo/nsfw-image-detection-384) 的公开仓库元数据。三处最新修订与项目固定修订一致。没有重新下载权重或复测模型质量。

## ComfyUI 托管安装核验

2026-12-28 在隔离目录检查，未使用或变更用户安装、模型、工作流或正式数据。

### 版本与来源

- 内置插件 `dev.mosael.comfyui` 从 1.30.3 升到 1.30.4，新装默认从 ComfyUI 0.47.0 升到 0.50.0。[GitHub 最新正式版接口](https://api.github.com/repos/Comfy-Org/ComfyUI/releases/latest) 与 [正式发布页](https://github.com/Comfy-Org/ComfyUI/releases/tag/v0.50.0) 一致，发布于 2026-12-23 23:44:35 UTC，草稿和预发布标志均为 false。
- [官方组织下载地址](https://codeload.github.com/Comfy-Org/ComfyUI/tar.gz/refs/tags/v0.50.0) 与[安装器沿用的地址](https://codeload.github.com/comfyanonymous/ComfyUI/tar.gz/refs/tags/v0.50.0) 返回的压缩包逐字节相同。大小 13,270,364 字节，实测 SHA-256 为 `c191c43fdf60f40005f546c9a7c4e140a576fc6e655269049ab58264eaba80cb`。插件的下载校验与受限解包流程读取该包成功，源码自报 0.50.0。未放宽校验或解包限制。
- 按原有三版滚动规则保留 0.45.0、0.47.0、0.50.0。已完整解压 0.39.0 后中断的用户继续安装时，原实现会误写新版本号。已复现并修复。只有下载和解压已经完成、源码仍在时才读取实际版本，重新下载仍受固定表约束。
- [上游 requirements.txt](https://github.com/Comfy-Org/ComfyUI/blob/v0.50.0/requirements.txt) 固定前端 1.62.3，[Manager 清单](https://github.com/Comfy-Org/ComfyUI/blob/v0.50.0/manager_requirements.txt) 固定 4.7。现有 [pysssss 609f3af](https://github.com/pythongosssss/ComfyUI-Custom-Scripts/commit/609f3afaa74b2f88ef9ce8d939626065e3247469) 仍为上游默认分支最新提交。沿用 torch 2.14.1、torchvision 0.29.1、torchaudio 2.11.0，以覆盖 Windows 上 Python 3.13 的 [cu126](https://download.pytorch.org/whl/cu126/) 与 [cu130](https://download.pytorch.org/whl/cu130/) 两个渠道。

### 验证范围

- 在独立 Python 3.13.7 环境下用 uv 禁止源码构建，共同解析上游两个清单与三件套。macOS arm64 14.0 及以上目标可解析 103 个包，Windows x64 104 个包，Linux x64 122 个包。macOS 13 目标缺少 torch 2.14.1 对应 wheel，原组合已有该限制。Windows、Linux 验证仅覆盖 PyPI 依赖解析，未在 NVIDIA 硬件上运行。
- 在本机 Apple Silicon 上实际安装 103 个包，`uv pip check` 通过。运行插件自带 MPS 张量加法检查通过。使用仅监听回环地址的临时 ComfyUI 实例，Manager 设为离线。无自定义节点时返回 1167 个节点。加载相同固定版本 pysssss 后，用 Mosael 插件客户端读取服务版本、Manager 版本和节点信息，确认 ComfyUI 0.50.0、Manager V4.7、设备 MPS 和 1181 个节点，其中 pysssss 13 个。实例已停止。未下载模型、执行图像推理或验证图像质量。
- 安装测试在修改前复现问题，修复后 72 项通过。测试和插件脚本 Ruff 检查、Git 空白检查通过。
- 在主工作区执行 `pytest -q -n 3 tests/test_comfyui*.py tests/test_local_service_install.py`，1133 项通过，用时 165.86 秒。两条弃用警告均来自 pypinyin 调用 Python 3.14 弃用的 `codecs.open()`。补强源码缺失时回到固定下载路径的断言后，再次运行托管安装模块的 72 项测试全部通过。

### 后续关注

[上游 server.py](https://github.com/Comfy-Org/ComfyUI/blob/v0.50.0/server.py#L1353-L1369) 已将无 `/api` 前缀的 HTTP 接口标为弃用。实测当前 Mosael 对 `/system_stats`、`/object_info`、`/v2/manager/version` 和 `/i18n` 的请求都可正常返回，但有弃用警告。已在同一隔离实例验证带 `/api` 的上述接口及 `/api/queue`、`/api/prompt` 可用。后续升级客户端时需按接口区分网页、WebSocket、用户文件、第三方节点及反向代理路径，避免对已有前缀的接口重复追加。本次保留运行中的连接协议。
