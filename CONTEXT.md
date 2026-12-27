# Mosael

本地优先的 AI 视频创作工作室(Electron 桌面应用)。这份文档定义架构讨论用的统一语言——
子系统文档见 docs/,决策记录见 docs/adr/。

## Language

### 命名

**Mosael**:
产品名,也是仓库名。一切对外可见处一律使用它——GitHub(`Alndaly/Mosael`,大小写敏感；
更新检查直连 GitHub API)、App 名、README、数据目录 `~/.mosael/`、主库 `mosael.db`
与打包二进制 `mosael-backend`。官网使用 `mosael.com`。

| | 规范名 |
| --- | --- |
| 环境变量前缀 | `MOSAEL_`(`config.ENV_PREFIX`) |
| preload 桥 | `window.mosaelDesktop` |
| 深链事件通道 | `mosael:open-*` |
| 浏览器分区前缀 | `mosael` |
| 工具通道 | `GET /api/agent/tools` / `POST /api/agent/tools/{name}`(进程内,无 stdio MCP) |

### 进程与协议

**事实源(后端)**:
FastAPI 后端(127.0.0.1:8800),持有全部持久状态;前端、发布执行器、sidecar 都只是它的客户端。
_Avoid_: 服务端(团队模式语境除外)、server

**卫星进程**:
由壳或后端拉起、经显式协议与后端通信的独立进程(发布执行器 / agent sidecar / ASR·TTS 解释器 / ffmpeg / 插件 / 飞书 bot)。
_Avoid_: 微服务

**worker 协议**:
拉取式任务执行契约:claim(CAS 原子认领)→ report(富状态回报)→ heartbeat;后端从不反向连接 worker。
_Avoid_: 推送、回调、消息队列

**执行模式**:
job kind 的属性,决定由谁执行:`in_process`(守护线程,进程死任务亡)或 `external`(worker 协议驱动,跨重启存活)。声明权在各领域(`register_external_kind`),读取权在任务总线。

### 任务总线

**任务总线**:
`jobs` + `task_events` 两张表加 `app/domain/jobs/__init__.py` 的接口;一切耗时操作收敛为 job。
_Avoid_: 队列服务、调度中心

**派发(dispatch)**:
`dispatch_job`:领域描述「怎么跑」,总线决定「由谁跑」。

**准入槽**:
按 kind 的信号量并发上限(render 2 / ASR 1 / TTS 1 / 插件工具调用 4),防单机 OOM;external 模式下等价于 worker 侧并发容量。

**远端回执(remote task)**:
一个已经提交给供应商的异步生成任务的轮询路径,存在 `Job.payload.remote_task`。从提交那一刻起它在花钱;
有回执的任务重启后**接着取**(取回 / resume),不再提交。见 [ADR-0019](docs/adr/0019-paid-remote-work-is-never-abandoned.md)。
_Avoid_: 超时(对付费的远端工作,我们这边没有"等太久"这回事)、重新发起

### 工作流

**工作流 vs 服务器上的工作流(工作流库)**:
「工作流」单说指 **Mosael 自己的 DAG**:节点、边、引擎、修订、运行(`domain/workflows/`)。插件那台服务器(ComfyUI)上存着的
`.json` 是**另一样东西** —— 由认领 `workflow_library` 能力的插件管,宿主这一侧在 `domain/server_workflows.py`(ADR 0035),
界面上叫「工作流库」。它能被当成一个生成模型、也能被一个工作流节点调用,但它不是 Mosael 的工作流。
_Avoid_: 把宿主模块再叫回 `workflow_library`(和 `workflows/` 只差一个词,读的人会 import 错);在说服务器上那张图时
只说「工作流」;改掉能力 id `workflow_library`(那是插件清单里的契约,不是模块名)

**节点注册表(NODE_TYPES)**:
节点的元数据接缝:驱动校验、画布 UI、智能体提示。

`video_to_gif` 是派生素材节点：输入视频 id，输出新的 GIF id；实现委托 `domain/assets/video_gif.py`，
绝不原地覆盖来源视频。

**执行器注册表(executors/)**:
节点的行为接缝:每种节点类型一个执行器适配器,签名 `handler(db, workflow, config) -> dict`。与 NODE_TYPES 一一对应(锁步测试钉死)。

**引擎(engine.py)**:
纯 DAG 调度器:拓扑、并行、条件路由、取消边界、事件与进度。对具体领域零 import。
建任务前的图校验、插件可运行性、花费担保在 `workflows/readiness.py`;运行收尾的计费与失败通知在 `workflows/settlement.py`。

