# Maintenance Hotspots

这份记录只覆盖已经显出维护风险、但不适合一次性大拆的区域。目标是把浅 Module 逐步深化:
小 Interface 后面藏更多行为,让改动有 Locality,让测试有稳定 Seam。

## Chrome 扩展边界

`browser-extension/` 有三个运行世界，不能为了少一层消息把它们揉在一起：

- `page-bridge.ts` 在页面主世界，只读站点播放器/字幕对象；不得持有 Mosael token。
- `content.ts` 在隔离世界，负责页面 DOM、时间跳转、视频像素截帧与跨域捕获时覆盖层的短暂隐藏/恢复；不得渲染产品 UI。
- `sidepanel.tsx` 是 React Chrome Side Panel，持有 Mosael 会话并调用后端；不得读取站点 Cookie。

侧栏控件必须经 `browser-extension/src/components/ui/` 的 shadcn/Radix 封装，页面布局使用 Tailwind v4；
`styles.css` 仅放主题 token 与 base layer，禁止恢复旧的 `sidepanel.css` DOM selector 样式。新增可见文案
必须同时补 `i18n.ts` 的简中和英文；manifest 可见字段则补 `_locales/en` 与 `_locales/zh_CN`。

站点字幕响应先收敛为 `TranscriptCue {start,end,text,tokens?}`，再进入 UI。Mosael 返回的 token
时间戳不能在分行时丢弃：行用于阅读，token 才是精确点击和播放高亮的定位单位。YouTube / B 站字段变化时只改各自
Adapter 与测试，不要让站点 JSON 形状穿进侧栏。双语轨按时间重叠对齐，不能假设两个供应商按同一
句子分段；缺失 duration 的 cue 必须补成可命中的区间，否则播放跟随永远找不到活动句。站点无字幕
的回退必须复用 URL 导入 → job → ASR → transcript API，不能在扩展里另写下载或识别实现。
任意页面都可能同时存在隐藏广告、占位与主播放器，DOM 能力必须通过 `platforms/video-element.ts`
集中选择，禁止退回 `querySelector("video")` 取第一个元素。

新增 yt-dlp 站点支持时不要继续扩展 `VideoPlatform` 域名枚举：通用页面由后端 `matching_extractor()`
按当前安装版本判断，只有需要读取站点私有字幕数据的页面才增加专用 Adapter。必须保留两个独立能力：
yt-dlp 可导入/转写，不代表页面中一定有可控制的 HTML5 `<video>`；后者不存在时应禁用跳转和截帧。
`tests/test_url_import.py` 的 extractor 合约测试必须遍历 yt-dlp 自带 canonical `_TESTS`，避免升级 yt-dlp
后静默缩小扩展支持面。

截帧的主路径必须读取 `<video>` 解码像素，不能把 `captureVisibleTab` 当事实源。后者只允许作为跨域
Canvas 的兼容路径，并且截图前必须关闭原生 controls、隐藏视频上方的页面覆盖层，finally 或超时都要
恢复；否则播放按钮、进度条或站点弹层会被错误写进素材。

URL 转写的复用身份集中在 `domain/assets/source_url.py`。新素材把 `source_url` / `source_url_key` 合并进
`media_info`，旧素材由其成功的单条 URL 导入任务反查；扩展只调用 `transcript-by-source`，不得自行拉取
整库素材后按标题猜测，也不得把一次生成结果仅留在 React 内存中。

后端 CORS 的 Origin 正则必须继续限制为 32 位 a-p
扩展 id，不能换成 `chrome-extension://.*` 或 `*`；CORS 也不能代替 Bearer 会话与工作区鉴权。

改动扩展时至少运行：

```bash
pnpm --dir browser-extension test
pnpm --dir browser-extension typecheck
pnpm --dir browser-extension build
cd backend && uv run --frozen python -m pytest -q tests/test_browser_extension_cors.py
```

## Provider 分类 — ✅ 已解决(2026-09-01)

原目录同时混有供应商分类(当时的 `comfyui` / `evolink`)和能力分类(`image` / `speech` / `video`)，公共
`__init__.py` 又同时持有契约、具体 Adapter 导入和注册，新增引擎时必须先猜它该按哪条轴归档。

现在分成三个有 Depth 的 Module：

- `providers/contracts/`：按能力定义 Interface；
- `providers/adapters/`：平台/企业命名空间 → 产品协议族 → 能力文件；Adapter 边界由凭据与协议决定；
- `providers/registry.py`：唯一装配入口，拒绝重复注册。

领域调用方只依赖 `app.ai.providers` 公共 Interface。`test_provider_architecture.py` 固定依赖方向，防止
契约反向依赖 Adapter、领域直接选择 Adapter 或根目录再次混入供应商文件。

ByteDance 已作为命名校准：方舟生成在 `bytedance/ark/`，火山语音与播客在
`bytedance/volcano/`。`bytedance` / `volcano` / `volcano-podcast` 仍是兼容的连接 id，不因目录重排迁移。
阿里云图像、视频和语音共享百炼 DashScope 协议族，统一在 `alibaba/dashscope/`，不再把企业名
直接当成含混的协议目录。
Evolink 使用同一生成协议跨图像/视频，保留单一 `generation.py`，避免浅层复制。ComfyUI 已移出内置 Adapter，
成为随应用发的插件(ADR 0020)：插件的生成连接由 `registry` 的动态来源给出同一个 `PluginGenerationAdapter`。

## 1. 发布执行器:平台 Adapter seam — ✅ 已收口(2026-10-27)

**Files**

- `electron/browser/publish/adapters.ts`
- `electron/browser/publish/selectors.ts`
- `electron/browser/driver/pageDriver.ts`
- `electron/browser/publish/publishWorker.ts`

**Problem**

发布执行器是 Electron 侧的**卫星进程**,经发布专用 **worker 协议**和后端**事实源**同步状态。
这里的方向没问题;风险在本地实现的 Module 过浅:

- `adapters.ts` 曾同时承载 `PublishAdapter` Interface、平台页面选择器契约、四个平台 Adapter 实现。
- `pageDriver.ts` 是通用 WebContents Driver,但已经长出小红书等平台命名 helper,说明平台知识开始反向泄漏。
- `publishWorker.ts` 同时处理 claim/report、并发、前台占用、截图、失败分类和单任务执行脚本。

**Completed**

- 已把平台页面选择器契约抽到 `electron/browser/publish/selectors.ts`。这是第一条低风险 seam:
  平台页面 DOM 变化现在可以独立 review,不用在 1000 行 Adapter 实现里找常量。
