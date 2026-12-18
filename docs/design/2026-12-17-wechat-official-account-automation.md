# 微信公众号自动化发布与账号池规划

- 状态：规划稿（先定方案，不改代码）
- 日期：2026-12-17
- 关联：[X 推文格式化与自动化发布规划](2026-12-17-x-tweet-formatting-and-automation.md)
- 参考实现：`/Users/kinda/Developer/publish` 的 `wechat-api.ts`、`formatter.ts`、`README.md`

> **实施补充（2026-12-17）**：按维护者要求，先以**浏览器池账号类型**接入 `wechat-official`
> （`mp.weixin.qq.com` 扫码登录与登录态复检）。随后确定**不另做公众号图文编辑器**：复用 Mosael 现有
> 文档编辑器（笔记 Markdown），在编辑器菜单里排版并保存为公众号草稿（`article`，保存为草稿，不直接群发）。
> 本文后续的官方 API transport、账号池与自动群发按阶段继续推进；届时用 `transport` 区分浏览器与 API
> 通道，平台 id 共用，不与 `weixin-channels`（微信视频号）复用登录态或适配器。

## 1. 目标与边界

把微信公众号（下文简称「公众号」）作为 Mosael 的正式发布平台接入，并且不只是单账号、单次草稿，而是能支撑矩阵运营的**自动化发布 + 账号池**。

这里必须先和现有的「微信视频号」区分开：

| 平台标识 | 平台 | 当前状态 | 接入方式 |
| --- | --- | --- | --- |
| `weixin-channels` | 微信视频号 | 已有视频 / 图文 / 登录态 | 桌面端内嵌浏览器 |
| `wechat-official`（新增） | 微信公众号 | 本次规划 | 公众号官方 API + 可插拔 API 执行器 |

公众号的三种发布动作必须拆开建模，不能统称「发布」：

| 动作 | 官方接口语义 | 影响 | 默认策略 |
| --- | --- | --- | --- |
| `draft` 保存草稿 | 创建草稿，不通知粉丝 | 低风险，可人工进后台检查 | **默认动作** |
| `publish` 发布 | 将草稿提交发布，生成文章页面 | 内容对外公开 | 需要明确确认；可配置审批 |
| `mass_send` 群发 | 推送给公众号粉丝 | 高影响、消耗群发额度、基本不可撤回 | 首期不做自动入口；单独设计权限和确认 |

目标：

1. 用户在 Mosael 里配置公众号账号，连接测试、白名单指引、默认作者/主题/封面都可管理。
2. Markdown/笔记可以格式化并预览成公众号富文本，正文图片、封面自动转存并创建草稿。
3. 多公众号可以组成账号池，按优先级、轮询、权重、健康度、额度和固定归属性选号；支持矩阵分发和失败前换号。
4. 发布页、工作流 `publish` 节点、智能体发布工具、定时任务全部走同一个发布领域入口和同一套账号池规则。
5. 自动化发布不牺牲安全：默认只创建草稿，凭证不泄露，超时/不确定结果绝不盲目重试，不能靠账号池绕过平台频率限制。

## 2. 现状核对

### 2.1 Mosael 现在的发布架构

- 现有平台：抖音、小红书、微信视频号、Bilibili、TikTok、X、YouTube；**没有微信公众号**。
- 架构是「只有一类执行器」：`docs/PUBLISHING.md` 明确所有账号都由桌面端 Electron 内嵌浏览器驱动真实页面。
- 账号即浏览器档案：`backend/app/domain/publish/__init__.py` 的 `create_account` 会无条件调用 `browser.create_profile`，`PublishAccount.profile_id` 指向浏览器档案。账号默认私有，通过 `domain/sharing` 显式共享给工作区。
- 执行器：`electron/browser/publish/publishWorker.ts` 轮询 `/api/publish/worker/claim`，默认最多 3 条并发；同一账号串行（认领时排除正在运行的账号），账号需要登录态复检，发布页/工作流/智能体最终都调用 `backend/app/domain/publish/start_publish`。
- 任务目前有 `content_kind`（`video` / `image-text` / `article`）、素材、正文、标题、标签、平台选项；没有 API 发布通道，也没有按平台/动作划分的配额和账号池选号。
- 没有 `scheduled_at` 字段；现有「自动化」是定时任务/工作流触发发布节点，前提是桌面端开着并且浏览器账号在线。
- 已有的「账号池」概念是浏览器档案池 + 账号共享，不是业务意义上的发布账号池（没有分组、轮转、权重、配额、自动选号）。

