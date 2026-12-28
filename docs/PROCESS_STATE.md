# 进程内状态清单

后端是**单进程 uvicorn**(`backend/run_backend.py` 直接 `uvicorn.run(app, …)`,没有 `workers=`)。
很多地方就建立在这个前提上,而那些地方的说明此前散在各自文件的注释里 —— 单看任何一处都不
显眼,合起来才看得出"能不能起第二个后端进程"这个问题的答案。

这份清单回答两件事:

1. **进程一重启,什么会丢?** 丢了之后是自动重建,还是要用户重新做一遍。
2. **起第二个后端进程会怎样?** 这是把后端搬上服务器、或者想横向扩一份时真正的拦路虎 ——
   数据库换不换 Postgres 不是关键,下面第一节才是。

> 清单由 `backend/tests/test_process_state_inventory.py` 看着(棘轮)。新加的模块级可变
> 状态必须写进这里并说明属于哪一类,否则那条测试会失败 —— 手写清单会腐烂,而这一份腐烂的
> 后果是"以为可以起两个进程"。

> **落在库里的「进行中」是另一回事,在另一处登记**:`app/domain/restart.py`。进程内的东西
> 重启就没了,而**在调用之前就落库的那些行不会** —— 它们停在最后一刻的样子,在界面上看
> 起来像还在跑。那张表由 `test_every_in_flight_row_has_someone_to_settle_it.py` 按 ORM
> **推导**着问:状态列默认成「进行中」的每一张表,要么给收尾函数,要么写清为什么不需要。
> (这条规矩此前被人工建立过四次,而第五、第六处照样漏了 —— 插件调用记录永远停在 running,
> Blender 互通记录永远停在 sending。)

---

## 一、单进程是**正确性**前提

这几处不是"多进程会慢一点",是**多进程就是错的**。

| 位置 | 是什么 | 起第二个进程会怎样 |
| --- | --- | --- |
| `app/domain/providers/auth.py:_leases` | 刷新供应商令牌的租约(独占权 + TTL) | 两个进程各锁各的,于是两边同时刷同一份令牌。冲突在**写回时**才发现,而那时两次网络请求都已经打出去了 —— 后写的赢,先写的那份 refresh_token 被对方作废。sidecar 本来就是多进程,它们**都经由后端**,所以后端内存锁正是这套拓扑下真正的临界区。 |
| `app/core/worker_key.py:_key` | 执行器通道的密钥:壳生成,经 `MOSAEL_WORKER_KEY` 交给后端与执行器 | 多进程必须由部署固定同一个 `MOSAEL_WORKER_KEY`;否则执行器只认得它拿到的那一份,发到另一个进程上全是 401 —— 发布、浏览器自动化、external 任务会各自看起来单独坏了(见 `test_worker_key_can_cross_a_network.py`)。 |
| `app/api/routes/oauth.py:_pending` | 登录 OAuth 的待完成流(state / PKCE verifier,TTL 600s) | 授权回调**必须落回发起它的那个进程**。落到另一个上就是"state 不匹配",而用户看到的是一句登录失败,重试还是失败(负载均衡多半又把他分到另一边)。 |
| `app/domain/publish/worker.py` 的认领(心跳在 `app/domain/publish/worker.py:_last_heartbeat`) | `claim_next_pending` 靠同事务内 select→update 保证原子 | 那句原子性写着「单进程 SQLite 后端 + 单个 worker」。多个认领者会重复领同一条待发布任务 —— 同一个视频发两遍。 |
| `app/domain/agent/login.py:_sessions` | 平台登录会话(带子进程句柄) | 轮询进度的请求打到另一个进程上就查无此会话,而浏览器窗口正开在第一个进程那边。 |
| `app/domain/blender/bridge.py:_locks` | 每个 Blender 连接一把互斥锁,保证同一个连接同时只有一次同步 | 两个进程各持各的锁,于是同一个 Blender 会被两次同步同时驱动。它们写的是同一份 `.blend` 与同一个传输目录,**后完成的覆盖先完成的** —— 而用户看到的是「发过去的场景不对」,不像并发问题。锁只在进程内有意义,这条路径没有数据库层面的兜底。 |
| `app/domain/voices/remote.py:_copy_locks` | 每份克隆音色远端副本(嗓子 × 引擎 × 连接 × 钥匙主人 × 模型)一把锁,保证同一份副本同时只有一个线程在建(ADR 0037) | 两个进程各锁各的,配音库的「复刻到百炼」和一次配音同时要同一份副本时会在远端**各建一个**:多出来的那个没人登记、白占账号的复刻名额(一个账号最多 1000 个)。它们名字里带着这把嗓子的前缀,删嗓子时按前缀列出来一起删,所以不会永远留着;但多进程下这里该换成库里的租约。 |
| `app/domain/local_services/supervisor.py:_services`、`app/domain/local_services/supervisor.py:_directories` | 本机服务的进程(ADR 0041):每个连接一个看护对象(子进程句柄、状态、崩溃重启的计数、日志缓冲、上一次有人用它的时刻 —— 闲置自动停按它算,看护线程每分钟看一遍),以及「同一个目录只起一份」的那把目录锁 | 两个后端进程各起各的:同一个连接的 ComfyUI 起两份,第二份撞端口起不来、却被当成「崩了」反复重启;目录锁各锁各的,拦不住两个连接起同一个目录。重启时进程内的这份没了,但子进程自成一组还活着 —— 下次启动按 pid 文件(`<数据目录>/local-services/pids/`)核对后接回来(见 `local_services/pidfiles`),对不上的不碰。 |
| `app/domain/local_services/installer.py:_runs` | 「让 Mosael 装」的每个连接最近一次安装或换版本(更新、回到上一版;ADR 0041 §4):后台线程、到了哪一步、字节和速度、取消开关 | 两个进程各起各的安装:「已经在装」只拦得住同一个进程里的;两份写同一个安装目录时插件那边攥着 `install.lock`,第二份会直说「另一次安装在用」。重启时进度没了、安装线程跟着停(退出时先取消),磁盘上的安装记录还在 —— 安装计划据此打勾,「接着装」从没做完的那一步开始。 |
| `app/domain/members.py:MEMBERSHIP_LOCK` | 成员变动的「先查再改」(最后一个所有者、重复邀请、邀请已处理)排成一队,锁里提交;删账号(accounts.delete_user_account)也拿它 | 两个进程各锁各的:两个人同时把最后两个所有者降级或移出,两边都查到「还剩一个所有者」,工作区就一个所有者都没有了;同一个人也会被邀请两次。多进程下要换成库里的条件更新(按剩下几个所有者判)。 |
| `app/domain/agent/autopilot.py:ALLOWANCE_LOCK` | 「本会话始终允许」是读出整份、加一条、写回 —— 这把锁把它排成一队 | 两张卡同时在两个进程里点了「始终允许」:两边读到同一份,后写的盖掉先写的,一条允许悄悄没了,下次又来问。 |
| `app/domain/plugins/registry.py:_INSTALL_LOCK` | 同一时刻只换一个插件目录 | 两个进程同时装同一个插件:两边都判「还没装」,一个把目录挪进另一个里面去。 |
| `app/core/secrets_at_rest.py:_lock` | 第一次取主密钥(标准输入只读一次;没配也没交的话在数据目录建一把) | 两个进程都没找到密钥文件时各建一把,盘上留下后写的那把 —— 先写那把加密进库的凭据从此解不开。配了 `MOSAEL_SECRET_KEY`(或桌面版从标准输入交)就没有这件事。 |
| `app/core/rate_limit.py:WindowLimiter._events` | 远程部署的登录、OAuth 与计费操作限流窗口 | 两个进程各有自己的计数，同一客户端可在每个进程分别用满额度。当前单进程拓扑下限额准确；横向扩展时必须先把这份窗口搬到共享存储或入口网关。 |
| `app/domain/model_library/__init__.py:_pending_downloads` | 模型下载在「查重 → flush → 外层提交」窗口内的 (连接, 目录, 文件名) 占位 | 两个进程各自占位，仍可能给同一个 `.part` 建出两条任务；插件的 O_EXCL 锁是最后防线。重启后由数据库里的 queued/running 行接管查重。 |