**工作流修订(WorkflowRevision)**:
工作流图的不可变持久快照。`Workflow.graph/revision/graph_hash` 只是最新修订的当前投影；创建、
画布保存、导入、智能体修改与恢复都经 `domain/workflows/revisions.py` 的统一 Interface 追加修订，
相同内容不增版。恢复旧版会产生新修订，不改写历史；一次执行在入队时绑定 revision id 与 hash，
之后的画布编辑不能改变已排队任务。
_Avoid_: 直接给 `Workflow.graph` 赋值；用本地撤销栈冒充持久版本；执行线程启动后再读取当前图

**模板版本(template_version)**:
官方模板定义自身的演进版本，位于 `graph.meta`，只记录副本来源；它与用户工作流修订是两条轴，
模板升级不会覆盖用户副本，用户每次保存也不会改写模板版本。
_Avoid_: 把模板版本当用户修订号；让官方模板更新静默覆盖已添加的工作流

**代码节点隔离**:
`code` 是普通的工作流内容,写入只需 `edit`;安全性由 `app/domain/sandbox`
的执行隔离保证,不靠把节点归给特权角色。执行器默认无网络、不继承后端环境变量、
限制写盘/内存/时长;当前平台没有可验证的隔离后端时**拒绝执行**(fail closed)。
_Avoid_: 恢复 `PRIVILEGED_NODE_TYPES` / `ensure_graph_node_privileges`;没有隔离时回落到普通子进程执行

### 剪辑

**一次手势 = 一条操作**:
撤销的粒度必须与用户感知的动作对齐。多选后的删除/移动/改文案等批量动作,一律做成**一个**
`SequenceOperation`(`*_batch` 系列),而不是循环调用单片段操作——后者会让删 5 段要按 5 次 ⌘Z。
批量操作**先全量校验再落库**:一个非法就整批不落,不留下改了一半的时间线。
_Avoid_: 前端 `for (const id of ids) await 单个操作(...)`;把顺序依赖(如波纹删除要从后往前)留在前端

### 协作

**画板修订(Board revision)**:
`Board.revision` 是无限画布当前投影的乐观并发令牌，不是历史快照编号。客户端每次写入携带
`base_revision`，服务端以条件 UPDATE 原子认领并递增；内容未变化不递增。冲突返回 409 和当前
修订，客户端重新载入当前投影，不得用一份过期的完整 canvas 静默覆盖队友或异步任务的结果。
`base_revision` 必填(存画布、在画板上跑产出者都是)。

**笔记的版本号与保存序号(Note revision / save_seq)**:
两件事，两个数。`Note.revision` 是**版本号**:版本记录里的「版本 N」,来源、画板文档格、`&revision=N` 引用链接钉住的
都是它。`Note.save_seq` 是**保存序号**:笔记的乐观并发令牌，每次写入都 +1;保存、恢复、彻底删除都带
`base_save_seq` 做条件写，对不上就 409。追加不带(见 `domain/notes.append_note`)。
一版记的是**正文**(标题、正文、来源);收藏、回收站、标签、主题、所属项目是属性，改它们不开新版，恢复也不动它们。
连续的手动编辑在存储上合成一版：同一个人、相邻都是编辑器里的保存、停笔不到 5 分钟、这一版从开始写起不到 30 分钟，
自动保存就改写最新那一版(版本号不动);否则开新的一版。只有最新那一版会被改写(见 `domain/notes/history`)。
_Avoid_: 拿版本号做并发判断(`base_revision`)—— 那会逼着每次保存都开一版

**产出者(Producer)**:
画板上「一格里能产出东西」的那件事由谁来做 —— 生成、写字、念出来、截一段是四个内置产出者
(`domain/boards/producers`,ADR 0021)。每个产出者声明能挂的格子种类(hosts)、要的权限、有无花钱
或对外的副作用(effects)和自己的表单;一格的产出者写在它的 `form.producer` 上,面板照它挂。
画板上的一切产出都走 `producers.run` / `POST /api/boards/{id}/run` 这一个入口。
产出者 `node:<节点类型>` 跑一个工作流节点 —— 这个人自己接的插件工具,或声明了 `surfaces: [..., "board"]` 的
内置节点。**画板上只放内容变换**(`boards/transforms`,ADR 0021 修订):吃画板上的素材 / 文字 / 3D 场景或凭空产出
素材,交出素材或点名落板的文字,不是流程 / 数据 / 知识库节点,必填字段创作者填得了;流程控制和数据搬运归工作流。
插件工具用**点运行的人自己的连接**。