### 2.2 参考实现中值得吸收的部分

`/Users/kinda/Developer/publish` 已经验证过公众号长文流程，主要价值在于：

- 多公众号账号：AppID / AppSecret、连接测试、默认作者。
- 笔记 frontmatter 支持：`title`、`author`、`digest` / `description`、`source_url`、`cover`。
- Markdown → 语义化公众号 HTML：
  - 标题、列表、引用、代码、表格、图片、任务列表、Callout；
  - 6 套内联 CSS 主题（经典绿、简约、暖色阅读、墨韵、科技蓝、杂志红）；
  - 可配置强调色、正文字号、行高；
  - 内联样式以适配公众号后台会剥离部分 CSS 的行为。
- 图片处理：
  - 本地/HTTPS 图片解析；
  - 正文图片压缩并上传替换；
  - 封面作为永久素材上传；
  - 参考实现常量：标题 64、正文图 900KB、素材图 10MB（实现时必须按当前公众号官方文档复核，不把这些常量当永久事实）。
- 草稿语义：默认只调用创建草稿，不直接群发；明确提示草稿不会推送粉丝。
- AppSecret 白名单说明和连接测试（`wechat-api.ts`）。
- 发布前预览、确认、账号完整性检查。

### 2.3 参考实现不能直接照搬的部分

- 没有账号池、选号策略、配额、冷却、健康度、失败前换号或矩阵分发。
- access token 缓存只在单个进程内存 `Map` 里；多 worker/多账号池时不够，需要共享缓存或分区执行。
- AppSecret 明文放 Obsidian 插件 `data.json`，云同步可能泄露；Mosael 必须走已有加密配置层/密钥管理。
- 只有创建草稿，没有「发布」「群发」的明确动作枚举、风险级别和权限边界；Mosael 需要补上。
- 没有 IP 白名单状态建模。公众号接口返回 `40164` 时应该给出「当前出口 IP 未加白名单」的可操作状态，而不是一句失败。
- 没有配额/频率限制管理、超时幂等处理、失败原因分类和部分成功恢复；这些是自动化发布的基础，不能省。

## 3. 目标架构

### 3.1 平台、内容形状与投递动作

平台注册表增加 `wechat-official`（别名：`公众号`、`微信公众号`、`wechat-mp`、`mp`；不得和 `weixin-channels` 混用）。

首期内容形状复用 Mosael 现有 `article`：

```text
content_kind = article
content:
  title          必填；长度上限按注册表（实现时核对官方文档）
  author         可选；默认取账号默认作者
  digest         可选；摘要/description 映射
  body           富文本源（Markdown/HTML），或由笔记文档转换
  source_url     可选；阅读原文链接
  cover          封面素材/图片（公众号文章必填，注册表声明 cover: required）
  options:
    theme        主题（账号/账号池/任务可继承覆盖）
    font_size    字号
    line_height  行高
    accent       强调色
    comments     评论设置
```

后续如果支持公众号「图片消息 / 小绿书」再评估是否新增 `image-text` 或 `newspic` 子类型；首期不把图片消息混进文章草稿。

**投递动作建模**：`PublishTask`/`PublishRequest` 显式增加 `delivery`（或按平台放入 options，但建议通用字段）：

- `draft`：默认；创建草稿，返回 `media_id`、草稿箱可查看信息。
- `publish`：把草稿提交发布；返回文章 ID/URL；必须二次确认，工作流/智能体同样展示。
- `mass_send`：首期只在注册表声明能力或直接不开放；若以后开放，必须是独立权限、独立确认文案、独立配额计数，不与其他动作共用「发布」语义。

### 3.2 执行器拓扑：公众号是第一批 API 账号

当前 Mosael 只有浏览器执行器；公众号官方 API 与浏览器登录完全不同，必须把「账号」和「执行通道」解耦，否则会把公众号硬塞进浏览器档案模型。