> **飞书长连接的子进程怎么起**:打包版的后端是冻结二进制、盘上没有 `app` 包,所以
> `python -m app.integrations.feishu.worker` 在那一版里必然 `ModuleNotFoundError`(2026-10-23:
> 设置页「长连接进程退出(code 2)」)。走的是 `app/integrations/feishu/connections.py` 里
> `worker_command` 的两条路:打包版 `mosael-backend feishu-worker <bot_id>`,开发版 `python -m …`。

## 二、单进程是**功能在场**的前提

这几处不会算错,但**功能只存在于持有它的那个进程里**。请求分到另一个进程上就是"这个功能不在"。

| 位置 | 是什么 | 重启 / 第二个进程 |
| --- | --- | --- |
| `app/ai/runtime/tts_daemon.py:_POOL` | 常驻 TTS 工作进程池 | 重启后第一次合成要重新加载模型(十几秒到几分钟)。第二个后端进程会**再养一份**,显存翻倍。 |
| `app/ai/runtime/asr_daemon.py:_POOL` | 常驻 ASR 工作进程池 | 同上。语音对话的首句延迟就取决于这个池热没热。 |
| `app/domain/agent/stream.py:_streams` | 正在跑的那一轮的 SSE 流 | 后端一重启线程即死,`finally` 执行不到,会话永远卡在「思考中」—— 所以有 `reconcile_orphaned_agent_sessions()` 在启动时统一拨回,并把那一轮留下的确认卡一并作废(否则那张卡还能被点,而它是**当场执行工具**的);那一轮落库的时间线里还在 `running` 的工具卡收成 `error`(`stream.settled_tool`,正常收尾同一条规矩),否则那一行永远转圈。**一条 SSE 流只属于一轮**:换轮就关流,客户端看会话还在跑就重新接(`useAgentTurnStream`),每帧带 `started_at` 给「已用」计时。 |
| `app/domain/agent/turn_scheduler.py:_scheduler` | 智能体回合的准入队列:最多 8 轮同时真在跑,超出排队;排队项只在内存 | 重启丢了排队项,但对应会话的消息仍在、状态可能还是 running —— `reconcile_orphaned_agent_sessions()` 会把它们拨回 idle。第二个进程各有一份 8 个名额,同时跑的上限翻倍;sidecar 数量随之翻倍。 |
| `app/domain/jobs/__init__.py:_KILLED` | 取消已经掐过、执行体还在跑的任务 | 取消在提交之前就掐子进程;执行体恰好在那一刻起的新子进程去库里查还是 running,没人掐它。登记时先看这里。执行体结束就忘掉,重启后没有执行体可言。 |
| `app/domain/jobs/__init__.py:_CHILDREN` | 任务的子进程句柄(ffmpeg / ASR / TTS) | 没有它,取消只是翻了个数据库字段:ffmpeg 跑完整段、烧掉用户明确要求停下的 CPU,然后把取消覆盖成「成功」。重启后旧句柄没了,那些孤儿由 `reconcile_orphaned_jobs` 收拾。 |
| `app/domain/jobs/__init__.py:_runner` | 进程内任务的派发器:名额、排队中的任务体 | 上限按进程算,第二个进程再给一份 16 个名额(其中后台道最多 4 个,见 register_background_kind)。排着队的任务体只在内存里 —— 重启丢了它们,对应的行还是 queued,由 reconcile_after_restart 按「重启打断」收尾,和正在跑的一样处理。 |
| `app/domain/jobs/__init__.py:RENDER_SLOTS`、`app/domain/jobs/__init__.py:ASR_SLOTS`、`app/domain/jobs/__init__.py:TTS_SLOTS`、`app/domain/jobs/__init__.py:PLUGIN_SLOTS`、`app/media/proxy.py:TRANSCODE_SLOTS`、`app/domain/workflows/node_budget.py:NODE_CONNECTIONS` | 几类重活同时跑几份(导出、识别、合成、插件进程、代理转码),以及工作流引擎能同时占几条库连接 | 名额按进程算:第二个进程再给一份,同时跑的 ffmpeg、模型进程翻倍,机器被压满;引擎那份本来就按本进程的连接池算,不出错。重启后归零,没有要恢复的。 |
| `app/integrations/feishu/inbound.py:_awaiting_replies` | 每个会话里还在等回复的飞书消息(收尾时摘 Typing 反应) | 一轮在哪个进程跑完,就在哪个进程收尾;第二个进程看不见别人贴的反应。重启丢了它,只是那几条消息上的「码字中」不会被摘掉 —— 回复照样发。 |
| `app/integrations/feishu/inbound.py:_paused_typing` | 智能体等选择卡/确认卡时,被暂存的原消息 id(等完再贴回 Typing) | 和 `_awaiting_replies` 同属一个进程;重启丢了它,等待中的 Typing 不会再贴回,回复照样发。第二个进程各存各的。 |
| `app/integrations/feishu/connections.py:_processes` | 每个机器人一个子进程 | 独立进程是 lark SDK 的硬约束(它的 ws 客户端共享模块级事件循环)。第二个后端会**再拉一份**,同一条消息被处理两次。 |
| `app/integrations/feishu/connections.py:_pumps` | 还活着的泵线程(读 worker 输出、写最后一次状态) | 和 `_processes` 同属一个进程。子进程自己退出时连接先从表里摘掉、泵还在写,停机要等的是它们全部 —— 不等就会在库关掉之后才写(测试里写进下一条用例清过的库)。重启时随进程一起没了,不需要恢复。 |
| `app/ai/sidecar/pi_client.py:_LIVE` | 正在跑的 sidecar 轮次 | 同 `_streams`。 |
| `app/domain/browser/__init__.py:_executor_contact` | 最近一次浏览器执行器来认领 / 心跳的时刻 | 只用来把排队超时说清楚(执行器在线 → 「排队太久、前面有几条」,不在 → 「桌面端没开」)。重启后归零,执行器下一拍认领就补上;第二个进程收不到另一边的认领,会把「排队太久」错说成「桌面端没开」—— 错的只是那句话,动作照样按超时收尾。 |
| `app/workers/scheduler.py:_stop_event` | 定时任务线程的停止信号 | 每个进程一个调度线程 —— 多进程下同一条定时任务会被触发多次。 |
| `app/core/outbound_proxy.py:_server`、`app/core/outbound_proxy.py:_tickets` | 出站的守卫代理(只听本机回环)和它发出去的票:yt-dlp、websocket、远程 MCP 这几处不经 httpx 的出网经它过出站检查(core/outbound_guard) | 要用时才起,之后跟进程同生同死;票只在一次调用期间有效,用完收回。重启后重起一个(端口不同),没有要恢复的;第二个进程各起各的,票只对发它的那个进程有效 —— 用它的客户端本来就在同一个进程里。 |
| `app/domain/remote_access/approvals.py:_pending` | 远程访问里等桌面点「允许」的连接请求(ADR 0115),两分钟有效 | 等待它的通道协程在同一个进程里;重启时通道一起断开,手机重连会再开一条新的请求,没有要恢复的。第二个进程看不见别人的请求 —— 通道落在哪个进程、桌面就得问那个进程,所以远程访问(和它的控制连接)只该跑在一个后端进程里。 |
| `app/domain/remote_access/pairing.py:_offers` | 桌面上「用手机扫码添加」那张二维码的一次性口令(ADR 0115 §5),每人一张、五分钟有效 | 它就是「此刻屏幕上那张二维码」:重启后二维码本来就该失效,重新点一次就有新的。第二个进程看不见别人出的口令 —— 和局域网口一样,远程访问只该跑在一个后端进程里。 |
| `app/domain/remote_access/notify.py:_installed` | 推送事件的 flush 钩子此刻挂着的那一个(ADR 0115 §7),`runtime` 起停时装上 / 摘下 | 只是「钩子挂没挂」:重启时 `runtime.start` 重新装上。挂在本进程的 Session 类上,第二个进程有它自己的一个 —— 只有控制连接在线的那个进程会真的报出去。 |
| `app/domain/plugins/catalog_watch.py:_watch_stop`、`app/domain/plugins/catalog_watch.py:_watch_thread` | 插件目录的巡检线程(启动时把每个实例替宿主做的事刷一遍 —— 生成模型、运行时报出的工具 —— 之后每分钟问一次指纹,变了才重新拉) | 重启后重新刷一遍,不丢东西(目录缓存在模型行和 `discovered_tools` 上)。第二个进程会**再巡检一份**:每分钟多问一次 ComfyUI,结果一样,只是多一倍请求。 |