- 已按平台拆到 `electron/browser/publish/adapters/*.ts`,`electron/browser/publish/adapters.ts` 只保留
  `ADAPTERS` 注册表(2026-10-24:那条 `if` 链换成了表)。调用方不感知文件布局。
- 已把小红书等平台 helper 移回对应 Adapter。`PageDriver` 只保留导航、DOM 探测、可信输入、文件、
  cookie、诊断与截图这些通用浏览器能力。
- **2026-10-24 又收了三层**(ADR 0080):
  - `platformContract.ts` / `platformContracts.ts`:平台事实(入口 / 文件框 / 提交 / 成功信号 / 浮层)成了数据;
  - `overlays.ts`:挡路浮层的声明式关法,执行器每步之前统一跑;
  - `verify.ts`:判定原语(文字进没进 / 按行按顺序 / 成功信号带 `formGone` 闸);
  - `fakePage.ts` + `platformContracts.pipeline.test.ts`:平台 × 形状自动展开的管道测试。

**Completed (2026-10-27)**

- `runPublishTask.ts` 接管单条任务的状态机:登录、上传、填表、提交、失败现场与回报。
  `publishWorker.ts` 只负责认领、并发、镜像和 controller 装配,不再拥有平台步骤。
- `PlatformContract.fields` 声明每种内容形状的标题、正文、标签、描述与短标题选择器;
  适配器填表只经 `fieldsFor(...)` 取字段,契约测试要求已支持形状齐全。
- 页面生命周期词表仍留在 `selectors.ts`,但不再与填表字段混用。

## 2. 前端全局样式 — ✅ 已解决(2026-07-22)

原 10k 行 `styles.css` 已全部内联为 TSX Tailwind v4 类(仅剩 ~100 行:portal / 层级覆盖、媒体预览滑杆与 TipTap 空态占位)。
Interface 从「全局 class 名 + cascade」变成了「设计刻度」——间距/圆角/色板约定见
`docs/ARCHITECTURE.md` 的前端关键约定。遗留风险转移到下面第 3 条(Tailwind v4 行为陷阱)。

## 3. Tailwind v4 行为陷阱(防回潮)

两个已踩实、已修、但**极易在新代码里复发**的坑:

- **`space-y` 对 inline 子元素是 no-op**:v4 把间距落在前一个子元素的 `margin-bottom` 上,
  Label 等 inline 元素的竖向 margin 无布局效果(v3 落在下一个块级兄弟的 margin-top 上才碰巧能用)。
  纵向堆叠一律 `grid gap-*` / `flex flex-col gap-*`。FormItem 已是 grid+gap。
- **`translate-*` 类与行内 `transform` 叠加**:v4 把 translate 类编译成独立的 `translate` CSS 属性,
  与行内 `transform` 是叠加关系而非覆盖 → 双重位移(字幕曾因此左漂半个画框)。
  定位由行内样式负责的元素(subtitleCss、拖拽 transform 等),className 里不得再写任何 translate/inset 定位类。

## 4. 超大 feature 文件

~~`WorkflowsView.tsx`(4086 行,还在长)~~ → 已拆(2026-09-29,见 4.2)、`EditorView.tsx`(现 786)、
`timeline/Timeline.tsx`(现 1737)。

按**内聚度**过一遍之后(行数不是判据;下表的直接 hook 数在 2026-10-27 重新量过):

| | 行(2026-08-25) | 现在(2026-10-27) | 直接 useQuery/Mutation | state | 判断 |
| --- | --- | --- | --- | --- | --- |
| `Timeline` | 1197 | 1737 | **1** | 3 | 大而内聚,不拆 |
| `NodeInspector` | 904 | 800(AI 生成、LLM 两段另成文件) | **2** | **1** | 纯渲染,行数是**宽度**不是混乱,不拆 |
| `WorkflowEditor` | 1123 | 989(画布行为收进 6 个 hook,见 4.2) | 3 | 9 | 见下 |
| `Editor` | ~~1143~~ 925 | **786**(`EditorView.tsx`) | **4**(序列/字体查询 + 2 个字体 mutation) | **2** | 序列变更已移入 `useSequenceMutations`;剩余是界面编排 |

`WorkflowEditor` 曾被判定为"最该拆的那个"。重新量之后:它的 state 分四组,而**「图数据」那组
(nodes/edges/dirty/runJobId)被引用 106 次**,其余三组加起来 36 次 —— 也就是说它其实也是
「大而内聚」,只是额外粘了几块小东西。已抽走一块(`useCanvasPosture`,见下),其余三组全拆完
最多再收回百来行,换不来结构上的改变。

**已做**:`useCanvasPosture` —— 是否已 fitView / 视口动过几次 / 正不正在平移。抽它的理由不是
让文件变短(只少了 5 行),是那三个 state 和工作流没有一点关系,混在一起时读的人要先分辨
`viewportTick` 是业务概念还是渲染细节。

**已做**:`useEditorPanels` —— 哪个页签、各栏多宽、窗口够不够宽。和 `useCanvasPosture` 同一
类东西:讲的是**这个人怎么用这个工具**,不是这一刻在剪什么。抽的时候顺手合了两组抄重的边界
数字,并把「读盘兜底」和「拖动夹范围」分开(合成一个 `Number(v) || fallback` 时,把栏位拖到
宽度恰好为 0 会弹回默认宽而不是收到最小值 —— 拖得越狠反而越宽)。`useEditorPanels.test.ts`
钉住了这个区分。

**`Editor` 里那一大把 useQuery/useMutation**,绝大多数是同一件事:对当前序列做一次编辑
(插入/移动/裁剪/删除/分割/调速/变换…),共用 `applySequence` / `settleWith` /
`resyncAfterFailedDrag` 三个语义。

**已完成(2026-10-27)**:这组编辑收进 `useSequenceMutations`,按 `runtime` / `clips` /
`tracks` / `subtitles` / `history` / `state` 分组;缓存写回、409 冲突替换、拖拽草稿收尾与
选区清理只有一份。`EditorView` 不再逐个声明序列 mutation。

> 教训:「这个文件太大了」不是一条可执行的判据。**查询数与 state 分组**才是 —— 前者说明它
> 承担了多少件事,后者说明那些事彼此相不相干。

### 4.2 前后端几个巨型文件 — 已按职责拆开(2026-09-29)

纯搬运,不改行为;原路径保留为入口并转发原来导出的名字,调用方一处没动。按路径扫源码的测试跟着改扫新位置。