建议引入正交概念：

```text
PublishAccount
  ├─ transport: browser | wechat_api | (以后: x_api / ...)
  ├─ platform: weixin-channels | wechat-official | x | ...
  ├─ profile_id: 仅 browser 有；API 账号为空
  └─ config: 按 platform 声明的配置（加密存储）

PublishTransport / PublishExecutor
  ├─ browser: 现有 Electron WebContentsView 适配器
  ├─ wechat_api: 公众号 API 执行器
  └─ 以后可扩展其他 API

PublishTask
  ├─ account_id 最终执行账号
  ├─ pool_id / allocation 信息（若来自账号池）
  ├─ delivery: draft / publish / ...
  └─ content_plan / 渲染快照
```

**账号模型改造要求**：

- `create_account` 按平台/transport 建浏览器档案：只有 `browser` 通道才调用 `browser.create_profile`；`profile_id` 改为可空。
- 浏览器池 UI 不再把所有发布账号都当浏览器档案；公众号账号进入 API 账号区（或在统一账号矩阵里以「API」徽标区分），不能显示无意义的「扫码登录」按钮。
- API 账号仍然沿用现有账号私有/共享模型：建号人是主人；只有主人能改/轮换凭证；被共享的人可以使用账号发布，但永远看不到 AppSecret；定时任务按任务主人的权限解析账号。
- API 执行器沿用现有 `PublishTask` 状态机、job 事件、任务中心、通知、取消和审计，绝不另起一套发布记录。

**公众号 API 的出口 IP 是核心约束**：

公众号后台需要配置调用端公网 IP 白名单。本地桌面用户宽带 IP 经常变化，且应用关闭后无法执行，所以需要层次化支持：

| 方案 | 优点 | 缺点 | 适用阶段 |
| --- | --- | --- | --- |
| 桌面端直接调 API | 无新增基础设施，AppSecret 留在本地 | 应用必须运行；出口 IP 随宽带变化，容易 `40164`；不适合无人值守 | W0 本地联调/手动草稿 |
| 本地固定出口代理 | 秘密仍在本地，出口固定 | 需要用户配静态代理/专线，应用仍需运行 | 小规模、固定环境 |
| Mosael Cloud 固定出口 API worker | 关闭应用也能按计划发草稿；出口 IP 固定，可集中缓存 token/配额 | 凭证需要上云和加密管理；需要工作区授权和审计 | W2 真正的无人值守自动化 |

规划建议：

1. **先做通用 API transport/executor 抽象**，W0 先允许后端本地执行（应用打开时可创建草稿）。
2. W1 的账号池在本地 API 执行器上先跑通选号、配额、草稿和矩阵分发。
3. W2 增加固定出口 worker（优先 Mosael Cloud 或可配置的固定出口部署）；UI 明确显示当前出口 IP、让用户加入白名单，并在 `40164` 时返回可操作状态。
4. 执行器认领协议扩展能力/通道字段：任务只能被支持该 `transport` 且能访问对应凭证的 worker 认领；同账号仍保持租约/串行约束。

### 3.3 公众号账号凭证、连接和健康度

公众号账号在 `PublishAccount.config` 的加密字段（不能明文进 JSON 导出、日志、前端响应）：

```text
app_id
app_secret
default_author
default_cover_asset_id / default_thumb_media_id
default_theme / font_size / line_height / accent
allowed_deliveries: draft (默认) / publish (显式开启)
account_type: subscription | service | unknown
verified: unknown | true | false
quota_limits: 可配置的 per-action 上限（draft / publish / mass_send）
```

补充状态字段（与现有 `binding_status`/`last_error` 协同，不复用登录态语义）：

- `credential_status`：`unknown | valid | invalid`（AppID/Secret 校验结果）。
- `egress_status`：`unknown | ok | ip_not_whitelisted`；记录最近观测到的出口 IP/错误。
- `cooldown_until`：限频、配额耗尽或平台错误后的冷却截止时间。
- `quota_counters`：按账号、按动作、按自然日（建议按 `Asia/Shanghai` 重置）记录尝试次数和成功次数；不把微信所有账号类型的配额写死，能做的是配置上限 + 根据平台错误自适应冷却。
- `last_checked_at`、`last_error_code`、`last_error_message`。