## 三、启动时装配的配置快照

它们把库里的设置装进**本进程**,改完即时生效。不是迁移,是启动装配;第二个进程读同一个库,
所以这一类多进程是安全的,只是"改了设置"要每个进程各自装配一次。

**但在测试套里它们会串台**,而这份清单原先回答不了这件事 —— 它问的是"起第二个进程会怎样",
不是"一条测试改了它、后面的测试会怎样"。实测:一条测试把 `max_retries` PUT 成 6 之后,
同一条"连不上时目录为空"的测试从 4.68 秒涨到 26.37 秒(全量里 49.5 秒,因为还有别处推到了 9)。
**测试全绿,只是慢;而"慢"在三千多个点里是看不见的。**

登记做到了,还原没做到 —— **登记本身制造了一种已受控的错觉**。现在
`tests/conftest.py::_restore_process_snapshots` 每条测试后把它们还原,
`test_process_state_inventory` 断言会串台的那几处都在还原名单里。全量套件因此快了约 9%。

还有两样不在这份清单里、在测试套里同样串台:请求语言(i18n 那个 ContextVar —— 测试都在主线程里跑,一条测试
设成 en 没改回去,这个进程后面的用例全说英文)和进程环境变量(`domain/network` 会按网络设置改写本进程的代理变量)。
`tests/conftest.py::_every_test_starts_from_the_same_process_state` 每条测试前后把它们按回去。后端测试并行跑
(pytest-xdist)之后每个 worker 是一个独立进程、各有一个数据目录,同一个文件的用例会分到不同进程:漏还原的
状态不再是「碰巧被后面某条改回去」,而是随机一批用例中招 —— 所以还原要放在 conftest 里统一做,不靠每条测试自觉。

