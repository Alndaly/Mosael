# 0114 — iOS App 是 Mosael 后端的原生客户端:SwiftUI + 生成式 API + 实时活动

- 状态:已采纳(第一步:工程骨架,「连服务器 → 登录 → 创作 / 对话 / 素材 / 我的」四个分区跑通)
- 日期:2026-12-02
- 相关:ADR 0111(灵动岛的活动模型)、ADR 0088(MosaelCloud —— 那里的「中转」是**模型接口**的中转,和本文 §2 的**设备通道**是两件事)、
  `docs/ARCHITECTURE.md`「Chrome Side Panel 扩展:受认证的外部客户端」「服务器切换(团队模式)」

## 背景

维护者:「如果我希望将当前这个产品的能力也做一个 iOS 的 App,分析一下该怎么实现,以及初步做一个框架」;随后补充:
「不仅仅是简单的一个任务列表查看,可以适当参考一下 LibTV 等这类软件的移动端」「UI 要好看、有品味、简洁明了」
「注意目录、分页设计,有些场合不应该出现底部的 tab」「注意 icon 的设计以及整体 UI 配色」;以及连接方式:
「是否可以通过某种绑定机制,直接用类似 Tailscale 这种点对点连接的方式,以服务器中转兜底,去做不同设备端的连接」。

Mosael 的能力几乎全在后端:FastAPI 领域内核、SQLite / 数据目录、ffmpeg、Python 插件子进程、ComfyUI / 供应商连接、
智能体 sidecar、任务总线。前端(React)和 Chrome 扩展都只是**受认证的客户端**,经 `/api/*` 读写同一份事实源。
`backend/openapi.json` 是接口的单一事实源(前端 `schema.d.ts` 由它生成,CI 核对)。

| 路线 | 说明 | 结论 |
| --- | --- | --- |
| A. 设备上跑后端 | 把 Python 后端、ffmpeg、插件搬进 iOS | 不可行:iOS 不允许起子进程、不能装 Python 插件、后台被挂起 |
| B. WebView 套壳 | 把现有 React 前端塞进 WKWebView | 桌面布局在手机上不能用,拿不到实时活动、分享扩展、相册、推送 |
| C. 原生客户端 | SwiftUI,接同一套 `/api/*`,和 Chrome 扩展同一种身份 | **采用** |

## 决策

### 1. 原生 SwiftUI 客户端,后端是唯一事实源

- App 不复制业务规则:任务进度、权限、确认卡、生成参数都从后端来;缺接口就**加在后端**,不在 App 里拼。
- 身份和 Chrome 扩展同一种:`POST /api/auth/login` 换一个独立 `AuthSession`(bearer token),存进 **Keychain**,不存密码。
- 服务器地址先于登录(和网页端 `ServerPicker` 同一个先后):先探活 `/api/health`,再登录。

### 2. 怎么连到「我的 Mosael」:绑定一次,直连优先,中转兜底

思路和 Tailscale 一样 —— **身份和通道分开**:绑定时交换一次密钥,之后走哪条路都用这把钥匙做端到端认证与加密;
路由按「同一网络直连 → 打洞直连 → 中转」依次尝试,中转节点只转发看不懂的字节。

**绑定(配对)**:桌面版「添加手机」出一个二维码 = 桌面的设备公钥 + 一次性配对码(几分钟过期、只能用一次)+ 候选地址
(局域网地址、端口)+ 中转会合号。手机扫码、生成自己的密钥对、用配对码换一个**设备会话**(桌面设置里逐台可见、可撤销)。
此后双方只认对方的公钥(钉住,不依赖 CA)。不开放无认证的监听,也不改出站守卫。

**三条路,同一个接口**:

| 路 | 什么时候用 | 做法 |
| --- | --- | --- |
| 1. 局域网直连 | 手机和桌面在同一个 Wi‑Fi | Bonjour(`_mosael._tcp`)+ 二维码里的地址;桌面版只在开了「允许手机连接」后才在局域网口监听,且只接已绑定设备 |
| 2. 打洞直连 | 不在一个网,但 NAT 能打穿 | 经 MosaelCloud 交换候选地址(只做信令),双方 UDP 打洞后走 QUIC;打不穿就退到第 3 条 |
| 3. 中转兜底 | 任何情况都能通 | 桌面版对 MosaelCloud 保持一条**出站** WebSocket,手机连同一个会合号;Cloud 只转发端到端加密的字节,读不到内容 |

- 已经在用 Tailscale / ZeroTier 的人,第 1 条直接覆盖:填 tailnet 地址就是「局域网」,不需要我们做任何额外的事。
- 客户端侧的接缝就是 swift-openapi-runtime 的 `ClientTransport`:现在是 `URLSessionTransport`(直连);中转是另一个
  `ClientTransport` 实现。上层的 Store、生成的客户端一行不改 —— 换路只换 Transport。
- 推送(APNs)也只能由常在线的 Cloud 发,所以第 3 条同时是「后台更新实时活动、任务做完推通知」的前提。

**实施顺序**(每步另写 ADR):先 1(配对 + 局域网,最小、马上能用,顺带覆盖 Tailscale 用户)→ 再 3(中转,
任何网络都能用,也是推送的基础)→ 最后 2(打洞只是省流量、降延迟的优化,复杂度最高,等真有大文件传输的痛点再做)。
团队 / 自托管服务器现在就能用:填 `https://…` 地址即可。

### 3. 接口:从 `backend/openapi.json` 生成,只生成用到的

- 用 Apple 的 **swift-openapi-generator**(SPM 构建插件)生成 Swift 类型和客户端,不手写请求、不手抄字段;后端改了形状,App 编译就报错。
- 生成器配置按 `operationId` **白名单**过滤:用到哪几条就生成哪几条。加一个功能 = 白名单里加几条。
- 生成器会**悄悄丢掉** `anyOf: [T, null]` 形状的可空字段(pydantic 的 `Optional[...]` 就是这个形状)。所以 App 吃的不是
  `backend/openapi.json` 原件,而是 `backend/scripts/openapi_for_swift.py` 规整过的一份(可空写成「不在 required 里的普通字段」),
  由 `export_openapi.py` 一起导出、`--check` 一起核对新鲜度,放在 `ios/Packages/MosaelKit/Sources/MosaelAPI/openapi.json`。
- 智能体对话的 SSE 以后用 `URLSession.bytes` 自己解帧,帧的形状仍用生成的类型;骨架阶段先发消息再轮询。

### 4. 工程形态:薄 App + 分层 Swift Package

```
ios/
  project.yml              XcodeGen:App、Widget 扩展两个 target(.xcodeproj 不进仓库)
  App/                     入口、四个分区的组装、App 图标 —— 只组装,不写业务
  Widgets/                 实时活动 / 灵动岛(ActivityKit)的 Widget 扩展
  Packages/MosaelKit/
    MosaelAPI              生成的客户端
    MosaelActivities       活动的线上形状(App 与 Widget 扩展共用)
    MosaelCore             服务器与会话(Keychain)、客户端工厂、任务流、作品流、素材库、对话的 Store
    MosaelUI               设计 token(间距、品牌色)、通用视图(活动标记、带认证的图片、收键盘)
    ConnectFeature         连服务器、登录
    CreateFeature          创作:作品流 + 输入面板 + 作品详情
    ChatFeature            对话:会话列表 + 一条会话
    AssetsFeature          素材:三列方格、按种类筛、从相册导入
    MeFeature              我的:账号、工作区、任务、实时活动的发布方
```