Token 生命周期：

- 公众号 `access_token` 通常有数小时有效期；实现时以当前官方接口为准（优先检查 `stable_token` 等官方推荐路径是否可用）。
- 单账号 token 刷新必须 **single-flight**：并发任务不能同时用旧 token 刷新触发失效；刷新前检查过期时间，失败只重试一次；token 和 secret 绝不出现在日志/错误消息/任务 payload 中。
- 多 worker 共享账号时需要共享 token 缓存/刷新锁，或约定账号同一时刻只被一个 API worker 持有令牌租约。

连接测试流程：

1. 调 token/获取接口（或官方提供的最小权限校验接口）；成功 → `credential_status=valid`。
2. 记录出口 IP 和 `40164` 等信息 → 返回给 UI：「请把 `<IP>` 加入公众号后台 IP 白名单」。
3. 测试接口只做读取/取 token，不创建文章、不群发。
4. 账号主页支持「测试连接」「停用」「冷却」「轮换 AppSecret」「删除」。

### 3.4 账号池（核心设计）

账号池是**工作区级的发布资源池**，不是浏览器档案的同义词。一个账号可以属于多个池；一个池只包含同一平台（首期公众号池）的账号。

#### 3.4.1 数据模型

```text
PublishPool
  id, workspace_id, name, platform = wechat-official
  mode: select | fanout          # 单选分配 / 矩阵分发
  strategy: priority | round_robin | weighted | least_recent | least_used
  sticky_key_enabled: bool       # 允许按系列/栏目/品牌做固定归属
  default_config: 主题/作者/封面/流式参数覆盖
  owner_user_id, sharing(workspace)
  enabled

PublishPoolAccount
  pool_id, account_id
  priority: int                  # 越小越优先
  weight: int                    # weighted/轮询权重
  enabled: bool                  # 池内暂停，不影响账号本身
  affinity_key/tags: optional    # 例如栏目、品牌、账号标签
  overrides: 默认作者/主题/封面等（可选）

PublishTask
  ...
  pool_id: nullable              # 来自账号池时记录
  account_id: final account      # 分配后落库，执行阶段不再换号（见下）
  batch_id / parent_task_id      # fanout 时关联子任务
  delivery: draft | publish | mass_send
  allocation_reason / allocation_snapshot
```

矩阵分发（`fanout`）建议实现为一条父任务 + 每个账号一条子任务：

- 子任务各自有 `account_id`、状态、结果、失败原因；
- 幂等键：`parent_task_id + account_id`（或显式 `batch_key`）；
- 父任务聚合状态：全成功 / 部分成功 / 全失败；部分失败不重跑已成功子任务；
- 每账号可覆盖标题/作者/主题/封面/摘要（例如不同账号品牌语气或栏目），默认继承池/任务。

#### 3.4.2 选号算法

单账号池分配在**创建任务或定时运行解析阶段**执行，执行器拿到已解析好的 `account_id`，避免确认卡和执行时选到不同账号。

筛选步骤（顺序固定，结果可解释）：

1. **硬条件**：平台匹配、transport 可用、账号启用、池内成员启用、内容形状/投递动作受支持、账号类型支持（如发布/群发权限）。
2. **权限**：`sharing.ensure_usable` 按本次 actor 校验账号可用；定时任务用任务主人 actor；确认卡展示实际账号或候选池。
3. **健康**：`credential_status=valid`、`egress_status=ok`、不在 `cooldown_until`、最近测试未过期。
4. **额度**：该动作当日/窗口剩余额度 > 0；草稿、发布、群发分别计数。
5. **内容约束**：账号标签/栏目 affinity、账号审核/认证要求、封面/主题默认是否完整。
6. **打分**：
   - `priority`：最低 priority 优先，同级按 least_recent/last_used；
   - `round_robin`：池内游标轮转；
   - `weighted`：按权重分配；
   - `least_recent` / `least_used`：上次使用时间或窗口内成功数最少；
   - `sticky_key`：如果任务带系列键且有历史归属，优先同一账号，除非不可用。