- `app/core/http_retry.py:_max_retries` — 出站重试次数。调用点散在十几个适配器里,不少拿不到 db 会话。
- `app/core/outbound_guard.py:_allowlist` — 内网访问的允许名单(部署设置里那份,见 domain/outbound_allowlist)。
  用它的地方(fetch_url、HTTP 请求节点)不少拿不到 db 会话。
- `app/core/logging.py:_configured` — 日志装配一次的闸。
- `app/ai/runtime/config.py:_cached`、`app/ai/runtime/config.py:_source` — TTS 运行时配置及其来源。
- `app/ai/sidecar/pi_client.py:_proxy_source` — 出站代理来源。
- 用哪个 ffmpeg:「管理 → 引擎 → FFmpeg」填的路径由 `app/domain/media_tools.py` 写进 `settings` 的 ffmpeg / ffprobe 两项
  (起 ffmpeg 的四十多处都读这两项,不少拿不到 db 会话;ADR 0048)。不是模块级名字,上面的棘轮看不见它,
  `tests/conftest.py::_restore_process_snapshots` 单独还原。
- 代理环境变量本身写在 `app/domain/network.py`(改的是**本进程**的 env,而不是给十几处 `httpx.Client` 逐个传 `proxy=`)。

## 四、纯缓存与去重

重启即重建,多进程下各算各的 —— 代价只是多算一遍。**这一类不构成部署约束**,列在这里是为了
让上面三类的边界清楚:不是所有模块级字典都是问题。

- `app/media/beautify.py:_DETECTOR`、`app/media/beautify.py:_DETECT_LOCK` —
  OpenCV 的 YuNet 人脸检测器(`FaceDetectorYN`,OpenCV 5 移除了 Haar)只在这个进程里加载一份,
  `_DETECT_LOCK` 保护它的检测调用(该调用不是线程安全的)。第二个进程会各自加载一份检测器、各锁各的,不共享用户数据,
  也不影响「能不能起第二个进程」的答案。
- `app/media/resolvers/__init__.py:_resolvers`、`app/media/resolvers/__init__.py:_lock` —
  「页面 → 媒体地址」的站点 resolver 注册表(现在为空),以及登记它时用的那把锁。注册发生在
  import 时(以后每个站点一个模块),重启就按同一份代码重建;多进程下各有一份同样的表。它不存
  用户数据,也不改变「能不能起第二个进程」的答案。
- `app/domain/agent/computer_use.py:_frame_labels` — Computer Use 最近 32 帧里每个控件引用叫什么(`e12` → 「保存 (Button)」),
  只为确认卡上那一句写得出元素的名字(ADR 0123)。重启就丢:卡上退回只写引用,执行不受影响(Electron 按元素身份在当前控件树里找回它,ADR 0123 P3);
  多进程下各记各的 —— 开卡和拍那一帧不在同一个进程时,卡上同样退回只写引用。
- `app/domain/coding_sandbox/container.py:_found`、`app/domain/coding_sandbox/container.py:_missing_until` —
  编码沙箱(ADR 0126 决定 5)找到的容器运行时,以及「没找到」记到什么时候(一分钟)。找到了留到进程结束(探一次要跑 `docker info`),
  没找到只记一分钟 —— Docker Desktop 比后端晚开是常事,而工具清单每一轮都要问一次。重启就重新探;多进程下各探各的。
- `app/core/secrets_at_rest.py:_UNDECRYPTABLE` — 报过「这份密文解不开」的那几段密文。纯去重:
  主密钥换掉之后,每读一次配置都会解一次密,同一个错会刷满日志(2026-10-23 那份日志里就是几十行
  一模一样的 ERROR)。重启后重新报一次,不影响任何数据。
- `app/ai/model_catalog.py:_cache`、`app/ai/model_catalog.py:_refreshing` — 供应商模型清单,带 TTL。
- `app/ai/runtime/remote_size.py:_cache`、`app/ai/runtime/remote_size.py:_refreshing` — 远端权重体积。
- 引擎就绪探测:`app/ai/runtime/tts_models.py:_probes`、`app/ai/runtime/asr_models.py:_probes`、
  `app/ai/runtime/separation_models.py:_probes` —— 都是 `download_state.ProbeCache`(此前两份逐字
  相同的实现,其中一份修过的「探测代次」另一份没有)。探一次要起子进程 `import` 那个引擎,
  重启后重探一遍即可;丢掉的只是"这台机器上问过了"这句话。
  分离那一份是后加的:它此前把"解释器这个文件在不在"当成装没装,于是半装的 venv 报「已安装」
  而每次分离都炸(见 `separation_models` 模块说明)。
- 下载进度:`app/ai/runtime/tts_models.py:_store`、`app/ai/runtime/asr_models.py:_store`、
  `app/ai/runtime/f5_models.py:_store` —— 都是 `download_state.DownloadStore`。
