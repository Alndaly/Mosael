# Mosael 项目评估 · 2026-12-23

评估基线为 `main` 的 `73e144770`，比本地标签 `v3.2.0` 多 19 个提交。下文讨论这份源码。[3.2.0 发布记录](../validation/2026-12-19-release-3.2.0.md)只证明该版本的交付情况，尤其不能用来判断后来的导出重写是否已经随安装包发布。

**建议保留现有的本地后端和独立执行进程，优先修正确认卡超时误报、工作区加载失败和冷启动链接丢失。** Mosael 最有价值的设计是让手动剪辑、智能体和工作流共用素材、时间线与任务记录。用户可以让模型完成初剪，自己继续调字幕，再从同一个工程导出。这个设计能否让人放心使用，取决于每一步是否准确反馈了已经发生的事。

## 从一个工程看各模块的分工

Mosael 是面向 macOS 和 Windows 的本地优先 AI 视频创作软件。[Electron 45](../../package.json) 管理桌面窗口和本机进程，[React 19 与 TypeScript](../../frontend/package.json) 实现工作台，[Python 3.14 与 FastAPI](../../backend/pyproject.toml) 承载业务逻辑。另有 [SwiftUI 客户端](../../ios/)、[Chrome 扩展](../../browser-extension/)和独立的 [Next.js 官网](../../website/package.json)。

以导入一段访谈、剪出短片并发布为例，图中省略账号和鉴权细节。

```mermaid
flowchart TB
  shell["Electron 桌面主进程"] -->|启动或复用| api["Python / FastAPI 创作后端"]
  shell -->|加载| ui["React 工作台"]
  ui -->|素材、编辑操作、导出请求| api
  clients["浏览器扩展 / iOS"] -->|按客户端能力调用 API| api
  api --> data["本机 SQLite 与素材目录"]
  api <-->|JSONL 控制与事件| pi["Node 智能体进程"]
  pi -->|HTTP 调用工具| api
  api --> jobs["任务记录与事件"]
  jobs --> render["无头 Chromium 绘制画面 / FFmpeg 混音编码"]
  worker["Electron 发布执行器"] <-->|认领与回报| api
  api -->|按需连接| cloud["MosaelCloud"]
```

