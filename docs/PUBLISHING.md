# 发布与账号矩阵

自媒体矩阵运营是核心卖点:多平台账号集中管理 + 成片自动分发。

## 只有一类执行器

平台注册表在 `backend/app/domain/publish/__init__.py`(`PUBLISH_PLATFORMS`),只有需要登录态的
真平台:`douyin` / `xiaohongshu` / `weixin-channels` / `wechat-official` / `bilibili` / `tiktok` / `x` / `youtube`,
默认由**桌面端内嵌浏览器**驱动真实平台页面：发布、封面、正文图与草稿走浏览器池里已登录的账号档案。
微信公众号额外支持可选的 API 直连通道（配置 AppID + AppSecret 后走 `cgi-bin/token` / 素材上传 / `draft/add`），
其余平台目前没有 HTTP/API 直连通道。

### 我们目前能发什么(界面只列 `IMPLEMENTED_KINDS`)

「平台能发」(注册表的 `kinds`)与「我们已经会发」(`IMPLEMENTED_KINDS`)是两件事,由棘轮
`test_publish_adapter_supports_match_registry` 对齐;界面的「内容类型」只列后者。注册表还声明了
B站 / YouTube 的图文形态,但没有对应适配器,所以不出现。

| 平台 | 视频 | 图文 | 文章(专栏) |
| --- | --- | --- | --- |
| 小红书 | ✓ | ✓ ≤18 图 / 正文 ≤1000 | ✓ 长文:标题 64、封面可选（编辑器顶部「添加封面 → 自定义封面」，未传则由平台生成；先「一键排版」再「下一步」） |
| 抖音 | ✓ | ✓ ≤35 图 / 标题 20 / 描述 1000 | ✓ 文章:标题 30 / 摘要 30 / 正文 20000，**封面必填一张** |
| 微信视频号 | ✓ | ✓ ≤18 图 / 标题 22 / 描述 1000 | — |
| Bilibili | ✓ | — | ✓ 专栏:标题 50 / 正文 100000；发布设置「自定义封面」可选（未设置自动抓取正文开头） |
| TikTok | ✓ | ✓ 照片轮播 ≤35 / 标题 90 / 描述 4000 | — |
| X | ✓ | ✓ ≤4 图 / ≥280 字 | ✓ 长文(Articles):标题 ≤100；封面可选（Add photos or video 上传并裁剪应用） |
| YouTube | ✓ | — | —（YouTube 没有长文形态;文字向只有**社区帖**,入口在频道页「创建 → 发帖」,不在 Studio。当前账号还没有频道，见 ADR 0079 补记） |
| 微信公众号 | — | — | `article`:文档编辑器 / 工作流 / 智能体共用排版 → 公众号后台草稿；浏览器池通道封面可选，API 直连通道需要封面；正文可含本地图片；不直接群发 |

文章那一档要不要图,由平台的 `content.article.cover` 声明(`required` / `optional` / `none`)——
抖音文章是 `required`,微信公众号草稿 / 小红书长文 / B站专栏 / X 长文是 `optional`(可给可不给);
小红书网页长文在「添加封面 → 自定义封面」上传并裁剪为 9:15,不传则由平台按正文生成。
界面上的提示、字段显隐与投稿时的校验都读这一处,平台名不写进通用表单。

### 显式发布动作

任务动作由平台声明 `PLATFORM_ACTIONS`:

| 平台 | 可用动作 |
| --- | --- |
| 微信公众号 | `draft`(保存为草稿) |
| 其余平台 | `publish`(正式发表) |

- 动作在创建任务时写入 `options.action`,任务接口返回 `action`,发布列表显示草稿 / 发表 / 群发徽标;
- `mass_send` 已保留在全局动作词表里,但只有平台声明并实现后才会出现选项,不会静默执行;
- 文档编辑器、工作流 `publish` 节点、智能体 `publish_asset` 共用 `start_publish` 校验,不支持的动作直接拒绝。

### 微信公众号文章

- 文档编辑器「保存到公众号草稿」直接读取当前笔记的标题与 Markdown,用与编辑器同款 Tiptap 解析后
  套 6 套内联样式主题并保存为草稿;
- 工作流 / 智能体的文章正文同样由共享渲染器 `frontend/src/shared/wechatFormat.ts` 生成(可指定 `theme`);
  已经排好版的 HTML 不会被重复包裹;