7. **原子占用**：在同一数据库事务内检查并写入账号租约/计数，防止两个任务并发选中同一账号的最后一个额度；返回 `selected_account_id`、原因和候选列表。

没有任何可用账号时返回结构化错误和每个账号的淘汰原因（凭证失效、IP 未白名单、冷却、额度耗尽、池成员停用），不做静默回退到随机账号。

#### 3.4.3 失败、换号和幂等

关键原则：**外部写操作之前可以换号；外部写请求已经发出后禁止自动换号或重试**。

- 可重试/可换号（尚未产生外部作品）：
  - `credential_status=invalid`、`40164` IP 白名单、配额/限频错误（如明确的额度错误）、本地参数校验失败。
  - 释放账号租约，写冷却/错误状态，若池策略允许 failover 则从候选集选下一个账号；同一个任务最多换 N 个账号，记录每次换号原因。
- 不可自动重试（请求可能已到达微信）：
  - 网络超时、连接中断、5xx/未知响应、创建草稿/发布接口结果不明确。
  - 标记 `waiting_manual` / `blocked`，提示用户去公众号后台核实；绝不自动重复 `draft/add` 或 `freepublish`，避免重复草稿/重复发布。
- 对 `fanout`：每个子任务是独立幂等单元；某个账号超时只影响该子任务，其他账号照常；重试时只重试未开始/明确未成功的账号。
- 记录每次选择的 `pool_id → account_id`、策略快照、原因、响应 media_id/error code，方便审计和重放判断。

#### 3.4.4 账号池管理界面

- API 账号管理和浏览器账号管理分开（或在统一「账号矩阵」中按 transport 筛选），不要给公众号显示浏览器登录状态。
- 账号卡片：公众号名称、AppID 脱敏、账号类型、凭证状态、出口 IP/白名单状态、冷却/额度条、默认作者/主题/封面、最近错误、测试连接、启用/暂停、编辑默认值、删除。
- 池卡片：池名称、平台、成员账号、策略、权重/优先级、矩阵模式、共享状态、池默认主题/封面；支持拖拽排序、批量启停、复制池配置。
- 发布表单/确认卡：显示了哪个池、将选哪个账号（或 fanout 的账号列表）、动作是草稿/发布/群发、内容摘要和封面；对 `fanout` 明确列出会创建几个账号草稿。
- 统计：每日各账号草稿/发布成功数、失败原因分布、冷却/白名单异常提醒；额度接近上限时提前提示，不盲目轮转。

### 3.5 公众号富文本格式化与内容管线

可把参考实现拆成可复用的纯格式化模块，不把 Obsidian 耦合带进 Mosael：

```text
Markdown/笔记正文
  → 规范化（标题、作者、摘要、封面、正文）
  → 安全 HTML 渲染（白名单标签/属性，剥离 script/iframe/事件属性）
  → 公众号主题渲染（主题 token → 内联 CSS HTML）
  → 图片解析/压缩/上传/rehost
  → 公众号草稿 payload
  → 预览快照 + 审计哈希
```

具体规则：

- 主题：先移植参考实现的 6 套主题或映射成 Mosael 的公众号主题预设；主题以 CSS 变量 + 内联样式输出，账号/池/任务三级覆盖。
- 排版元素：标题、段落、加粗、斜体、删除线、引用、列表、代码、表格、分割线、链接、图片、Callout、任务列表；未知元素降级为纯文本，不能把原始危险标签带进草稿。
- 标题/摘要：
  - `title` 默认取 frontmatter `title` 或笔记标题，按公众号当前标题上限截断/校验（不静默截断：超限由用户确认）；
  - `digest` 优先 `digest`/`description`，否则自动从正文生成受限摘要；
  - `author` 优先任务值，其次账号/池默认；
  - `source_url` 只接受 http/https，最终映射「阅读原文」。
- 图片：
  - 本地素材/笔记图片优先走 Mosael 素材域；远程 HTTPS 图片受出站安全策略约束，拒绝私网/回环/危险协议；
  - 正文图上传前压缩/转格式（参考实现的 900KB / 10MB 常量必须在实现时按官方最新限制和真机核对）；
  - 正文图使用公众号「上传图文消息内的图片」接口替换为微信返回的 URL；封面走永久素材上传并拿到 `thumb_media_id`；
  - 图片失败如果发生在草稿创建前可换号/重试（有限）；草稿创建后失败不重复建草稿，留下恢复信息。