- 本机引擎下载的取消开关:`app/ai/runtime/tts_models.py:_download_scopes`(每个引擎一个
  `AbortScope`,负责停掉 pip / git / worker 的进程树)和
  `app/ai/runtime/tts_models.py:_cancel_pending`、`app/ai/runtime/asr_models.py:_download_scopes`
  与 `app/ai/runtime/asr_models.py:_cancel_pending`(取消后到线程清完半截文件之间的短窗口)、
  `app/ai/runtime/asr_models.py:_engine_locks` 与 `app/ai/runtime/asr_models.py:_engine_locks_guard`
  (同一 ASR 引擎共用一个托管 venv,安装运行环境与删除 venv 按引擎串行)。它们只属于发起下载的那个进程;重启后线程与开关一起消失,
  盘上残留由下一次安装接管。第二个进程看不见另一个的下载,取消请求必须落回原进程。
- `app/ai/runtime/f5_models.py:_failed_at` — 语言包上一次**失败**发生的时刻(UTC ISO),只给
  界面上那句「最后一次 …」用;状态和原因本身在那条 `_store` 记录里。重启后是空的:下载线程本来
  就随进程一起没了,失败记录也一起没了(和上面 `_store` 同一类);多进程下各记各的。
- `app/ai/runtime/separation_models.py:_store`、`app/ai/runtime/denoise_models.py:_store`、`app/ai/runtime/nsfw_models.py:_store` —
  分离引擎、降噪引擎(DeepFilterNet)、本机识别 NSFW 预览图的权重的**安装进度**,都是 `install_state.InstallStore`。和上面两个 `_store`
  同一类:静息时的事实源在盘上(那个托管 venv 的解释器在不在),内存这份只在"正在装"和
  "刚失败"时有话说。重启丢掉的是"有人正在装"这句话,而那个安装线程本来就随进程一起没了 ——
  重启后状态回到 missing,再点一次即可,不会出现"页面说装好了其实没装"。
  多进程下各算各的:A 进程在装,B 进程看到的是 missing。它不构成部署约束,但两个进程同时装
  同一个 venv 会互相踩 —— 当前部署是单后端进程(见第一节),真要起第二个时这一条要一起想。
- `app/ai/runtime/separation_models.py:_install_guard`、`app/ai/runtime/denoise_models.py:_install_guard` —
  分离和降噪引擎的「开始装」与「删除」互斥:下载线程在跑时删除会看到 `installing` 并拒绝,
  删除进行时也不允许再起一个安装。锁本身不存状态,重启后是空的;多进程下各锁各的,
  只靠上面那份 `_store` 判断「正在装」,所以两个进程仍可能同时动同一个目录 —— 当前部署是单后端进程。
- `app/ai/runtime/workers/tts.py:_LOADED` — 已加载的模型。
- `app/ai/runtime/workers/asr.py:_SHERPA_RECOGNIZER` — sherpa-onnx 建好的识别器(**按语种留最近
  一个**:SenseVoice 的语种是构造参数,换语种要另建一个)。一个约 240MB,所以只留一个 —— 重启后
  第一次转写重建一次(实测约 0.35s),多进程下各建各的、不共享。
- `app/ai/runtime/workers/asr.py:_QWEN_LOADED` — Qwen3-ASR 加载好的识别器 + 对齐器(ADR 0122),键是
  (识别仓库, 对齐仓库),**只留最近一套**:换档就先清掉再加载,两套一起留着是几个 GB 的显存/内存。
  重启后第一次转写重新加载一次(0.6B 在 Apple 芯片上约十几秒),多进程下各载各的。
- `app/media/sound_mix.py:_FILTER_SCRIPT_FLAGS`(本机 ffmpeg 从文件读滤镜图用哪种写法)、
  `app/media/video_encoding.py:_HW_SELF_TESTED`(硬件编码小样自检通过过的分辨率与参数)——
  都是"问过 ffmpeg 了"。只记成功的探测,重启后第一次导出再问一遍,多花零点几秒。
- `app/domain/media_tools.py:_status` — 上次探 ffmpeg 的结果(找不找得到、在哪、什么版本),给管理页显示。
  启动时在后台探一次、保存路径和点「重新检测」时重探;生效的 ffmpeg 换了就现探。重启后重探,多进程下各探各的。
- `app/core/db.py:_writers` — 这个进程里谁正攥着 SQLite 的写锁(第一句写在什么时候、哪个线程、从哪一行开始写),只用来在
  database is locked 的报错和「写锁攥太久」的警告里点名,不参与任何判断。重启后是空的,那时也没有在攥锁的事务;多进程下各记各的,
  攥锁的要是另一个进程,报错里说「锁在别的进程手里」。
- `app/api/routes/sequences.py:_SEQUENCE_JSON` — 序列 JSON 按 revision 缓存。每序列一条,不随流量增长。
- `app/media/filmstrip.py:_making` — 每个素材目录一把锁:同一段素材的帧条同时只做一份,后到的等它做完直接拿(画板上同一段
  素材挂了好几处时,此前各起一份 ffmpeg)。帧条本身和「做不出来」的标记都在素材目录里,重启不丢;多进程下各锁各的,
  只是可能多做一遍。每段打开过帧条的素材一条,不随请求数增长。
