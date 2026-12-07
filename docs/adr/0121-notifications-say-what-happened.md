# 0121 — 系统通知把事说清楚:端到端加密的通知详情、按对象分组、点开直达

- 状态:已采纳 —— 2026-12-07(维护者:「121 继续，按照你觉得合适的规划」);四条见文末「已拍板」,第 4 条随之实现
- 日期:2026-12-05
- 相关:ADR 0115(设备绑定、Cloud 中转与推送,拍板 4「推送默认只写任务种类 + 状态」)、ADR 0114(iOS 客户端)、
  ADR 0044(智能体对话按出处分)、
  `backend/app/domain/remote_access/{notify,runtime}.py`、`cloud/src/cloud/remote/push.py`、
  `ios/Packages/MosaelKit/Sources/MosaelCore/PushCenter.swift`、`ios/App/MosaelApp.swift`

## 背景

维护者反馈:「iOS 系统层面的通知不够详细」。2026-12-05 逐条走查 App 能收到的系统通知:

| 通知 | 谁生成 | 标题 | 正文 | subtitle | thread-id | category | 点开 |
|---|---|---|---|---|---|---|---|
| 任务完成 | 后端 `notify.job_event`(按任务目录 `announce`)→ Cloud `PushRelay._alert` | 任务种类(「AI 生成」) | 「完成了」 | 无 | `jobs` | 无 | 只打开 App(载荷里的 `job_id` 没人读) |
| 任务失败 | 同上 | 任务种类 | 「没有成功,打开 Mosael 看看原因」 | 无 | `jobs` | 无 | 只打开 App |
| 确认卡等批 | 后端 `notify.confirmation_event`(等 5 秒,自动放行的不报)→ Cloud | 「Mosael」 | 「有一张确认卡等你批」 | 无 | `confirmations` | 无 | 只打开 App |
| 智能体回复 | —— | —— | —— | —— | —— | —— | **不推** |
| 实时活动(远程更新) | 后端 `job` 事件 → Cloud `_activities` | 手机开活动时自己写的种类名 | 状态 / 进度 | —— | —— | —— | 打开 App |
| 实时活动(本地) | `LiveActivityPublisher`(App 在前台时) | 同上 | `job.message` | —— | —— | —— | 打开 App |

App 里没有本地 `UNNotificationRequest`,也没有 Notification Service Extension;前台时 `AppDelegate.willPresent`
让确认卡弹横幅,其余只进通知中心。

问题集中在三处:

1. **说不出是哪件事**。三台电脑、五个工作区、同时跑四个生成时,锁屏上是四条一模一样的「AI 生成 · 完成了」。
2. **说不出结果**。失败只叫人「打开看看」;确认卡不说在等什么批;智能体回完话根本不推 —— 而「交代给智能体、走开、回复到了再回来」
   正是手机上最常见的用法。
3. **点了不到地方**。点任何通知都只是打开 App 停在上次那一页。

ADR 0115 拍板 4 把推送限制在「种类 + 状态」,理由是**推送经过 Cloud,不能让 Cloud 看见标题和正文**,并注明「显示任务标题要端到端加密」。
本 ADR 就是那一步。

## 决策

### 1. 详情端到端加密:电脑封、Cloud 只转、手机的通知扩展拆

通知分两层:

- **明文层**(Cloud 看得见,和今天一样):主机写好的两种语言的通用文案 —— 任务种类 + 状态、「有一张确认卡」、「有一条新回复」。
  手机拆不开详情时(换了电脑、扩展超时、密钥对不上),系统照样显示这一层,不会是空白;
- **密封层**(只有那部手机拆得开):标题、subtitle、正文、分组、点开去哪儿。Cloud 原样放进 APNs 载荷,并加
  `mutable-content: 1` 唤起手机上的 Notification Service Extension 解开、替换。

**密钥不用新交换**。ADR 0115 的通道本来就是两把静态 X25519 钥匙:电脑上每个人一把主机钥匙(`RemoteHost.private_key`),
手机每次连一台电脑生成一把设备钥匙(公钥记在 `RemoteDevice.public_key`,也就是「已允许的设备」那一行)。两头各算一次 DH 就得到同一份密钥:

```
seal_key = HKDF-SHA256(ikm = X25519(主机私钥, 设备公钥), salt = 空, info = "mosael/push-seal/v1", 32 字节)
密文     = base64url( nonce(12) ‖ ChaCha20-Poly1305(seal_key, nonce, 详情 JSON, aad = "mosael/push-seal/v1") )
```

- **撤销即失效**:在电脑上移除一台设备,它那一行没了,电脑从此不再为它封;不需要另外的轮换机制;
- **一台设备一份密文**:主机在事件里带 `sealed: {设备公钥: 密文}`,只封给**当前允许的**设备;手机登记通知令牌时把这次连接的
  设备公钥一起交给 Cloud(公钥本来就是公开的),Cloud 按公钥挑出那一份放进那一台的推送 —— 一台手机收不到给另一台的密文;
- **主机私钥不出电脑,设备私钥不出手机**:手机只把算好的 `seal_key` 存进 App 与扩展共用的钥匙串(App Group 访问组,
  `AfterFirstUnlockThisDeviceOnly`),扩展只读这一把。

### 2. 详情里写什么

密封层的 JSON(`v = 1`):

```json
{"v": 1,
 "text": {"zh": {"title": "…", "subtitle": "…", "body": "…"}, "en": {…}},
 "thread": "chat:<会话 id>",
 "link": {"to": "conversation", "workspace": "<工作区 id>", "id": "<会话 id>"}}
```

用户写的内容(对话标题、回复)两种语言一样,模板句子各写一份;手机按自己的语言挑。四种通知:

| 通知 | 标题 | subtitle | 正文 | thread | 点开 |
|---|---|---|---|---|---|
| 智能体回复(**新**) | 对话标题 | 电脑名 · 工作区名 | 回复的开头(去掉 Markdown,≤ 140 字);出错时是出错原因 | `chat:<会话>` | 那段对话 |
| 任务完成 | 那件事的名字(任务的 `payload.subject`,如提示词、工作流名;没有就任务种类) | 同上 | 「AI 生成完成 · 」+ 任务自己的那句话(按手机语言重新渲染) | `jobs:<工作区>` | 生成类(AI 生成 / 语音 / 播客)→ 创作页上那件作品;其余任务手机上没有专门的一页,只打开 App |
| 任务失败 | 同上 | 同上 | 「AI 生成失败 · 」+ 失败原因 | 同上 | 同上 |
| 确认卡等批 | 发起它的对话标题(外部智能体开的卡写「确认卡」) | 同上 | 卡上那句话(如「删除 3 个素材」) | `confirmations` | 那段对话(没有会话的卡只打开 App) |

`category` 和 `thread-id` 明文层就带(`mosael.reply` / `mosael.job` / `mosael.confirmation`,分组 `replies` / `jobs` / `confirmations`;Cloud 按事件种类写,不含内容;扩展拆开后把分组换成上表那一列):App 启动时注册这三类,
各带一句「隐藏预览」时的占位文案(锁屏关了预览时显示「一条新回复」而不是「通知」),以后给确认卡加「批准 / 拒绝」按钮也挂在这里。

### 3. 智能体回复什么时候推

一轮对话从「在跑」回到「空闲」时(和任务同一条 flush 钩子),满足以下条件才推:

- 对话的主人控制连接在线(和任务同一条);来自飞书的对话不推(飞书自己有消息);
- 这一轮跑了 **≥ 20 秒**(从人发出那句话算起),或者出错了 —— 坐在电脑前一问一答的那几轮不打扰手机(待拍板 3);
- 同一条回复只推一次(会话被重复拨回 idle 时按回复那条消息的 id 去重)。

「人自己按了停止」这件事不落库(只在那一轮的运行时里),所以被停下的长轮次也会推一条;它的正文是停下前说到的那一段。

App 在前台时:回复通知只进通知中心,不弹横幅(对话页本来就在流式显示)。