- 预览：
  - 发布页内嵌公众号阅读样式预览，支持字号/主题/移动宽度检查；
  - 保存最终渲染 HTML 哈希/版本，执行器按同一快照创建草稿，不在 worker 里另渲染一套；
  - 前端和后端共享 golden fixtures（Markdown 输入 → HTML 输出），避免两套格式化漂移。
- 账号/池默认：主题、字号、行高、强调色、默认封面、默认作者；任务级覆盖写进任务快照。

### 3.6 入口统一

#### 发布页

- 账号选择支持「单账号」与「账号池」；选池时展示选号策略，`select` 模式显示解析出的账号/当前可用候选，`fanout` 模式显示账号列表。
- 内容类型：公众号首期只有「文章」，默认动作为「保存草稿」；「发布」需要显式勾选/切换并二次确认；群发首期不显示或在能力注册中禁用。
- 表单：标题、作者、摘要、封面、阅读原文、主题/排版设置、正文编辑器/笔记导入、预览、账号/池选择、投递动作、确认卡。
- 确认卡必须写清：目标账号（fanout 则全部账号）、动作风险（草稿/公开文章/群发）、标题、摘要、封面、字数、是否含外链/图片，以及账号池换号策略。

#### 工作流 `publish` 节点

- 平台：`wechat-official`；账号来源：固定 `account_id` 或 `pool_id`（池支持 select/fanout）。
- 内容：`content_kind=article`，`body` 可由上游笔记/文本/模板生成；标题、作者、摘要、封面、主题、投递动作可选。
- 输出：
  - 单账号：`draft_media_id` / `article_id` / `article_url` / `delivery`；
  - 账号池 `select`：实际选中的 `account_id` + 结果；
  - `fanout`：`children` 列表，每项含账号、状态、结果或错误；父任务总状态区分部分成功。
- 错误码：`ip_not_whitelisted`（附当前出口 IP）、`credential_invalid`、`quota_exhausted`、`cooldown`、`waiting_manual`、`unsupported_delivery`、`partial_fanout`。
- 定时任务/工作流是主要自动化入口；是否原生支持 `scheduled_at` 单任务排期另行决定，首期沿用已有调度器。

#### 智能体与确认卡

- 把现有 `publish_asset` 演进为通用 `publish_content`（或统一发布工具），支持 `platform`、`account_id`/`pool_id`、`content_kind`、`title`、`body`、`cover`、`delivery`、`theme` 等；`publish_asset` 如保留只能是短期的内部别名，规划建议一次迁移，不长期双轨。
- 智能体不能读 AppSecret；只能得到账号池可用性/选号结果/草稿 `media_id`。
- 发布 / 群发是外部副作用，确认卡必须展示实际文本/HTML 摘要、目标账号/矩阵列表、动作后果；`mass_send` 首期不开放给智能体；草稿也需要确认（低风险不等于无副作用）。
- 提供只读的排版/选号预检能力（或工具 dry-run 模式）：返回选中的账号、容量、标题/摘要校验、预览摘要，不创建任务；避免模型盲猜。

### 3.7 安全与合规

- **凭证**：AppSecret/token 使用 Mosael 现有加密配置与本地密钥/系统钥匙串；若引入 Cloud worker，上云前必须明文告知并显式授权，云端按工作区隔离加密，支持删除/轮换/吊销；任何 API/日志/任务结果不回显 secret/token（脱敏展示 AppID 后四位等）。
- **权限**：账号仍为私有资产；池的共享、可用、管理分三层；只有主人能改凭证/白名单配置；共享用户只能按授权发布；智能体审批记录 actor 和批准内容。
- **内容安全**：HTML 白名单清洗（防 XSS/脚本/危险 iframe/事件属性）；远程图片做 SSRF/协议/大小检查；限制图片数和正文大小；最终公开内容在确认卡可预览。
- **平台合规**：默认草稿，不自动群发；账号池轮转只用于合法多账号矩阵分发和容量管理，不能用于绕过微信频率/群发限制；记录频率并提供限流/冷却；提醒用户遵守公众号运营规范。
- **幂等/审计**：记录选择账号、租约、动作、渲染快照、响应 ID、错误；不明结果禁止自动重试；可追溯到具体 pool 配置和确认人。