- 代码块使用 Shiki TextMate 语法（按浅色/深色切换主题）生成逐 token 内联颜色，避免公众号清掉 class/style 表；表格、嵌套列表、标点保护等规则见黄金测试;
- 正文里的 `mosael-asset:<id>` 本地图片会先变成 `MOSAEL_WX_IMAGE_<id>` 占位,执行器认领任务时解析出
  `inline_media` 路径,打开公众号编辑器后逐张上传并替换;缺图时任务直接失败,不静默丢图;
- 封面可选:选中后走真实图片库上传与裁剪确认;不选则草稿保持无封面;
- 作者、摘要作为平台文本选项(`author` / `digest`)传入,由适配器写入后台表单;
- 当前只保存草稿,不自动点正式发表或群发(涉及创作声明与管理员扫码);
- 保存草稿成功后记录后台 URL 里的 `appmsgid` 并生成不带会话 `token` 的草稿后台地址，发布列表显示「草稿 appmsgid」与「打开草稿后台」。`appmsgid` 只用于公众号网页后台定位草稿，**不是**公众号 API 返回的草稿 `media_id`；正式发表/群发的作品 ID 与链接继续走通用 `post_id / url` 字段。

#### 公众号 API 直连通道

账号配置可选填：

- `wechat_api_app_id`：公众号 AppID
- `wechat_api_app_secret`：公众号 AppSecret（加密保存；API 响应中脱敏）

两者必须同时配置：填齐后该账号的公众号文章任务由发布执行器直接调用公众号 API（`cgi-bin/token` →
永久素材上传封面 → `media/uploadimg` 上传正文图片 → `draft/add`），不再打开浏览器；只配置其中一项会被拒绝，两项都空则继续走浏览器池。

- API 通道的草稿要求一张封面（`thumb_media_id`），无封面会明确失败；浏览器池通道仍允许无封面草稿；
- API 草稿返回 `media_id` 并作为 `post_id` 记录（结果 `ids.media_id`），没有公开作品链接；发布列表显示「草稿 media_id」；
- 正文中的 `MOSAEL_WX_IMAGE_<id>` 会先通过 `media/uploadimg` 换成微信图片 URL 再写入草稿内容；
- 仅实现草稿保存；正式发表/群发不在此通道内。

### 通知与账号

- 当前失败通知复用站内通知的 `publish` 类型;
- 一个任务只绑定一个账号,不做多账号自动轮换;
- 账号配置只用于登录与平台基础配置,不保存发布默认值;主题、作者、摘要、封面等每次由发布请求或工作流/智能体显式传入。

### X 帖子

X 的图文与视频都没有独立标题:图文正文是一条加权 ≤280 的正文,视频把标题与描述合并后同样按加权
长度校验。URL 固定按 23 计,ASCII/Latin 按 1 计,其余(CJK/全角/emoji 等)按 2 计;前端实时计数与后端
`start_publish` 使用同一规则。

事实来源与逐平台的真机核对记录见 [ADR 0076](adr/0076-auto-publish-image-text-and-articles.md);
「怎么进这一页、怎么判成功、哪些浮层要关」写在契约里,见下一节与
[ADR 0080](adr/0080-publish-automation-contract-and-pipeline.md)。

后端只负责入队(`status=pending`),真正干活的是 Electron 里的发布执行器。所以**网页版无法发布**
——UI 会提示"需要桌面端"。

> 曾经还有一个 `executor` 字段区分 `local`(`folder` 投递到本地目录、`webhook` POST 给外部自动化)
> 与 `browser`。那两个从来不是「账号」:没有登录身份、没有平台,却因为 `create_account` 无条件建档,
> 每存在一个就在浏览器池里留一个永远不会有登录态的空壳。它们代表的能力已从产品中移除,`executor`
> 字段连同散在领域层、worker 与两个前端组件里的 9 处分叉一并删除。升级时自动清理旧数据。
>
> 注意别和**定时任务的 webhook 触发器**搞混——那个仍然存在,是「外部 POST 进来触发工作流」,
> 与「发布到 webhook」是相反方向的两件事。

平台元数据里还有 `title_max`(抖音 30 / 小红书 20 / 视频号 16 / B站 80,创建任务时即校验)、
`short_title`(视频号需要)、`PLATFORM_ALIASES`(接受"抖音"/"b站"/"xhs"/"视频号"等中文别名)。

## worker 协议(后端 ↔ 桌面执行器)