### 4. 点开直达

扩展把 `link` 放进通知的 `userInfo`;App 委托收到「点了通知」交给 `NotificationRouter`(MosaelCore,`@Observable`),
它记下一条待去的地方;四个分区订阅它:切到对应分区,工作区不同先切工作区,再把对话 / 作品压进导航栈。没连上电脑时先存着,连上再去。

### 5. 协议改动

主机 → Cloud(控制通道文本帧):

```json
{"type": "job", "job": {"id", "state", "progress", "alert": 文案?}, "sealed": {"<设备公钥>": "<密文>"}?}
{"type": "confirmation", "alert": 文案, "sealed": {…}}
{"type": "reply", "alert": 文案, "sealed": {…}}
```

手机 → Cloud:`PUT /remote/push/alert {token, environment, locale, seal_key}` —— `seal_key` 是这次连接的设备公钥(必填)。
Cloud 的推送令牌表加 `seal_key` 列;迁移删掉旧的通知令牌行(它们没有 `seal_key`,手机下次连上会重新登记),不留兼容分支。

APNs 载荷:

```json
{"aps": {"alert": {"title": "AI 生成", "body": "完成了"}, "sound": "default", "thread-id": "jobs",
         "category": "mosael.job", "mutable-content": 1},
 "sealed": "<给这台手机的密文>"}
```

`sealed` 截到 3000 字节以内(APNs 上限 4KB);主机侧已按字数裁好,超了就不带密封层,只发明文。

## 后果

- Cloud 看到的东西和今天一样多(种类 + 状态 + 一串设备公钥),拍板 4 的约束不变;
- 手机多了一个扩展目标(`MosaelNotifications`)和一个无依赖的小包 `MosaelPush`(封装格式、钥匙串、详情解析),App 与扩展共用,
  有一份 Python 生成的测试向量保证两边一致;
- 设备钥匙按连接生成:换一台电脑、重新扫码后,旧电脑发来的通知拆不开,退回明文层 —— 正确行为;
- 远程会话依旧不读手机的语言设置:详情两种语言都封进去,单条推送多几百字节;
- 电脑名取本机主机名(和报给 Cloud 的设备名同一个);主机名没设好的 Mac 上它可能是一串 IP。

## 实现

- 电脑:`remote_access/seal.py`(封装)、`notices.py`(写什么)、`notify.py`(flush 钩子多认一种「一轮收尾」,事件带 `sealed`)、`runtime.py`(在线程里读库封好再发;回复的 20 秒门槛与去重);
- Cloud:推送令牌表加 `seal_key`(迁移 0035 删旧的通知令牌),`PUT /remote/push/alert` 要求 `seal_key`,`PushRelay` 认 `reply`、按公钥挑密文、写 `category` 与 `mutable-content`;
- iOS:`MosaelPush`(封装、详情、钥匙串、改写、三类通知)、`MosaelNotifications` 扩展、`PushCenter` 登记时带设备公钥并把钥匙交给扩展、`NotificationRouter` 与四个分区的跳转;
- 契约:`contracts/push-seal-cases.json`,后端 `tests/test_remote_notices.py` 与 iOS `MosaelPushTests` 各跑一遍。

## 验证记录

2026-12-06,模拟器 iPhone 17 Pro(iOS 26)走真推送:隔离 Cloud 接 APNs sandbox,电脑端是一个独立数据目录的后端,手机语言英文。
四种通知都由通知扩展拆开密封层后显示,标题 / subtitle / 正文如下(subtitle 一律是「电脑名 · 工作区名」;这次的电脑名
显示成局域网 IP「192.168.5.57」,见「后果」最后一条):