### 3.8 数据与迁移要点

- `PublishAccount`：新增 `transport`（默认 `browser` 兼容旧数据）、`profile_id` 可空、账号能力/状态字段；`config` 按平台 schema 校验；旧浏览器账号迁移为 browser，不影响现有平台。
- 新增 `PublishPool`、`PublishPoolAccount`、账号租约/配额记录（可按 SQLite 现有结构实现，遵循迁移 ledgers）。
- `PublishTask`：新增 `pool_id`、`delivery`、`batch_id`/`parent_task_id`、`content_plan`/渲染快照引用（或存渲染哈希 + 文件引用）；`account_id` 在分配后必填。
- `PublishedPost`/任务结果：公众号结果记录 `delivery`、`media_id`、`article_id`、`url`、`thumb_media_id`、各子任务状态；保留平台原始错误码枚举，不做字符串硬编码散落。
- 工作流/智能体/发布页继续共用 `start_publish`，不要新建第二套公众号发布实现；把 API 执行器和账号池接入只发生在执行器/分配层。

## 4. 实施阶段建议

### W0：公众号基础与草稿发布（P0）

- 平台注册：`wechat-official`、`article`、必须封面、公众号标题/摘要/正文限制（实现前核对官方文档）、`draft` 动作。
- 账号模型：`transport`/可空 `profile_id`、加密 AppID/AppSecret、默认作者/主题/封面、连接测试与出口 IP/白名单状态、账号管理 UI（不等同浏览器池）。
- API 执行器（先本地后端执行）：token 单飞缓存、错误码映射、草稿 payload、正文图片/封面上传、超时不明不重试。
- 公众号格式化模块：Markdown/笔记 → 安全 HTML → 主题内联 CSS → 预览快照；6 套参考主题或首批 2–3 套（看产品排期）。
- 发布页：公众号账号、文章表单、草稿创建、结果展示（`media_id`、草稿箱提示）。
- 真实测试号/测试公众号做连接、草稿、图片、错误码验证。

验收：可以安全地创建一篇带正文图片和封面的公众号草稿；AppSecret 不出现在前端/日志；40164 清楚提示出口 IP；不会误触发发布/群发。

### W1：账号池与自动化（P1）

- `PublishPool`/成员/策略/共享、租约/配额/冷却、按动作计数、矩阵 fanout 父任务子任务。
- 选号算法与可解释错误、失败前换号、不明结果停靠、fanout 部分成功聚合。
- 工作流 `publish` 节点接入公众号账号/池/动作/输出；智能体发布工具接入并展示确认卡；定时任务触发走池选号和配额。
- 账号池 UI、任务详情显示实际账号、选号原因、轮换/暂停/额度面板；审计与通知。
- 单测/并发测试/假微信服务集成测试；测试账号验证。

验收：多账号池可以按策略稳定分配草稿；同一账号不会并发越界；配额/冷却生效；失败前可换号，已发请求不重复；矩阵分发部分结果清晰；确认卡与实际目标一致。

### W2：固定出口无人值守与显式发布（P2）

- Mosael Cloud/固定出口 API worker（或本地固定出口代理方案）支持关闭桌面端仍由定时工作流创建草稿；凭证加密上云/授权/审计。
- `publish`（发布文章）显式动作、权限与二次确认；`mass_send` 单独产品/合规评审，不随本阶段默认开放。
- 公众号图片消息（newspic）如需则另立内容形状评估；配额/健康看板、失败告警、重试策略调优。
- 复用同一 API transport 抽象给未来 X API 等平台。

### 与 X 规划的协同

两个平台的共性应该一次设计好：