执行器是个没有用户会话的 Node 进程,走 `/api/publish/worker/*`。这条通道**要带共享密钥**
(`X-Mosael-Worker-Key`,由 `require_worker_key` 校验)—— 「只监听 127.0.0.1」挡不住浏览器:
用户随便打开一个网页就能 POST 到本机。真正把执行器和网页分开的是那把密钥(见
`backend/app/core/worker_key.py`)。**打包版由 Electron 壳生成,只经 `MOSAEL_WORKER_KEY`
环境变量交给后端和执行器,不写数据目录** —— 0600 挡得住别的用户,挡不住同用户的插件。只有开发态
(壳没给环境变量)才退回写文件。跨机部署时两边配同一个 `MOSAEL_WORKER_KEY`。

| 端点 | 用途 |
| --- | --- |
| `POST /worker/claim` | 认领最老的 pending 任务并原子翻成 running。带上执行器身份(`worker`),排除**任何执行器**正在跑的账号 → 同账号串行 |
| `PATCH /worker/report` | 回报富状态:`pending/running/success/failed/login_required/waiting_manual/permission_required/blocked/cancelled`(权威清单在 `domain/publish.TASK_STATUSES`,`report_task` 按它校验)。`success` 时带上 `post`(见下) |
| `POST /worker/claim-check` | 认领一个待复检登录态的账号 |
| `POST /worker/mark-due` | 开机全量巡检:把所有账号标记待复检 |
| `PATCH /worker/account` | 回写 `binding_status` / `last_error` / `profile_name`(平台侧昵称) |
| `POST /worker/heartbeat` | 每拍心跳(空闲约 4s、忙时 0.5s);后端 30s 内有心跳即判在线(`worker_online`) |

任务富状态会同步映射到任务总线的 `job`,并产生站内通知(成功/失败/需重登/被拦截…)。
**已取消的任务不给后到的回报复活**(`report_task` 里的规则)。

### 认领回来的任务长什么样

执行器从 `claim` 拿到的只有**一种形状**(ADR 0080 的迁移纪律:旧数据在启动时补齐,读的一侧
不再有「没有就用默认值」那种兼容分支):

| 字段 | 说明 |
| --- | --- |
| `content_kind` | `video` / `image-text` / `article`,**必填** |
| `media_paths` | 素材路径,**按发出去的顺序**;视频就是只有一个元素的列表 |
| `body` | 图文 / 文章的正文;视频这一档是空串 |
| `title` / `tags` / `options` | 与发布页同源;`options` 在**建任务时**就补齐并校验过,执行器拿到的永远是完整字典 |

协议里**没有** `asset_id` 单数、也没有 `video_path`:视频就是 `media_paths[0]`。形状与素材
的旧写法只存在于迁移脚本里(见 `backend/app/db/migrations.py` 的 publish 两条)。

### 发出去的那条作品(`post`)

发成功时,任务记下这条作品在平台上的 ID 与链接(`publish_tasks.post`:`platform / post_id /
url / ids / published_at`),之后按作品 ID 查数据(TikHub 之类)就靠它。任务列表接口、job 结果
(工作流发布节点的 `post_id` / `post_url` 输出)、智能体的 `list_publish_tasks` 都能读到。

ID 是执行器从**平台自己的发布接口的响应**里读的(`electron/browser/publish/publishedPost.ts`):
点提交前开始监听那一个接口,等到平台确认后停。读原文而不是 JSON.parse —— 抖音 / TikTok
的 19 位 ID 过一次 JS 数字就错了;每个平台的 ID 都有形状校验。读不到就是空 `post_id`,不编。
YouTube 另有一路:详情页上的 youtu.be 链接(适配器早就在读,用来认「这一支」)。

监听用的是上传视频时已经 attach 的 debugger,只在「提交 → 等确认」这一段 `Network.enable`,
停下就 `Network.disable` —— 不违反下面「不常驻 CDP」那一条。

> 各平台发布接口的地址与字段来自它们的网页端在用的那一版;平台改版后读不到时,执行器日志里
> `runTask post:` 那一行会列出截到了哪些响应、读出了什么,照着改 `POST_SOURCES` 即可。

### 多个执行器

支持,而且**必须靠身份区分**。回收悬挂任务有两条判据:

1. **「这个账号不在我当前在跑的集合里」** —— 只有**认领者**说了才算数,所以它只作用于
   `claimed_by` 等于自己的任务。拿自己的集合去判别人的任务,结论必然是"孤儿",于是两个
   执行器会互相把对方正在跑的任务标成失败,而错误文案还写着「请到平台确认是否已发布」。
2. **「多久没动静了」**(`STALE_RUNNING_MINUTES`)—— 这条是全局的,而且必须是:执行器彻底
   死掉之后没人再来认领它的任务,只有这条能把它们收回来。