**能力(Ability)**:
内容格自己会做的事(ADR 0025 修订「能力住在内容格上」)—— 音频 / 视频格会转写、分离人声、降噪,视频格会转 GIF,
便签 / 文档会翻译,插件工具按它吃什么内容挂在那几种格子上(`role: "ability"`,从字段声明推)。**宿主那一格的内容
就是它的输入**(`host_fields`),设置按产出者存在宿主的 `form.abilities` 上,这一轮是哪一项记在 `run.ability`,产出
新建成宿主右边的一列、连线。选中一格,操作条上一排图标就是它的能力;点一项,它的面板挂在格子下面。凭空按参数出素材
的插件工具不是能力,是**空格子的一种填法**(`role: "slot"`,和配音 / 生成一起在空槽的切换里)。智能体用
`set_form`(带 producer)在宿主上写设置、`run_board_item`(带 producer)替人点运行:只读的直接跑,花钱或对外的
出确认卡,用批准者自己的连接。
_Avoid_: 按 item 种类猜该挂哪块面板;为某一种产出单开路由或请求体;把产出者当成 item 种类;
在画板那边另列一张「能上画板的节点」清单(声明在 NODE_TYPES 上);把流程控制、数据搬运、调用工作流放上画板
(画板是「想法摊开,边看边做」,工作流是「做一次,跑无数次」);再放一格单独的「工具格」去处理另一格的内容
(同一件事的两半 —— 它是那一格的能力)

**画板的撤销步(Board undo step)**:
画板上撤销的一步 = 人做的一件事(和剪辑的「一次手势 = 一条操作」同一条)。拖着、拉着大小、在框里打字时不记,松手 / 离开
才记;不是人做的变化(媒体校正宽高比、面板补齐的默认值、服务端纠正回来的运行态)并进当前这一份。**在画布上点的一次运行
是一步**:它落下的占位和产出不管什么时候到都算在这一步里,撤它就把这一轮放上画布的东西整份拿下来(素材、笔记还在各自的库里),
重做放回;还在跑的那一轮撤不动(ADR 0025「修订:一次运行是撤销里的一步」)。不是这一摞里哪一步引起的服务端落下(智能体加的、
别处点的运行交回的)撤不掉。
_Avoid_: 运行不进撤销栈、落下的格子一律补回(⌘Z 落到运行之前那一步上,撤掉的是别的);把一次自动校正、一次服务端纠正记成一步;
撤销一次运行时删掉素材或停掉任务

**活动事件(Activity event)**:
工作区级、追加写、不可变的协作审计投影。产品领域通过 `domain/collaboration.record_activity`
发布，事件保留 `actor_id` 并在读取时解析显示名；已有 WorkflowRevision.created_by、
SequenceOperation.actor_id、Job.created_by 投影进同一事件流。领域历史仍是各自复现/撤销的事实源，
Activity 不替代它们。

**评论 / 提及 / 审阅(Comment / Mention / Review)**:
都绑定 `(workspace_id, subject_type, subject_id)`，当前支持 board/workflow/sequence/asset。评论是
协作事实；提及是评论与成员的关系，并借站内通知投递；审阅有 pending → approved / changes_requested /
cancelled 的显式生命周期。通知只是送达机制，不是评论或审阅的事实源。
_Avoid_: 把评论塞进画布 JSON；把通知当审计历史；仅在前端判断谁能作出审阅决定

### 渲染

**画笔**:
把时间线在某一刻画成一张画面的那份代码:选层(`sceneLayersAt`)、摆位和调色(`paintScene`、`gradeShader`)、画字(`TextLook`)。
只有一份,在前端;监视器和成片都用它。
_Avoid_: 在后端再画一遍画面(见 [ADR-0132](docs/adr/0132-the-film-is-drawn-by-the-preview-painter.md))

**导出页**:
`film-export.html`:后端起的无头 Chromium 打开它,用画笔逐帧画成片。取当前帧、智能体看画面和量版面也走它。

**备料**:
导出前给导出页准备素材:每段只搬用到的那一截,浏览器解得开的原样搬,解不开的转一遍(`backend/app/media/film/footage.py`)。

**契约语料**钉死。
_Avoid_: 说「合并成一个渲染器」(见 [ADR-0004](docs/adr/0004-preview-export-parity-by-contract.md))

**契约语料**:
`contracts/*.json`:语言中立、由多侧测试各跑一遍的可执行规约。改语义**先改语料**,看两侧一起红,
再改实现——反过来做就把语料降级成实现的复读机。
_Avoid_: 当成文档、当成 fixture、先改实现后补语料

### 数据