| 文件 | 拆前 | 拆后 | 去向 |
| --- | --- | --- | --- |
| `frontend/src/app/messages.ts` | 7,360 | 11 | `app/messages/<语言>/<分区>.ts`,中英各 14 片,每对分区键集合相同(测试守着) |
| `frontend/src/features/workflows/WorkflowsView.tsx` | 3,678 | 433 | 列表页;编辑器 `WorkflowEditor.tsx`(811)+ `useWorkflow{Graph,CanvasEdits,Save,Run,EditorKeys,DisplayElements}` + 工具栏 + 检查器三件 |
| `frontend/src/features/boards/BoardCanvas.tsx` | 2,316 | 831 | 工具栏、评论层、`useBoard{History,Viewport,Documents,FileImport,SequenceLinks,ItemEdits}`、`useFrameDrag`、纯函数 |
| `backend/app/core/i18n.py` | 5,123 | 251 | 文案表分到 `core/messages/` 14 片,合并时 key 重名直接报错 |
| `backend/app/domain/sequences/operations.py` | 1,872 | 241 | 只留时间线操作表;算子分到 placement / tracks / text / clip_properties / cutting |
| `backend/app/domain/boards/canvas.py` | ~1,580 | 188 | shape / validation / persistence / run_state / outputs / receipts |
| `backend/app/domain/generation_catalog/__init__.py` | 1,717 | 364 | 能力描述符数据分到 `generation_catalog/descriptors/` |
| `backend/app/domain/workflows/templates/catalog.py` | 2,050 | 346 | 三张大图模板与模型选择、schema 各成一个 `templates_*.py` |

**没拆**:`backend/app/db/migrations.py` 2026-10-27 已按滚动窗口退休到约 860 行,保留窗口内的一次性迁移与对账步骤;不按行数拆,因为「这一步在谁之前」比文件长度重要。

### 4.1 三个数据装配文件 — ✅ 已完成（2026-09-01，第二阶段 2026-10-28）

`models.py`、`api/schemas/__init__.py`、`api/client.ts` 曾分别混放所有领域的 Implementation，修改画板
或调度需要在三个大文件里寻找对应块。现在 browser、publish、jobs/task-events、notifications、
scheduler、workflows、boards 已按同一领域边界完成三侧切片，稳定 Interface 仍是：

- `app.db.models`
- `app.api.schemas`
- `@/api/client`

这轮同时消除了调度页 8 处直接拼路由、重复的 job 获取函数、手写 notification schema，以及 boards
对 schema 装配入口的潜在循环依赖。

2026-10-28 第二阶段收口：`assets/media`、`timeline/sequences`、`provider configuration` 三块已在
models / schemas / client 三侧按同一领域边界切开。当前三个聚合入口只剩装配：`models.py` 63 行、
`api/schemas/__init__.py` 50 行、`api/client.ts` 38 行。后端 `test_domain_assembly_entries` 与前端
`clientAssembly` / `domainShadows` 守住“切片是实现细节、装配入口是唯一公共 Interface”。

## 5. 预览与导出 — ✅ 画面只剩一份实现(2026-12-20)

画面曾在两侧各画一遍,先靠契约对齐,对不齐的总在用例之外。现在成片由预览的画笔在无头 Chromium 里逐帧画,
理由和取舍见 [ADR-0132](adr/0132-the-film-is-drawn-by-the-preview-painter.md)。仍有两份实现的是声音,由
[`contracts/audio-mix-cases.json`](../contracts/audio-mix-cases.json) 钉着,**改它先改语料**。

画文字用的 HTML-in-canvas 是 Chromium 的实验特性:升级 Playwright 后要把 `backend/tests/test_film_*.py` 重跑一遍。

## 6. `_migrate_*` 会持续堆积

运行时没有迁移框架,已装机的表结构变更全靠 `app/db/migrations.py` 里的 `_migrate_*` 链。
退休判据写在 [ARCHITECTURE.md](ARCHITECTURE.md):引入时间早于**最早仍支持的 Release** 即可删。
支持窗口是**最新公开版往前 8 个版本序号**(含最新共 9 个 Release);2026-10-27 已把 v1.9.11 之前的 229 条一次性迁移退休;2026-10-28 随 v2.2.4 把门槛推进到 v2.0.0;2026-10-29 随 v2.3.0 推进到 v2.0.1;2026-10-30 随 v2.3.1 推进到 v2.1.0;2026-11-01 随 v2.4.0 推进到 v2.1.1;2026-11-02 随 v2.4.1 推进到 v2.2.0;2026-11-03 随 v2.4.2 推进到 v2.2.1;2026-11-03 随 v2.4.4 推进到 v2.2.2;2026-11-20 随 v2.6.9 推进到 v2.6.1;2026-11-20 随 v2.6.10 推进到 v2.6.2;2026-11-21 随 v2.6.11 推进到 v2.6.3;2026-11-22 随 v2.6.13 推进到 v2.6.5;2026-11-23 随 v2.6.14 推进到 v2.6.6;2026-11-24 随 v2.6.15 推进到 v2.6.7;2026-11-25 随 v2.8.0 推进到 v2.6.9;2026-11-26 随 v2.8.1 推进到 v2.6.10,`schema_baseline.json` 与打包升级夹具改由真实 v2.6.8 新装库导出(v2.6.8 给 agent_sessions 加了 working_set,其余与 v2.6.0 基线一致);2026-11-26 随 v2.9.0 推进到 v2.6.11,真实 v2.6.11 schema 与 v2.6.10 一致,`schema_baseline.json` 与打包升级夹具保持原形状;2026-11-28 随 v2.10.0 推进到 v2.6.12,v2.6.12 没有表结构变化,基线仍与 v2.6.11 一致;2026-11-30 随 v2.10.1 推进到 v2.6.13,v2.6.13 与 v2.6.12 的表结构一致,基线保持原形状;2026-11-30 随 v2.10.2 推进到 v2.6.14,v2.6.14 与 v2.6.13 的表结构一致,基线保持原形状;2026-12-01 随 v2.10.3 推进到 v2.6.15,v2.6.15 与 v2.6.14 的表结构一致,基线保持原形状；2026-12-02 随 v2.11.0 推进到 v2.7.0;2026-12-06 随 v2.15.0 推进到 v2.9.0,退休 v2.9.0 引入的 `tool_confirmations.turn_id` 补列,基线补上这一列;2026-12-07 随 v2.15.0 推进到 v2.10.0,v2.10.0 与 v2.9.0 的表结构一致,没有可退休的一次性迁移,基线保持原形状;2026-12-07 随 v2.16.0 推进到 v2.10.1,退休 v2.10.1 引入的 `assets.content_sha256` 补列,基线补上这一列;2026-12-08 随 v2.16.1 推进到 v2.10.2,v2.10.2 与 v2.10.1 的表结构一致，没有可退休的一次性迁移，基线保持原形状；2026-12-08 随 v2.16.2 推进到 v2.10.3,v2.10.3 与 v2.10.2 的表结构一致，没有可退休的一次性迁移，基线保持原形状。2026-12-08 随 v2.16.3 推进到 v2.11.0,v2.11.0 与 v2.10.3 的表结构一致，没有可退休的一次性迁移，基线保持原形状。
2026-12-12 随 v2.17.4 推进到 v2.16.0(v2.16.0 与 v2.15.0 schema 相同,`schema_baseline.json` 不变);
2026-12-14 随 v3.0.0 推进到 v2.16.1(v2.16.1 与 v2.16.0 schema 相同，只改了迁移计划的注释,`schema_baseline.json` 不变);
2026-12-15 随 v3.0.1 推进到 v2.16.2(v2.16.2 与 v2.16.1 schema 相同,`schema_baseline.json` 不变);
2026-12-16 随 v3.0.2 推进到 v2.16.3(v2.16.3 与 v2.16.2 schema 相同,`schema_baseline.json` 不变);
2026-12-23 随 v3.3.0 推进到 v2.17.4。用 v2.17.4 新建数据库核对了 108 张表，列名与顺序均与 `schema_baseline.json` 一致。
2026-12-28 随 v3.4.0 推进到 v3.0.0。用 v3.0.0 新建数据库重新生成 111 张表的基线，包括智能体应用、命令授权和 Hooks。
2026-12-19 随 v3.2.0 推进到 v2.17.3(v2.17.3 的 schema_baseline 已含实体 keywords/palette 与实体素材 label,无需再重建);
2026-12-17 随 v3.1.2 推进到 v2.17.2(v2.17.2 与 v2.17.1 schema 相同,`schema_baseline.json` 不变);
2026-12-17 随 v3.1.1 推进到 v2.17.1(v2.17.1 与 v2.17.0 schema 相同,`schema_baseline.json` 不变);
2026-12-17 随 v3.1.0 推进到 v2.17.0(v2.17.0 与 v2.16.3 schema 相同,`schema_baseline.json` 不变);
2026-12-10 随 v2.17.3 推进到 v2.15.0(两版 schema 相同,`schema_baseline.json` 不变);
2026-12-09 随 v2.17.1 推进到 v2.13.0,`schema_baseline.json` 按真实 v2.13.0 重建为 108 张表(补远程访问与网络素材凭据)。