- `app/domain/model_library/__init__.py:_snapshots`、`app/domain/model_library/__init__.py:_listing_locks` — 模型库(ADR 0034、ADR 0038 §9):每个连接最近一次列出的「哪个文件的预览图在那台服务器上的哪儿」(连同模型旁边的预览视频、别处的示例图、插件交的 NSFW 依据、怎么对上 Civitai 的),以及记着的地址没了时只让插件列一遍的那把锁。重启后是空的:界面要预览图时宿主先替它列一遍。多进程下各记各的,只是多列一遍。
- `app/domain/model_library/previews.py:_indexes`、`app/domain/model_library/previews.py:_fetch_locks`、`app/domain/model_library/previews.py:_slots` — 模型预览图:每个连接「那台服务器上谁有预览图、是图还是视频」的索引的内存那一份(真身在磁盘上,`<数据目录>/model-previews/<连接>/server-previews.json`,说没有的十分钟内不再问)、同一个地址同时被要好几次时只去取一次(只缩一次缩略图、只转一次视频)的每地址一把锁,以及同时去取的名额(每个连接去那台服务器两张,别处的图床全进程三张)。重启后锁和名额是空的、索引从磁盘读回;预览图、缩略图、转好的预览视频本身在磁盘缓存里,不丢。多进程下各记各的,同时取的张数按进程数翻倍。
- `app/domain/model_library/nsfw_local.py:_scores`、`app/domain/model_library/nsfw_local.py:_queue`、`app/domain/model_library/nsfw_local.py:_queued`、`app/domain/model_library/nsfw_local.py:_unreadable`、`app/domain/model_library/nsfw_local.py:_digests`、`app/domain/model_library/nsfw_local.py:_weights`、`app/domain/model_library/nsfw_local.py:_worker`、`app/domain/model_library/nsfw_local.py:_dirty` — 本机识别模型预览图(ADR 0038 §9):按缩略图内容的哈希记的结果的内存那一份(真身在磁盘上,`<数据目录>/nsfw-classifier/scores-<版本>.json`,攒几条写一次、队列空了写)、排着队的缩略图和它们的哈希、这次进程里认不出的、每个缩略图文件的哈希(按修改时间和大小复用)、读进内存的权重(二十来 MB)、那一个后台线程和还没写盘的条数。重启丢掉的是排着的队和没写盘的几条:下次列模型库时还没结果的会重新排进去。多进程下各算各的,同一张图可能被算两遍,写盘时后写的那份为准(都是同一个模型算的同一个数)。
- `app/domain/plugins/catalog_watch.py:_failed` — 插件目录刷不出来时的退避:每个(实例, 能力)记着刷失败时的指纹、连着失败了几次、下次什么时候再试(一分钟起翻倍、最多半小时;那边指纹又变了立刻再试)。重启后是空的:第一次巡检照常整份重拉一遍,之后重新从一分钟退起 —— 多问的只是那一次。多进程下各退各的,刷不出来的那台被多问一倍。
- `app/domain/providers/auth.py:_refresh_failed_at` — 刷新失败冷却。重启后是空的,于是第一次会说「已授权」哪怕它刷不动 —— **这个方向是有意选的**:说成"还不知道"只会晚一次发现,说成"需重新授权"是在没坏的时候喊坏。
- `app/domain/workflows/approvals.py:_RESUMED` — 「这一次等待(运行 + 那张单)的恢复**已经派出去了**」的标记,挡住"同一个等待被两条唤醒路各派一遍"
  (人的决定与重启 resumer 在毫秒级窗口里撞上,而那时库里还没有任何可写的状态)。重启后是空的:进程没了,那几条恢复线程也一起没了,
  下一次唤醒(下一道门上的决定、或者又一次重启)照常派得出去。多进程下各记各的,同一次等待可能被两个进程各派一遍 ——
  而"谁来跑这个任务"本来就是进程内的事(见第五节的 `_RESUMERS`),真要起第二个后端进程时这一条要跟着一起想。
- `app/domain/media_script/container.py:_found`、`app/domain/media_script/container.py:_missing_until` — 本机容器运行时探测结果与否定缓存(60 秒);重启或 `forget()` 后重探,多进程各探各的。
- `app/integrations/feishu/client.py:_token_cache`(租户令牌)、
  `app/integrations/feishu/inbound.py:_seen`(消息去重)、
  `app/integrations/feishu/onboarding.py:_onboard_state`(引导流程)、`app/domain/poem.py:_token`。

## 五、导入期注册表(不是"状态")

模块导入时填一次,之后只读。每个进程都一样,不构成任何约束。

- `app/domain/agent/turn_runtime.py:_current` — 主循环跑一轮用的运行时(生产恒为 pi sidecar;只有测试经 `use_turn_runtime` 换成替身)。
- `app/domain/agent/tools/catalog.py:_DEFINITIONS` — 智能体工具的登记处。`app/agent_tools/` 的各族模块在 import 时
  登记进来(`app.main` 导入一次),之后只读;领域里读工具清单的人只认它,不反过来 import 工具层。
- `app/domain/agent/confirmable/registry.py:_TOOLS` — 确认卡工具的登记表。
- `app/domain/agent/confirmable/registry.py:_FAMILIES` — 按名字前缀认领的一族确认卡(插件工具 `plugin__…`),同样在 import 时登记。
- `app/domain/jobs/__init__.py:_EXECUTION_MODES`(每个 kind 在进程内跑还是交给外部执行器)、
  `app/domain/jobs/__init__.py:_BACKGROUND_KINDS`(哪些 kind 是没人在等的维护活,在派发器里走后台道;目前是预览代理)、
  `app/domain/jobs/__init__.py:_RECEIPT_DELIVERERS`、
  `app/domain/jobs/__init__.py:_SETTLE_LISTENERS`(任务落终态后谁跟着收拾,目前是浏览器:工作流一次运行开的会话随它关)、
  `app/domain/jobs/__init__.py:_CANCEL_LISTENERS`(某种任务被取消时,外面跟着要撤的那张单,和取消同一个事务 —— 目前是发布单)、
  `app/domain/jobs/__init__.py:_RESUMERS`(重启后哪一类任务能**接着干**而不是判失败 —— 目前只有生成:
  提交给供应商之后远端照样在生成、照样扣费。回执本身落在 `Job.payload.remote_task`,不在内存里)
- `app/domain/sequences/undo/registry.py:_REGISTRY`
- `app/domain/workflows/executors/registry.py:_REGISTRY`、
  `app/domain/workflows/executors/registry.py:_PREFIX_REGISTRY`、
  `app/domain/workflows/executors/registry.py:_PREFLIGHTS`、
  `app/domain/workflows/executors/registry.py:_PREFIX_PREFLIGHTS`(节点的运行前检查,import 时登记)
- `app/domain/workflows/approvals.py:_RUN_CARD_SENDER` — 「工作流停在等人确认上,把那张卡发到飞书」的实现。
  组装根在导入期登记(集成层填进来),运行时只读 —— 领域层不认识飞书(见 ADR 0064)。