**数据归属**:
每张表归一个领域模块所有,行创建只发生在拥有方(`app/domain/ownership.py`);跨领域需要新行时调用拥有方的领域函数。ORM / schema / 前端 client 可以按领域切片以获得 locality，但切片是实现细节；`app.db.models` / `app.api.schemas` / `@/api/client` 是统一装配入口。

**归属棘轮**:
`tests/test_data_ownership_ratchet.py`:存量越界冻结在 allowlist 只减不增;新增越界与修复后未删条目都会失败。

**中间产物(素材)**:
某道工序**逐条**做出来、只为拼成它的最终产物的那些素材:逐句配音的一句(`dub_line`)、对口型的一块(`lipsync_chunk`)。
素材行上 `assets.intermediate` 记着是哪一种(空串 = 素材库里的正常素材,取值见 `domain/assets/intermediates`),由做零件的那道
工序在登记时说。素材库、挑素材的弹窗、剪辑台素材池、智能体的 `list_assets` 默认不列;时间线和工序照常按 id 用它;素材页
筛选条上按下去看。见 ADR 0036。
_Avoid_: 靠名字(「· 配音」)、`source` 或 media_info 里的标记去猜一份素材是不是零件;为了让素材库清爽把它删掉(时间线还在用)

**表结构演进**:
运行时**不跑迁移框架**。`init_db()` = `create_all`(新装机建全表)+ 一串 `_migrate_*`(已装机补差)。
改表 = 改该领域的 `model_slices/*.py`(尚未切片的表仍在 `models.py`) **且** 加一个 `_migrate_*`,
少一步就是「新装机好、老用户崩」。
`test/bundle.smoke.mjs` 会拿 `test/upgrade_db_fixture.py` 生成的旧库启动真正的打包 Electron,同时验证
冻结后端升级、health、renderer 加载与升级后数据,不是只检查产物存在。
_Avoid_: 说「加个 Alembic 迁移」——那套已随漂移移除

**迁移退休判据**:
一个 `_migrate_*` 的引入时间**早于最早仍支持的 Release** 时即可删除(它只服务从未公开的 dev 库)。
晚于的必须留着——那是真实用户的升级路径。删错=用户打开看到空工作室。
**v3.3.0** 最早支持 **v2.17.4**，两者相隔 8 个稳定 Release。版本门槛以 `backend/app/db/support_window.py` 的 `OLDEST_SUPPORTED_RELEASE` 为准。
每次发版都要保持“最早支持与最新公开版相差不超过 8 个版本”,同步 Release Notes、
`docs/adr/0006-migrate-instead-of-branching.md` 与 `test/upgrade_db_fixture.py`。
_Avoid_: 凭「看起来很旧」删迁移;凭本机没有该目录就断定没人有

**用量台账**:
`provider_usage_events` + `provider_pricing_rules` 两张表加 `app/domain/usage.py` 的接口;记录 AI 对话、图片/视频/音频生成、嵌入等供应商调用的可审计事实。调用方只上报 provider/model/capability/operation/units/raw_usage/duration,价格估算与幂等写入收敛在台账模块。
`provider` 是**连接的厂商**(vendor,价目规则按它配),不是更细的引擎 id:百炼一条连接下的 qwen-tts 和 CosyVoice 都记 `alibaba`。
_Avoid_: 把费用写进 `task_events`、把供应商账单逻辑散落在各 adapter、用 toast 文案替代可查询的成本事实;记账时把引擎 id(`alibaba-cosyvoice`)当 provider —— 价目规则永远对不上,账上全是「未定价」

### 智能体

**工具注册表**:
`backend/app/agent_tools/`(按族分模块,登记进 `domain/agent/tools/catalog`)是唯一工具定义处;`/api/agent/tools` manifest 派生它,所有 runtime(pi sidecar / 飞书)从 manifest 生成工具,不再手写第二份。

**确认门控**:
变更工具的属性(manifest 的 `confirmation: true`):调用只创建待确认卡,用户批准后才执行;sidecar 对此类工具统一阻塞轮询。
_Avoid_: 按工具名硬编码确认逻辑

**上下文预算**:
一次对话还能塞多少 token,由**模型的上下文窗口**决定(模型行的 `context_window` → 目录 → 双档回退:
云端 128K,本机/LAN 128K(本机档 2026-10-22 从 64K 调上来),由 `fallback_context_window` 按 base_url 判定)。
每轮重发的工具定义加系统提示本身就 ≈32.5K,它们合计不得超过回退窗口的六成(`test_tool_definitions_budget`)。
估算锚定在**最后一条带 usage 的助手消息**(供应商回的真实 input+output),此后的新消息按
`CHARS_PER_TOKEN = 3.5` 估。sidecar(`compaction.ts`)与后端(`domain/context_meter.py`)各有一份实现,
**回退值与估算规则必须逐字一致**——不一致时用户看到的水位和真正触发压缩的时机会对不上。
_Avoid_: 按消息条数判断"聊得够久了";把 `maxTokens` 当上下文窗口