每次发布都要重算窗口并清一轮,否则 `init_db()` 会慢慢长成考古现场。

**删之前必须核对发布时间**(`gh release list` 的时间是 UTC,git log 默认本地时区,边界很容易算反),
以及那一版实际用的数据目录/库文件名——删错的代价是用户打开看到空工作室。

## 7. 兼容垫片会**持续**制造真 bug — ✅ 已清除(2026-08-04)

上一次改名(旧名 → Mosael)留下的一批"单向兼容垫片"曾经出过下面这些**功能性**问题,
全都不是文案问题:

- 建发布账号仍造旧前缀的登录分区 → 每个新账号一出生就是"待迁移的旧数据"
- npm dev 脚本认旧环境变量名而壳认新的 → 设新变量会让后端与壳连到**不同端口**
- 前端写旧前缀的 localStorage 键,而启动时的迁移每次把它搬走 → tab 状态反复迁移
- 一个断言在前缀改名后变成在防一个**已不存在**的名字,真正的碰撞面无人看守
- i18n 提示还在描述已被删除的回退路径 → UI 对用户撒谎

运行期双读垫片已经收敛:自有数据在启动/首次读取时迁移并删除旧来源；用户持有的工作流导出文件
和旧环境变量只在输入边界归一。Electron 壳、renderer、后端与 worker 必须来自同一 Release，
不再用旧协议名或旧报文头猜测混装版本。

留下的教训,比那份清单更重要:

- **垫片的成本不在它自己,在它制造的"两种写法都行"**。只要两种都读得通,新代码就会随机长出
  旧的那一种,而它在读取期永远不报错。
- **同一个字段有两个读法,即使没有垫片也会发生**。插件的入口曾经是:清单模块读 `runtime.entry`,
  执行器自己读顶层 `entry` —— 中间靠调用方现搭一个 `{"_path", "entry"}` 的假清单粘着。两边都
  "对",谁都没坏,直到有人按现行清单写了个插件:装得上、跑不动,报的还是「未声明 entry」。
  **判据是形状的主人只有一个**:执行器要的是目录和入口这两样东西,不是"一份清单",让它直接
  要那两样,第二个读法就没有存在的地方了。
- **单向垫片也有半衰期**。它是迁移的一部分,不是架构的一部分 —— 迁完就该有人来删。判据是
  "还有没有处在旧形态的装机",而那是个能问清楚的问题。
- **改名要连生成物一起改**:后端默认值/字段改了要重跑 `cd frontend && pnpm gen:api`,
  `pyproject.toml` 的包名改了要重跑 `uv lock` —— 否则旧名会从生成文件里长回来。

## 8. 打包产物的初始化顺序:类型和单测都看不见

pi-ai 0.82 重排模块后,`api/*.lazy` 入口一旦被 esbuild 打进单文件,`createModels()` 会在
`ModelsImpl` 所在的惰性块初始化之前就跑,于是**每一轮对话**都报 `is not a constructor` ——
而源码正确、tsc 全绿、后端测试全绿。这类故障只有把产物真正跑起来才看得见。

- 从 `@earendil-works/pi-ai/compat` 引入(它在包的 `sideEffects` 白名单里,不会被摇掉),
  不要用 `api/*.lazy`。换入口即绿,是**入口**问题不是版本问题。
- `agent-sidecar/test/bundle.smoke.mjs` 已接进发版 CI。它要求**正面证据**(必须走到发起网络
  请求),而不是「某个错误串没出现」—— 后者会把「进程一启动就崩」也判成通过,我就这么骗过
  自己一次。任何只做否定断言的冒烟都要按这条重写。

## 9. 授权规则一旦有第二个入口,就必须收敛成一份

确认卡现在有两个入口:HTTP 路由(bearer token)和飞书卡片(open_id → 账号绑定)。身份来源不同
是合理的,但「能不能批、批了会发生什么」只能有一份实现(`authorize_and_approve`)。