1. **导入**。桌面端按媒体后缀筛选系统交来的文件，前端在工作区就绪前暂存文件。后端在导入本机路径时校验运行模式和工作区权限。[系统入口](../../electron/system/protocol.ts#L26) · [前端接收](../../frontend/src/lib/deepLink.ts#L41) · [导入接口](../../backend/app/api/routes/assets.py#L238)
2. **剪辑**。编辑请求携带 `base_revision`。如果用户已经改过时间线，后端会比较操作涉及的实际对象。对互不影响的属性编辑可以重放，两次都依赖位置的编辑会被保守地判为冲突。操作日志用于撤销，版本快照用于恢复。这个区别对人和智能体轮流编辑尤其重要。[并发规则](../../backend/app/domain/sequences/concurrency.py) · [操作与快照](../../backend/app/db/model_slices/sequences.py#L122)
3. **自动化**。Python 管理会话、工具权限和执行记录。模型运行期间释放数据库连接，流式回复写入草稿。Node 进程经标准输入输出接收指令和返回事件，经 HTTP 调用后端工具。可重复的固定流程则由工作流引擎按节点依赖调度，互不依赖的分支可并行执行。[会话主循环](../../backend/app/domain/agent/host.py#L909) · [进程协议](../../backend/app/ai/sidecar/pi_client.py#L769) · [工作流引擎](../../backend/app/domain/workflows/engine.py)
4. **导出与发布**。进程内任务在数据库事务提交后才交给执行器，事务回滚就不会启动。配置为外部执行的任务保留在队列中等候认领。平台网页的交互由 Electron 发布执行器负责，后端持有任务进度与结果。[任务派发](../../backend/app/domain/jobs/__init__.py#L833) · [导出用例](../../backend/app/domain/render.py#L390) · [发布协议](../PUBLISHING.md)

**数据边界由部署和用户选择决定。** 上图展示单机模式。团队部署的共享数据存放在团队服务器。云模型会收到本次调用所需的输入，发布也会联网。Cloud 账号独立于本地账号。iOS 可以扫码直连局域网主机，也可以经 Cloud 找到设备，创作仍依赖连接的主机或服务器。[数据去向](../../README.zh-CN.md#L182) · [账号边界](../CLOUD_ACCOUNTS.md) · [手机连接方式](../../ios/README.md#L26)

## 哪些设计值得保留

| 新需求 | 建议从哪里入手 | 这样做的理由 |
| --- | --- | --- |
| 增加模型服务商 | [能力接口与适配器注册表](../../backend/app/ai/providers/registry.py) | 协议、参数映射与供应商差异集中在适配器，业务流程可以复用 |
| 接入一套可独立安装的工具 | [插件包、实例与能力](../PLUGIN_ARCHITECTURE.md)，参考 [ComfyUI](../../plugins/bundled/comfyui/) | 同一个包可以连接多个服务实例，各自保存配置、凭据和启用的能力 |
| 新增可编排的处理步骤 | [节点声明](../../backend/app/domain/workflows/node_types.py)和[执行器](../../backend/app/domain/workflows/executors/)，再核对[智能体工具对应关系](../../backend/tests/test_agent_workflow_parity.py) | 调度逻辑保持稳定，节点输入、输出和界面端口可以共同校验 |
| 新增画面效果 | [选层](../../frontend/src/features/editor/playback/sceneModel.ts)、[绘制](../../frontend/src/features/editor/playback/scenePaint.ts)与[成片测试](../../backend/tests/test_film_picture.py) | 同一份绘制代码服务于监视器与导出，测试还要检查最终编码的画面 |

基线的[节点快照](../../frontend/src/api/generated/workflow-node-ports.json)包含 98 种内置节点，[工具清单](../MCP.md#tools)列出 186 个工具，其中 61 个走确认卡。实际会话可用的工具还受环境与权限影响。按 OpenAPI 的路径与 HTTP 方法组合计数，创作后端有 675 个操作，Cloud 有 135 个。

从基线回看最近 100 个非合并提交（12 月 14 日至 22 日），45 个同时触及至少两个应用目录，其中 28 个同时触及 `frontend/` 与 `backend/`。统计按提交去重，范围为这两个目录及 `electron/`、`agent-sidecar/`、`cloud/`、`ios/`、`browser-extension/`、`website/`、`plugins/`，包含各目录内的测试和生成文件。这说明近期跨端改动很常见。建议继续用共享契约约束字段，同时增加跨进程时序测试，因为字段完全正确时也可能把过期状态告诉用户。

## 当前分支最重要的变化

提交 `0224fedb6` 将视频导出切换到随包的无头 Chromium。[导出页](../../frontend/src/features/editor/filmExport/filmPainter.tsx#L57)复用预览的 `sceneLayersAt` 和 `paintScene`，FFmpeg 负责必要的素材转码、混音及最终编码。纯音频导出无需浏览器。文字绘制依赖 Chromium 的实验能力，浏览器版本和导出页现在都属于交付所需的运行环境。

[ADR 0132](../adr/0132-the-film-is-drawn-by-the-preview-painter.md) 记录的 M4 Max 样片中，60 秒动画推广片导出从 103 秒降到 16 秒，60 秒纯剪切从 2.4 秒增加到 6.1 秒。这是仓库记录的两组样本，本次没有重跑性能基准。

[安装包冒烟测试](../../test/bundle.smoke.mjs#L132)已有随包浏览器的[单帧绘制检查](../../backend/app/media/film/page.py#L63)。下一步建议在 macOS 和 Windows 安装包上分别导出带文字动画和纯剪切的短片，检查字体与音画同步，并分别记录耗时，避免把某一类样片的加速推广到全部工程。

## 三个可复现的问题，按建议处理顺序排列

> 后续进展（2026-12-23）　这三项已修复。下面保留基线版本的复现记录，当前行为见[确认卡超时测试](../../agent-sidecar/test/card-lifecycle.test.mjs)、[工作区加载测试](../../frontend/src/app/WorkspaceGate.dom.test.tsx)和[冷启动导航测试](../../frontend/src/lib/deepLink.startup.dom.test.ts)。

### 1. 智能体可能把已执行的操作报告为未执行

**优先处理。** [后端批准操作](../../backend/app/domain/agent/confirmations.py#L369)时先提交 `approved`，再执行。若确认卡在最后一次查询和作废请求之间被批准，[作废接口](../../backend/app/domain/agent/card_expiry.py#L97)只更新仍为 `pending` 的记录，并返回真实状态。[Node 侧](../../agent-sidecar/src/tools.ts#L186)忽略了作废响应，遇到通信错误也只记日志，随后[统一报告没有执行](../../agent-sidecar/src/tools.ts#L234)。

复现时使用当前源码打包的 sidecar 和[现有测试](../../agent-sidecar/test/card-lifecycle.test.mjs)的假后端、假模型。让最后一次 GET 返回 `pending`，在测试副本中改变 POST 的响应，读取模型下一次请求中角色为 `tool` 的消息。

| 作废请求的结果 | 实测模型收到的结论 | 应有行为 |
| --- | --- | --- |
| `expired` | 已作废，未执行 | 保持现有行为 |
| `approved` | 已作废，未执行 | 告知已批准、结果待确认，禁止自动重试 |
| `executed`，附成功结果 | 已作废，未执行 | 返回真实执行结果 |
| 连接断开 | 已作废，未执行 | 告知无法确认状态，重新查询后再决定 |

误报可能诱发重复提交。此次没有观察到真实重复执行或扣费。建议让作废请求返回卡片，复用已有的 `confirmationOutcome` 处理终态，单独处理批准中与通信失败，并把上表四行固定为回归用例。

### 2. 首次读取工作区失败会显示创建页

在无缓存、无待处理邀请时，用 React、TanStack Query 与 jsdom 运行实际的 [WorkspaceGate](../../frontend/src/app/App.tsx#L478) 和 [useWorkspaces](../../frontend/src/lib/workspaces.ts#L18)，用名称代替子页面。让列表请求函数抛出模拟的 503 错误，重试一次仍失败后，查询状态为 `error`，渲染结果却和成功返回空数组一样，均为 `FirstWorkspace`。返回已有工作区时正常进入 `Studio`。

建议仅在查询成功且列表为空时引导新建。无缓存的失败应提示重试，后台刷新失败且仍有可用数据时保留当前工作区。这里没有发现工作区数据被删除。

### 3. 从官网唤起应用时，插件或模板链接可能丢失

[主进程](../../electron/system/protocol.ts#L26)等页面加载完就发送事件。[应用启动入口](../../frontend/src/app/main.tsx#L25)提前接收邀请和文件，普通导航要等 [Studio](../../frontend/src/app/App.tsx#L654) 挂载后才开始[监听](../../frontend/src/lib/deepLink.ts#L366)。

在 jsdom 中先安装启动监听，再发送插件链接和文件事件，最后挂载工作台监听。文件得到补投，插件路由仍为空。挂载后再次发送相同链接，正确进入 `#/plugins`。模板使用同一分支，建议一并验证。可按文件接收的方式暂存已校验的导航请求，工作区就绪后只消费一次，并保持只导航、由用户决定是否安装。

## 其他交付边界

- [中文 README](../../README.zh-CN.md#L25) 强调自带模型账号，代码还实现了[可选的 Cloud 模型与单价同步](../../backend/app/domain/cloud_connection.py#L35)和[套餐下单](../../frontend/src/api/domains/cloud.ts#L241)。建议分开说明两种接入方式、谁收费和什么数据会发出。[Cloud 文档](../../cloud/README.md#L384)仍注明未做真实商户或沙箱联调，无法据此确认线上销售状态。
- [iOS 持续集成任务](../../.github/workflows/tests.yml#L318)编译模拟器应用，尚未运行[已有的 Swift 测试](../../ios/README.md#L75)。建议把这组测试接入同一工作流。
- [RelayHub](../../cloud/src/cloud/remote/hub.py#L48)把设备连接和待配对请求留在单进程内。若计划增加 Cloud 进程或副本，需要先验证跨进程配对、断线与令牌撤销。

## 验证范围

本机定向运行 **626 项测试，全部通过**。同一测试文件在排查中重复运行的结果只计一次。下列数字不包括额外的三组模拟实验。

| 范围 | 通过数 | 覆盖内容 |
| --- | ---: | --- |
| 创作后端 | 353 | 真实画面和声音导出、依赖分层、供应商接口、任务派发、确认卡、时间线并发、工作流及工具清单 |
| 前端 | 233 | 编辑器播放、深链、首次创建工作区、离线登录、查询重试及邀请处理 |
| Cloud | 40 | 模型对话网关、设备中转、连接协商和推送 |

用 Vite 在临时目录构建导出页，通过 `MOSAEL_FRONTEND_DIST` 指向该目录，导出测试开启 `CI=1`，包含实际启动 Chromium 绘帧的检查。另通过前端 `tsc --noEmit`、[创作后端](../../backend/scripts/export_openapi.py)和 [Cloud](../../cloud/scripts/export_openapi.py) 的 OpenAPI 快照检查（`--check`），并确认临时生成的 TypeScript 声明与仓库版本逐字节一致。

本次未跑全量 CI、双平台安装包、iOS 真机或真实第三方付费与发布链路。上述模拟实验验证了特定时序下的返回值和页面选择，无法估算线上发生频率。