1. **`PublishTransport/Executor` 抽象**：浏览器与 API 通道并存；公众号先落地 API 通道，后续 X API 直接复用。
2. **`PublishAccount` 的 transport/profile 分离**：避免 API 账号被塞进浏览器档案池。
3. **账号池模型通用化**：首期支持公众号，后续 X/其他多账号平台可复用池、租约、配额和矩阵 fanout。
4. **内容入口统一**：笔记/Markdown 作为来源，X 走加权短帖格式化，公众号走富文本主题格式化；两者都生成不可变内容计划和确认快照。
5. **失败语义统一**：外部写请求前可换号；写请求后宁可人工确认也不盲目重试。

建议推进顺序：先落共享的 transport/账号池契约和 X P0（纯文字 + 加权格式化），同时做 W0 公众号账号/格式化/草稿；随后 W1 公众号账号池与自动化；W2 再根据是否需要「关闭应用也能自动创建草稿」决定固定出口/Cloud worker 的投入。

## 5. 测试、验收与风险

### 5.1 必须覆盖的测试

- 公众号 API 模拟服务：
  - token 获取/过期/刷新单飞、40164 白名单、配额/限频、AppID/Secret 错误、下载/上传图片、创建草稿、发布、未知超时；
  - 同一请求超时绝不自动重复创建草稿；错误码映射稳定。
- 格式化：
  - Markdown 到公众号 HTML 的 golden fixtures（标题/列表/引用/代码/表格/图片/Callout/链接/HTML 清洗）；
  - 主题 token 与内联 CSS 输出；正文图/封面上传替换；超限提示。
- 账号池：
  - 过滤条件、优先级/轮询/权重/least-recent/sticky、配额和租约并发、冷却、换号上限、fanout 子任务部分成功、按 actor 的共享权限；
  - 执行器能力路由（local/Cloud/fixed egress）和同账号串行。
- 入口：
  - 发布页 DOM/视觉浅色深色与移动预览；工作流节点与输出；智能体确认卡；定时触发 actor 与账号池解析；
  - 取消/停用账号/删除池对未完成任务的语义。
- 安全：
  - AppSecret/token 不进入日志/响应/错误；XSS/SSRF/过大图片拒绝；共享用户不可见凭证。
  - 真实测试号/公众号草稿金丝雀，不自动群发。

### 5.2 主要风险

- **公众号 IP 白名单**：最大上线阻碍；本地宽带变化/用户不会配置会导致 `40164`。必须把出口 IP 明示、可测试、可换固定出口；否则自动化只能局部可用。
- **账号池误用换号造成重复内容**：必须把「写前换号 vs 写后停靠」做成状态机硬约束，并测试并发租约。
- **凭证上云**：用户信任和密钥管理成本；W2 前必须明确授权与加密边界，不能在日志/任务结果中泄露。
- **公众号 HTML/CSS 规则漂移**：平台会剥离样式、调整素材/标题限制；格式化和图片限制要有官方复核步骤、真实测试号验证和可更新配置。
- **能力边界膨胀**：首期不要把发布/群发/图片消息同时做全；先做草稿 + 账号池自动化，群发留独立评审。
- **与现有浏览器账号体系冲突**：account/profile/worker claim 都要一次改对，避免公众号账号被错误地要求扫码登录，或 API 任务被浏览器 worker 认领。

## 6. 待确认决策（建议默认值）

1. **是否一开始就要求关闭桌面端也能自动创建草稿？**
   - 建议：W0/W1 先本地 API 执行器（应用打开）；若必须无人值守，W0 就要纳入固定出口/Cloud worker 的成本与凭证上云授权。
2. **账号池默认模式**：建议支持 `select`（轮转选一个）为默认，`fanout`（矩阵分发）作为显式开启的模式；失败策略默认写前换号、写后停靠。
3. **默认投递动作**：建议只开放草稿；发布需要显式确认；群发首期不支持自动化。
4. **首期内容形状**：建议只做文章 `article`；图片消息/小绿书另立阶段。
5. **凭证存储位置**：建议本地阶段放 Mosael 加密配置；Cloud worker 必须由用户显式授权并支持设备/工作区级删除与轮换。
6. **账号池共享**：建议池跟随现有账号共享模型：主人可管理，共享成员可使用；池选中的账号仍逐个做 actor 权限检查。
7. **公众号账号与视频号的关系**：两者在平台、账号、凭证、执行器上完全独立；仅可在 UI 里同屏展示，不复用登录态和任务适配器。