**上下文整理(compaction)**:
超过窗口的 `COMPACT_RATIO = 0.8` 时,把早期对话交给模型摘要、保留最近 `KEEP_RECENT = 8` 条。
切点**必须回退到一条 user 消息**,否则会留下没有对应 tool_call 的孤儿 tool_result。摘要失败时
降级为截断,但**仍然如实回报**发生了什么——静默降级会让用户以为上下文还在。发生在**两轮之间**,
不在 `transformContext`(那个在工具循环里每次 LLM 调用都跑)。
_Avoid_: 压缩=丢最老的 N 条;失败了不说

**思考档位**:
会话级设置(off / low / medium / high),决定**我们是否主动向供应商要**思考内容。
「关闭」不等于模型不思考——k3、DeepSeek reasoner 这类模型无论如何都会回思考,照常解析、照常显示。
与模型设置里的「推理模型」是两件事:后者只决定拿到思考内容后**怎么解析**。
_Avoid_: 把 off 理解成"屏蔽思考显示"

**子智能体(子代理)**:
主智能体经 `run_subagent` 派出的**同进程**调查代理:只拿只读工具,中间过程留在它自己那里,
父模型只收结论——它解决的是**上下文**问题,不是算力问题。派发默认**不阻塞**:立即返回
`subagent_id`,等不等由主智能体自己决定(`wait_subagents`);没等的报告在回合收尾统一送达,
决不丢(sidecar 是回合级进程,这轮不送就没了)。存档进工具结果的 `details.subagent`(UI 用),
**不进 content**。UI 上它是一段会话,与主对话同一套渲染。
_Avoid_: 给子智能体写权限;把报告塞进 content;轮中 steering 注入完成通知(有竞态)

**智能体互通(@ 通知)**:
一个会话的智能体给另一个会话发消息(`notify_agent_session`),走 `/messages` 原有语义:
闲则立即开新一轮、忙则排队。发起方身份取自令牌(`_SESSION_ID`),来源是结构化字段
`origin_session_id`(自动命名跳过、前端画徽章)。
_Avoid_: 用参数转述发起方;靠信封文案字符串匹配判断来源

### 供应商

**连接(ProviderProfile)**:
一个端点 + 一份凭据 + 一种鉴权方式(api_key / oauth)。**不是模型**——它下面可以有任意多个模型。
_Avoid_: `profile.default_model`(已删,是"一档案一模型"时代的字段);拿模型名当档案名建一堆档案

**模型(ProviderModel)**:
连接下的一行,是**产出类型**与运行时参数的**唯一挂载点**:`capability_ids`(留空回落 vendor 预设)、
`context_window`、`reasoning` / `vision` / `reasoning_effort` / `developer_role`。
拥有方是 `backend/app/domain/providers/models.py`,建行只经 `upsert`。
运行时参数**只下发用户显式设过的键**——`None` 与"显式设成 false"在下游行为不同。
_Avoid_: 把能力挂在连接上(同一端点常常既有对话模型也有生图模型)

**产出类型(output kind)**:
一个**模型**产出什么:chat / image / video / audio / tts / podcast 六种,存在 `ProviderModel.capability_ids`
(列名是历史叫法,它说的就是产出类型)。它回答「这个模型能拿来做什么」,**不是**宿主能力。
_Avoid_: 把产出类型叫「能力」而不加限定 —— 宿主能力也叫能力,见文末 Flagged ambiguities

**宿主能力(Capability)**:
宿主要办成的**一件事**:配音(speech)、转写、翻译、降噪、人声分离、文档解析、素材外链……
登记在 `backend/app/domain/capabilities/__init__.py`,候选 = 宿主内置实现(`builtin:` 前缀)+ 这个人自己的、声明了它的插件连接。
一件事可以由不同产出类型的模型办成,也可以根本不经模型(本机 ffmpeg 降噪)。
_Avoid_: 用宿主能力名去查模型的 `capability_ids`(配音是 `speech`,模型那边是 `tts`,两者不是同一张表)

**能力默认(ProviderDefault)**:
每种**产出类型**(chat / image / video / audio / podcast)指向**一行模型**,不是一个档案。
只认这个人显式设的那一行;没有或指向失效就返回未配置,不替他静默挑别的模型。
**tts 没有这一格**:念字的模型是**音色选择**的一部分(`VoiceRef.model`,ADR 0087 §4)。