执行器的身份跨重启稳定(`userData/publish-worker.id`,可用 `MOSAEL_WORKER_ID` 覆盖 ——
容器里数据目录常常是临时的)。**稳定是必需的**:重启后第一拍要认出自己那些没跑完的任务,
那正是判据 1 存在的理由。不报身份的老执行器行为不变(单执行器部署)。

回收一律置 `failed` 而不是重排:任务可能其实已经发出去了,重排会造成重复投稿。

## 平台契约与判定口径(改适配器前先读这一节)

每个平台"发布这件事"写成一份**契约**(`electron/browser/publish/platformContract.ts`、`platformContracts.ts`):
按形状的入口(直连地址 / 要点的 tab)、按形状的文件框、提交按钮、**成功信号**、要关的浮层。
页面上的中文与 CSS 在 `electron/browser/publish/selectors.ts`(匹配真实站点的词表,豁免翻译),契约引用它。

改某平台之前,先分清它属于哪一类:

| 你要改的 | 改哪里 |
| --- | --- |
| 投稿地址 / tab 文案 / 文件框 / 提交按钮 / 成功判据 / 该关的提示框 | **契约**(`platformContracts.ts`)+ 必要时 `selectors.ts` |
| 那个平台特有的动作(逗号成段、zone 编辑器、封面、视频 ID 核对) | 适配器本身 |
| "这一次到底成没成"的口径 | **`electron/browser/publish/verify.ts`**(`textEntered` / `linesEntered` / `successVisible` / `awaitResult`) |
| "平台弹了个东西挡住下一步" | **`electron/browser/publish/overlays.ts`** 的规则 + `selectors.ts` 的 `overlays` |

执行器在**每一步之前**统一清一遍浮层(`publishWorker` 的 `step()`),适配器不需要记得"这里可能有个提示框"。

**改契约的代价**:平台改版导致契约失配时,`platformContracts.pipeline.test.ts`(假页面 + 平台 × 形状自动展开)
会先在 CI 里红;真机失败时也会说出具体是哪一步、缺什么,而不是一句"未确认发布"。

**旧数据不许用运行时分支兼容**:任务与工作流图里的旧形状由迁移一次补齐(见
[ADR 0080](adr/0080-publish-automation-contract-and-pipeline.md)),读的一侧只认新形状。

## 账号矩阵

账号矩阵已从发布页抽离到独立的**「浏览器池」tab**(见 [ARCHITECTURE.md](ARCHITECTURE.md) 的 `browser/` 子系统):
发布账号 = 挂了平台的浏览器档案(`publish_accounts.profile_id`),与不挂平台的通用档案同屏管理。
发布页现在只做发布本身(发布记录 + 新建发布),账号的「增」和「管」都归口浏览器池。

- 每账号一张卡:平台、登录态徽标、平台昵称、上次检测、最近错误、登录/复检、启停开关、右键重命名/删除。
- **登录会话持久化**:每发布账号一个 Electron `persist:mosael-<accountId>` 分区(`~/Library/Application Support/Mosael/Partitions/`),重启不掉登录——这是"睡一觉起来照常自动发"的基础;账号并入浏览器池时**沿用这个既有分区**,登录态不丢。通用档案则用 `persist:pool-<id>`。
- **账号归人,默认私有**:发布账号是某人在平台上的登录态,建的人就是主人(`owner_user_id`),默认只有他自己
  看得见、用得上;要给同事用,由主人在卡片上共享到工作区(账号和它的浏览器档案一起共享、一起收回,见
  `domain/sharing`)。**私有账号只有主人和被共享到的人能用来发布** —— 在 `publish.start_publish` 这一处查,
  发布页、工作流发布节点、智能体 `publish_asset` 卡都经过它,拒绝时回一句说清怎么办的话
  (`shareErr_notUsable_publishAccount`)。谁在发:发布页是当前用户;工作流是这次运行的操作人,定时任务 /
  webhook 触发的运行记在**任务主人**头上;确认卡是批准它的人。执行器认领的是建任务时已经过闸的任务,不再重查。
  详见 [PERMISSION_MODEL.md §3.6](PERMISSION_MODEL.md)。
- **登录态复检**:执行器空闲时后台静默巡检(bound/login_required 超过 12h 或 unknown 即到期),把 UI 拉回真实状态。手动「复检」把账号打回 `unknown` 让下一轮立刻认领。

### checking 卡死的自愈(踩过的坑)