一度是两边各抄一遍。那种状态下**今天是一致的**,但谁往路由里加第四道校验,另一条就会静默漏掉
—— 在授权路径上,静默漏掉等于越权。`tests/test_feishu_card_confirmation.py` 打桩共用函数、
断言两个入口都经过它,把这件事钉住。

以后再加入口(比如 Slack、命令行)照此办理:入口只负责认身份和翻译错误。

**入口还要负责说清"是哪个应用眼里的那个身份"。** 飞书的 `open_id` **按应用隔离**(官方《用户身份概述》:
「不要在跨应用的数据通信中使用 open_id」)—— 同一串 id 在 A 应用和 B 应用里是**两个人**。绑定的键缺了
"哪台机器人"这一维时,症状长得完全不像身份问题:换过应用之后旧行永远匹配不上(设置页说已绑定、
机器人回「你还没有绑定」)、同一个人在两台机器人上是两行(列表里看着像重复用户)、而 `requester_binding`
会拿 A 应用眼里的 id 配 B 应用的 token(飞书回一句和原因无关的英文报错)。凡是从某个渠道进来的身份,
**"谁"和"哪个应用/机器人眼里的谁"必须一起认** —— 详见
[ADR 0070](adr/0070-feishu-bindings-belong-to-an-app.md)。

## 10. `-webkit-app-region: drag` 会在页面之前吃掉鼠标事件

**症状与病因隔了三层**,我为此连着给出两个错误诊断(原生 `title` tooltip、窗口边缘热区),都改错了地方。

现象是「并排对比」里**第一张缩略图**的 hover 态一会儿在一会儿没有;真正的线索是用户那句
「第一张图片横向中间的位置无法被鼠标选中」——那条竖带正好压在 56px 图标侧栏的 x 区间上,而侧栏是
`-webkit-app-region: drag`。

拖拽区由 Blink 计算好交给 OS,**在页面拿到事件之前**就被消费:z-index 多高、盖在多上面、有没有
`pointer-events` 都不管用,只有显式的 `-webkit-app-region: no-drag` 能从中减掉一块。

- 任何覆盖到顶栏 / 侧栏区域的全屏叠加层,根元素都要写 `[.is-desktop_&]:[-webkit-app-region:no-drag]`,
  自身需要拖窗的子区域(如叠加层自己的工具条)再 `drag` 回来。
- **浏览器预览里复现不出来**——没有 Electron 就没有拖拽区。这类问题只能在桌面端验证;
  在预览里反复"验证通过"只会把诊断带偏,我就是这么浪费了两轮。

## 11. pi 的凭据字段名不是 OAuth 规范里的那几个

`provider_quota` 六家解析器**全部**取不到令牌、UI 一律显示「尚未授权登录」,而档案明明是已授权的。
原因是取键取的是 `access_token` / `api_key`(OAuth / OpenAI 的习惯写法),而 pi 的 CredentialStore
存的是 `{type:"oauth", access, refresh, expires}` 与 `{type:"api_key", key}`。

- 读凭据一律经 `_TOKEN_KEYS`(已含两套写法),不要在新代码里再写一次字面量键名。
- `expires` 是**epoch 毫秒**,不是秒、也不是"还剩多少秒"。按秒比会让所有令牌看起来都过期了 55 年。
- 这类"字段名对不上"的故障**类型全绿、单测全绿**,因为两侧都在自说自话。判据只有一条:
  拿真实凭据跑一次。

## 12. 同一个常量在 sidecar 和后端各写了一份 — ✅ 已由契约钉住

四个回退常量在 `agent-sidecar/src/{pi,compaction}.ts` 与 `backend/app/domain/providers/model_limits.py`
各有一份:`FALLBACK_CONTEXT_WINDOW = 128000`、`LOCAL_FALLBACK_CONTEXT_WINDOW = 128000`
(本机/LAN 端点;2026-10-22 从 64K 调到 128K;固定开销仍受 `test_tool_definitions_budget` 的六成上限约束 —— 见 `test_tool_definitions_budget`)、`FALLBACK_MAX_OUTPUT_TOKENS = 4096`、`FALLBACK_REASONING_MAX_OUTPUT_TOKENS = 32768`,
以及 `CHARS_PER_TOKEN = 3.5`(`compaction.ts` ↔ `domain/context_meter.py`)。

不是疏忽:整理决策必须在 sidecar 里做(它才拿得到消息与 usage),而水位显示必须在后端算(前端只认
REST)。现在由 [`contracts/context-meter-cases.json`](../contracts/context-meter-cases.json) 说了算 ——
常量和两条回退公式(窗口按端点、输出额度按窗口与思考能力)都有语料,两侧各跑一遍。

**回退只是最后一手。** 真实上限的来源依次是:用户在模型设置里填的 → 供应商 `/models` 目录 →
`backend/app/domain/providers/model_limits.py` 里内置的查证表 → 上面那几个回退常量。内置表**只在后端**,
sidecar 拿到的是后端算好的数(见 `domain/providers/runtime.sidecar_provider`),所以它不进契约 ——
进契约的是两侧都要会算的那份回退。

内置表是**手写的查证结果**,没有上游会纠正它:改一条就更新模块头的来源与日期,
`backend/tests/test_model_limits.py` 盯着形状(小写键、无厂商前缀、向下取整到整千、输出不超窗口)。
表里记的是模型**能接受的最大值**;不填「最大输出 Token」时实际发出去的是
`OUTPUT_BUDGET_CAP = 65536` 封顶后的预算 —— 两个数在设置页分别显示,别把它们合成一个。

**前端曾是悄悄的第三份**:模型设置弹窗里写死 `FALLBACK_CONTEXT_WINDOW = 32000`,而远程端点运行时
用的是 128000 —— 用户看到「当前按 32000 使用」,请求却按 128000 发,于是「为什么输出额度只有
16,384」(= min(16384, 128000/4))从界面上根本推不出来。那一份已经删掉:生效值由接口下发
(`effective_context_window` / `effective_max_output_tokens`),界面只负责显示。

## 13. 视觉输入格式归一化 — ✅ 已收口(2026-08-31)

`analysis.service.analyze_asset` 原本会先用 `browser_compatible_image` 把 HEIC 等格式转成模型可消费的
JPEG；无限画布 `boards._look_at` 却直接读原文件，并把所有非 PNG 后缀标成 `image/jpeg`。因此同一张
HEIC 在素材分析入口能成功，在画布「看图」入口却以错误 MIME 和原始字节送给模型；WebP 也会被错误
标成 JPEG。