**执行面(execution surface)**:
能力回答“模型会什么”,执行面回答“这次调用经哪个 Adapter”。`agent` 走 pi Agent Adapter,API Key 与 OAuth
订阅都能用;`direct` 走后端 OpenAI-compatible Adapter,只认有 `base_url`、**不由 pi 承载**的 API Key 连接;`gateway` 走
sidecar 的**无工具、无记忆单次补全** Adapter,只给**由 pi 原生 Provider 承载**的连接:已登录的 OAuth 订阅,以及预设点名了
`pi_provider` 的 API Key 连接(Google Gemini —— 它的原生协议要在多轮工具调用里回传思考签名,OpenAI 兼容层做不到;
判据是 `presets.served_by_pi`,看预设不看鉴权方式)。画板写作、工作流 LLM 选择
`automation` 集合(=`direct` + `gateway`),运行时按连接是否由 pi 承载分派;无限画布与工作流 LLM 共用这条
无状态 Interface,但工作流节点目前只组装文本消息。普通 HTTP 调用的素材分析仍独立选一个 `direct`
模型;AI Studio 的 `analyze_asset` 工具调用则从短期服务令牌绑定的 `agent_session_id` 解析当前连接与模型，
API Key 走 `direct`、OAuth 走 `gateway`。图片直接送视觉输入；视频在 Gateway 上用采样帧 + 已有转写，
因为 pi 的单次补全协议没有原生 video block；用户强制 `native` 时明确失败，不暗中改模式。包括 Gemini
原生视频分支在内，不存在 `gpt-4o-mini` 或其他硬编码模型回退。Gateway 沿用短期服务令牌与凭据租约做刷新，
不监听端口、不向浏览器返回 OAuth Token。支持视觉的智能体可直接接收当前消息图片;Gateway 协议也支持
图片 data URI。视频/音频和已有素材按调用方走采样帧、转写或 `analyze_asset`。
_Avoid_: 用 capability 代替执行通道;把 OAuth Token 或任意供应商地址暴露成通用反向代理

**vendor 预设**:
`backend/app/domain/providers/presets.py` 声明某个 vendor 支持哪些能力、设置页要收集哪些 `fields`、支持哪些鉴权方式。
前端只渲染后端声明的 `fields`,不硬编码通用凭据模型。它是**兜底**:模型行没写能力时按它回落。
_Avoid_: 仅凭 vendor 文案推断能力

**Provider Adapter 结构**:
`app/ai/providers/contracts/` 按能力定义生成与语音 Interface；`adapters/` 按连接协议组织具体
Implementation。目录先表达企业/平台归属，再按真正独立的产品协议族分层，最后才按能力拆文件；
`registry.py` 是内置 Adapter 的唯一装配入口，重复 `(vendor, kind)` 或语音引擎 id 在启动时失败；
`app.ai.providers` 是领域 Module 使用的稳定公共 Interface。企业归属与协议边界是两层信息：例如
`bytedance/ark/{image,video}` 与 `bytedance/volcano/{speech,podcast}` 同属字节跳动，但凭据、控制台、
端点和协议不可互换，所以仍是两套 Adapter，持久化 vendor id 也不因目录重排而改变。
阿里云三类能力共享百炼 DashScope 产品协议，归在 `alibaba/dashscope/{image,video,speech}`。
_Avoid_: `providers/image/<vendor>.py` 式纯能力目录；一个供应商一个巨型文件；领域 Module 直接选择具体 Adapter

**Evolink 平台 Adapter**:
`ai/providers/adapters/evolink/generation.py` 按一份平台协议承载图像与视频生成,上游引擎由模型 id 区分,不是每个引擎再写
一份 Adapter。Seedance 2.5 连**模式**也在模型 id 里(`-text-to-video` / `-image-to-video` /
`-reference-to-video` / `-video-edit` / `-video-extend` 是五个 id),描述符按 id 各给一份而不是加模式
开关。网关按图片的**张数与位置**认帧(1 张 = 首帧,2 张 = 首+尾),单独的尾帧会被当成首帧;编辑/续写
的 `video_urls` 第一位永远是被处理的那段。本地引用素材先传 Files API(图片做浏览器归一化,视频/音频
原样),任务走 `/v1/images|videos/generations` + `/v1/tasks/{id}`,限时结果立即落回本地素材库。
它与各家原生 Adapter 并列,不复用 OAuth Gateway,也不在本地承诺绕过上游内容审核。

