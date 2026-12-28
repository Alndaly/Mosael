# 架构

全局一张图:[architecture/mosael-architecture.html](architecture/mosael-architecture.html)(可交互,双击用浏览器打开)。
源是同目录的 `mosael-architecture.json`(Archify 规格,组件挂着仓库里的出处);进程或通信方式变了先改它,再重新生成 HTML。

## 三段自举:App 启动时发生了什么

`open "Mosael.app"` 一条命令背后是三件事,顺序由 `electron/main.cjs` 编排:

1. **拉起后端** — spawn 打包的 `mosael-backend` 二进制(开发模式则是 `uvicorn`),轮询 `/api/health` 等它就绪:只要进程还活着就一直等(冷启动 / 迁移可能要几分钟),只有进程退出才算没起来;冒烟跑例外 120s。
   默认端口 8800 已有服务时，打包版只复用健康、应用名为 `mosael`、版本和数据目录标识都匹配的后端。开发模式只检查健康状态，见 [启动参数](../electron/main.cjs#L947)和[复用判定](../electron/backend-lifecycle.cjs#L35)。
   与正式版同开时用 [`pnpm dev:isolated`](../scripts/dev-isolated.mjs)，默认用 `~/.mosael-dev`、后端端口 8801 和独立的 Electron 会话。Vite 仍用 5173。普通 `pnpm dev` 不提供这套隔离。
2. **开窗加载前端** — 打包版 `loadFile(frontend/dist/index.html)`,开发版 `loadURL(localhost:5173)`。
   hash 路由(`#/editor?p=<id>`)——因为 `file://` 下 path 路由不可用。
3. **启动发布执行器** — `browser.bundle.cjs` 里的 worker 开始轮询后端认领发布任务(见 [PUBLISHING.md](PUBLISHING.md))。

后端是**唯一事实源**。前端和发布执行器都只是它的客户端——这也是为什么发布执行器能在 App 重启后接着干活。

### 从窗口加载到工作区就绪

Electron 在 `did-finish-load` 后即可交付系统请求，此时用户可能还没登录。
[前端入口](../frontend/src/app/main.tsx) 在渲染前调用 [installDesktopInbox](../frontend/src/lib/deepLink.ts)，
按到达顺序暂存文件和普通导航链接。工作台挂载后取走待处理请求，此后直接接收新请求。已取走的请求不会随工作台重新挂载而再次投递。
邀请链接由 [inviteLinks](../frontend/src/lib/inviteLinks.ts) 单独处理，避免加入工作区后又被同一条链接导航一次。

[WorkspaceGate](../frontend/src/app/App.tsx) 等待工作区查询和待兑现的邀请。首次查询失败时显示错误和重试入口，
刷新失败时保留已有的工作区。只有成功读到空列表且没有正在处理的邀请时，才引导用户创建第一个工作区。

## Chrome Side Panel 扩展：受认证的外部客户端

`browser-extension/` 是独立分发的 Chrome MV3 客户端，不进 Electron 安装包。点击工具栏图标由
`chrome.sidePanel` 打开原生侧栏；`page-bridge` 在站点主世界读取 YouTube / B 站自己的播放器与字幕
对象，其他 HTTP(S) 页面走通用 HTML5 播放器适配；隔离世界里的 `content` 只转发数据、从多个候选中
选择真正可见且可播放的 `<video>`、执行词/句级时间跳转与视频像素截帧，`sidepanel` 负责 UI 与
Mosael API。网页中没有可见注入节点，也没有悬浮层。

侧栏本身是 React 19 入口 `sidepanel.tsx`，表单与交互控件只经扩展自己的 `components/ui/`（Radix /
shadcn）暴露，布局使用 Tailwind v4 utility；`styles.css` 只保留 Tailwind 入口、产品色 token 与基础层，
不回到按 DOM id 维护手写样式。Chrome `_locales` 负责扩展名称、描述与工具栏标题；运行中 UI 字典由
`i18n.ts` 管理，支持跟随浏览器或固定简中 / English，选择保存在 `chrome.storage.local`。

扩展复用公开 API：`/api/translate`、`/api/assets/url-support`、`/api/assets/import-url`、
`/api/assets/{id}/transcribe`、`/api/jobs/{id}`、`/api/assets/{id}/transcript`、
`/api/assets/transcript-by-source`、`/api/assets/import` 与 `/api/browser/profiles`，
所以双语回退、无字幕自动转写、已生成逐字稿恢复、
工作区权限、后台任务和素材入库仍走原来的事实源。它用 `/api/auth/login` 换取独立 `AuthSession`，
只把会话保存到 `chrome.storage.local`，不保存密码；后端 CORS 仅额外接受形如
`chrome-extension://[a-p]{32}` 的真实扩展 Origin，接口本身仍逐条认证和鉴权。

扩展故意不申请 `cookies` 权限：Chrome Cookie 不会被导出到后端。用户可在侧栏选择 Mosael
已经管理的浏览器池档案；下载任务只把 `profile_id` 交给后端，由既有浏览器池复用档案 Cookie 与代理。
前端先用 DOM 判断是否有可操作播放器，再用 `/api/assets/url-support` 查询当前安装的 yt-dlp extractor；
因此「后端可导入/转写」与「页面可跳转/截帧」是独立能力，不能用站点域名枚举混为一个布尔值。截帧优先对 origin-clean 的
`<video>` 直接 `drawImage`，保留媒体固有分辨率且不含 HTML 控件；跨域媒体污染 Canvas 时，隔离世界
临时隐藏覆盖在视频矩形上的页面元素和原生 controls，等两个 animation frame 后再由侧栏
`captureVisibleTab` 裁切，最终无论哪条路径都只入库视频画面。

## 后端:领域内核 + 薄路由

`backend/app/domain/` 是真正的内核,`api/routes/` 只做 HTTP 转译与鉴权。

| 领域 | 职责 |
| --- | --- |
| `sequences/` | 剪辑内核:insert/move/trim/delete/split/cut-range 等操作,每次操作校验不变量并落 `sequence_operations` + `sequence_revisions`。撤销/重做拆成两层 —— `history.py` 只管队列(往回找该撤销的那一条、能不能重做),**怎么撤销**在 `undo/` 注册表里按操作类型成对登记(逆向 + 正向),`UNDOABLE_KINDS` 由注册表派生而非手写。新增一种操作 = 记录它 + 登记一对逆操作,`tests/test_undo_registry.py` 守着这个配对 |
| `render.py` | 序列 → RenderPlan(纯函数)→ ffmpeg 执行导出 |
| `transcripts/` | 逐字稿:ASR 导入、token 级编辑、投影到时间线(删句 = 剪源区间) |
| `workflows/` | DAG 工作流:节点注册表(元数据)+ `executors/` 执行器注册表(行为)+ 统一并行调度引擎(`execute_graph`);新增节点 = 元数据 + 一个执行器文件,引擎不动。**嵌套**:`subgraph`(内嵌可复用子图)、`call_workflow`(调另一工作流当子流程,子 job 收纳 + 级联取消 + 防递归/过深)、`output`(声明工作流输出契约);子图与循环体都跑在同一套引擎上(并行/条件一致)。**引用即依赖**(`reference_dependencies`):节点 `{{…}}` 引用了谁就等谁落定,拓扑排序、环路校验、调度共用这一份 —— 此前只有被规范化成数据边的引用(顶层字段、两段路径)才排先后,`{{分镜.json.shots}}` 或循环 `inputs` 里的引用可能在上游跑完前被读成空值 |
| `publish/` | 发布:平台注册表(**只有需要登录态的真平台**)、任务队列、worker 协议;账号即挂平台的浏览器档案(`profile_id`)。执行器侧另有**平台契约 / 浮层策略 / 判定原语**(`electron/browser/publish/platformContracts.ts`、`overlays.ts`、`verify.ts`),见 [ADR 0080](adr/0080-publish-automation-contract-and-pipeline.md) |
| `browser/` | 浏览器池 / 持久登录:`BrowserProfile`(可复用登录身份 = 持久分区 + 代理 + 元数据)统一发布账号与通用档案;会话受**租约**(一档案一时刻一会话)。RPA 节点 / 智能体 / 手动会话都经「入队动作 + 执行器回报」桥驱动 Electron 里的浏览器 |
| `scheduler/` | 触发器(manual/interval/daily/weekly/webhook)→ 触发工作流。webhook 凭任务级密钥触发,同一把密钥还能查那次运行的进度、取消它(`api/routes/hooks`),密钥由服务端独管、可重置。启用着的任务一定跑得起来(`ensure_runnable`):绑的工作流删了,任务随即停用。注意:桌面端关掉进程后端就停了,所以定时任务依赖应用常驻(见「系统能力层」) |
| `agent/` | 智能体会话:pi Agent Adapter(主循环 `host` 只认 `turn_runtime.TurnRuntime` 这道缝,真实实现是 pi sidecar `PiSidecarRuntime`,测试换成 `tests/turn_runtime_fake`)+ sidecar 流式协议 + 会话/记忆 + 工具循环 + 子智能体。**记忆**是每轮都在的短约定(`memory.py`,封顶);**技能**是按需读的做法(`skills/`,[ADR-0040](adr/0040-agent-skills.md)):开放的 SKILL.md 文件夹,内置的在 `builtin_skills/`、工作区的在 `<数据目录>/skills/<工作区>/`、插件带的在包里的 `skills/`,启用与来源记在 `agent_skills` 表;系统提示里只有名字和一句说明(封顶、顺序固定),全文经只读工具 `use_skill` / `read_skill_file` 读,输入框的「/」把全文挂到这一轮;「命令」就是技能的两个字段([ADR-0126](adr/0126-agent-runtime-depth.md) 决定 4):正文的 `$ARGUMENTS` 换成「/技能」后面那段话(输入框算好随消息带 `skill_arguments`),`disable-model-invocation` 的只能由人点名、不进模型的目录;导入的技能是不可信指令,不改确认卡和权限档,脚本不执行。插件清单里给外部智能体看的工具目录叫**工具集**(`toolsets.py`、`/api/agent/toolsets`),和技能是两件事 |
| `voices/`(配 `ai/runtime/`) | 语音:音色库与克隆、字幕配音(`subtitle_dub.py`)、TTS 设置的数据库那一侧(`tts_settings.py`);ASR / TTS 的引擎目录、worker 与守护进程在 `ai/runtime/`。**语言能力挂在权重上而不是引擎上**(`ai/runtime/f5_models.py` 是那张表,也由它回答「这份文本本地克隆念不念得了」;`ai/runtime/tts_language.py` 只认书写系统)。**一把嗓子还能复刻到远端引擎**(`remote.py`,[ADR-0037](adr/0037-cosyvoice-remote-voice-clone.md)):副本按账号(连接 + 钥匙主人)和模型挂在嗓子下面(`voice_enrollments`),`speak_to_file` 在合成前把 `voice_id` 解析成远端副本 —— 没有就建、远端没了重建一次;上传前要这个账号点过头(409 `remote_voice_consent_required`),删嗓子先删远端。「这次合成走哪条连接、哪个模型」只在 `target.py` 算一处 |
| `generation/`(配 `generation_catalog/`) | 文生图/视频。**参数描述符(`generation_catalog/`,纯静态,供应商与资产库也查它,所以不在生成包里)是唯一事实源** —— 界面按它渲染控件、智能体按它知道能给什么、提交按它校验(五条路都汇到 `create_generation_job`,漏拦的后果不是报错:供应商可能默默忽略,于是要的 10 秒跑出默认的 5 秒)。描述符只按精确 `(vendor, model, kind)` 匹配，**查不到时不猜这个模型**(同系列不同型号的时长、角色、枚举经常不同)。但「不猜模型」不等于「什么都不知道」:请求是我们自己构造的,Adapter 说得出自己发哪几项标量参数(`parameter_surface`),那个面与模型名无关时兜底就用它 —— **只给键、不声称取值范围**;面依赖模型时才是空参数表。用户还可以给自己那条连接写一份参数组,在模型行上按 kind 指过去(见 [ADR-0015](adr/0015-generation-parameters-come-from-the-adapter.md))。布尔、枚举、特殊时长和分辨率-时长组合也属于这份契约。输入素材**带角色**,不靠位置 —— 各家接口本来就有 role,而扁平列表表达不了。角色分**三条互不相通的路**:首尾帧(决定成片的第一格和最后一格)、参考素材(参考图/视频/音频,一帧都不出现在成片里,只影响风格与主体)、视频输入(`source_video` 是被编辑的那一段、`first_clip` 是被续写的那一段、`driving_audio` 驱动口型与卡点)。素材之间的规矩全由描述符声明:份数上限 `source_limits`、槽位按顺序叫什么 `source_labels`(插件给的,三处界面把第 i 个名字标在第 i 格上)、互斥组 `exclusive_source_groups`、必填 `requires_source`、搭伴 `requires_companion`、参考图下限 `min_reference_images`、跟着素材变的时长上限 `conditional_max_duration_seconds`。首尾帧在请求体里放哪也由描述符说(`frame_fields`:缺省按位置进 `image_urls`,`start_end` 是两个单独的字段),提交时记进生成记录、由运行器交给适配器 —— 适配器不按模型名猜形状,目录不认识的模型一律走缺省。数字来自各家接口自己的报错,不是文档里的建议值;角色的名字和给智能体的说明也在这里(`SOURCE_ROLE_LABELS` / `SOURCE_ROLE_HELP`),**只此一份** |
| `translate.py` | 文本翻译:Google 免费端点 + 走工作区模型的 LLM 两条路,字幕面板与工作流节点共用 |
| `assets/from_url.py`(配 `media/ytdlp.py`) | 从链接导入素材:先探清单再下选中的几条,音频/视频与画质上限在下载前定;需要登录的站点**借浏览器池档案的 cookie**(经既有动作队列问 Electron 要),入库仍走 `register_file_asset` |
| `assets/trim.py` | 截一段存成新素材:画板的「剪一段」和工作流的「截取片段」节点共用。 |
| `assets/video_gif.py`(配 `media/video_gif.py`) | 视频转 GIF:领域层排任务并登记派生素材,媒体层只负责 ffmpeg 转码。来源关系只写到新 GIF 的 `media_info`,原视频字节与记录都不改;素材页右键与工作流节点共用这一条路径 |
| `assets/listing.py`(配 `assets/intermediates.py`) | 素材列表:按游标一页页给(排序键 + id 做游标,翻到一半有人导入也不重复不漏),种类 / 来源 / 搜索 / 标签 / 排序都在服务端做,只带卡片字段(`AssetCardOut`);页签数字另取 facets,剪辑台按时间线取完整字段。**中间产物**(`assets/intermediates.py`:逐句配音的一句、对口型的一块)由做零件的那道工序在登记时说,列表、挑素材的弹窗、剪辑台素材池、智能体 `list_assets` 默认不列([ADR-0036](adr/0036-intermediate-assets-stay-out-of-the-library.md)) |
| `assets/web_capture.py` / `assets/web_download.py` | 浏览器会话交来的东西入库:顶栏截屏、采集图片、下载视频(`POST /api/assets/capture`,看文件头只收图片)和网页里点的下载(`/api/assets/web-download`,只收素材库认得的类型);出处记在 `media_info`(来源页、标题、截取时间、哪种截法),不冒充 `source_url`。自动化里触发的下载和「浏览器·截图」经执行器的产物入口(`/api/browser/worker/actions/{id}/artifact`,带那条动作的租约令牌)入库,出处另记运行和节点 |
| `model_library/` / `server_workflows.py` | 两项**目录类能力**的宿主一侧([ADR-0034](adr/0034-model-library.md)、[ADR-0035](adr/0035-workflow-library.md)):按 `op` 问认领它的插件工具,规整回答(路径、图摘要、预览地址都先过一遍)、补上「Mosael 里谁在用它」(引用表的 `generation_model`);下载模型、装节点包是能取消的后台任务,写操作一律不覆盖、撞名 409 带建议名,改成了让这个连接的目录重拉。唯一的例外是应用表单([ADR-0038](adr/0038-comfyui-workbench.md) §2)的 `annotate`:只改工作流里 `mosael` 那几处标记、带着读到时的改动时间覆盖写,在这之间被改过回 409 `stale`。ComfyUI 工作台(ADR-0038 §3、§6)在这里多四个口子,都不写那台机器上的文件:画布上那张图的应用表单(`app/live`)、写进画布要改的标记(`app/marks`)、选中节点那一格的模型目录(`model-library/node-folders`),和跑画布上的图(`run`:建一个普通的生成任务,图放在任务载荷的 `workbench_graph` 里交给插件,不进生成参数,任务出口不带它) |
| `plugins/` | 插件:子进程执行 + 权限门 + MCP 暴露;市场索引与安装(`registry.py`)、文件双向搬运(`artifacts.py` 交出 / `inputs.py` 收下)、跨调用状态(`state.py`)。**不认识素材库** —— `media_bridge.py` 只定义来源与落点的契约,由 `domain/assets/plugin_bridge` 在组装根登记(同 jobs 不认识智能体) |
| `core/outbound_guard.py`(配 `core/outbound_proxy.py`) | **后端出站的唯一一道检查**:后端发出去的每一个请求、每一跳都过它,装在发请求的那一层 —— httpx 的请求经 `RetryingClient` 缺省带着的传输层,不经 httpx 的(yt-dlp、websocket、远程 MCP)经本进程里的守卫代理;智能体对话进程自己连供应商,地址在交给它之前查。规则按地址的出处分:**别人给的**(工作流、智能体、模板、从链接导入、生成参数里的链接)哪种部署都只许去公网;**部署配的**(内置服务、连接里填的地址、这些服务回给我们去取的)桌面版照连,多人共用的部署里同样只许去公网。内网地址由部署管理员放行(`DeploymentConfig.outbound_allowlist`,管理 → 部署设置 → 内网访问)。插件子进程自己的联网不经它 |
| `core/abort.py` | 取消的**作用域**:`dispatch_job` 给每个进程内任务建一个 `AbortScope`(登记成任务的「子进程」,取消及其级联经 `kill_job_child` 调到它),随上下文变量带进节点线程池。`AbortableClient`(`RetryingClient` 和出站检查的 `send` 都建在它上面)在作用域里记下自己建的每条连接,取消时 `shutdown(SHUT_RDWR)` —— 阻塞的读当场醒来,之后不再发新请求、不再重试 |
| `core/pip_install.py` | **通往 pip 的唯一一道门**(声音克隆 / 转写共用)。带上管理页「引擎」里那个下载源镜像、`--prefer-binary`(挡的是"为了新版本号去本机编译 Rust")、够用的超时重试;失败时挑出 pip 自己的结论行而不是取输出尾巴,并把完整输出落盘 |
| `core/run_log.py` | 子进程的完整输出落盘(`~/.mosael/logs/`)。装依赖、下权重两条路共用 —— 界面只放一句话,而排查要全文,此前全文哪儿都没有 |
| `core/text.blame_line` | 从子进程输出里挑出**说明失败原因**的那一行。**不取最后一行**:那常常是收尾提示、分隔线,或者一根 tqdm 进度条(这个坑踩过三次,判据因此收在一处) |
| `ai/runtime/remote_size.py` | 问下载源要**实际的**文件大小(HuggingFace `?blobs=true` / ModelScope `/repo/files?Recursive=True`),按这次真正要取的文件算而不是整仓。问不到就退回目录里的估算**并说出它是估算** |
| `billing/` | 用量台账:按服务商回报的用量 / 扣费记账,失败没回报的记 0,免费的(Edge 配音)记 0 且标 `free`、不进花费汇总;**记账的 `provider` 是连接的厂商**(价目规则按它配):语音合成记 `connection_vendor_for_speech_engine(engine)`,百炼一条连接下的 qwen-tts 和 CosyVoice 都记 `alibaba` —— 此前 CosyVoice 记成引擎 id `alibaba-cosyvoice`,永远对不上价,老账当年由迁移 `migrate-speech-usage-follows-todays-booking` 改过来(该迁移现已随支持窗口退休);复刻音色记一笔免费的 `tts / enroll_voice`([ADR-0037](adr/0037-cosyvoice-remote-voice-clone.md));回包里的用量另作核对(`ReportedUsage.observed`),对不上只记日志和依据不改账。没给 `job_id` 的调用挂在当前正在执行的任务上,`run_costs` 顺着 `parent_job_id` 把一次工作流运行的整棵任务树按币种加起来,记进运行结果 |
| `jobs/` | **任务总线**:所有后台工作(导出/转写/生成/工作流/发布)统一为 `jobs` + `task_events`;终态时按 payload 里的 `receipt` 回执给发起方(监听状态变化,不认某个函数 —— 各处写法不一) |
| `accounts.py` / `members.py` / `usernames.py` | **账号**和**工作区成员**分开:`accounts` 管一个人的账号行从建出来到删掉(注册与第三方登录建号同一个 `create_account`、认人、资料与头像、改密与重置、删号、部署管理员名单与授予);`members` 管谁在哪个工作区、怎么被邀请进来(邀请链接、按用户名邀请、角色、移出、最后一个所有者不变量、删工作区);用户名怎么规整在叶子 `usernames` 里,两边都用它。`accounts` 依赖 `members`(建号时用邀请码、删号时处理独占的工作区),反过来不行 |
| `notifications.py` | 站内通知:按用户投递,团队模式扇出给工作区成员 |

### 依赖方向:一个环都不许有,延迟导入也不行

`backend/tests/test_import_layering.py` 把**函数内的延迟导入也算上**:模块之间、领域包之间都不许成环。
延迟导入只是把环藏到了导入期之外,两个模块照样互相认识。曾经冻结过 31 个模块和 14 个包,每一处都是职责放错了层,
拆法只有两种:

- **该住在下层的东西挪下去**:静态生成目录(`domain/generation_catalog/`)、授权声明词表(`domain/consent.py`)、
  节点连接预算(`workflows/node_budget.py`)、F5 权重的挑法(`ai/runtime/f5_models.weights_for`)、
  随包插件目录与安装分开(`backend/app/domain/plugins/bundled.py` / `bundled_install.py`)。
- **下层替上层做事的,在下层开一道缝,由组装根 `app.main._wire_seams` 接上**:

| 缝 | 下层只声明 | 上层登记 |
| --- | --- | --- |
| `assets.deletion.add_guard` / `on_deleting` | 删素材前的拦截(抛 `AssetNotDeletable`)与善后 | 发布(还在发的不删)、资产库(摘掉参考图) |
| `assets.importer.on_imported` | 有字节的素材入库之后接着做的事 | 文档的本地解析 |
| `plugins.instances.on_tools_stale` | 启用 / 换服务器 / 换出站路线后重拉 MCP 工具清单 | `plugins.tools.pull_tools_quietly` |
| `workflows.graph_runner.use` | 容器类执行器(循环体、子图、调用工作流)回头跑图 | 引擎在模块末尾自己登记 |

**依赖写在模块开头**(`tests/test_imports_live_at_the_top.py`,只减不增):环没了之后,函数里的 `from app.… import`
不再有理由存在,统一挪到顶部 —— 读一个模块的开头就知道它认识谁。测试会打补丁的名字按属性取(顶部 `from app.x import y`,
调用处 `y.名字`),补丁打在定义处一个地方就够;其余名字直接导入。留在函数里的只有组装根、命令行、底层(`core/`、`db/`)
分层允许的反向依赖,以及挪上去会改写意思的少数几处。**名字只从定义它的模块导入**(`tests/test_imports_come_from_where_names_live.py`):
不转出、不借道,装配入口只有 `app.db.models`、`app.api.schemas`、`app.ai.providers` 三个。

用例也按「做的是哪一域的事」放:看图分析、拆镜头在 `analysis/use_cases.py`,转写在 `voices/use_cases.py`,
资产的补画 / 表情 / 说话在 `workflows/entity_drawing.py`(跑的是工作流节点)—— 闸都是素材 / 资产自己的那一道,
只是入口不放在被读的那一层。

### 任务总线是枢纽

任何耗时操作都建一个 `job`,前端任务中心只认 `jobs` + `task_events`,不关心是谁在干活。这让"取消任务"能有统一语义:
`cancel_job()` 把 job 落终态,工作流引擎**在每个节点边界重读 job 状态**决定是否停下;节点里正在等的出站请求
(大模型、配音、翻译、HTTP)由 `core/abort` 当场断开,子进程(ffmpeg、插件、订阅授权的 sidecar)经 `kill_job_child` 掐掉,
浏览器动作的脚本求值和导航和中止开关赛跑 —— 所以不必等那一步自己答完;子工作流经父子 job 链随父级级联取消。
取消之后才失败的节点按「已取消」记,一步失败时已落定的产物照样进任务结果(`GraphRun`)。事件统一经 `emit_job_event()` 发,
TaskEvent 行只在总线创建。

每种 kind 有一个**执行模式**:`in_process`(默认,守护线程)或 `external`(外部 worker 经
`/api/jobs/worker/*` 的 claim/report 协议认领,跨后端重启存活——发布器同款模式的推广,
见 [ADR-0002](adr/0002-claim-report-worker-protocol.md))。`MOSAEL_EXTERNAL_JOB_KINDS=render`
即可把渲染交给独立 worker 机器,领域代码不改。

**任务的归属与播报**([ADR-0018](adr/0018-job-ownership-and-announcements.md)):

- `dispatch_job` 在它起的线程里把"当前父任务"设成这个任务,于是执行体里建的任务(字幕配音
  逐句的合成、导出收尾排的预览代理)都是它的子任务,取消会一并级联。两档:工作流引擎和调度器
  是**严格**的(父任务已结束就拒绝派生);执行体自己是**派生**的(父任务刚落终态也照样挂上)。
- 每种任务在界面上的样子在 `domain/jobs/catalog.py` 声明一次:名字、做完要不要说
  (`always` / `failures` / `never`)、可能改动的资源、在哪一页看它的记录;`GET /api/jobs/kinds`
  发给前端。前端只补图标和"资源 → 缓存键"两张表(`components/jobs/jobKinds.tsx`)。
  `create_job` 用到的每个种类都得在目录里、每个种类都得有图标,都有测试守着。
- **只有任务中心播报**:它按目录给顶层任务弹提示、发系统通知、刷新改动过的数据。发起任务的
  组件只说"排上了"。站内通知(铃铛)不变。

**付过钱的远端工作不会被我们放弃**([ADR-0019](adr/0019-paid-remote-work-is-never-abandoned.md)):
提交给供应商之后,只有两种结束方式 —— 远端给出终态,或者用户取消。

- 回执在开始等的那一刻落库:`poll_until_ready`(七家异步适配器唯一共同经过的轮询循环)把轮询路径
  报给运行器装的 `RemoteTaskWatch`,运行器写进 `Job.payload.remote_task`。
- 提交和取回是两步:每家异步适配器实现 `resume(poll_path, …)`(`generate` = 提交 + 这一半)并声明
  `supports_resume`;漏了的会被棘轮拦下。
- 后端重启时,有回执的生成任务**接着取**(`jobs.register_resumer`),不再判"中断,请重新发起" ——
  照那句话做就是再付一次;开发时 `--reload` 每改一行代码就是一次重启。
- 轮询上限 6 小时,只防"供应商永远不回话";`wait_for_job` 没有自己的超时(取消会级联到子孙任务)。
- 循环一项失败后不再开始新的迭代(停止信号在失败的那个线程里立起来),失败全部报出来。

**失败原因只有认得出的才当 key**(`core/i18n.is_message_key`):任务消息和工作流错误都接受"key 或
一句现成的话",判断只在这一处。认不出的原样显示、不当模板填、不当 key 落库 —— 此前一句带 JSON
花括号的 LLM 报错被截成 80 字存进 `error_key`,读的时候拿它当模板 format,一条坏行把整个执行历史
接口打成 500,面板上看起来就是"一次都没跑过"。读取端不为改正之前的旧行留分支:迁移
`_migrate_job_keys_are_keys` 把库里不是 key 的清掉(每次启动都跑,不变式是 key ∈ 文案表 ∪ {""})。

### 社区:老的社区服务已删除,现在只有 Mosael Cloud(ADR 0039)

旧的社区服务(`community/`,ADR 0026)连同它的 `deploy/community/` 在 2026-10-21 整体删掉了 ——
它给的是"账号 + 提交审核 + 画板分享"一整套,而产品现在用的是 **Mosael Cloud**(`cloud/`,ADR 0039):
账号、插件 / 工作流 / 画板的分享与浏览、评论点赞收藏、通知。**官网和桌面端都只跟 Cloud 通信**,
仓库里不再有第二套账号或第二套分享模型。桌面端接入当年那批列和表,当年由迁移
`_migrate_drop_the_community_integration` 删过(现已随支持窗口退休);社区那侧的会话与设备授权随之作废。

### 资产库(ADR 0027)

**资产**(`domain/entities`,表 `entities` + `entity_references`)是「一个有名字的东西」—— 人物 / 场景 / 道具;
**素材**(`assets`)是文件。资产只引用素材(参考图带角度 `role` 和先后 `position`),不复制;资产归**工作区**,不挂项目。
种类的专有字段收在 `attributes` 里、按种类白名单校验(`entities/catalog.normalize_attributes`),指向的音色 / 3D 场景 /
3D 模型要在同一个工作区;真人的授权声明由服务端记下声明人和时间。角度、种类、授权选项的名字只在后端文案表里
(`GET /api/entities/catalog` 按请求语言发出),界面不另抄。

- **删除**:删资产不删素材,有变体要显式带上 `with_variants`;删素材时 `domain/assets/deletion` 先调
  `entities.forget_asset` 摘掉引用、在资产的 `lost_references` 上记一笔「少了哪一张」,资产本身不动。
- **`@资产` 汇进生成漏斗**:`create_generation_job` 收 `entity_ids`,在校验之前调 `entities/mentions.attach_entities`
  —— 提示词描述拼进提示词,参考图按先后(三视图 > 正面 > 全身 > 其余)轮流挑,能挂几张只听描述符
  (`source_limits.reference_image`、`exclusive_source_groups`,查不到不挂),挂不下的写进 `request.entities` 回执。
  五个入口(AI 工作台、画板、工作流 `ai_generate` 的 `entity_ids`、智能体、定时任务)走的都是这一处。
  可灵这类「先建主体再引用」的模型由描述符的 `reference_subjects` 说;每个资产的那几张带同一个 `subject`,适配器按
  `contracts/generation.subject_groups` 分组、每组建一个主体,名字仍按内容哈希算(`kling/elements`),不存映射表。
- **画板的资产格**(`kind: "entity"`,字段 `entity_id`):连进生成格时 `boards/actions.upstream_entities` 按连线把它并进
  `entity_ids`,和正文里 `@` 的是同一个参数;新引入的资产格要在本工作区,已在板上的不再校验。能力(补全多角度、
  生成表情)是 ADR 0027 的阶段 4,到时照内容格能力的做法挂在它身上。

### 创意画板:生成能力的第五个入口

画板(`domain/boards`)是一张无限画布,上面摆的是便签、图片、视频、音频、文档引用、3D 场景引用和分组框。它**不自己
实现生成** —— 出图出片汇进 `create_generation_job` 那条漏斗(前四个入口:AI 工作台、定时任务、
工作流节点、智能体),于是描述符校验、能力探测、计量记账、任务中心全都白拿。

画板上能产出东西的动作是一张**产出者注册表**(`domain/boards/producers`,ADR 0021):每个产出者
声明能挂在哪种格子上、要什么权限、有没有花钱或对外的副作用、收什么表单(在领域里用 pydantic 校验),
入口只有 `producers.run`(路由 `POST /api/boards/{id}/run`)。一格的产出者写在它的 `form.producer`
上,前端照它挂面板(`boardItemState.producerOf` → `boardComposers.BUILTIN_COMPOSERS`),不按种类猜。
内置产出者背后是几条路,因为它们本来就不是一回事:

| 动作 | 走哪条 | 同步还是任务 |
| --- | --- | --- |
| 出图 / 出片 | `create_generation_job` | 任务 + 回执 |
| 写 / 改文案 | `ai_chat.chat`(与工作流 LLM 共用单次补全 Interface;智能体走 pi Agent Adapter) | 同步,几秒就回 |
| 文案转音频 | `start_synthesis`(TTS 不是「生成」能力,选的是音色) | 任务 + 回执 |
| 剪一段 | 一次 ffmpeg,`register_file_asset` 登记成新素材 | 任务 + 回执 |
| 跑一个节点(`node:*`:一格的能力、空格子上的生成器;3D 场景格渲白模同路) | `workflows.executors.get_executor`,作用域是 `BoardScope`(`boards/tools`) | `board_run` 任务 + 回执 |

**画板上没有单独的工具格**(ADR 0025 修订「能力住在内容格上」)。把内容变成新内容的节点是**内容格自己的能力**:
音频 / 视频格会转写、分离人声、降噪,视频格会转 GIF,便签 / 文档会翻译,插件工具按它吃什么内容挂在那几种格子上。
凭空按参数出素材的节点(ComfyUI 的文生图工作流、Manim / Remotion 动画)是**空格子的一种填法**,和配音 / 生成一起
出现在空槽的切换里。节点产出者不逐个登记:内置节点在 `NODE_TYPES` 上声明 `"surfaces": ["workflow", "board"]`
(和哪几个输出落到画板上的 `board_outputs`),插件工具是**运行的这个人**自己接的那些(`plugins.tools.exposed`)。
两个来源过同一道门:**画板上只放内容变换**(`boards/transforms.content_transform_gap`,ADR 0021 修订)——
分组不是流程 / 数据 / 知识库(`workflows.WIRING_CATEGORIES`),交出素材或点名落板的文字,吃画板上的内容或
凭空产出素材,必填字段里没有映射 / 原始 JSON / 代码。挂在哪也从声明推(`boards/transforms.board_role` /
`board_hosts` / `host_field`):画板上露出来、能接上游的字段里有素材 / 3D 场景字段的,是那几种格子的能力
(`role: "ability"`,字段的 `media` 说了只收哪几种就只挂那几种);只有文字字段、又只交出文字的(翻译)是便签 / 文档的
能力;只有文字字段却交出素材的(提示词出图)是那种素材空格子的填法(`role: "slot"`,`fills_empty_slot`)。

一项能力跑的时候,**宿主那一格的内容就是它的那个输入**(`host_fields`:便签给字、文档给钉住那一版的正文、媒体给素材、
3D 场景给场景 —— `tools.prepare_node_run` 的 `host_input`,宿主还没有内容就起不了任务);设置存在宿主的
`form.abilities[产出者] = {config, bindings}`(每一项分开放,宿主自己的草稿和产出者不动),这一轮是哪一项记在
`run.ability` 上;产出新建成宿主右边的一列、连一根线(`canvas._derive`),宿主自己的内容一个字段不动
(`producer_ids.derives_outputs`)。空格子上的生成器跑完,对得上这种格子的那一份填进它,别的新建在右边。
`GET /api/boards/producers` 发的是画板那一份描述:字段去掉工程字段、模板字段成 `type: "text"`,带 `role`、`hosts`、
`host_fields`、`board_description`、`board_group`(按吃什么内容归组,能力图标的兜底)和 `output_kinds`。
能力别的输入绑定连进宿主的上游格子(`form.abilities[…].bindings`),值由服务端在运行那一刻按连线顺序从画布上取;
能接哪几种格子由 `boards.tools.bindable_kinds` 一处决定,随接口发给界面(`board_sources`)。

前端:选中一格,操作条(`BoardCanvas` 的 `ItemToolbar`)上一排图标是它的能力(`boardTools.boardAbilities`,读
`role` + `hosts`,内置的在前、多的收进「⋯」);点一项,它的面板(`AbilityComposer`,字段按 `composerFields` 分块,
宿主字段不出现)挂在格子下面,一次只挂一块 —— 点开哪一块是一时的界面状态,不进画布。

**产出落回画布靠回执**:建任务前用 `set_receipt()` 或 `job.payload["receipt"]` 标记「这次的
产出属于哪张板的哪一项」,任务落终态时由 `domain/boards.deliver_generated` 填回去。回执的登记
在组合层(`app/main._wire_seams`)的**导入期**,不在 lifespan 里 —— 不跑 lifespan 的入口
(TestClient、脚本)照样要能把产出填回画布。

`deliver_generated` 读任务结果**只经过 `outputs_of(job)`**,归一成
`[{"type": "asset", "asset_id"}, {"type": "text", "text"}, {"type": "json", "value"}]`:生成任务一次可能出多张(`asset_ids`),
语音合成和剪辑一次出一段(`asset_id`),便签写字交回正文(`text`),跑一个节点交回的已经是这个形状(`outputs`)。这不是新旧兼容,是几种任务
本来就不同;只认一种的话,另一种落终态时占位会被当成失败摘掉 —— 用户看到的是「生成完就没了」。

节点的 `form` 与 `run` 是画布 JSON 的一部分,不是 React 选中态的副产品。`form` 保存提示词、模型、
参数与引用素材；`run` 保存 job id 和 idle/queued/running/succeeded/failed/cancelled 终态。保存时若旧快照
晚到,服务端保留已经落下的终态,避免失败任务被 stale autosave 改回 loading。边的命中半径覆盖左右可见
`+` 号,拖到交互目标即可吸附。五类节点都按同一套六态语义提供节点级描边、状态标签和终态内容，不能
只在空媒体槽里判断 `job_id`。Composer 的重建键只包含节点 id、产物 id 与成功终态：新产物或手动换
素材会从节点表单重新水合局部交互状态；成功会清空已消费的 prompt/手动引用并保留稳定模型选择，
拖动、逐字编辑、失败/取消不会清空，输入必须留给重试。便签写作同步返回，但同样是一个任务
（`board_write`，在请求线程里经 `jobs.run_job_inline` 跑完）：running → succeeded/failed 由任务总线
收尾、回执落回节点，任何异常都不会把节点留在 running；节点外壳与按钮读取同一生命周期。
提示词同时保存供模型调用的纯文本 `prompt` 与供编辑器水合的 TipTap `prompt_document`；后者保留正文中
`@` 素材 chip 的准确位置。只保存 `mentioned_asset_ids` 无法在组件重建后区分文件名文字与原子引用。

智能体改画板走 `edit_board`(细粒度算子 + 确认卡),和 `edit_workflow` 同一套:它表达意图,
服务端落到当前画布 —— 让模型吐回整份 canvas 的话,稍复杂一点的板必然出错(漏项,或把用户
一手拖好的位置推平),而这两种错都不报错。一格的能力的设置也由算子写(`set_form` 带上那一项的 producer,
开卡时按注册表判它是一项能力、写回算子的 `ability`;空格子上的生成器、3D 场景格渲白模写的是那一格自己的表单);
开卡时的干跑除了 `check_canvas`,还让这次写了的那几份表单(`producers.written_forms`)过一遍
`boards.producers.check_forms` —— 和界面、运行同一张注册表、同一张「什么能接什么」。
替人点运行是 `run_board_item`(带上 producer 就是宿主的那一项能力):开卡前 `producers.dry_run`(起任务之前会问的
全问一遍,不写东西),批准后 `producers.run`,执行者是批准的人;只读的工具(effects 为 none)由
`ConfirmableTool.needs_card` 判成不用问人,卡照开(留痕、同一条等待协议)但立即执行。

一格的做法与版本、内置产出者的端口和服务端取值、落点与来历线、每种格子的字段表,按
[ADR-0025](adr/0025-board-recipes-versions-and-ports.md) 分阶段收进产出者声明(设计已定,尚未落地)。

### 工作流节点的字段声明

一个节点的表单**完全由 `NODE_TYPES` 的 `config` 声明生成** —— 编辑器不认识任何具体节点,
智能体和 MCP 读的也是同一份。所以「加一个字段」就是加一行声明,而**漏一个声明位不会报错**,
只会让界面安静地少一块能力。这份契约同时约束插件(见 [PLUGIN_MANIFEST](PLUGIN_MANIFEST.md)
的 `input_schema`,键名不同、语义一一对应)。

| 键 | 作用 | 判据 |
| --- | --- | --- |
| `type` | 控件形态:`template` / `string` / `number` / `object` / `graph` / `code` | **自由文本一律 `template`** —— 引擎对每个字符串值都做 `{{}}` 替换(`interpolate` 递归整个 config,不看类型),写 `string` 不是"不支持变量"而是声明落后于实现,后果是那一格没有 `@` 引用菜单。剩下的 `string` 只有三类:带 `options` 的枚举、带 `options_from` 的现查清单、选择器背书的 id |
| `required` | 必填 | 少了它跑不起来 |
| `advanced` | 收进面板的「高级」一档 | **留空也能跑**的才算。不是"我觉得它高深" |
| `options` | 静态枚举 → 下拉 | 渲染分支里 `options` **优先于** `type`,所以给选择器字段改 `type` 是无效的。**值一律是中性标识符**(`true` / `GET` / `image`):它会原样存进图、原样显示在下拉框上,是值不是文案,没有出口能把它翻掉 |
| `depends_on` | 这个字段跟着谁走 | 父字段一换,这里存的旧值就失效(换了供应商配置,模型还挂着上一家的)。声明在后端而不是前端一张表 —— **插件节点是运行时才知道的** |
| `active_when` | 这个字段在哪些配置下参与节点 | 形如 `{ "engine": "builtin:chat" }`，也可给允许值数组。表单显示、动态选项请求、就绪检查和运行前必填校验都读这一条；父值是运行时模板时保持启用。两端语义由 `contracts/workflow-field-activation.json` 对账。它表达的是能力分支，不用在某个节点组件里写某一家的特例 |
| `outputs` | 这个节点交出什么 | 和执行体**真正返回的键**是同一批,两个方向都由棘轮钉着:声明了没返回 = 下游连上去拿到空;返回了没声明 = 界面上连不到它(`ai_generate` 的 `asset_ids` 就这么藏了一版) |
| `description` | 字段下面那行小字 | **只说标签说不出的东西**(约束、默认、格式、留空的含义)。说不出新东西就不写 —— 标签「系统提示词」下面再写一遍「系统提示词」,读的人要多花一次注意力才发现什么也没得到。反过来,执行器有硬约束而表单只字未提,那是要**补**说明 |
| `allow_custom` | 清单之外还能手填 | 模型名那种:新模型上线往往早于目录更新,只给下拉会把人堵死在「列表里没有,于是填不进去」的死角。**由声明说了算** —— 编辑器此前是按字段名猜(`key === "model"`) |
| `options_from` | 选项要现查:来源名 | 清单由 `domain/workflows/field_options.SOURCES` 里同名的函数给;有 `depends_on` 时,父字段的值作为 `parent` 带上,清单跟着它变。编辑器对所有这种字段走同一个接口(`GET /api/workflows/field-options`)。**一对互相牵连的字段(引擎 + 音色)是两格声明,不是编辑器里的特例** —— 语音节点曾把音色存成两个键、由编辑器按引擎显示其一,两个键一前一后,换引擎时那一格上下跳,看起来就是两个音色框。加一个来源 = 加一个函数;棘轮钉着"声明里用到的来源都存在"。**编辑器不认识任何具体节点**:插件的包/工具/连接、发布账号、可调用工作流、对话连接与模型此前是按 `node.type` 写死的一串 if,而**插件节点是运行时才有的类型** —— 那张表永远覆盖不到它,装了插件的人在那两个下拉里一个选项都看不到。来源函数拿得到的上下文是 `parent`(依赖字段的值)、`node_type`(插件节点的包名在类型里)和 `workflow_id`(可调用工作流要排掉自己),棘轮钉着取选项那段不出现 `node.type` |
| `sole_option_default` | 留空 = 清单里只有一项时用那一项 | **是默认,不是预选**:表单把那唯一的一项显示成当前值,但不替人写进配置 —— 父字段常常是上游接进来的(工作流的数据边、画板的场景格),编辑那一刻清单还不知道;做决定的是运行时的同一条规矩(插件连接的 `resolve_instance`、渲白模的镜头),有好几项时不猜、报出来 |
| `one_of` | 同组字段恰好填一个(值是组名) | 浏览器上传的 `asset_id` / `file_path` 是一组。运行前校验报「都填了」和「都没填」;表单里一格填了,同组其余的就收起来,从源头上填不出两个;就绪检查同一条规矩。接了上游或写了 `{{…}}` 引用都算填了。执行时由 `host_files.upload_source` 再兜一次(两个都给就报错,不替人挑) |
| `media` | 素材字段只收哪几种素材 | 一种写字符串(`"video"`),几种写列表(`["audio", "video"]`)。素材选择器只列这几种,画板上只有这几种格子接得上(`boards.tools.bindable_kinds`,写绑定、运行时取值认同一份)。转写没声明时,画板格子上写着「接图片、视频或音频」 |
| `editor` | 这一格用哪个控件画 | **形状由声明点名,不由"字段住在哪个节点"决定**。今天是 `asset_grid`(「一次挑一组素材」的那一个共用格子控件,见 [ADR 0072](adr/0072-one-declared-asset-grid.md))与不写(默认控件)。`test_asset_group_fields_use_the_shared_grid` 钉着"凡一次挑一组素材的字段必须点名它";`editor` 也是"这一格有没有选择器"的三种背书之一(和 `options_from` / `options` 并列,见下)。同族的还有 `edited_by`(这一格由**另一个字段的控件**一起编辑,自己不单独出格) |
| `entry_labels` | 这一格里**每一项**叫什么从哪里取 | 引用写在一格里的某一项上时(生成参数的一项、输入素材的一行),画布上那一项自己是一个输入口,名字和参数面板里那一格同一处取:`generation_parameters` → 生成参数的名字(「画面比例」),`source_roles` → 那一行的角色(「首帧」,同一角色几行带上第几个)。没声明的键值映射,键就是用户起的名字;列表里说不出名字的一项是「字段名 n」。声明了前端不认识的来源,接点名的棘轮(`portsHaveHumanNames`)会红 |

**指向某样东西的字段给选择器,不给文本框**(棘轮 `test_entity_fields_have_a_picker`):字段名是
`<实体>_id(s)`(场景、镜头、项目、时间线、轨道、账号、连接、工作流……)或推导出的数据类型是
asset / sequence / scene 的,声明里必须说清单从哪来 —— `options_from`、`options`、`editor`,或是素材字段。
挑出来的值在工作流里仍然可以是一段 `{{…}}` 引用:工作流的检查器告诉表单「这里能写引用」(`references`),
下拉在这个工作区的东西后面列上游的输出,手敲只收引用(随手敲的一串字是一个不存在的 id);画板和插件的
「试一下」里值只能是清单里的一项,给标准下拉(项多了自动换成能搜的那一版)。

字段在表单里的**顺序就是声明顺序**。编辑器不重排 —— 要换顺序改声明。

**接点在哪、叫什么只有一处**(前端 `features/workflows/portNames`)。一处引用落在表单能单独填的那一格上:原始 JSON 框整格一个口,
键值映射的一行、生成参数的一项、输入素材的一行各一个口。口的名字取自同一份声明、按界面语言 —— 画布卡片、引用标签、「输出变量」、
产出面板、就绪提示读的都是它,**不取路径的最后一段**(那样生成参数的口叫 `aspect_ratio`、输入素材第一行的口叫 `0`)。输出名由目录给;
同一个节点上两个口翻出同一个名字时,目录出口在后面带上各自的键(`node_catalog.distinct_labels`)—— 那是给插件的兜底,内置节点由棘轮钉着不撞名。

`label` 和 `description` 里写的是**消息键**,不是句子 —— 目录里存 key、出口才翻(见
[CONVENTIONS](CONVENTIONS.md#多语言))。写死一句中文不会报错,只会让英文界面上那一格是中文。

每一条都有对应的棘轮钉着(见 [CONVENTIONS](CONVENTIONS.md) 的清单),因为它们的共同点是
**违反了不会报错**:界面照常渲染,只是少了 `@`、少了一档、留下一个对不上的组合,
或者多一行白占地方的小字。

### 数据模型要点

SQLite(WAL)+ SQLAlchemy 2.0。工作区资源挂 `workspace_id`:只读入口显式调
`ensure_workspace_access`,写入入口显式调 `ensure_workspace_perm`。权限不从 HTTP 方法推断,
因此同一领域 Interface 从 worker / MCP / 飞书调用时不会静默改变语义。用户级资源
(如 Provider Profile /凭据)按 owner 隔离;实例配置由 `ensure_deployment_admin` 守卫。

**表结构怎么演进**(重要,曾被误记为 Alembic):运行时**不跑迁移框架**。`init_db()` 做两件事——
`Base.metadata.create_all` 建出新装机需要的全部表,再依次跑 `app/db/migrations.py` 里的一串 `_migrate_*`
函数,给**已装机**补上 `create_all` 不会施加的变更(加列、改外键、**改主键**、回填)。

**改主键只能重建表**(SQLite 不支持 `ALTER TABLE … PRIMARY KEY`):建新表、按判据搬行、换名,整段
只在"那一列还不在"的时候跑(见 `_migrate_feishu_bindings_know_their_app`,29 → 30)。这类迁移有一条
额外的坑:**只搬父行还在的那些行**(join 一下 `workspaces` / `users`)—— 主键里的外键指着一条已经不在的
行时,搬过去会当场 `FOREIGN KEY constraint failed` 把启动卡死(这条在种子的老库上真撞到过)。
**归属判据要能说"不知道"**:那一笔里"绑定落库那一刻工作区里只有一台机器人"是唯一能无歧义归属的判据,
说不清的一律留空 + 记原因,绝不回填成"现在那台"。

改表结构因此是两步:①改拥有该表的 `model_slices/<domain>.py`(新装机由 ORM metadata
得到正确结构);②加一个 `_migrate_*`(已装机由此跟上)。只做①的话,
新装机正常、老用户升级后崩在缺列上。

**跑过的记账,下次跳过**:一次性迁移成功后把名字写进 `schema_migrations`,启动时先读这张表。
此前五十几个迁移每次启动全跑一遍,靠各自幂等兜着 —— 对,但代价随数据量长:十四个会整表读
(每条工作流的图、每张画板的画布)。实测空库 0.07s,两千工作流 + 一千画板 + 五千消息之后
0.40s,而它们什么都不做。记账之后这一段是 0.00s,升级那一次仍照常跑满。

**对账不是迁移**,三步除外:`create-current-schema`(create_all 每次都要跑,否则新版本加的表
永远建不出来)、清孤儿共享、job 消息键归一 —— 它们处理的东西会不断再产生,用 `_recurring()`
声明,不记账。失败的迁移不记账,下次启动重来。棘轮:`tests/test_migration_ledger.py`。

**记过账的迁移,身体不能再改**:那台机器再也不会碰它,所以事后改函数体对**所有已经升过的
机器无效** —— 而 bug 留在的恰恰是有历史数据、最需要修的那些库上。要改行为就新开一个步骤名
(新名字 = 新的一行账 = 老机器会跑)。指纹记在 `tests/migration_bodies.json` 里,算在
**可执行源码**上,所以补注释和 docstring 不受影响。棘轮:
`tests/test_migration_bodies_are_frozen.py`。

**步骤在计划里的位置也是语义**:加列的那一步必须排在读这一列的步骤之前。
`tests/test_schema_migrations_cover_the_models.py` 按 `schema_baseline.json` 建一个老库、
把全套迁移真的跑一遍,再对模型的每一列 —— 它就是这么抓到 `migrate-deployment-admin`
排在三条读 `users.is_deployment_admin` 的迁移之后、老库启动直接炸的。

发版 CI 还会运行 `test/bundle.smoke.mjs`:它先用 `test/upgrade_db_fixture.py` 造一份最小旧库,再真正
启动打包后的 Electron。通过条件不是「安装包能解压」,而是冻结后端完成升级并健康、打包 renderer
完成加载,最后旧库新增字段与数据仍正确。这条冒烟覆盖的是源码单测碰不到的打包路径和启动顺序。

`_migrate_*` 有明确的退休判据:**它保护的最早版本一旦不再需要支持,就可以删**。判据是引入时间
对比最早仍支持的 GitHub Release —— 早于它的只服务从未公开的 dev 库,可以删掉;晚于它的仍在为
真实用户的升级路径服务。支持窗口是**最新公开版往前 8 个版本序号**(含最新共 9 个 Release):
v3.3.0 最早支持 **v2.17.4**。门槛以 `backend/app/db/support_window.py` 的 `OLDEST_SUPPORTED_RELEASE` 为准，调整时同步 ADR-0006、CONTEXT、Release Notes
和打包升级夹具(`test/upgrade_db_fixture.py` + `backend/tests/schema_baseline.json`)。
仓库里一度还留着 30 个 Alembic 迁移文件,但它们从不被执行、且自
2026-07-23 起就与 `models.py` 漂移(此后模型改了 6 次、迁移 0 次),已随这条规约一并移除。

团队成员是**邀请制**:管理员按用户名发邀请(`workspace_invitations`),对方在站内通知里接受/拒绝。
工作区授权只使用 `owner > admin > editor > viewer` 四级角色,不再维护逐权限覆盖矩阵。
每张表归一个领域所有(`app/domain/ownership.py`),行创建只发生在拥有方,棘轮测试强制
(见 [ADR-0003](adr/0003-data-ownership-over-splitting-models.md))。**当前 ALLOWLIST 为空,没有存量越界。**
2026-09-23 曾把路由层藏起来的 11 处越界摆进名单,后来已逐处收掉;此前整个 `app/api/routes/`
写在豁免前缀里,理由是「路由是薄转译」—— 于是这句话在文档里是全称,在代码里不是。
一个被普遍相信的保证比一个没有的保证更坏,因为它让人不再去看。
文件布局可以按领域切片:`app/db/model_slices/*`、`app/api/schemas/*`、`frontend/src/api/domains/*`
提高 Locality,但切片不是公共 Interface。调用方仍分别只从 `app.db.models`、`app.api.schemas`、
`@/api/client` 这三个统一装配入口导入,因此继续拆文件不会把布局变化扩散到全仓。
**三侧都已切完**：ORM 类分在 `model_slices/` 里、schema 分在 `api/schemas/` 里，前端
`api/domains/` 同构；两个装配入口只剩一串转发，里面**不定义任何东西**。
（这里曾经写着确切的类数与文件数。每次拆分它们都会多几个，而没有任何东西提醒去改这句话 ——
一个写在散文里的数字，唯一的作用是在一年后骗人，而"分在若干个文件里"这个信息去掉数字照样成立。
要数就去数：`ls backend/app/db/model_slices | wc -l`。）`SourceAssetRef` 作为生成域的共享 schema 独立成文件，不反向依赖装配入口
(画板产出者的表单在领域里自己声明,见 `domain/boards/producers`)。
`tests/test_domain_assembly_entries.py` 与 `frontend/src/api/clientAssembly.test.ts` 钉住重导出身份和 ORM
metadata 注册，防止“文件移动成功、统一入口漏装配”这种只在运行期出现的错误 —— 前者已从逐域手写的
断言换成三条通用不变量，新切一个域自动被覆盖。

**代码节点是内容,隔离是执行器责任**:工作流的 `code` 节点与其他节点一样按
`edit` 授权。它通过 `app/domain/sandbox` 执行:默认无网、不继承后端环境变量,
并限制文件、内存、进程数与时长。所有平台统一使用 Docker（预先准备 `python:3.14-alpine`）；
原 macOS 原生策略因 home 外文件读取与资源约束缺口已移除。无可用隔离后端时 fail closed。旧的 `PRIVILEGED_NODE_TYPES` 与
`ensure_graph_node_privileges` 已删除,不得以普通子进程作为回落。

- `sequences` / `tracks` / `clips` — 时间线;`sequence_operations` 记录每次编辑及其逆操作(撤销)
- `jobs` / `task_events` — 任务总线
- `workflows` — DAG 存 JSON:`{nodes:[{id,type,config,position}], edges:[{source,target,source_handle}]}`
- `publish_accounts` / `publish_tasks` — 发布账号与发布记录(`publish_accounts.profile_id` 指向所挂的浏览器档案)
- `browser_profiles` / `browser_sessions` / `browser_actions` — 浏览器池:持久登录身份、会话(租约)、待执行动作队列
- `notifications` — 每用户一行,`type` 含 `team`(为协作申请预留)
- `provider_profiles` / `provider_models` / `provider_defaults` — AI 供应商的连接、模型、能力默认(见下)

### 安装包里带着画成片的浏览器

导出的画面由无头 Chromium 画(见「预览与导出」)。安装包带 `chromium-headless-shell`:`pnpm fetch:film-browser` 按后端锁定的
Playwright 版本下到 `build/film-browser`,打进 `film-browser/`,壳经 `PLAYWRIGHT_BROWSERS_PATH` 指给后端。前端构建用 `asarUnpack` 放在
asar 外(Python 读不了 asar),经 `MOSAEL_FRONTEND_DIST` 指过去。ffmpeg 不随包,用这台机器上的,或者在管理页点一下装。

### 声音克隆的运行环境由 App 托管

F5-TTS、Qwen3-TTS Base 和 Qwen3-TTS CustomVoice 的运行环境和模型权重占用数 GB。
应用随包提供基础解释器，部署管理员按需安装每个引擎的依赖和权重。

- **随包只带解释器**(`build/python`,~48MB,由 `pnpm fetch:tts-python` 在构建期抓取)。
  下载的包在解包、执行**之前**按 `scripts/tts-python-release.mjs` 里钉死的 sha256 校验
  (取自上游 release 的 `SHA256SUMS`),对不上就删包退出 —— 这个解释器会在用户机器上跑 pip。
  打包版后端是 PyInstaller 冻结二进制、`sys.executable` 指向自己**建不了 venv**,所以壳经
  `MOSAEL_TTS_BASE_PYTHON` 把它指给后端(`electron/main.cjs`)。**开发时也用它**:
  `interpreter.base_python()` 在注入之后先找仓库里的 `build/python`,而不是后端自己 ——
  两者次版本可以不同(后端 3.14;随包 3.13,因为 whisperx 还不支持 3.14),托管 venv 装不装得上
  取决于建它的解释器。
- **重的部分按需装**:部署管理员在管理页「引擎」点「下载」时 `ensure_engine_runtime` 用那个解释器在
  `~/.mosael/tts/venv-<引擎>` 建环境(一个引擎一份,转写、分离同理)、装引擎依赖,再拉模型权重。
  顺序不能反——权重是用那个环境里的 huggingface_hub 拉的。
- **随包解释器换次版本时**,旧 venv 跑不起来了(site-packages 和扩展都绑着建它的那个版本)。
  启动对账 `drop-venvs-built-on-another-python` 删掉它们,引擎回到「未安装」,点一次下载按新解释器重装;
  权重不在 venv 里,不受影响。

探测顺序是 用户覆盖 → 托管 venv → 本进程解释器(`tts_models.candidate_pythons`),所以点过下载
之后自动可用。管理页「引擎 → 声音克隆」的「TTS 解释器」因此是**高级覆盖项**,留空是常态。

**本机引擎的安装在管理页,不在设置页。** 转写、声音克隆、人声分离、降噪的安装 / 下载、克隆的解释器与
模型下载源、pip 下载源,后端都是 `ensure_deployment_admin`:往这台机器上装东西是部署级动作,不属于
任何工作区。所以它们在 `features/admin` 的「引擎」tab;设置页只留成员自己的东西(配音那一页剩下
工作区音色库和内置引擎的只读状态)。用到引擎的地方(逐字稿、降噪对话框、字幕配音)引擎没装时,
部署管理员得到一条去「引擎」tab 的路,成员得到一句「由部署管理员安装」(`components/layout/ConfigNotice`
的 `EngineNotice`)—— 给成员一个跳进他打不开的页、或一点就 403 的按钮,等于死入口。

音色库的新建入口负责“上传或现场录制参考音频”这条不依赖项目的路径。设置页与剪辑页复用
`features/voice/VoiceCreationDialogs.tsx` 的同一个 `UploadVoiceDialog`，麦克风生命周期进一步收口到
`useReferenceAudioRecorder`；不能在各页面复制 `MediaRecorder`，否则权限失败、空录音、编码扩展名和
关闭弹窗释放硬件会逐入口漂移。创建字段也不能内联进音色列表，否则空状态和列表高度会在点击后突变，
并绕开 `ModalShell` 的 sticky header/footer、焦点环安全区与统一提交状态。

“从转写说话人创建”仍归剪辑页，因为它依赖当前项目素材的 Transcript 上下文，但交互同样使用
`VoiceFromSpeakerDialog`，不在可滚动侧栏里展开。两条入口最终都写入同一份工作区音色实体。音色库和
创建入口只在“本地音色克隆”引擎下出现；远程 TTS 使用供应商自己的音色目录，不能把本地参考音色库
展示在远程引擎下，避免暗示两者可以混用。

**「选了哪把嗓子」只有一种形状:`VoiceRef`**(`domain/voices/voice_ref`,ADR 0087)。部署默认、语音对话偏好、人物资产、
合成任务、字幕配音、创作页的语音记录都存 / 收它;前端只经 `api/domains/speech` 的 `voiceRefOf` / `clonedVoiceRef` 造它。
写入时由 `engine_catalog.check_voice` 照音色目录校验并补齐(火山的资源族在 `extra` 里,原样经合成请求交回那一家
Adapter),合成前由 `voice_for_synthesis` 解析默认、查不花钱的那几样。本机克隆通过 `builtin:clone` 选择音色，
`model` 保存引擎和可选权重（`f5-tts`、`f5-tts/fr`、`qwen-clone`、`qwen-clone-1.7b`）。
Qwen3-TTS Base 的 0.6B 保留 `qwen-clone` 标识，1.7B 使用独立标识。两者共用推理实现，分别管理权重、校验清单和运行环境。
任务显式指定的型号优先，未指定才读取部署默认值。指定型号缺失时提示安装，避免自动换档改变成片。管理页和配音面板按 `/api/tts/models` 的
`clones_voices` 区分克隆与预置音色，按 `needs_reference_text` 判断参考文本是否必填。Qwen3-TTS Base 需要参考音频的原文，
F5-TTS 可自动识别。Qwen3-TTS CustomVoice 的运行时是 `qwen-tts`，通过独立的 `builtin:qwentts` 提供预置音色。

升级时只在读取部署默认值时将已下架的 `fish-speech` 回退到 `f5-tts`，保留空默认值。
历史项目中显式指定的旧模型需要用户重新选择。已生成的音频保持不变。
模型选择依据和复现步骤见[本机音色复刻评测](validation/2026-12-28-voice-clone.md)。

**两个下载源是分开的**:「模型下载源」管 HF 权重(`HF_ENDPOINT`),「依赖下载源」管 pip 索引
(`--index-url`)。装引擎要拉 2.5–3.5GB,国内直连 PyPI 常常慢到不可用,而它与权重镜像并不是
同一件事。自定义 index 只接受 http(s),避免任意字符串进子进程 argv。

## AI 供应商:连接、模型、能力默认

三层,粒度各不相同——**混成一层是这块此前所有麻烦的根源**:

| | 是什么 | 表 |
| --- | --- | --- |
| **连接** | 某个用户配置的端点 + 鉴权方式(api_key / oauth) | `provider_profiles` |
| **模型** | 连接下的一行。能力与运行时参数的唯一挂载点 | `provider_models` |
| **能力默认** | 某个能力(chat/image/video/tts/podcast/embedding)用哪一行模型 | `provider_defaults` |

连接和秘密都归创建它的用户，但生命周期分开：`ProviderProfile` 保存端点与非密选项，
`ProviderCredential` 保存 API Key、OAuth 令牌、密字段和动态模型目录。业务读取只拿
`ResolvedConnection`；`resolve_connection()` 与 `require_connection()` 都按 `owner_user_id` 选择，
不会从另一个用户的第一条连接回退。

早期只有「档案」一层,还带一个 `default_model` 字段。于是同一个端点上的对话模型和生图模型没法
分别出现在两个能力分区里,用户被迫**拿模型名当档案名**建一堆档案——同一把 key 重复五遍,改一处
不牵连另一处成了负担而非特性。`default_model` / `capability_ids` / `model_overrides` 三个字段已从
`provider_profiles` 删除,替代品是模型行;此前散在二十来处的 `profile.default_model` 统一收敛到
`provider_models.model_id_for(db, profile, capability)`。

- **能力在模型上**。模型行的 `capability_ids` 是用户写下的能力;留空时按
  `provider_models.evidenced_capabilities` 那**一条**规则认:生成能力(图像 / 视频 / 音频)和语音合成要正面证据
  —— 内置目录认得、连接声明过(`declared_capabilities`)、用户写过该种生成的参数契约
  (`GenerationCapabilityDeclaration`),或供应商预设只有一种能力;都没有时多能力预设只替**对话**作保
  (`PRESET_FALLBACK_CAPABILITIES`)。曾经兜底的是整个预设,于是 OpenAI 兼容端点上的每个对话模型都进了出图下拉。
  所有消费方(生成选择器、默认模型、工作流模板、智能体、价格预填)只读 `effective_capabilities`。连接出现在哪几个
  能力分区 = 其下启用模型的能力 ∪ 供应商预设(好让用户在「AI 绘图」里找到连接、给能出图的模型标上能力)。
- **生成选择器预选这个人的默认模型**:`/api/generation/options` 的每一项带 `is_default`(同一个
  `resolve_default`),前端经 `pickGenerationOption` 落在「存着的 → 默认 → 不选」,从不拿清单第一项顶上。
- **运行时参数只下发显式设过的键**(`runtime_limits`):`context_window` / `max_output_tokens` /
  `reasoning` / `vision` / `reasoning_effort` / `developer_role`。带上 `None` 会让 sidecar 分不清
  "没设过"和"设成了 false",而两者的默认行为不同。
- **模型列表 = 已配置的行 + 供应商目录里还没配的**。目录说端点有什么(会变),模型行说用户做过
  什么(不该被目录冲掉)。目录里查不到的模型(私有部署、别名)可以手填,与目录来的平权,只额外
  标一个「目录中已不存在」。
- 供应商创建表单中的 `storage=default_model` 只是“创建时顺手加入一条模型行”，界面称为
  **初始模型**，不是能力默认；编辑连接时隐藏，由模型列表管理。Endpoint 属于供应商连接协议，标签
  不跟当前设置分区叫“对话/视频 Endpoint”；多能力供应商由各 Adapter 将同一地址归一到对应原生根。
- **数据归属**是 `app/domain/providers/models.py`,建行只经它的 `upsert`(棘轮盯着)。

Provider 代码用三层 Module 表达能力与连接协议两条轴：

| 路径 | 角色 | 依赖规则 |
| --- | --- | --- |
| `app/ai/providers/contracts/` | 图像/视频生成与语音能力 Interface | 不依赖 Adapter 或 Registry |
| `app/ai/providers/adapters/` | 按供应商/平台连接协议组织的 Implementation | 依赖契约和共享下载 Seam，不反向依赖公共门面或 Registry |
| `app/ai/providers/adapters/shared/` | 只有适配器用的实现辅助:HTTP 失败归类、异步任务轮询、音频产出落盘 | 放在 adapters 底下,领域碰不到;契约层因此只剩领域也要认的类型与角色 |
| `app/ai/providers/registry.py` | 内置 Adapter 的唯一装配入口 | 精确注册 `(vendor, kind)` / 语音引擎 id，重复键启动失败 |
| `app.ai.providers` | 领域调用方的稳定公共 Interface:**只转出契约与 Registry**(ADR 0086)。语音引擎在契约上声明目录信息(要不要钥匙、语速)和音色目录(`voices(context) -> list[VoiceOption]`,ADR 0087),Registry 汇总;播客是独立的契约,由 `registry.podcast_engine()` 交出 | 领域 Module 不直接选择、也不经门面间接认识具体 Adapter |

Adapter 目录先按**平台/企业归属**建立命名空间，再按**产品协议族**划分真正的实现边界；协议族内部
横跨多种能力时，再按 `image.py` / `video.py` / `speech.py` 拆分。ByteDance 下的
`ark/{image,video}` 与 `volcano/{speech,podcast}` 表达同一企业的两套控制台和协议，持久化 vendor id
仍各自兼容。阿里云的图像、视频和语音共享百炼 DashScope 连接协议，因此统一位于
`alibaba/dashscope/{image,video,speech}`;声音复刻(`voice_enrollment.py`,契约在 `app/ai/providers/contracts/voice_enrollment.py`)
和数字人共用百炼临时存储的上传(`uploads.py`)。详见
[ADR-0010](adr/0010-provider-contracts-adapters-registry.md)。

新增连接时先区分供应商凭据、端点协议与模型能力。普通 Chat Completions 端点登记在 `domain/providers/chat_endpoints.py`，由 `presets.py` 生成表单、能力和目录策略。账号或部署特有的服务地址不能作为公共默认值。缺少已验证的模型目录时使用手填或内置清单，无独立探活接口就不发探测请求。

媒体生成按供应商、模型和媒体类型选择参数描述符。fal.ai、Replicate、BFL 复用 `adapters/shared/queued_media.py` 的提交、回执恢复和下载流程，各自负责鉴权、状态映射、回执校验及取消能力。Google 原生生图与 Stability Audio 分别按自己的协议提交。参数证据和范围见[供应商核查](validation/2026-12-28-provider-coverage.md)。

配音引擎目录按当前用户列出可用的连接、型号和语速方式，不返回凭据。音色目录、试听、远程复刻确认和合成都携带同一份 `VoiceRef` 的连接及型号。账号归属由服务端重新核实，任务执行时也要检查显式停用的型号。配置模型时，百炼的两种语音协议按模型族拆开。超出原生范围的语速由宿主在合成并记账后一次调整。

Evolink 是「平台 Adapter」的例子：一个 `(evolink, image|video)` 协议实现服务多个上游引擎，
`model` 只负责选择 Seedance/Kling/Gemini Omni/Hailuo/WAN/GPT Image/Gemini/Seedream。它先把本地输入
上传到 Files API（图片归一化，视频/音频原样上传），按角色与顺序组装 `image_urls` / `video_urls` /
`audio_urls`，再走统一异步任务协议并立即下载限时结果；不会按引擎复制 HTTP Adapter。原生
火山 Seedance 与 Evolink Seedance 是两条独立连接，能力描述符仍按 `(vendor, model, kind)` 分开。
各模型族的已接通能力、证据等级与尚未接通差距见
[视频生成引擎能力矩阵](VIDEO_GENERATION_CAPABILITIES.md)。

所有远程媒体下载共用 `ai/providers/media_transfer.py`。API 客户端的 Authorization/API Key 只发往
显式受信同源；对象存储预签名地址不带凭据，重定向一旦跨源立即丢头。大文件流式写 `.part` 后原子
替换，inline/multipart 输入则有 64MB 上限。新增引擎不应再自己写
`client.get(url).write_bytes(...)`。

### 能力和执行面是两条轴

能力回答「这个模型会什么」,执行面(execution surface)回答「这次调用经哪个 Adapter」。把两者合在
一个 `vision_model` 或供应商开关里,会让调用方在 OAuth/API Key、工具权限和会话状态之间暗中换语义。
当前装配关系如下:

| 调用方 | 执行面 | Adapter / Interface | 状态与工具 | 视觉输入现状 |
| --- | --- | --- | --- | --- |
| AI Studio 智能体 | `agent` | pi Agent Adapter | 有会话、记忆、技能、工具循环和子智能体 | 当前消息图片在所选模型声明视觉能力时直接送入;已有素材可经工具分析 |
| 无限画布写作/看图 | `automation` | `ai_chat.chat` → `direct` 或 `gateway` | 无状态、无工具的单次补全 | 图片经 `browser_compatible_image` 统一格式/MIME 后发送;视频发送采样帧 |
| 工作流 LLM 节点 | `automation` | `ai_chat.chat` → `direct` 或 `gateway` | 无状态、无工具的单次补全 | 节点目前只组装文本消息 |
| 素材分析 API / `analyze_asset` 工具 | 普通 HTTP=`direct`;AI Studio 工具=`automation` | `analysis.service` → `ai_chat.chat` | 无状态单次分析;工具调用继承令牌绑定的智能体会话模型 | 图片先归一化;视频走原生输入或采样帧 + 转写;OAuth Gateway 使用采样帧 |

`automation` 是选择集合而不是第四种传输协议:有 `base_url` 的 API Key 连接分派到后端 `direct`
Implementation;已登录 OAuth 连接分派到 sidecar `gateway` Implementation。两者对调用方暴露同一个
`ai_chat.chat` Interface。`analyze_asset` 的模型来源取决于调用身份：普通 HTTP/MCP 请求保持独立选模，
AI Studio 工具回连的短期令牌绑定 `agent_session_id`，服务端据此解析当前连接、模型与视频模式，工具参数
不能自报或覆盖这些事实。OAuth 图片与视频采样帧复用 `gateway`；Gateway 不支持原生 video block，
`auto` 因而走采样帧，显式 `native` 则明确提示改用抽帧。这里不再有 `gpt-4o-mini` 或其他硬编码模型
回退；Gemini 原生视频的 `generateContent` Adapter 也必须从模型行解析显式 `chat` 模型，模型不可用就
明确失败。

Gateway 的边界与安全不变量见
[ADR-0009](adr/0009-oauth-automation-through-a-tool-free-sidecar-gateway.md)。

**订阅计划(OAuth)的令牌自动刷新**。access token 普遍只有几小时,刷新是协议里就有的一步,但刷新
协议在 pi 的 Provider 定义里——自己在 Python 里实现等于把六家协议再抄一遍。所以后端只负责**决定
什么时候刷**,动作交给 sidecar 跑一次 `models.getAuth`(`refresh_oauth_credential`)。触发点有三处:
对话路径(pi 解析鉴权时)、查额度、以及**列档案**——少了最后一个,隔夜打开设置页必然看到一行
「已过期」,而它只要被用到就会自己好。刷不动才是用户需要知道的事,那时才用警告色说「需重新授权」;
失败带 5 分钟冷却,否则这个最常被拉的接口会每次都起一个 node 去撞同一堵墙。

**额度只在点击时查**(`domain/providers/quota.py`,六家各一个解析器)。这些端点都不是官方承诺的
公开接口(Anthropic 的 `oauth/usage`、Codex 的 `codex/usage` 都是各自 CLI 内部在用),定时轮询
既容易撞限流,也会在对方改接口后变成后台里一直失败的任务。查不到不抛 5xx——"这家不支持"和
"这次没查成"都是正常结果,统一的 500 错误提示会把两者吞成一句"请求失败"。

**重试是所有 AI 调用共享的**(`RetryingClient`,凡是发出站请求的那些模块都从它派生)。它是 `httpx.Client`
子类,在 `send()` 里对 429/5xx/RequestError 做指数退避 + 抖动,因此对调用方完全透明。此前只有对话
路径有重试,而限流对生图、生视频、TTS、向量化一视同仁。重试上限在管理 → **部署设置**(和出站代理挨着,只有部署管理员能改),进程级生效。

## 智能体的上下文:预算与整理

**窗口来自模型**:模型行的 `context_window` → 供应商目录 → **内置查证表** → 双档回退:云端 **128K**,
本机/LAN **128K**(按 base_url 判定;本机档 2026-10-22 从 64K 调上来)。工具定义加系统提示每轮重发、压不掉,
本身就 ≈32.5K;这块固定开销不得超过回退窗口的六成,由 `backend/tests/test_tool_definitions_budget.py` 盯着。本机端点里只有 vLLM 的 `/v1/models`
报得出服务端真实窗口(`max_model_len`),目录会认它;Ollama / LM Studio 的 OpenAI 兼容目录只给 id。四层合并**只在 `backend/app/domain/providers/model_limits.py` 的 `resolve()`
一处发生**,**三条执行通道**都经过它:智能体那条(`domain/providers/runtime`)、直连 HTTP 那条
(`domain/ai_chat.target_for`,翻译/素材分析/工作流 LLM/AI 编排/发布文案/提示词优化/画板写作/放行判断
八个调用点)、以及设置页的回显 —— 界面显示的数和请求真正带的数必须是同一个。

直连那条此前**根本不经过它**:模型设置里填的「最大输出 Token」在那八个调用点上一个字节都发不出去,
而设置页那行写着「运行时真正会用的数」。`RUNTIME_FIELDS` 里每一格是不是两条通道都有落点,
由 `test_runtime_fields_reach_both_channels.py` 钉住;只有一条通道用得上的要在 `SIDECAR_ONLY`
里写明理由。

内置表(同一模块的 `KNOWN_LIMITS`)是手写的查证结果:多数端点的 `/models` 根本不报上限,于是 1M 窗口的
模型会被当成 128K。按**模型名前缀**匹配、不按 vendor(中转端点的 vendor 一律是 `openai-compatible`,
OpenRouter 的 id 还带 `厂商/` 前缀),最长前缀赢,数值一律向下取整 —— 报小只是早一点整理,报大是整轮请求被拒。

两个回退常量与判定逻辑在 sidecar(`agent-sidecar/src/compaction.ts`,`pi.ts` 引用)和后端各有一份,
**必须一致**——否则前端显示的水位和真正触发整理的时机会对不上。两侧由 `contracts/context-meter-cases.json`
钉住;内置表只在后端(sidecar 拿到的是后端算好的数),所以它不进契约。

**输出预算和上下文水位是两件事**:`stopReason=length` 表示本轮 `maxTokens` 已耗尽,推理 token 也计入;
它不能被解释成上下文窗口已满。一轮**没说完就停下**(`length` 且还没写出工具调用、`finish_reason=tool_calls`
却没有工具调用、Anthropic 的 `pause_turn`)时,sidecar 先让模型从断处续一次,续完仍没说完就报错
(`output_limit` / `tool_call_lost` / `paused`,见 `agent-sidecar/src/pi.ts` 的 `stallOf`)—— 不论正文多长,
对话里都有一行说清楚,而不是停在一个冒号上。正常结束却停在冒号上的也续一次,续完不论怎样都不报错(那是模型的决定)。
**会话记忆里只有对话**(`agent-sidecar/src/conversation.ts`)。pi 把系统提示和工具表放在消息列表开头的 `system` 消息里;
它们每轮由后端重新生成,不进 `adapter_state`,轮内丢早先消息时也一条都不丢 —— 丢了的话模型这一步没有规则、没有一个工具。
**供应商中途断开**(流断了、过载、限流、网关超时)是另一回事:前面调过的工具都还算数,sidecar 等一两秒接着跑
(`agent-sidecar/src/interruptions.ts`,子智能体同一份),没说出字来的原样重发,说到一半的让它从断处接着说;连着断三次、
中间一步都没跑成才报错。鉴权、额度用完这类重试没有用的,一次都不试。
另一头:每次请求前 `guardRunawayTurn` 用 pi 自己的估算复核,留不出 1024 Token 的回答就不发这个请求,报
`context_full`(窗口太小),而不是让 pi 把 `max_tokens` 夹到个位数、换回半句话;轮内裁锚点之前的工具结果时,
发送副本里锚点的用量跟着减(`discountAnchor`),否则两边的估算都还停在裁之前。知道模型上限时按 `OUTPUT_BUDGET_CAP = 65536` 封顶(**那是预算,不是上限**:
`max_tokens` 在部分接口上要和输入一起装进窗口);查不到上限时,普通兼容模型保守回退到 4K,推理模型回退到 32K,
两者都不超过上下文窗口的四分之一。

**单个工具结果太长就落盘(ADR 0126 决定 6)。** 上面那道闸管的是「整个请求装不装得下」,裁掉的部分模型要不回来;
在它之前还有一道：一次工具结果的文字超过 24 000 字,sidecar(`agent-sidecar/src/spill.ts`)把全文交给后端存进
`data_dir/agent-results/<会话>/`,模型只看到开头、结尾和 `result_id`,要看中间那段就调 `read_tool_result` 按行号或关键词翻
(`backend/app/domain/agent/tool_results.py`)。只读得到自己这段对话存的;删对话时一起删。

**判"是不是推理模型"用的是行为,不是我们的控制能力。** 这两件事此前共用一个数据结构:判据是
`thinking.profile_for(...)` 里有没有一档发得出去 —— 而那条判据回答的是「我发不发 thinkingLevelMap」。
qwen 和 GLM 用的不是 `reasoning_effort`(前者 `enable_thinking`、后者 `thinking.type`),我们这条路
发不出去,于是它们连同任何没查证过格式的推理模型都被当成"不思考",拿到 4K 的非推理额度。
现在 `thinking.burns_output_budget()` 单独回答行为那一问,**`None` 表示不知道**(不是 False),
由模型行上用户勾的「推理模型」决定;都没有才保守取 False。用户在模型设置里填的值不受封顶约束 —— 那一格存在的
意义就是突破默认预算。失败事件仍须携带真实 usage 与 context,供消息用量、计费和上下文水位展示使用。

**用量估算锚定真实 usage**:取最后一条带 usage 的助手消息(供应商回的 input+output),此后的新消息
才按 `CHARS_PER_TOKEN = 3.5` 估。纯靠字符估会随对话变长持续跑偏。同一套锚定规则在
`agent-sidecar/src/compaction.ts` 与 `backend/app/domain/context_meter.py` 各实现一次——前者决定何时
整理,后者供前端实时显示。

**整理发生在两轮之间**,不在 `transformContext`(那个在工具循环里每次 LLM 调用都会跑)。超过窗口的
`COMPACT_RATIO = 0.8` 时,把早期对话交给模型摘要,保留最近 `KEEP_RECENT = 8` 条:

- **切点必须回退到一条 `user` 消息**,否则会留下没有对应 `tool_call` 的孤儿 `tool_result`,下一轮直接 400。
- **摘要失败降级为截断,但仍如实回报**。静默降级会让用户以为上下文还在,而它已经没了。
- 结果作为一条 `compaction` 记录进时间线,前端折叠显示(移出多少条、腾出约多少 token)。
- 用户也可以在输入框的「会话设置」里点**立即整理上下文**——不必等它自己到线。

**思考档位**(off / low / medium / high)是**会话属性**:同一个模型有时要深想、有时要快答。off 表示
我们不主动向供应商要思考,**不表示模型不思考**——k3、DeepSeek reasoner 无论如何都会回思考内容,pi
照常解析、我们照常显示(藏掉才是撒谎)。这与模型设置里的「推理模型」是两件事:后者只决定拿到思考
内容后**怎么解析**。思考经 `thinking_start/delta/end` 流式落进同一条 timeline(与工具调用保序),
前端渲染成默认收起的折叠块。

## 预览与导出:同一支画笔

画面只有一份实现,在前端(`frontend/src/features/editor/`)。监视器和成片都调它([ADR 0132](adr/0132-the-film-is-drawn-by-the-preview-painter.md)):

| | 预览 | 导出 |
| --- | --- | --- |
| 在哪画 | 用户看着的那一页,`CanvasCompositor` | 后端起的无头 Chromium 打开 `film-export.html`(`backend/app/media/film/`) |
| 素材 | 1080p 代理,跟着播放头,来不及就先画手里那张 | 原片用到的那一截;要哪一刻就等到哪一刻 |
| 谁来选层、摆位、调色、画字 | `sceneLayersAt`、`paintScene`、`gradeShader`、`TextLook` | 同左,同一份代码 |
| 声音 | WebAudio(`playback/audioMix.ts`) | ffmpeg(`media/sound_mix.py`) |

导出分四步:**备料**(浏览器解得开的原样剪出来,解不开的转一遍)→ **混音** → 几张页**分段同时画**,页面里编成高码率 H.264 传出来,
ffmpeg 按用户选的画质编码 → **接起来封装**。取消就停掉这次起的所有进程。智能体看画面、量版面,「取当前帧」走的也是这张页。

时间线的开发、测试里记住三条:

- **加一种画面效果只改前端。** 后端把时间线原样交过去(`PictureSource`),不解读。
- **真有两份实现的才进 `contracts/`**:声音、字幕的框、文字层、变换的范围与取样。画法自己的用例在 `features/editor/cases/`。
- **浏览器起不来就不导出**,在建任务之前说清楚,没有第二条画法可退。`mosael-backend check-film` 能查一台机器画不画得了。

**预览侧不再有第二条画法**。曾经并存一条 `<video>`/`<img>` 元素路作兜底,两条路的取景、层级与
调色都对不齐,「预览长什么样」于是取决于当时走了哪条。现在画不出来时**明说**而不是降级——
`previewReadiness.ts` 把状态判定成 转码中 / 生成失败 / 本机解不动 / 环境不支持,由
`PreviewUnavailable` 铺在监视器上,后两种给「重新生成代理」按钮,转码中按秒轮询自愈。
判定只看**播放头当前要画的**素材,末尾一个还在转码的片段不会挡住开头能放的部分。

## 前端:服务端真相 vs 瞬时状态

- **React Query** 持有一切服务端实体(项目/素材/序列/任务/账号…),是唯一的服务端缓存。
- **Zustand** 只放拖拽草稿与瞬时 UI 状态(正在拖的 clip、选中集…)。

这条线不能混:把服务端实体塞进 Zustand 会立刻产生两份真相。

### 多语言:我们自己的文案 vs 数据自带的文案

两套,别混:

- **我们自己的**(界面、节点声明、任务消息、失败原因)存 key,出口按请求方的语言翻(`core/i18n.t`
  与 `render_message`,语言由中间件放进 ContextVar)。棘轮钉着每个 key 两种语言都有。
- **数据自带的**(插件清单里作者写的、内置模板里节点的名字)是一段 `{"zh": …, "en": …}`,
  由 `core/i18n.pick_text` 挑:要的那种 → 同一主语言的变体(`en-US` 认 `en`)→ 作者声明的
  原文语言 → 部署缺省 → 作者写的第一条。**翻译贴着它翻译的那个东西写**,不另开一张对照表。

落库的东西按它**是谁的**决定在哪一刻定语言:任务消息和失败原因存 key + 参数(读的时候翻,
用户切语言后历史记录跟着变);模板生成的图是用户的数据(他随时能改名),所以节点名在**造图
那一刻**定死。

插件还拿得到「读的人在用哪种语言」:进程插件在请求体的 `locale` 和环境变量 `MOSAEL_LOCALE`,
MCP·stdio 在环境变量,MCP·http 在 `Accept-Language` —— 清单里的文案我们替它挑,而工具跑出来的
那些字只有它自己写得出。

**每个客户端都要把读的人的语言报上来**,后端的翻译全靠这一栏(中间件 `CarryLocale`,在 `app/api/middleware.py`)。
浏览器扩展曾经写死 `Accept-Language: zh-CN`:英文用户在扩展里收到的每一句后端文案都是中文,
而扩展自己的界面跟着浏览器语言走 —— 两半对不上,且没有任何地方会报错。

**客户端自报身份**的请求头是 `X-Mosael-Client`,语法 `<界面>/<版本>`(`app/1.4.3`、
`browser-extension/0.1.0`),在 `api/deps/auth.parse_client_header` **一处**解析,拆进
`auth_sessions` 的 `client_surface` / `client_version` 两列。认不出来就一对空串 ——
"不知道"是这两栏的合法状态,比编一个假的诚实。此前它只有一栏、没有语法:前端发版本号、
扩展发产品名,于是管理页把扩展那一行渲染成「vbrowser-extension」。

**反方向,后端也用响应头告诉客户端一件事:这次请求建了任务。** `X-Mosael-New-Jobs: N` 由中间件
`AnnounceNewJobs` 在任务总线 `create_job` 记下的基础上统一加(`jobs.watch_new_jobs`),CORS 点名
放行;前端请求层看到它就广播 `mosael:jobs-created`,App 让所有 `["jobs", …]` 列表失效。建任务的
接口有几十个、返回的也不都是 job —— 此前只有少数几个按钮记得自己刷新任务中心,其余的要等下一轮
轮询(空闲时 8 秒)。后台线程里派生的子任务不经过请求,仍靠轮询。

**请求中间件一律写成纯 ASGI**(`app/api/middleware.py`、`core/rate_limit.py`,补响应头共用
`core/asgi.adding_headers`),不用 `@app.middleware("http")`。后者把响应体放进一条内存管道、在另一个
任务里转发;拖视频进度条时浏览器每次跳转都中止上一个按范围读取的请求,而管道那头还在往下推。实测一条
370MB 录屏在 Chromium 里单次跳转,三层这样的中间件是 0.17–14.5 秒,纯 ASGI 是 0.03–3.7 秒。

**没接住的异常也要是一个读得到的 500。** Starlette 最外层的 ServerErrorMiddleware 在 CORS 外面,
它回的 500 不带 `Access-Control-Allow-Origin`,浏览器连状态码都不交给页面 —— fetch 直接失败,前端
只能说「连不上后端」,一个后端 bug 被说成网络问题(Blender「发送当前场景」连报过几次)。所以最里层
装着 `AnswerCrashes`:就地答一个带 CORS 的 JSON 500(按请求语言说「后端出错了」,不外泄异常原文),
再把异常原样抛出去,日志和测试照旧拿得到堆栈。它必须**最先** `add_middleware`,回复才会经过 CORS。

### 分层:底下那几层不认识功能模块

`components/`(通用件与外壳)、`lib/`、`api/`、`domain/` 是给所有功能用的,**不 import `features/…`**
(由 `design/layering.test.ts` 守着);唯一的组合根是 `app/`。反过来是允许的,功能模块之间也允许
互相用(画板用素材预览、剪辑台用配音面板)。

智能体对话是一个**功能模块**而不是一组通用件:`features/agent/` 里是整套对话壳(气泡、工具调用、
确认卡、语音、追踪视图),`features/ai-studio/` 只是把它摆进 AI 工作台那一页。此前它散在
`components/agent/` 和 `features/ai-studio/` 两处(那个目录现在已经不存在),于是 components
反过来依赖 features。

### 关键约定

- **时间线几何**是纯函数(`domain/timeline/geometry.ts`),组件绝不内联几何计算。吸附是**两级**的:目标轨片段边缘优先,播放头/零点/跨轨边缘只在本轨无命中时参与(单一候选池会让字幕 cue 边界劫持同轨对接)。
- **样式全部内联为 TSX Tailwind 类**,`styles.css` 只剩 portal / 层级覆盖、媒体预览滑杆与 TipTap 空态占位(~100 行);禁手写全局 class、禁共享类字符串文件。刻度:昼 `#f6f8fb`+`#4466a5` / 夜 `#141517`+`#91a9da`(独立调校非翻转),`--radius: 8px` 派生 sm=6/md=8/lg=12/xl=16,分段控件一律药丸形,表单填充用 `--field` 实底。
- **阴影只做层级暗示**:只有真正脱离画布的浮层有阴影,单层、alpha ≤ 0.34;停靠面板不加。分层仍靠发丝边框 + 底色层级。
- **控件一律用 Radix/shadcn**(`components/ui/`),禁原生 `select`/`alert`/`confirm`/手写弹层;**动态长列表下拉一律可搜索 Combobox**(`components/app/combobox.tsx`)。
- **业务弹窗统一三段式**(`components/app/modals.tsx` 的 `ModalShell`):顶栏与动作栏 sticky 并复用
  中段的半透明 `popover` 表面 + backdrop blur,中间 body
  独占滚动并保留 `py-5` 焦点环安全区。底层 `DialogContent` 只留给命令面板、媒体预览这类非表单
  专用布局；命令面板仍须使用相同的半透明表面与 blur，不能回退到完全不透明；不能在业务页重复
  组合一套 `overflow-y-auto` 弹窗。
- **Tailwind v4 两个陷阱**(已踩实):`space-y` 落在前一子元素的 margin-bottom、对 inline 元素(如 Label)蒸发 → 纵向堆叠一律 grid/flex+gap;`translate-*` 类编译为独立 `translate` 属性、与行内 transform **叠加**而非覆盖 → 定位由行内样式负责的元素类里不得再写定位类。
- **表单一律 shadcn Form**(react-hook-form + zod),字段级错误就地红字,表单级错误用 destructive Alert。
- **拖拽一律 dnd-kit**(原生 HTML5 DnD 在 Electron 下真实鼠标不触发);dnd 相关 hooks 必须在任何 early-return 之前。
- **文案全部走 i18n**(`app/messages.ts`,zh-CN / en-US 双份,键必须成对)。
- **深链事件通道**:跨页面跳转用 `mosael:open-*` CustomEvent(workflow / publish task /
  settings / board / asset)。"打开哪一条"是一封**待取的信**(`lib/deepLink.ts`):发的一方
  放进信箱并立即广播一次;收的一方用 `useOpenRequest` —— 已挂载的当场收,还没挂载的挂载时
  自己来取,接不住(那一条还没加载出来)就返回 `false` 留着,列表到货后再投。此前是 80/300/800ms
  定时连发,赌对方什么时候准备好:慢机器上三次都赶不上就丢;页面卸掉之后定时器照样触发,在 CI 上
  撞上已经拆掉的 jsdom 把整轮测试打红。Mosael 没有知识库能力,不保留对应的事件或兼容分支。
- **详情恢复先恢复身份、再取数据**:`usePersistentSelection` 同步读取 localStorage 中的稳定 id，
  `CanvasDetailLoading` 在 React Query 返回前保留详情语义。工作流、画板、调度、插件和素材不能先以
  `null` 渲染列表页再异步切回详情，否则刷新会闪一次错误页面。
- **工作区智能体只有一套壳**:`features/agent/CanvasAgentChat.tsx` 被剪辑、笔记、工作流、画板、3D 场景和工作台的「助手」复用。
  每一处各接各的对话(页面那一层 `useAgentPlace` 说自己在哪,`currentAgentSession` 按「工作区 + 地方」各记一个,ADR 0044);
  流、确认卡、附件和会话切换不能在各业务页复制；停靠态是布局列，悬浮态才是 overlay。
  左上角标题由 `AgentSessionSwitcher` 直接渲染当前会话并提供搜索，不能再包一层有边框的 selector。

### 桌面适配

前端通过 `window.mosaelDesktop`(preload 暴露)判断是否在 Electron 里,给 `<html>` 打 `is-desktop` / `is-mac` / `is-win`:

- 无边框窗:顶栏全宽横贯,mac 红绿灯落在顶栏左侧(面包屑让位 88px),Win/Linux 用 `titleBarOverlay` 并给顶栏右侧留位。
- 拖拽区:顶栏与侧栏可拖窗(`-webkit-app-region: drag`),其中交互元素必须 `no-drag`,否则点击被当成拖窗吃掉。
  **注意它不遵守层级**:拖拽区由 Blink 算好交给 OS,在页面拿到事件**之前**就被消费,z-index /
  绘制顺序一概无效。因此任何盖在侧栏或顶栏上方的全屏叠加层(对比视图、悬浮面板)**必须自己声明
  `no-drag`** —— 只有显式的 `no-drag` 能从拖拽区里减掉一块。见 MAINTENANCE_HOTSPOTS.md 第 10 条。

**悬浮层级**:工作流的悬浮面板与画布节点都支持 `Cmd/Ctrl + [` / `]` 升降层级
(`components/app/useFloatingPanel.tsx` 持模块级 z 序表,`Z_BASE = 55`)。**节点永远不得高于悬浮
面板** —— React Flow 的 `.react-flow__viewport` 带 `transform`、自成一个层叠上下文,节点的 z-index
在那个上下文内部生效,天然低于外层 fixed 面板,这条约束由结构而非纪律保证。焦点用
`onPointerDownCapture` 记(捕获阶段:拖拽与缩放都会 `stopPropagation`)。

### 系统能力层(`electron/system/`)

每个能力一个模块 + 统一 `register(ctx)`,`main.cjs` 只负责遍历;esbuild 打成
`system.bundle.cjs`,缺失不挡启动(只是退化)。

| 能力 | 解决什么 |
| --- | --- |
| `residency` | **关窗 = 收进托盘,不退出**。后端是主进程 spawn 的子进程,退出即随之停止 —— 在此之前 Windows/Linux 关个窗就把定时任务一起关了,而用户以为它还在跑 |
| `tray` | 关窗不退之后,应用还活着的**唯一可见证据**;只做前者就是关不掉的幽灵进程,两者必须成对 |
| `loginItem` | 开机自启(带 `--hidden` 静默驻留)。和 residency 是一对:一个让它开机就活着,一个让它一直活着 |
| `power` | 有任务在跑时 `prevent-app-suspension`。渲染/发布是分钟到小时级,机器合盖会把 ffmpeg 一起挂起 |
| `badge` | mac/Linux 角标数字、Windows 任务栏进度。切走之后也看得到进度 |
| `notify` | 任务完成通知,**窗口有焦点时不发**(应用内已有 toast,否则同一件事说两遍) |
| `protocol` | `mosael://` 唤起 + 视频/音频/图片文件关联(只进「打开方式」候选,不抢默认程序:Windows 由 build/installer.nsh 登记,mac 标成 Alternate + Viewer,同档里不压过 QuickTime / 预览)+ 全局快捷键 |

两条贯穿性的约束:

- **状态是推进来的,不是拉出去的。** 系统层不认识后端、也不知道「任务」是什么,只知道有个数字叫
  `runningJobs`(渲染层的 TaskCenter 本就在轮询 `/api/jobs`,顺手推给它)。托盘文案、角标、防睡眠
  吃同一份快照。这条单向依赖是这一层能被单独测、也能被整体摘掉的原因。
- **协议只导航,不执行。** 自定义协议是外部输入面:任何网页 `location = "mosael://…"` 就能触发,
  不需要用户确认。所以只支持「打开某个页面」(view 走白名单、id 限字符集),不支持「运行工作流」
  —— 后者意味着随便访问一个网站就能静默驱动你的自动化。将来要做,正确形态是链接只发起一个
  **待确认请求**,由应用内弹确认卡。

单实例锁在 `main.cjs`(必须早于 app ready):没有它,双击两次图标就有两个实例 —— 两个发布 worker
抢同一批任务、两套内嵌浏览器争同一个登录分区,而后端因为端口健康检查会复用,表面上「没问题」。

### 内嵌浏览器(`electron/browser/`)

主进程里所有「驱动一张网页」的事都在这里,esbuild 从 `index.ts` 打成 `browser.bundle.cjs`。
目录就是层,**只往下依赖、文件之间不许成环**(`electron/browser/layering.test.ts` 钉着),根上只留跨块共用的
`types` / `errors` / `log` / `trace`:

| 层(从下往上) | 管什么 | 入口 |
| --- | --- | --- |
| `driver/` | 驱动一张页面(`pageDriver`)和纯页面操作(读页、取图、视频探测、坐标换算 `coords.cjs`):只认一个 webContents | `pageDriver.ts` |
| `views/` | 内嵌视图与悬浮面板(`accountViews`、`panel*`)、浮层与让位(`floatLayer`、`hostLayers`)、下载;**视图宿主** `viewHost` 在主窗口里建好它们,并接管工具条、页面列表、面板这些对前台视图的操作 | `viewHost.ts`、`accountViews.ts` |
| `page/` | 顶栏的页面工具(截图、取图、取视频、读页、存下载):作用于前台那个视图 | `pageTarget.ts` |
| `comfy/` | ComfyUI 工作台:借宿主的视图开工作台会话(`comfyHost`)、编辑器桥、画布视图 | `comfyHost.ts` |
| `publish/` | 发布执行器:认领任务、平台契约与适配器(`adapters/`)、发表后的核对、账号登录与复检;发布专用的类型在 `publishTypes` | `publishWorker.ts` |
| `pool/` | 浏览器池的 RPA / 智能体执行器(`browserWorker` / `action*`):动作要用顶栏的页面工具,工作台调用交给 `comfy` | `browserWorker.ts` |

`page` / `comfy` / `publish` 同在一层、互不认识。主进程按 **宿主 → 工作台 → 发布 → RPA** 的顺序启动(`startViewHost`、
`startComfyHost`、`startPublishWorker`、`startBrowserWorker`),停的时候反过来;三个执行器都从 `views/viewHost.hostedViews()`
现取视图,宿主重建之后不攥着旧的。`driver/coords.cjs` 与 `trace.cjs` 不进 bundle,`main.cjs` 与 `computerUse/` 直接 `require` 它们。

## 智能体与 MCP

[能力提供方与智能体接入调研](analysis/2026-12-28-capability-providers-and-agent.md)对照了应用界面、工作流和智能体的可选参数与授权范围。[逐项清单](analysis/2026-12-28-agent-coverage.md)可按连接、模型、工具名或工作流节点查阅对应源码。

智能体通过 MCP 工具读写系统(查素材、改时间线、跑工作流、生成内容)。
**不可撤销或对外的操作先出确认卡**(`tool_confirmations` 表 + 前端卡片),用户批准后才执行;库内可撤销的变更由工具清单的 `confirmation` 标记决定,多数直接执行 —— 见 [MCP.md](MCP.md)。

卡上那句话**落库存 key、出口才翻**(`summary_key` + `summary_params`,`ConfirmationOut` 按请求方的语言
渲染),和 `Job.message` 同一条规矩:卡活得比一次请求久,写入时就翻会把语言冻死在那一刻。
**确认卡尤其不能含糊** —— 它是授权界面,用户点「批准」之前唯一会读的就是这一行,一个英文用户
读不懂的授权提示等于没有提示。措辞是拼出来的,所以拼进去的每一段也留成 key(`core/i18n.fragment`,
`render_nested` 递归展开;连接号本身也随语言变)。老卡没有 key,原样返回它当时的原话。

**两种卡,一个等法,两种超时结局。** 确认卡问「这件事能不能做」,选择卡(`ask_user`,
`agent_questions` 表)问「你要哪一个」;后者不能被「本会话始终允许」自动答掉 —— 自动回答等于
让模型自己编一个。两者都让这次工具调用**停在那里等人**:等法由 manifest 上的标记
(`confirmation` / `awaits_answer`)驱动,各 runtime 自己生成 —— 应用自己那条(sidecar)阻塞
轮询,直连 MCP 的客户端自己轮询 `get_confirmation` / `get_answer`。所以工具描述里**不写怎么等**,
写死一种必然对另一种说谎。

等待确认超时后，sidecar 重新查询卡片。还在等人的卡交给后端尝试作废，最终以[作废接口返回的实际状态](adr/0007-agent-permission-modes.md)为准。
只有确认已作废的卡才报告操作没有执行。用户抢先批准时，已完成的操作返回执行结果，仍在执行或无法确认状态时提示结果未知、不要自动重试。
选择卡超时仍返回「还没答」，用户稍后作答时由回执把答案送回这次对话。

智能体也能复用**浏览器池**:`browser_pool_list` 只读发现档案(不含 cookie),`browser_pool_open(profile_id)`
是确认卡工具——不经用户批准一张**点名该登录身份**的卡(显式授权每会话),智能体拿不到任何已登录档案。

工作流画布里的 AI 编辑也是同一套:每条工作流一个常驻智能体会话(`external_key = workflow:<id>`),
有记忆,改图走 `update_workflow` 工具 + 确认卡,画布检测到 `updated_at` 变化自动同步(未脏时)。

### sidecar 的生死

后端 spawn 它、用 stdin 喂帧,正常退出路径是**stdin 关了就退**。这条路在两种情况下到不了,
两种都留下一个 3.5MB 的 node 进程,没人管也没人看得见:

- **EOF 永远不来**:管道的写端只要还被任何一个进程持有就不关,而后端 fork 出的别的子进程会
  继承这个 fd。后端被 SIGKILL 之后,只要那些孙子进程还在,sidecar 就收不到 EOF;
- **EOF 来了但事件循环没空**:轮次是**故意不 await** 的(await 会让 stdin 停读),读循环结束时
  可能还挂着一次没返回的模型请求 —— 远端任务的轮询上限是六小时。

所以读循环结束时显式 `process.exit(0)`,并且另有一条看门狗按 `process.ppid` 判断父进程还在
不在(`agent-sidecar/src/lifetime.ts`)。判据用 ppid 而不是「ping 得到后端吗」:父进程一死,
内核立刻把孤儿挂到 init/launchd 名下,ppid 变成 1 —— 这是**内核给的事实**,不需要对方还能
答话,而后端正是在答不上话的时候才需要这条。看门狗的定时器 `unref()`:它自己不能成为
"进程还有事做"的理由,否则会把它要防的那件事变成必然。

### 子智能体

`run_subagent` 把一段独立调查派给**同进程内**的子智能体(sidecar 里另起一个 pi Agent,
不另起进程——它要的 models/streamFn 已在手上)。它只拿**内置的只读工具**(后端注册表里
`effect="reads"` 的那一批);**插件工具无论清单怎么写都不进子智能体** —— `read_only` 是插件作者
自报的,不能当一条用户看不见的执行路径。确认卡是对用户说的话,而卡上的发起方是用户看不见的
子智能体,这样的卡没法批;调查本来也不需要写权限。

派发**默认不阻塞**:调用立即返回 `subagent_id`,主智能体接着干别的,要结果时调
`wait_subagents`(报告经工具返回值进上下文);它不等的话,回合收尾时统一清算——等全部跑完,
把没送达的报告作为通知消息续一轮,模型消化完才真正结束。刻意不做轮中 steering 注入:
steering 存在「最后一次取队列之后 settle」的竞态,而 sidecar 是回合级进程,这轮不送报告就
永远没了。同一条消息里的多个 `run_subagent` 天然并发(pi-agent-core 并行执行工具批)。

过程全程可见:子智能体的每步工具调用以 `subtool` 协议事件外发(挂发起调用的 id),
跑完由 `subagent_result` 事件把完整存档(阶段性文字 + 每步工具)填回发起那张卡的
`details.subagent`——**只进 details 不进 content**,省下父模型的上下文正是派子智能体的意义。
前端把存档合成为一段"会话"(任务=用户气泡,产出=助手消息),与主对话共用同一个 ChatBubble。

**模型与思考档由人定**([ADR-0126](adr/0126-agent-runtime-depth.md) 决定 1):「设置 → 智能体 → 子智能体」
(存在默认模型表里 `DEFAULT_ROLES` 的用途格,挑对话模型,另存一个思考档;界面不放在供应商页,那页只管连接与默认模型)。`domain/agent/subagent_model` 每轮解析,随 `run_turn` 帧的
`subagent` 交给 sidecar;没设模型就跟随这一轮的模型。sidecar 第一次派发时才建它的模型,提示缓存用自己的路由键
(`<会话>:subagent`)。全部子智能体花掉的加总成终态帧的 `subagentUsage`,后端另记一条 `agent_subagent` 账,记在实际用的那个模型上。

### 对话导出

`GET /api/agent/sessions/{id}/export?format=markdown|jsonl`([ADR-0126](adr/0126-agent-runtime-depth.md) 决定 3)。
`domain/agent/export/records` 把一段对话按发生顺序写成有类型的记录(`session` / `message` 带步骤、用量与账 / 没挂上步骤的
`confirmation`),`jsonl` 与 `markdown` 两个写法读同一串;格式名 `mosael.agent-session/1`,字段只增不改。不含 `adapter_state`、
系统提示、凭据;工具结果只留摘要。界面在 AI Studio 对话那一行的右键菜单里。

### Hooks

工作区的规矩([ADR-0126](adr/0126-agent-runtime-depth.md) 决定 4):`agent_hooks` 一行 = 时刻(`turn_start` / `before_tool` /
`after_tool` / `turn_end`)+ 条件(工具名通配、对话出处)+ 动作(本机命令或工作流)。`domain/agent/hooks/` 分四块:`catalog`(时刻、
`HookEvent`、谁认这一次)、`actions`(无 shell 跑命令、stdin 进 JSON、退出码 2 = 拦;起工作流运行)、`firing`(挨个跑、时间线留行、
归纳拦不拦与附加说明)、`use_cases`(设置页增删开关;本机命令要桌面版 + 部署管理员 + 信任目录)。`turn_start` / `turn_end` 由
`host._run_turn_thread` 叫;工具前后由 sidecar 的 `hooks.ts` 在工具出口经 `POST /api/agent/hooks/fire` 叫。

### 编码沙箱

`backend/app/domain/coding_sandbox/`([ADR-0126](adr/0126-agent-runtime-depth.md) 决定 5):智能体把信任目录里的一个项目拷进
`data_dir/agent-sandboxes/<会话>/<副本>/work`(按 `.gitignore` 与缺省规则跳过依赖和缓存,记下每个文件的哈希),在只挂这份副本、缺省断网的
Docker 容器里跑命令,改完一张 `edit` 卡落回 —— 卡上是整份 diff,批准时逐个文件对哈希,真目录里又被改过的不覆盖。副本只属于开它的那段对话:
文件工具对它免卡(`host_files.ensure_trusted_path(also=...)`),删会话即删。没有 Docker 的机器上这组工具不进清单(`@tool(available=...)`)。
和 `domain/sandbox`(`run_code`、工作流代码节点:一段 Python、什么都不挂)是两件事。

### 评测

`backend/evals/`([ADR-0126](adr/0126-agent-runtime-depth.md) 决定 3,不在 `app/` 里):一条用例一个 YAML(准备、几句话、卡怎么批、期望),
`scripts/agent-eval.py` 用当前代码起一个隔离后端、按用例逐条跑真模型、出报告(通过率、每条的 token / 费用 / 用时、没过的原因)。
过程从对话导出读，状态从接口、文件、命令量。真模型要花钱，不进 CI;`tests/test_agent_evals.py` 用假的回合运行时测框架本身。
说明见 `backend/evals/README.md`。

### 智能体互通

`list_agent_sessions` 列出本工作区的会话(忙/闲);`notify_agent_session` 给另一个会话发
消息——就是 `POST /sessions/{id}/messages` 的原有语义:对方空闲立即开新一轮,忙则排队。
发起方身份取自 turn 令牌链上的 `_SESSION_ID`(不由参数转述,转述可伪造);来源走结构化字段
`origin_session_id` → `payload.from_agent_session`——标题自动命名跳过它,前端靠它画
「来自其他智能体」徽章,任何地方都不做信封文案匹配。

## 服务器切换(团队模式)

`API_BASE` 在**模块加载时**解析一次(`api/transport.resolveApiBase`):先看 `localStorage["mosael.server.url"]`,再看
起 Vite / 构建时给的 `VITE_MOSAEL_API_URL`,都没有才是 `http://127.0.0.1:8800`。例外:开发服务器开在 5173(`pnpm dev`
钉死的端口)以外、又什么都没配时,不退回 8800,而是一个解析不出来的 `.invalid` 地址 —— 隔离环境此前是先按 8800 加载、
再写 localStorage 切过去,第一批请求打到了维护者正在用的那台开发后端。发版构建不带这个变量,行为不变。
切服务器 = 写 localStorage + **整页 reload** 让它重新解析(会话随之失效,落回登录页)。

因为 `hasUsers` 探测与 `login` 都打向 `API_BASE`,**服务器入口必须在登录之前**——所以 `ServerPicker`
同时挂在登录页和设置页(同一组件)。切换前探活 `/api/health`,探不通给"仍要连接"兜底。

## 解耦形态与决策记录

进程层是「微内核 + 卫星进程」:后端唯一事实源,重活出进程,接缝画在进程边界、协议显式化。
**不做网络微服务**——理由与边界见 [ADR-0001](adr/0001-no-network-microservices.md);
统一语言见根目录 [CONTEXT.md](../CONTEXT.md)。

### 声音处理:分离与降噪是能力,不是流程里的一步(1.4.0)

两件事同一个形状 —— 契约(`ai/providers/contracts/{separation,denoise}.py`)只说要什么、拿到什么,
不提引擎;实现在 `adapters/local/`;`registry.py` 是唯一装配点,重复 id 启动即失败;领域层
(`domain/assets/separation.py`、`domain/assets/denoise.py`)负责素材那一侧:取声音、调引擎、登记**新**素材,
原素材一个字节不动。四个入口(工作流节点、智能体工具、素材库、剪辑台右键)只跟领域层说话,
加一个引擎不改任何入口。

- **分离**([ADR-0016](adr/0016-source-separation-is-a-capability.md)、[ADR-0122](adr/0122-local-separation-and-asr-refresh.md)):
  两家本机引擎 —— 默认的 BS-RoFormer(经 audio-separator,双轨模型直接出人声/伴奏)和备选的 Demucs ——
  各跑在自己的托管 venv 和自己的 worker(`workers/separation_<引擎>.py`,共用 `separation_protocol`)里
  (和转写、克隆的 torch 版本会打架),权重按引擎分目录(`separation_models.weights_dir`)。
  **「装没装」的判据是起子进程 import 引擎真正用的模块**(`demucs.api`、`audio_separator.separator`),
  和转写、克隆同一条(`runtime/separation_models.probe_runtime`,缓存在 `download_state.ProbeCache`
  里,三种答案:跑得起来 / 跑不起来 / 还没测过)。此前这里看的是 `venv/bin/python` 在不在,于是
  pip 装到一半断掉的环境写着「已安装」,而 `ensure_runtime` 看到"已安装"就早返回、永远不去修它 ——
  用户拿到的是三个字「已安装」配一句「这个运行环境里没有 demucs:No module named 'numpy'」。
  现在跑不起来就一路补到底(包括解释器在、依赖不全的那种),装完再探一次,还是起不来就带着
  子进程说的那句话报出来。棘轮:`tests/test_runtime_readiness_is_an_import_probe.py`。
  字幕配音的「原声怎么办」(`domain/voices/original_audio`,
  剪辑台、智能体、工作流三个入口共用,由配音任务收尾时处理)选 `separate` 时只问领域有没有可用
  引擎；问不到就在排队前明确失败，执行中分离失败也原样上报，绝不静默改成整轨静音。问得到时每个发声的片段走一次剪辑台的「分离音频」,只是放到
  音频轨上的换成背景音:画面留在原处,源片段静音,可撤销。**不能**把视频片段直接指向背景音
  素材 —— 视频轨上的纯音频素材既不算画面、也不进混音,成片里就只剩静音。
- **降噪**([ADR-0017](adr/0017-noise-reduction-is-a-capability.md)),三个引擎:
  - 内置 `ffmpeg`(afftdn):**先量噪声底再下手**(写死的 `nf` 要么降不动、要么削人声),永远可用,
    `auto` 挑的就是它;只对持续的底噪有效。
  - `deepfilternet`:官方发布的 Rust 二进制(Python 包和新 torchaudio 不兼容),设置里显式下载,
    按平台**固定 SHA-256** 校验(`runtime/denoise_models`)。效果最好。
  - `rnnoise`:ffmpeg 自带的 `arnndn` + 打包进应用的模型文件(`runtime/models/rnnoise/`)。
  后两个都会把音乐当噪声,`auto` 从不挑它们。「只留人声」不在降噪里 —— 那是分离的人声那一份。引擎自己给出名字、说明、没准备好时的提示,界面
  不认识任何引擎。安装进度两种能力共用 `runtime/install_state.InstallStore`。
- 两者取声音都走 `media/audio_io`,**保留原采样率和声道**;转写那条 `_extract_audio` 降到
  16 kHz 单声道,只适合喂识别模型。视频降噪后画面原样拷贝、只换声音,产出的仍是视频。

### 生成参数从哪里来（1.4.0）

一条链上有四个来源,**按这个顺序**取第一个命中的:模型行上的声明(`generation_capability_refs`,
按 kind 分行)→ 目录里精确匹配的那一份 → 这条通道的 Adapter 说得出的参数面 → 空。
前三种各自回答一个不同的问题,不能塌成一个:

| | 谁说的 | 说了什么 | 取值验证过吗 |
| --- | --- | --- | --- |
| 目录 | 我们 | 键 + 取值范围 | 是 |
| Adapter 参数面 | 代码本身 | **只有键** | 否 |
| 用户写的参数组 | 用户 | 键 + 取值范围 | 否(保存时只校验形状) |

「这个模型真的没有参数」和「我们不认识这个模型」是两种处境,塌成一个就让后者看起来像前者 ——
界面因此要在落到 Adapter 兜底时**出声**,说出那几个键并说明没人验证过取值。反过来,界面
**不许替目录编值**:一个键出现而取值清单没声明时,凭空造出 `1024x1024` / `5 秒` 再取第一项当默认,
等于替这个端点作了它没做过的声明。

Adapter 声明 `surface_depends_on_model = False` 要同时满足两条:不按模型 id 分支,且面里每一项
在用户设置之前都不出现在请求里。两条由 `tests/test_adapter_parameter_surface.py` 钉住,退出声明
是一次显式编辑。可视表单的字段、分组、「这一格是谁的默认值」和「这个参数的取值装在哪个键里」
全部由后端 `domain/generation/custom_profiles.py` 描述 —— 抄到前端的那两份立刻就漏掉了四个
`default_*` 键。

### 3D 与画布协作（1.2.0）

3D 的 `domain/scenes/types` 定义物体、相机和关键帧；镜头通过 `camera_id` 引用物体。`sceneGraph` 与 `sceneTracks` 处理姿态采样、分组和帧编辑，`SceneDopeSheet` 只负责时间线交互。参考帧、灰模与 GLB 共用去除编辑辅助对象的导出副本。

**导入的模型归工作区,不归某个场景**(1.4.2)。此前它挂在 `scene_id` 上,而**工作流每跑一次都
新建一个场景** —— 于是在 Blender 里建好的产品模型在结构上永远进不了自动成片:那个场景还不存在,
模型没处挂。归工作区之后,`create_scene` 里那句「建完场景再导模型」和专为 Blender 接回而设的
`create_scene_with_model` 特例一起消失了 —— 它们都是那个错位边界的产物。当年的老数据由
`_migrate_scene_models_to_workspace` 自动搬过;该迁移现已随支持窗口退休,仍在旧版本的用户需要先升到带它的版本。

**后端也能渲白模**(`domain/scenes/render`):几何、机位采样、投影、光照逐项对照工作台的 three.js,
所以工作流和智能体(跑在后端)也能拿 3D 场景当生成参考。**导入的模型也画得出**
(`scenes/render/model_mesh`,1.4.2):此前后端把 `kind="model"` 整个跳过,而工作台的 three.js
画得出 —— 于是同一个场景在编辑器里有那件道具、在自动流程渲的每一张参考帧里没有,两边都不报错。
渲不动的(Draco/meshopt 压缩、面数超出 `TRIANGLE_BUDGET`、文件不在)逐条报出是哪一件、为什么
(`model_warnings`),而不是只记一个数。`domain/scenes/operations.render_shot_references` 是
唯一的"渲参考 + 入库"实现,节点「渲染白模参考」(画板上是 3D 场景格自己的产出者 `scene_render`,跑同一个执行器)、接口 `POST /api/scenes/{id}/shots/{shot}/references`、
智能体工具 `render_scene_references` 共用;还会从机位轨迹**算出**一句镜头语言(焦段、机位高度、
推拉/环绕/跟拍/摇/俯仰)供提示词使用。拍摄相机按世界坐标摆,不随分组变换(和工作台的 `pose()` 一致)。

**「从主题到完整视频」(模板 v30)按这套流程出片**:视觉圣经定下角色与场景 → 每个角色一张三视图、
每个场景一张设定图 → 分镜给出景别/焦段/运镜和每镜的出片路径 → LLM 按分镜搭白模(每镜一个布景台、
一台相机,台距由布景尺寸算出来,因为场景时间是所有镜头共用的,同一套人偶没法在不同镜头里站在不同位置)
→ 逐镜渲白模,再走首尾帧(按白模画首帧、必要时加尾帧)或参考素材(三视图 + 设定图 + 白模运镜视频)。
布景台的间距由布景实际尺寸算出来(不再是固定 40 米),每台收进一个组;「可用的 3D 道具」节点
(`scene_props`)把工作区里的模型列成「id + 名字 + **实测**长宽高」交给布景师,布景 schema 因此
能写 `kind="model"` —— 没有这份清单时,设计布景的那个 LLM 不可能凭空写出一串模型 id,自动流程的
布景就只能是基本体拼的。
两组素材在 Seedance 上互斥,生成节点用 `source_group` 逐镜选一组;能选哪几条由视频模型的能力决定。

评论与标记是画布协作层，使用独立模式和可见性开关；标记弹窗由每张画布的 provider 管理，任一时刻只打开一个。评论保留富文本提及信息并支持原地编辑。切换模式不卸载数据节点的连接点，撤销快照不能包含临时交互状态。文档节点只保存笔记 ID 与版本，通过工作区校验后读取正文。