画布现已复用 `app.media.image_preview.browser_compatible_image`：

- HEIC/HEIF 等容器由随应用打包的 `pillow-heif/libheif` 解码，生成并缓存派生 JPEG，原件不动；
- JPEG/PNG/WebP/GIF/AVIF 保留原始字节并携带真实 MIME；
- 转换失败时只跳过这一份素材，与视频抽帧失败保持相同的尽力而为语义。

这个 Seam 有足够的 Depth：素材预览、缩略图、智能体附件、素材分析和无限画布都只学习一个 Interface，
格式支持的修改具有 Locality。前端凡是把图片交给 `<img>`、Canvas 或大图灯箱，都必须使用
`assetPreviewUrl`；`assetFileUrl` 只用于下载原件以及视频/音频播放。不能因为缩略图已经是 JPEG 就在点击
放大时切回原文件——HEIC 会在缩略图正常的同时于详情页破图。详情弹窗 DOM 回归钉住内联与放大两条路径，
画布回归测试钉住 HEIC 的真实 JPEG 字节和 MIME，以及 WebP 原字节与真实 MIME；素材分析已有独立 HEIC
回归。这里不能只检查“系统里有 ffmpeg”：Linux 发行版常裁掉 HEIC demuxer，二进制存在不代表具备该
能力。回归还会禁用 ffmpeg 路径，确保安装包使用自带解码器。图片数量、编码大小和视频输入仍由各传输
Adapter 按自身协议限制，不强行塞进格式归一化 Module。

## 14. `analyze_asset` 有两种调用身份，不能共用一套选模假设

普通 HTTP/MCP 请求与 AI Studio 工具回连虽然进入同一个路由，却不是同一种身份语义：

- 普通请求没有 `agent_session_id`，按素材分析配置选择 `direct` 模型；
- 智能体工具使用短期 service token，`AuthSession.agent_session_id` 是当前连接、模型、工作区与
  `analysis_video_mode` 的事实源；不能相信工具参数自报 profile/model/mode；
- 当前连接是 API Key 时走后端 `direct` Adapter；是订阅/OAuth 时走无工具、无记忆的 `gateway`，
  不需要也不允许用虚构的 `base_url` 修复；
- Gateway 只接受图片 block，不接受原生视频。`auto` / `frames` 发送均匀采样帧(传输层最多保留 8 张)
  与已有转写；显式 `native` 必须失败并建议抽帧，不能暗中换模式；
- sidecar 必须依据当前模型元数据接受视觉输入。模型不支持图片时明确失败，不能丢掉帧后只分析文字。

这里最危险的回归不是请求失败，而是**静默换模型**：工具身份丢失后回落到独立选模器，用户选 Kimi
却可能在另一连接上付费。回归测试至少要覆盖 session-bound OAuth 模型、视频帧确实进入 Gateway、
会话 mode 覆盖工具参数，以及 OAuth `native` 的明确错误。

## 15. 画布节点状态属于节点，不属于选中面板

图片/视频/便签/音频节点的提示词、模型、参数、引用素材与任务状态都落在 `BoardItem.form` /
`BoardItem.run`。选中面板只编辑这份数据，不能另存一份组件局部状态后在二次点击时重新推导；否则
占位文案会变化、失败节点会继续转圈、刷新后也无法恢复轮询。

服务端 `normalize_canvas` 负责旧字段迁移，`_keep_arrived_results` 负责在 stale autosave 晚到时保住
任务终态。改画布序列化或任务回执至少覆盖：失败立即停 loading、重新打开仍保留表单、成功/失败终态
不被旧快照覆盖、来源素材已删时创建任务前就给出明确错误。连线命中范围应覆盖可见 `+` 号，而不是只
覆盖 React Flow 默认的细边界。

状态视觉必须读统一的 `itemRunStatus`：idle 中性、queued 等待、running 动态主色、succeeded 成功色、
failed 错误色、cancelled 虚线弱化；即使节点已有旧产物，重跑失败也要在节点外壳上看得出来。表单的
“重置”有两层：产物版本变化后从 `BoardItem.form` 重新水合组件局部状态；成功后由领域层清空已消费的
一次性输入（prompt、手动引用素材），同时保留模型等稳定选择。失败/取消不能清空，拖动和逐字保存更
不能参与 reset key，否则会丢失光标和重试输入。便签写作也把 running/succeeded/failed 写进
`BoardItem.run`（经任务与回执，和生成同一套），不能只让提交按钮转圈。
正文中的 `@` 引用还要把 TipTap JSON 存进 `form.prompt_document`；`prompt` 只是模型所需纯文本，
`mentioned_asset_ids` 只说明引用了谁，两者都无法单独恢复 chip 在句子中的位置。
引用在文档结构中是不可拆的 `assetRef` 原子节点，视觉使用“小缩略图 + 素材名”的紧凑胶囊；不要把它
降级成普通文本，否则重新聚焦节点后会丢失素材身份与预览能力。
节点内的排队、运行和失败文案必须同时给内容 grid `min-w-0`、给文本 `overflow-wrap:anywhere`；供应商
错误常带连续 URL/请求 ID，只做 `line-clamp` 会裁高度，却不会阻止长 token 把内容盒撑出节点宽度。
画板视频时长的离散值和整数区间统一呈现为参数行 `Pick`：区间要展开 min..max 的每个整数，不能用原生
`number` spinner（视觉不统一），也不能只列端点（会丢掉区间中合法的时长）。
生成面板要给模型与参数留出稳定宽度；参数触发器不能参与 flex shrink，空间仍不足时让参数组换行，不能
把模型、画幅、分辨率、时长分别压成一串省略号。节点上方操作条与下方生成面板的控件密度应保持一致。
上下浮层到节点边框的距离统一读取 `BOARD_NODE_PANEL_OFFSET`；新增面板不能直接在 `NodeToolbar` 上写
`offset` 数字，否则上方操作条和下方表单会再次出现一边疏、一边密。

视频转 GIF 是另一条相同的数据归属规则：源视频只读，新 GIF 记录 `derived_from_asset_id` 与转换参数；
素材页右键和工作流节点必须汇到同一个领域函数，不能各自拼 ffmpeg 命令。

## 16. 弹窗宽度必须按“不可信长文本”设计

供应商错误常同时包含 URL、JSON、request id 与无空格错误码。普通中文句子能换行，不代表这些内容也
能换；只给段落 `break-words`，而 flex/grid 子项仍是默认 `min-width:auto`，弹窗一样会被 min-content
撑宽。