**生成能力契约**:
`domain/generation_catalog/__init__.py` 只按精确 `(vendor, model, kind)` 返回能力；未知/手填模型保留提示词
提交，但 `parameter_keys=[]`，不会继承同供应商第一款型号，也不会伪造 1024、720p、5 秒等默认值。
描述符同时表达布尔参数、供应商枚举、特殊时长与“分辨率 → 合法时长”组合，AI 工作台、无限画布、
工作流和 MCP 共用。Adapter 只读取已声明参数并翻译字段名；外链素材与素材库文件使用同一角色语义。
供应商结果与远程输入统一经 `ai/providers/media_transfer.py`：预签名地址不携带 API 凭据、跨源跳转
主动丢弃受信头、流式下载经 `.part` 原子落盘。

**生成参数模板(GenerationCapabilityProfile)**:
用户对某条连接后端点能力的可复用声明，只归该连接且只服务 image 或 video 一种 kind。它补充静态
目录装不下的私有别名和中转差异；保存时验证结构与 Adapter 能消费的参数名，但不冒充供应商已验证事实。

**生成参数声明(GenerationCapabilityDeclaration)**:
一行模型在一种 kind 下“参数契约从哪里来”的选择，按 `(provider_model_id, kind)` 唯一；可指向内置
目录契约或同连接的生成参数模板。没有声明行表示跟随精确目录。解析、可选项与任务提交统一经过
`domain/generation/resolution.py`，调用身份是 `(provider_profile_id, model)`。
_Avoid_: 用一个 ref 同时描述图片与视频；由画板/工作流/MCP 各自拼契约；只凭 `(vendor, model)` 随机选连接

**插件生成连接**:
认领了 `generation` 宿主能力的插件实例,在生成域里的样子就是一条普通**连接**:`provider_profiles.plugin_instance_id`
指向它(级联删),厂商 `plugin:<包 id>`;插件报来的模型清单缓存成 `source = "plugin"` 的模型行,每行自带能力描述
(`declared_capabilities`,宿主词汇以外的参数进 `parameter_schema`)。适配器由注册表的动态来源给出,一次生成是对插件
那个工具的一次流式调用(进度、回执、取消文件)。设置页里只读,改动回插件页。ComfyUI 是随应用发的第一个(ADR 0020)。
_Avoid_: 在生成链路里写 `if 是插件`;在设置页改插件建出来的连接;把 ComfyUI 当内置供应商

**念字引擎(speech engine)**:
「用谁来念」的那个实现:Edge、OpenAI、百炼 qwen-tts、CosyVoice、火山、ElevenLabs、MiniMax、硅基流动、本机克隆、本机预置音色 Qwen3-TTS CustomVoice,以及声明了 `speech` 的插件连接。
它是配音这项**宿主能力**的候选,id 形如 `builtin:edge`。**引擎 ≠ vendor ≠ 连接**:百炼一条连接下有两个引擎(qwen-tts、
CosyVoice),Edge 和本机引擎不要连接。远端引擎在契约上声明目录信息(ADR 0086)。
_Avoid_: 把引擎 id 当 vendor id 去找连接(经 `connection_vendor_for_speech_engine`)

**音色(voice)**:
引擎念字时用的那把嗓子。四个来源:引擎**内置**的、按**账号**现拉的(火山)、本机引擎**预置**的(Qwen3-TTS CustomVoice)、
配音库里的**克隆音色**。音色可能只对某几个模型有效(百炼按模型给;复刻出的音色绑死在建它的模型上)。
_Avoid_: 把音色当成一个与模型无关的字符串

**音色选项(VoiceOption)**:
目录里列出的一项音色:id、名字、来源,以及语言、性别、风格、适用的模型(ADR 0087)。供应商私有的附加信息放在不透明的
`extra` 里,只有那一家 Adapter 解释。

**音色目录(VoiceCatalog)**:
回答「这个引擎、这个模型下有哪些音色」的契约。内置、账号、预置三种来源都实现它;克隆音色是领域数据,由领域层并进同一份清单(ADR 0087)。

**音色选择(VoiceRef)**:
「选了哪把嗓子」的**唯一形状**:引擎 + 音色(引擎音色 id 或克隆音色 id,二者取一)+ 模型 + 连接 + 不透明 `extra`。
部署默认、智能体朗读偏好、人物资产、合成请求、创作页的语音记录都存它(工作流节点、画板条目、智能体卡第 3 步跟上);
写入时照**音色目录**校验并补齐(`engine_catalog.check_voice`:属不属于引擎、适不适用模型,`extra` 由目录带上),
合成前只查不花钱的那几样(`voice_for_synthesis`)(ADR 0087)。语速不在其中 —— 那是念法,不是嗓子。
本机克隆使用 `builtin:clone`，`model` 存放本机引擎及可选权重。Qwen3-TTS Base 的 0.6B 用 `qwen-clone`，1.7B 用 `qwen-clone-1.7b`，F5-TTS 用 `f5-tts` 或 `f5-tts/fr` 等。
Qwen3-TTS CustomVoice 走独立的 `builtin:qwentts` 引擎和预置音色目录。
_Avoid_: 各处各存一套 `engine` / `engine_voice` / `engine_model` / `voice_id` 列;把火山的资源族这类单家字段做成公共列