- `app/domain/workflows/approvals.py:_RUN_CARD_SETTLER` — 「这一次等待结束(取消 / 超时)之后把那张卡收回成
  结果态」的实现。同一个方向:领域只决定**什么时候**要收(判 `feishu_message_id`),怎么改那条消息是集成层的事
  (见 ADR 0069)。它排成 `after_commit`,所以失败也只影响那张卡,不影响已经落库的取消 / 超时。
- `app/domain/workflows/approvals.py:_RESUME_DISPATCHER` — 「把暂停在等人确认上的运行接着派发出去」的实现。
  引擎在 import 时登记自己,运行时只读 —— 反过来让领域去 import 引擎就成了环(tests/test_import_layering 一个环都不许有)。
- `app/domain/workflows/graph_runner.py:_run_graph`、`app/domain/workflows/graph_runner.py:_start_workflow_job`、`app/domain/workflows/graph_runner.py:_continue_called_run` —— 容器类执行器
  (循环体、子图、调用另一个工作流)回头跑图的入口。引擎在模块末尾登记自己,运行时只读;执行器只认识这道缝。
- `app/domain/assets/deletion.py:_guards`、`app/domain/assets/deletion.py:_cleanups` —— 删素材之前的拦截(还在发布的不删)
  与善后(资产库摘掉参考图)。组装根在导入期登记,运行时只读;素材域不认识发布和资产库。
- `app/domain/workflows/deletion.py:_listeners` —— 删工作流之前,依赖它的东西怎么办(定时任务、触发器同一个事务里停用)。
  组装根登记,运行时只读;工作流域不认识定时任务和触发器。
- `app/domain/assets/importer.py:_imported_listeners` —— 有字节的素材入库之后接着做的事(文档的本地解析)。组装根登记,运行时只读。
- `app/domain/plugins/instances.py:_tools_pullers` —— 连接启用 / 换服务器 / 换出站路线之后重拉 MCP 工具清单的实现
  (`plugins.tools.pull_tools_quietly`)。组装根登记,运行时只读;实例那一层不认识工具调用。
- `app/domain/render.py:_export_review_hooks` — 渲染成功后的自动语义视觉质检钩子;分析域在组装根登记
  `review_export`,运行时只读。
- `app/domain/feishu/gateway.py:_TRANSPORT` — 「怎么发飞书」的实现(发文字 / 发卡片 / 取附件 / 加表情 / 列群)。
  组装根在导入期登记(集成层填进来),运行时只读 —— 和上面那条同一个道理:领域层不认识集成层,而两族节点
  (「等人确认」和 4 个飞书能力节点)要的是**同一份**发送原语(见 ADR 0066)。
- - `app/domain/agent/origins.py:_origins`(外部渠道登记的系统提示补充与 turn 收尾回送;飞书在 import 时登记)
- `app/domain/plugins/media_bridge.py:_sink`、`app/domain/plugins/media_bridge.py:_source`
- `app/domain/capabilities/__init__.py:_registry` — 宿主能力的契约表(素材外链、文档解析……,ADR 0031 §5):组装根在导入期
  登记,运行时只读;挑哪一家读的是库里的默认,不在这里。
- `app/domain/capabilities/__init__.py:_uses`、`app/domain/capabilities/__init__.py:_use_finders` — 一项能力「用在哪」
  (ADR 0032 §4):宿主界面入口登记的那几条,和现扫工作流节点、智能体工具的函数。组装根在导入期登记,运行时只读。
- `app/domain/capabilities/__init__.py:_finishers` — 调用类能力的收尾(ADR 0033 §3):智能体、工作流直接调了认领它的
  插件工具之后产出落到哪(文档解析 → 那份文档的一次解析)。组装根在导入期登记,运行时只读。
- `app/domain/plugins/host_capabilities.py:_lookup` — 插件实例变了,去哪查宿主那一侧的对齐钩子:组装根交给它
  `capabilities.instance_hooks`。钩子本身登记在能力表 `_registry` 里(生成:实例 → 连接 + 模型行,见 ADR 0020;
  工具清单:重问插件报了哪些工具),这里不另存一张表(ADR 0032 §1)。
- `app/domain/plugins/service_gate.py:_gate` —— 插件调用之前问一声本机服务(ADR 0041):停着就起、后台刷新目录跳过停着的。
  组装根把 `local_services.GATE` 交给它;插件域不 import 本机服务(那边要反过来调插件)。
- `app/domain/plugins/dynamic_tools.py:_listeners` —— 插件报出的工具清单刷新之后跟着动的那一侧(工作流域:把存着的老节点改写成取代它的工具)。
- `app/domain/plugins/moves.py:_tool_listeners`、`app/domain/providers/moved_models.py:_listeners` —— 插件报的一次性改名
  (`moved`,ADR 0045)落到各领域:工具改了名,工作流节点、画板格子跟着改;模型改了名,生成会话、记录、用量、定时任务、
  画板、工作流里存着的引用跟着改。组装根在导入期登记,运行时只读;做过哪几批记在库里(`plugin_instances.applied_moves`)。
- `app/domain/authority.py:_run_authority` —— 花某人的连接时那道闸(ADR 0047)从哪取「这次运行的授权」:组装根交给它
  `workflows.authority.current_authority`(沿任务父链收,任务和修订都在库里)。供应商、插件两个域不认识工作流。
- `app/domain/workflows/revisions.py:_saved_listeners` —— 存出新的一版之后要告诉谁(ADR 0047:绑着这张图的、别人的定时任务
  要等主人认可,给主人发通知)。组装根在导入期登记 `scheduler.approvals.remind_owners`,运行时只读;去重看库里没读的通知。
- `app/ai/providers/registry.py:_GENERATION_SOURCES` — 生成 Adapter 的动态来源(`plugin:<包 id>` → 插件生成
  供应商)。装了哪些插件在库里,这张表只记「去哪儿问」。