- `DialogContent` 的实际宽度必须限制在 `100vw - 2rem`，`ModalShell` 与滚动 body 都要 `min-w-0`，
  body 只允许纵向滚动。
- 业务弹窗采用与 Revornix 一致的三段结构：外壳 `overflow-hidden`，header/footer 分别
  `sticky top-0` / `sticky bottom-0` 且有与中段同源的半透明 `popover` 背景、backdrop blur 与
  分隔线，只有 body 滚动。body 的 `py-5`
  是焦点环安全区，不是可删的装饰间距；删成只有 `pb-*` 后，第一个输入框的蓝色顶边会再次被
  overflow 裁掉。实现统一落在 `components/app/modals.tsx`，业务弹窗不要各自拼结构。
- `CommandDialog` 虽然不使用业务三段式，外层也必须保持 `bg-popover/90 + backdrop-blur-xl`，内部
  `Command` 使用透明背景；否则内部的默认 `bg-popover` 会把外层透明度完全盖掉。录制器这类 footer
  左侧有说明、右侧有主按钮的弹窗，须在单个 `w-full` 包装层上显式设置 `items-center justify-between`，
  不能只依赖通用 footer 的右对齐。
- 展示服务端错误的正文使用 `whitespace-pre-wrap [overflow-wrap:anywhere]`：保留有意义的换行，同时
  允许长 URL/JSON 在任意位置折行。
- 事件时间线、子任务列表等嵌套 grid 的内容列必须是 `minmax(0,1fr)`，对应子项也要 `min-w-0`；只在
  最内层补断词规则无法修复父级固有宽度。

## 17. 生成描述符不能替未知模型猜能力

能力目录、Adapter、三个生成界面与 MCP 是一条契约链：

- `known_capabilities_for` 只给提交校验使用；精确查不到表示平台不知道，不能套用同 vendor 的第一项；
- `capabilities_for` 查不到模型时**不猜这个模型**，但也不再一律返回空集：请求是我们自己构造的，
  所以 Adapter 说得出自己发哪几项标量参数；那个面与模型名无关时（`surface_depends_on_model = False`）
  兜底就用它，**只给键、不声称任何取值范围**（ADR 0015）。面依赖模型的 Adapter 仍返回
  `parameter_keys: []`。前端必须分得清三种处境：“字段缺失的旧描述符”“明确为空”“有键但没人验证过取值”，
  最后一种要出声说出那几个键，而不是静默地什么都不摆；
- Adapter 只翻译已声明参数。新增 `request.parameters.get("x")` 时，必须同时声明 `x` 并让 UI/MCP
  能表达它；编辑专属等模式级参数在契约支持模式范围前不要伪装成全模型参数；
- `supports_audio` 只表示输出可能有声音，只有 `supports_generate_audio` / `boolean_parameters` 才能
  生成开关；枚举放 `parameter_choices`，分辨率限定时长放 `duration_by_resolution`；
- 外链和素材库文件是同一个领域角色，必填、上限、互斥和搭伴校验必须同时计数。

- 界面**不许替目录编值**：一个键出现、而取值清单没声明时，不要凭空造出 `1024x1024`、`720p`、
  `16:9`、`5 秒` 这类清单再把第一项当默认值 —— 那等于替这个端点作了它没做过的声明。没有可选值的
  键渲染成自由输入，不填就不发（`DURATION_UNSET`）。

回归至少运行 `test_generation_capability_contract.py`、`test_capabilities_match_reality.py`、
`test_adapters_read_only_declared_parameters.py`、`test_adapter_parameter_surface.py`
与前端 `generationCapabilities.test.ts`。供应商结果下载
必须走 `media_transfer`，不得复用携带 API 凭据的提交客户端去请求预签名对象存储地址。

## 18. 音色创建入口必须共享录音与弹窗生命周期

设置页“新建音色”和剪辑页“上传克隆”是同一个领域动作：两者都产生参考音频 `File` 并调用
`uploadVoice`，所以统一使用 `features/voice/VoiceCreationDialogs.tsx`。剪辑页“从说话人”需要项目素材和
Transcript，保留独立 `VoiceFromSpeakerDialog`，但不能退回侧栏内联表单；内联会改变列表与空状态高度，
也让窄侧栏同时承担表单布局。

麦克风只由 `useReferenceAudioRecorder` 持有。修改时至少验证：权限拒绝与录音器不可用文案不同；小于
有效阈值的空录音不覆盖已选文件；取消/关闭/卸载会停止所有 tracks；实际 MIME 决定文件扩展名；设置页
和剪辑页都能打开带 sticky footer 的同一上传/录制弹窗。“从说话人”弹窗还要验证素材切换后清空旧的
speaker，且没有 Transcript 时给出明确原因。

剪辑页的音色库区域必须由 `engine === "clone"` 整体守卫（标题、卡片、空状态、编辑表单、创建弹窗
一起控制），不能只隐藏选择框。远程引擎使用 `/api/tts/voices` 返回的供应商目录；回归测试需要覆盖从
本地克隆切到远程引擎后，本地音色库与创建动作全部消失。

能复刻的远程引擎（百炼 CosyVoice，`clones_voices`，ADR 0037）是例外的一半：带上 `workspace_id` 时，`/api/tts/voices`
在系统音色后面接一组 `cloned: true` 的配音库嗓子，下拉分「系统音色 / 我的克隆音色」两组；选了克隆的那一项，请求带 `voice_id`、
`engine_voice` 留空，默认值和按字幕文字替人挑发音人都只落在系统音色上（克隆音色要上传参考音频，得是人亲手点的）。
新入口要发这类请求时包一层 `withRemoteVoiceConsent`：后端回 409 `remote_voice_consent_required` 才弹确认框，
不同意时什么都不传、也不报错（`isConsentDeclined`）。上面那条守卫不变：音色库的管理区仍只在本地克隆下出现。

## 19. 供应商连接表单不能重新混入模型默认

`provider_profiles` 已没有 `default_model`；预设里 `storage=default_model` 仅用于创建连接时调用
`provider_models.upsert` 加入第一条模型记录。编辑弹窗必须通过 `fieldsForMode` 隐藏它，不能让用户误以为
改的是能力默认。真正的默认在 `provider_defaults`，真正的模型增删改在 `ProviderModelList`。

Endpoint 标签描述供应商连接协议，不描述用户碰巧从哪个能力分区打开弹窗。尤其百炼一条连接横跨
chat/image/video/tts，固定写“对话 Endpoint”会在 AI 视频页制造错误语义；应使用供应商级名称，并在
hint 说明各 Adapter 如何把兼容地址归一到原生 API 根。