| 通知 | 怎么触发 | 锁屏 / 通知中心上显示 | 点开 |
|---|---|---|---|
| 智能体回复(出错) | 没配模型的对话里发一句话 | 「夜景片头文案」/「This turn failed · 还没有选好对话模型:…」 | 直达那段对话 ✅ |
| 任务完成 | 导入一段视频后转 GIF | 「城市夜景延时.mp4」/「Video to GIF finished · GIF created」 | 只打开 App(转 GIF 不是作品类任务,按设计) |
| 任务失败(作品类) | 图像生成连到一个拒绝连接的本机端点 | 「海边灯塔,长曝光」/「AI generation failed · OpenAI request failed: [Errno 61] Connection refused」 | 直达创作页上那件作品 ✅ |
| 确认卡等批 | 外部智能体开一张删除素材的卡 | 「Confirmation」/「Permanently delete 1 assets (城市夜景延时.mp4) — the files are removed from disk and cannot be recovered」 | 只打开 App(没有会话的卡,按设计) |

三类通知在通知中心里各成一组,互不叠在一起;App 在前台时回复只进通知中心、确认卡照常弹横幅。

走查中修掉的一个问题:App 委托原先用 async 版的 `userNotificationCenter(_:didReceive:)`,async 函数返回后系统的完成回调落在
并发线程池上,UIKit 在那里断言主线程 —— **一点通知 App 就崩溃(SIGABRT)**。改为完成回调写法,conformance 标 `@preconcurrency`,
两个回调都在主线程跑(`ios/App/MosaelApp.swift`)。

模拟器上的限制:锁屏状态下点通知,系统只提示侧滑出「打开」,不执行默认动作(SpringBoard 日志 `didExecute? NO`),所以「点开直达」
是在解锁状态下点横幅验证的;真机锁屏点开会先要求解锁,解锁后同样交给 App。

## 已拍板(2026-12-07)

维护者把取舍交给实现方,按下面定:

1. **锁屏上显示多少:跟随系统**,不另加开关。iOS 默认「解锁时显示预览」,锁着时是「Mosael · 一条新回复」这类占位;
   想在锁屏上就看到正文的人把 Mosael 的预览改成「始终」。不加开关是因为系统已经有这一层,App 里再放一个只会两处说法打架。
2. **回复正文:开头 ≤ 140 字,去掉 Markdown 和代码块**(`notices.REPLY_EXCERPT_MAX`,已是现状)。
3. **哪些回复要推:跑了 ≥ 20 秒或出错的轮次**(已是现状)。坐在电脑前一问一答的那几轮不打扰手机。
4. **确认卡加「批准 / 拒绝」按钮:做**。原推荐「下一步再做」的顾虑是「在扩展外安全地发起一次远程请求」,评估后这样落地:
   - **只给能一按就定的卡**:电脑在密封层里带 `decide: {workspace, card}`,条件是卡还在等、而且卡上**没有开关**(`ConfirmableTool.choices`)
     —— 有开关的卡要人看着拨,通知上一按就批等于替人选了默认值,那种卡点开进对话里批;
   - **按钮挂在一个新类别 `mosael.confirmation.decide` 上**,这个类别 Cloud 不写(它看不见卡),由通知扩展拆开详情、见到 `decide` 后换上;
     没有 `decide` 的确认卡仍是 `mosael.confirmation`,不带按钮;
   - **两个按钮都 `authenticationRequired` + `foreground`**:锁屏上谁都按得到,先解锁;按下后打开 App,由 App 用它**已有的连接**去批
     (和对话页里卡上的按钮同一对接口),结果当场一句提示(「已批准」/「没能交给电脑:…」)。**不在后台悄悄发请求**:
     后台被唤醒的那几秒里要重新连上电脑(可能走中转),失败了人也不知道 —— 而批一张卡恰恰是要确定结果的事;
   - 冷启动按进来时连接还没好:`NotificationRouter.decision` 先记着,连上那一刻交出去,交完(成没成)都清掉,不重放。
   实现:后端 `notices.confirmation_detail` / `decidable_from_notification`;iOS `MosaelPush.NotificationCategory.decision`、
   `NotificationVerdict`、`NotificationDecision`、`NotificationRewriter`(换类别)、`MosaelCore.NotificationRouter.decide`、
   `NotificationDecisions.apply`、`MainTabs` 里交出去并提示。契约语料 `contracts/push-seal-cases.json` 多一条带 `decide` 的确认卡。