### AI Studio 安装队列

`app/domain/studio_models/library.py:_transitions` 按用户和模型记录正在提交安装、启动、停机或移除的操作。请求结束即释放，防止同一进程里并发清理正在使用的文件。多个后端进程不共享这份集合，不应并行管理同一个模型目录。

`app/domain/studio_models/tasks.py:_runs` 按用户和安装目标保存进度、中止信号和最近结果。进程退出会中止当前传输和受管子进程。保存在模型目录内的清单与可续传片段独立于这些进度记录，重启后用户可以明确继续安装。进度轮询与取消必须落到启动任务的后端进程。

`app/domain/studio_models/runtime/__init__.py` 的 `_slots` 在导入时固定两个引擎，各有一把切换锁、一个中止信号和至多一个受管进程。
同一引擎的安装、切换、停止与卸载必须交给同一桌面后端进程。临时端口和令牌随进程失效，不能从数据库恢复。
关闭桌面后端时调用 `runtime.shutdown()` 中断安装并收回本进程启动的服务，保留已验证的安装包和用户权重。

`app/domain/studio_models/runtime/external.py` 的 `_launchers` 在导入时固定 Ollama 和 LM Studio 两个启动器。每个启动器各自持有启动锁，获得锁后复查端口。同一服务的启动请求必须交给同一桌面后端进程。
Ollama 启动器保存本进程启动的子进程句柄，退出时只回收该子进程。LM Studio 由官方命令行工具通知其守护进程提供服务，生命周期由 LM Studio 管理。已有服务不受影响。

## 六、守着上面那些状态的锁

- `app/domain/studio_models/library.py:_lock` 保护模型操作的登记和释放。
- `app/domain/studio_models/tasks.py:_lock` 保护安装任务状态与并发上限。

这些锁自己不存东西,只让同一个进程里的几条线程轮流碰上面某一份状态:那份状态归哪一类,锁就归哪一类,不另成约束。

- `app/ai/model_catalog.py:_cache_lock`、`app/ai/runtime/remote_size.py:_lock`、`app/ai/runtime/config.py:_lock`、
  `app/ai/runtime/tts_daemon.py:_POOL_LOCK`、`app/ai/runtime/asr_daemon.py:_POOL_LOCK`、`app/ai/sidecar/pi_client.py:_LIVE_LOCK`
- `app/api/routes/oauth.py:_pending_lock`、`app/domain/agent/login.py:_sessions_lock`、`app/domain/agent/stream.py:_streams_lock`、
  `app/domain/blender/bridge.py:_guard`(守 `_locks` 这张表本身)、`app/domain/jobs/__init__.py:_CHILDREN_LOCK`、`app/domain/providers/auth.py:_lock`、
  `app/domain/voices/remote.py:_locks_guard`(守 `_copy_locks` 这张表本身)
- `app/domain/local_services/installer.py:_registry_lock`、`app/domain/local_services/supervisor.py:_registry_lock`
- `app/domain/model_library/__init__.py:_lock`、`app/domain/model_library/__init__.py:_download_submit_lock`、`app/domain/model_library/nsfw_local.py:_lock`、`app/domain/model_library/previews.py:_lock`、
  `app/media/filmstrip.py:_making_guard`(守 `_making` 这张表本身)、`app/domain/poem.py:_token_lock`、
  `app/domain/media_tools.py:_status_lock`(探 ffmpeg 一次一个:启动时的后台探测和管理页的「重新检测」可能撞上)
  `app/media/filmstrip.py:_making_guard`(守 `_making` 这张表本身)、`app/domain/poem.py:_token_lock`、
  `app/domain/workflows/approvals.py:_RESUMED_LOCK`(守 `_RESUMED` 那张表本身,见第四节)、
  `app/core/outbound_proxy.py:_lock`(守 `_tickets` 和起守卫代理那一下)
- `app/domain/remote_access/approvals.py:_lock`(守 `_pending` 那张表本身,见第二节)、`app/domain/remote_access/pairing.py:_lock`(守 `_offers`)
- `app/integrations/feishu/client.py:_token_lock`、`app/integrations/feishu/connections.py:_process_lock`、
  `app/integrations/feishu/inbound.py:_seen_lock`、`app/integrations/feishu/inbound.py:_awaiting_lock`、`app/integrations/feishu/onboarding.py:_onboard_lock`

不守状态、也不构成部署约束的两把:

- `app/domain/documents/local.py:_PDFIUM` —— pdfium 有全局状态、不是线程安全的,本进程里碰它的地方排成一队。每个进程各有一份 pdfium,
  第二个进程互不相干。
- `app/integrations/feishu/worker.py:_write_lock` —— 在飞书机器人的**子进程**里,让几条线程写到标准输出的协议行不交错。

---

## 想起第二个后端进程的话

按上面第一节逐条处理,而不是先去换数据库:

1. **worker_key** —— 已经能配了(`MOSAEL_WORKER_KEY`),这条最省事。
2. **oauth `_pending`** —— 挪进数据库(它本来就有 TTL,是天然的表)。
3. **provider_auth 租约** —— 挪成数据库里的租约行(TTL + 持有者),语义不变。
4. **publish 认领** —— 需要真正的行锁(`SELECT … FOR UPDATE SKIP LOCKED`),**这一条才是换 Postgres 的理由**,而不是"SQLite 不够大"。
5. **agent/login `_sessions`、feishu `_processes`、scheduler** —— 这些绑着子进程,天然属于"某一个进程"。正确做法是把它们从 web 进程里搬出去,成为单独的、只有一份的常驻服务,而不是让每个 web 进程都养一份。
- `app/domain/agent/computer_use.py:_touched_this_turn` — 这一轮智能体有没有经 `computer_act` 动过手(做过一次就置位),回合收尾据此决定要不要让桌面壳熄灭「被控制中」;重启丢掉没关系,那一轮已经结束了。