账号被翻成 `checking` 后,若执行器中途崩溃/出错,它**不在任何认领条件里**,会永久卡死。三重保险:

1. 后端 `claim_check` 把**超过 10 分钟仍是 checking** 的账号视为悬挂,重新认领;
2. 执行器复检的 catch 里把账号翻回复检前的状态,绝不留在 checking;
3. 「复检」按钮在 checking 态**不禁用**,作为手动逃生口。

---

## ⚠️ 内嵌浏览器的硬约束(改动前必读)

这两条是付出真实调试代价换来的,违反会立刻表现为"页面打不开 / 点登录卡死"。

### 1. 禁止给账号视图常驻 attach CDP debugger

曾为反检测用 `wc.debugger.attach("1.3")` + `Page.enable` + `Page.addScriptToEvaluateOnNewDocument`
注入 navigator 补丁。结果:**bilibili / 小红书 / 视频号这类重前端 SPA 渲染直接坏掉、页面空白、`loadURL` 长时间不 resolve**。
单变量 A/B 确认:关掉 debugger 后登录页正常渲染出二维码与表单。前身项目从没这东西,所以"原来都能打开"。

**反检测只保留不需要 debugger、不破坏渲染的两条**(已验证 `navigator.webdriver=false`、UA 无 Electron):

- 引擎层:`app.commandLine.appendSwitch("disable-blink-features", "AutomationControlled")`(`electron/main.cjs`)
- UA 层:`platformUserAgent()` 去掉 UA 里的 `Electron/x.y.z` 标识(`accountViews.ts`)

debugger 只允许 **文件上传时按需 attach**(`pageDriver` 的 `DOM.setFileInputFiles`,JS 无法给 file input 赋值),用完不常驻。

### 2. `openLogin` 里登录导航必须 fire-and-forget

`await driver.goto(loginUrl)` 会等**整页加载完**才返回 → IPC 不 resolve → 登录按钮一直转
(重站 + 后台巡检争用时实测 18s)。正确做法:`views.show()` 亮出视图后 `void driver.goto(...)` 立即返回,
poll 循环接管登录态判断。改后登录 IPC **8ms** 返回,视图立刻显示并随加载出二维码。

### 3. 文字字段优先模拟真人打字

标题、短简介、标签这类短文本优先用 `PageDriver.typeInto` / `typeLines` / `type` 发送真实按键
(`isTrusted=true`,带逐字间隔和停顿),而不是直接写 value / `execCommand('insertText')`。
超过 480 字的长正文、排版后的富文本 HTML(如公众号文章)仍走粘贴/整段写入——真人也不会逐字敲长文。
平台自动补全改写或真实输入落不稳时,统一 `typeOrFill` / `typeTextOrPaste` 会先清空再降级到 DOM 事件,
并在 `publisher.log` 记下 `typed (trusted)` 或 fallback。

### 4. 看门狗与后台巡检的固有慢

`pageDriver.goto` 的 `loadURL` 有 45s 看门狗、`evaluate` 有 20s 看门狗(老版无超时,靠自然 resolve)。
**后台巡检**(`checkAccountStatus`)在视图 **不 show、零尺寸** 的状态下加载,Chromium 会节流隐藏视图,
重站可能很慢甚至撞 45s——这是隐藏视图的固有特性,不是 bug;**前台登录**(视图 show)则正常。

## 调试

日志:`~/Library/Application Support/Mosael/logs/publisher.log` —— 认领、runTask 各步、goto(含 loaded/timeout/rejected)、
checkLogin 结果、复检、回报,以及所有原本会被静默吞掉的 catch,全部有记录。

> **观测器效应警告**:用 `--remote-debugging-port` 起 App 会与 `wc.debugger` 争用,把 `sendCommand`
> 拖慢到 20+ 秒,足以掩盖或伪造时序问题。**别用它测 debugger/加载时序相关的东西**。

## 自动发布的串法

发布节点可以挂进工作流:`开始 → 导出时间线 → 发布`(`publish` 节点引用 `account_id` + `{{export.asset_id}}`),
再由定时任务(interval/daily/weekly/webhook)触发 → 全自动"剪辑成片 → 分发到矩阵账号"。
定时触发的运行替**任务主人**发:图里引用的账号得是主人自己的、或共享给了工作区的,否则那一次运行带着
「这个发布账号属于别人且没有共享出来」失败。节点的账号下拉只列当前用户能用的账号。
批量则是「工作流 × 参数行」,逐行跑、单行失败不打断整批。