## 20. 工作区智能体入口必须共享会话壳与布局语义

剪辑、笔记、工作流、创意画板、3D 场景和 ComfyUI 工作台的「助手」都渲染 `features/agent/CanvasAgentChat.tsx`。
这不是几个相似聊天框，而是同一个壳在各处的入口：只有 `place`(页面那一层 `useAgentPlace` 登记的地方,每一处各接各的对话,
见 ADR 0044 与 `features/agent/currentAgentSession.ts`)、`contextLine`、空态文案与输入示例不同。消息流、附件、
队列、确认卡、上下文水位、会话创建/删除/切换只能在共享壳里维护。

- 停靠态必须参与业务页 grid/flex 布局，是一列真实宽度；只有悬浮态可以 fixed overlay。否则剪辑页
  打开助手就会盖住监看器，且面板宽度变化无法被时间线布局感知。
- 左上角直接显示当前会话名称，由 `AgentSessionSwitcher` 提供搜索和切换。标题可省略，点击面保持
  扁平；不要恢复“AI 助手 + 带框下拉”两套并列标题。
- 切会话前必须中止旧 SSE、清空本地流态再写入 selection key；创建会话要先播种 React Query 缓存，
  否则列表重拉的空窗会回落到旧会话。
- 新的工作区入口只能传上下文并复用组件，不能复制 `CanvasAgentChat`。回归至少覆盖：当前标题、搜索、
  空结果、切换、中止旧流，以及 docked 根节点无外框且占据布局列。

## Verification rule

完整的门禁清单只有一份:README「测试与检查」那一段,和 CI(`.github/workflows/tests.yml`,五组并行(checks / frontend / backend / cloud / formats))跑的是同样的几步。
每个 slice 至少跑:

- `pnpm lint`(仓库根)**每次都跑** —— 它是 oxlint(frontend、website)加三处 ruff(backend、cloud、
  packages/mosael-formats),是 CI 的第一步。只跑 frontend 那半漏过 F401,CI 连红过三次
- `pnpm build:browser` when touching `electron/browser/**`
- `pnpm --dir frontend build && pnpm --dir frontend exec vitest run` when touching frontend(`build` = `tsc --noEmit` +
  vite build;整套 vitest 要跑满,`design/` 下的棘轮扫全仓)
- `cd backend && ./.venv/bin/python -m pytest -q` when touching backend — **跑满,别只跑相关文件**:
  测试间的隔离缺陷(线程写进正被重建的库、状态串台)只在满载和特定顺序下才现形,单文件全绿说明不了什么。
  它默认按核数并行(pyproject 的 addopts 带 `-n auto --dist worksteal`,pytest-xdist;16 核的 Mac 上两分多钟,串行二十分钟以上),
  每个 worker 一个自己的数据目录(`backend/tests/conftest.py`)。点名文件或某一条用例
  (`python -m pytest tests/test_x.py::test_y`)时不分发、在本进程里串行跑,`print` / `-s` / `--pdb` 照常;
  整套串行写 `-n 0`。**新写的测试不许依赖别的测试先跑过**:并行时同一个文件的用例会分到不同进程,
  进程级的「当前值」(语言、环境变量、模块里的缓存)由 conftest 每条还原,新加的那种要登记进
  `docs/PROCESS_STATE.md` 并加进还原名单
- `pnpm --dir agent-sidecar test:bundle` when touching sidecar deps or its build config
- `pnpm --dir website test && pnpm --dir website build` when touching 官网、文档或插件 README:
  每次推 main 的 CI 都跑这道门禁(`website test` 把文档正文和插件 README 都按页面那一套编译、渲染一遍,几秒钟;
  build 另外查 TypeScript、路由和服务端渲染),
  本地先跑可以在提交前发现 TypeScript、路由、MDX 与服务端渲染问题
- targeted browser smoke only when the change affects actual platform page driving
- **桌面端**(不是浏览器预览)when the change touches 拖拽区 / 无边框窗 / 内嵌浏览器 —— 见第 10 条
- **拿真实凭据跑一次** when the change touches 供应商凭据、令牌刷新或额度解析 —— 见第 11 条

## 11. 全仓架构审查(2026-09-18)

一次按「依赖方向 / 重复实现 / 巨型模块」扫过全仓的审查。十处已整改,记在这里是因为**每一条的
形状都会复发**,下次加功能时值得先对一眼:

- **规则跟着"事情"走,不跟着入口走。** 字幕配音的「原声怎么办」曾只长在工作流执行器里,于是
  剪辑台和智能体发起的配音选不了;「没点名就用默认模型」在三个入口各抄一份;定时任务的执行分派
  长在轮询循环里,而「立即运行」和 webhook 各拼各的(其中一条忘了查重入)。判据:**同一件事有
  第二个入口时,规则必须先收敛,再接入口。**
- **路由不是第二个领域层。** 画板的四个动作(生成/写字/念/截)整个写在路由里,连提示词拼装和
  素材摊平都在。现在在 `domain/boards/actions.py`,路由只认人、翻错误。后来(ADR 0021)四个动作
  又收成一张产出者注册表(`domain/boards/producers.py`),四条路由合成一条 `/run`。
  2026-10-28 同一形状又在两处找到并收掉:`routes/plugins.py` 的包列表 / 实例视图 / 市场条目组装
  进了 `domain/plugin_page.py`(和 `dashboard` 一样是一页的读模型,放进 `plugins/` 会和能力表成包级环),
  接入归属判定进了 `backend/app/domain/plugins/instances.py` 的 `owned`,调用记录进了 `backend/app/domain/plugins/invocations.py`;`routes/auth.py` 的
  认人、改资料、头像、改密码、部署管理员名单进了 `domain/accounts.py`。
- **私有名字不跨包借用**(`tests/test_private_names_stay_in_their_package.py`):被借的那一刻它就是
  一个没人承认的接口 —— 而四处里有三处借的其实是**放错了地方**的规则。
- **抄第二份就会漏掉修复。** 下载进度/就绪探测曾有三份实现,其中"探测代次"那个坑只修在一份上。
- **一个东西的知识摊在四处**:确认卡的每个工具曾要在权限表、校验链、摘要链、执行链各补一段;
  工作流节点的「后果落在哪」曾是与声明并列的两张表 —— 而插件节点(运行时才知道类型)就这么漏了。
  现在都是**声明的一格**。
- **前端底层不认识功能模块**(`design/layering.test.ts`);**接口路径只写在 `api/domains/*`**
  (`design/apiSeam.test.ts`,存量只减不增)。