**克隆音色(Voice)与远端副本(VoiceEnrollment)**:
克隆音色 = 本机的一段参考音频 + 文字 + 授权声明,归工作区,是这把嗓子**唯一的来源**。远端副本 = 它复刻到某家账号、某个模型上的一份,
丢了随时可从本机重建(ADR 0037)。

**订阅额度**:
`backend/app/domain/providers/quota.py`,六家(anthropic / codex / openrouter / kimi / xai / copilot)各一个解析器。
**只在用户点击时查**——这些端点都不是官方承诺的公开接口,定时轮询既容易撞限流,也会在对方改接口后
变成后台里一直失败的任务。查不到不抛 5xx:"这家不支持"和"这次没查成"是两种正常结果。

**AI 调用重试**:
`core/http_retry.RetryingClient`(httpx.Client 子类,在 `send()` 里对 429/5xx/RequestError 指数退避重试)。
它是**所有** AI 出站调用的统一入口(21 个模块直接 import),不是对话专属——生图、生视频、TTS、向量化同样会遇到限流。
_Avoid_: 在某一条调用路径里手写重试循环

## Relationships

- 一个 **job** 属于一种 kind;kind 有且只有一个**执行模式**
- **引擎**只认**执行器注册表**;**执行器注册表**与**节点注册表**一一对应
- **卫星进程**经 **worker 协议**(external 类)或 stdio/subprocess(共生类)与**事实源**通信
- 每张表有且只有一个**数据归属**领域;**归属棘轮**守护它
- **用量台账**从任务总线、智能体、生成执行器接收事实,不反向决定业务是否成功
- 一个**连接**有 0..n 个**模型**;**能力默认**指向一行**模型**;**vendor 预设**只在模型没声明产出类型时兜底
- **宿主能力**由候选(内置实现 / 插件连接)办成;配音的候选是**念字引擎**,它的默认是一个**音色选择**,不是一个提供方
- 一个**念字引擎**经**音色目录**列出**音色选项**;用户的选择存成**音色选择**;**克隆音色**在可复刻的引擎上以**远端副本**出现
- 能力的实际 HTTP/SDK 差异由 Adapter 接缝与**执行面**负责,不由**连接**或**模型**表达
- **上下文预算**由所选**模型**的窗口决定;超过阈值触发**上下文整理**;**思考档位**是会话属性,与模型无关

## Example dialogue

> **Dev:**「我要加一种『视频翻译』节点,改哪里?」
> **架构:**「**节点注册表**加元数据,**执行器注册表**加一个执行器文件——**引擎**不动。如果它耗时,内部建 job 走**任务总线**;将来想让翻译跑在 GPU 机器上,把它的 kind 注册成 external **执行模式**就行,worker 经 **worker 协议**认领,领域代码不改。」

## Flagged ambiguities

- 「worker」曾同时指发布执行器与任意后台线程——现约定:**worker** 专指经 worker 协议认领任务的外部进程;进程内的叫守护线程/执行器。
- 「注册表」需带限定词:**节点注册表**(元数据)/ **执行器注册表**(行为)/ **工具注册表**(智能体)/ 平台注册表(发布)。
- 「能力」有两个意思 —— 现约定:模型产出什么叫**产出类型**(`ProviderModel.capability_ids`,chat / image / video / audio / tts / podcast);
  宿主要办成的一件事叫**宿主能力**(`domain/capabilities` 的 `Capability`,speech / translate / denoise……)。二者在语音上撞得最凶:
  产出类型叫 `tts`,宿主能力叫 `speech`。说「能力」时带上限定词。
- 「音色」曾同时指引擎音色 id、克隆音色的 `voices.id`、火山资源族与音色的组合 —— 现约定:一个**音色选项**是目录里的一项,
  一个**音色选择**是存下来的那一份(ADR 0087)。
- 「供应商」在 UI 里指**连接**(设置页那一行),在讨论 vendor 支持什么时指**vendor 预设**。谈架构时用**连接** / **模型** / **vendor 预设**三个词,别用「档案」——它此前既指供应商档案又指浏览器档案(`BrowserProfile`),而后者才是「档案」的正主。
