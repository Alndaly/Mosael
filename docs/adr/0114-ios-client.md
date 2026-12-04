# 0114 — iOS App 是 Mosael 后端的原生客户端:SwiftUI + 生成式 API + 实时活动

- 状态:已采纳(工程骨架与四个分区跑通;2026-12-04 起 `xcodebuild` 编译门禁已进 CI)
- 日期:2026-12-02
- 相关:ADR 0111(灵动岛的活动模型)、ADR 0115(设备连接)、ADR 0088(MosaelCloud —— 那里的「中转」是**模型接口**的中转,和本文 §2 的**设备通道**是两件事)、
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

### 2. 怎么连到「我的 Mosael」:同一个 Cloud 账号下自动出现,直连优先、中转兜底(详见 ADR 0115)

- **团队 / 自托管服务器**:现在就能用,填 `https://…` 地址、用那台服务器的本地账号登录。
- **自己的桌面版**:手机登录**同一个 MosaelCloud 账号**,账号下开放了连接的电脑自动列出来,点一下就连;
  第一次连接在桌面上点一次「允许」。两端用各自的公钥做端到端加密(Noise),路按「局域网直连 → Cloud 中转
  → 打洞直连」选,Cloud 只做目录、信令和转发,看不到内容。已在用 Tailscale 的,tailnet 地址算局域网。
- **没有 Cloud 账号**:桌面出二维码,扫码在局域网里绑定(同一种绑定,只是不经 Cloud)。
- 客户端接缝是 swift-openapi-runtime 的 `ClientTransport`:直连服务器用 `URLSessionTransport`,连主机用 `HostTransport`;
  上层的 Store、生成的客户端不改。推送(APNs)由 Cloud 发,依赖同一条主机控制通道。

初稿把扫码当主路;维护者指出「同账号下直接绑定来得更方便」,改为账号绑定为主、扫码兜底。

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
    MosaelCore             会话(Keychain)与连接(直连服务器 / 经 Cloud 的加密通道,ADR 0115)、任务流、作品流、素材库、对话的 Store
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
按任务目录的 `announce` 规则;做完的那一下原地换成对勾 / 叹号,过一会儿消失。App 在后台时只能靠推送更新(ADR 0115 §7),
在那之前活动按 `staleDate` 标成过期,不假装还在实时。

### 6. 页面结构:创作是中心

移动端 AI 创作 App(LibTV、即梦、可灵)的共同形状是**创作在首页**,任务进度长在作品上,不另开一页去看。所以:

- 四个分区:**创作**(作品流 + 钉在底部的输入面板)/ **对话** / **素材** / **我的**(账号、工作区、任务)。分区栏不挂红色角标
  (红点读作「出错 / 有通知」;在跑的任务已经在作品卡、锁屏和灵动岛上)。
- 创作页的生成种类和网页 AI Studio 对齐:**图片 / 视频 / 音频**;音频作品用波形卡,详情页可播放,进度仍来自任务流。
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

- 骨架在模拟器里连本机后端跑通四个分区;真机要等 ADR 0115 的第 2 步(或填团队服务器地址)。
- `backend/openapi.json` 多了一个消费者;iOS 那份规整过的 spec 由 `export_openapi.py --check` 守着新鲜度。
  CI 已加 `xcodebuild build`(macOS runner,不签名;XcodeGen 现场生成工程)。
- §2 的后端、Cloud 工作量与实施顺序见 ADR 0115;绑定是领域能力,另一台电脑、平板也走同一套。
- 签名:App 与 Widget 扩展各要一个 App ID(`dev.mosael.ios`、`dev.mosael.ios.widgets`),团队仍是 `27W3D2ZUT9`;上架前补。