- 依赖只往下:Feature → MosaelUI → MosaelCore → MosaelAPI;Feature 之间不互相引用,App 负责拼起来。
- 状态用 Observation(`@Observable`),Swift 6 严格并发;iOS 26 起步(Liquid Glass)。
- 时间:后端的无时区时间是 UTC(和前端 `parseServerTime` 同一条)。

### 5. 实时活动 = 灵动岛的同一个模型(接 ADR 0111)

`MosaelActivityAttributes.ContentState` 就是 ADR 0111 的 `id / state / title / detail / progress / priority`(加一个 SF Symbol)。
谁发布:和网页端任务中心同一条规矩 —— **只有任务流知道「哪个任务刚结束」**:先记基线、跃迁只报一次、取消的不报、
按任务目录的 `announce` 规则;做完的那一下原地换成对勾 / 叹号,过一会儿消失。App 在后台时只能靠推送更新(§2 第 3 条),
在那之前活动按 `staleDate` 标成过期,不假装还在实时。

### 6. 页面结构:创作是中心

移动端 AI 创作 App(LibTV、即梦、可灵)的共同形状是**创作在首页**,任务进度长在作品上,不另开一页去看。所以:

- 四个分区:**创作**(作品流 + 钉在底部的输入面板)/ **对话** / **素材** / **我的**(账号、工作区、任务)。分区栏不挂红色角标
  (红点读作「出错 / 有通知」;在跑的任务已经在作品卡、锁屏和灵动岛上)。
- **专注页不出现分区栏**:登录之前(没有分区可去)、点开一件作品(底栏换成这件作品自己的动作:再来一次、存到相册)、
  进了一条对话(底下是输入框)。这些页用 `.toolbarVisibility(.hidden, for: .tabBar)`,返回键回上一层。
- 列表一律**游标分页**(后端 `next_cursor`),滚到最后一格取下一页,不一次拉全库;下拉刷新。
- 多行输入框的回车是换行:收键盘靠「拖动内容」和「点内容先收键盘」(`MosaelUI.dismissesKeyboard`),输入时点作品卡不会误开。

手机上**不做**:时间线剪辑、3D 场景、ComfyUI 工作台、浏览器池、插件管理 —— 桌面的大工作面,在手机上两边都不好用。
接下来按顺序:确认卡(智能体等你拍板,最适合手机)→ 对话 SSE → 分享扩展(链接、照片、视频直接进素材)→ 画板只读。

### 7. 图标与配色:跟着品牌标记走

- App 图标用品牌标记(`brand/mosael-icon-*.png`)满版重绘,浅色 / 深色 / 着色三版都给(iOS 26 的图标外观)。
- **强调色**是标记里的靛蓝:浅色 `#5643FA`、深色提亮到 `#8C82FF`。只用在「需要注意的那一个东西」上:发送键、选中、我的气泡。
- **表达性的面**(正在生成的卡片、以后的欢迎页)用标记的三色:靛蓝 `#5643FA` → 紫 `#C27FEF` → 蜜桃 `#FDB9A0`(`BrandPalette`)。
- 其余面一律系统分组底色;间距只用 4 / 8 / 12;阴影只给浮着的东西(和仓库的 UI 自查规则同一套)。

## 后果

- 骨架在模拟器里连本机后端跑通四个分区;真机要等 §2 的配对(或填团队服务器地址)。
- `backend/openapi.json` 多了一个消费者;iOS 那份规整过的 spec 由 `export_openapi.py --check` 守着新鲜度。
  CI 加一道 `xcodebuild build`(macOS runner)放在下一步。
- §2 要在桌面后端加三样东西:设备会话(可撤销)、受控的局域网监听、到 Cloud 的出站中转连接;Cloud 加信令与转发。
  都是后端的领域能力,iOS 以外的客户端(另一台电脑、平板)也能复用同一套绑定。
- 签名:App 与 Widget 扩展各要一个 App ID(`dev.mosael.ios`、`dev.mosael.ios.widgets`),团队仍是 `27W3D2ZUT9`;上架前补。
