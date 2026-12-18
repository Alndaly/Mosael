# X 推文格式化与自动化发布规划

- 日期：2026-12-17
- 状态：规划稿（未改代码）
- 参考实现：`/Users/kinda/Developer/publish`（Obsidian「自媒体发布预览」插件）
- 关联：`docs/PUBLISHING.md`、ADR 0076、ADR 0078、ADR 0080、ADR 0006
- 配套文档：[微信公众号自动化发布与账号池规划](2026-12-17-wechat-official-account-automation.md)（公众号 API transport、账号池、配额与固定出口设计在那里统一展开）

## 1. 目标

1. 吸收 `publish` 仓库里成熟的 X 推文格式化经验，补齐 Mosael 的推文文案处理、计数、分段与预览能力。
2. 让 Mosael 支持**纯文字推文**和**长帖/线程**的自动发布，不再要求每条 X 发布都必须挂视频或图片。
3. 让发布页、工作流 `publish` 节点、智能体确认卡、AI 文案与定时任务共用同一套内容计划和校验，避免「界面能写、执行器发不出」。
4. 保持现有桌面浏览器发布执行器的账号模型与权限模型；把可选的 X API 发布作为后续独立 transport，而不是和浏览器适配器混写。

## 2. 现状核对

### 2.1 Mosael 已经有的 X 能力

当前 X 的注册表在 `backend/app/domain/publish/__init__.py`，执行器在 `electron/browser/publish/adapters/x.ts`，平台页面契约在 `electron/browser/publish/platformContracts.ts` / `contracts/platform-contracts.json`。

| 内容形状 | 现状 | 限制/问题 |
| --- | --- | --- |
| `video` | 浏览器上传视频，标题+简介+标签写入帖子正文 | 上限按 280 个 Unicode 码点计，不是 X 加权字符；没有格式化/分段预览 |
| `image-text` | 1–4 张图片 + 标题/正文，标题并入正文 | 后端按 `title_max=70`、`body_max=260` 分别计数；**合起来不按 280 加权字符校验**；必须有图 |
| `article` | 浏览器进入 X Articles 编辑器发长文，标题 ≤100 | 属于长文，不是普通推文；受账号 Premium/组织资格限制；无封面 |
| 纯文字推文 | **不支持** | `CONTENT_KINDS` 只有 `video / image-text / article`；非文章形状没有素材会被 `start_publish` 拒绝 |
| 线程/长帖 | **不支持** | 没有分段计划、线程提交、逐条 ID 采集；`PublishAdapter` 也要求上传动作 |

补充约束：

- `start_publish` 在非 `article` 形状强制 `assets` 非空；`worker.claim_next_pending` 遇到空 `asset_ids` 会以「素材文件缺失」失败。
- 后端长度检查使用 `len()`，前端使用 `[...text].length`（都以 Unicode 码点为单位）。X 的 280 规则是加权字符：URL 固定算 23，CJK 通常算 2，emoji/组合字符有自己的规则。因此现有 X 长度判断与平台实际口径不一致。
- 发布页只有视频有可用 AI 文案按钮（`kind !== "video" || !assetId` 时禁用）；`backend/app/domain/publish/copy.py` 的提示词仍是短视频/图文口吻，没有 X 的加权字数风格与线程约束。
- `PublishTask` 只有 `published post` 单条记录；`PublishedPost` / 工作流输出只有单个 `post_id` / `post_url`，线程需要多 ID/多 URL。
- `PublishTask` 没有计划段字段；`publishTypes.ts` 里的 `scheduledAt` 只是适配器占位，后端没有原生排期。当前真正的「自动化」路径是：**定时任务/工作流触发 → `publish` 节点 → 建发布任务 → Electron 执行器认领**。这条路径在桌面应用打开、X 登录态有效时可用；应用关闭时浏览器发布不可用。
- 现有 X 账号是浏览器登录态（持久分区）。`x.ts` 只驱动真实页面，不调用 X API，也没有 OAuth 授权。

### 2.2 结论

用户直觉方向正确：**普通 X 发布必须有素材（视频或图片+文字），纯文字推文和线程是缺口**。现有 `article` 只是 X Articles 长文，不能替代普通推文/线程。当前也没有 X 加权字符格式化与分段预演能力。

## 3. 参考仓库中值得吸收的做法

`/Users/kinda/Developer/publish` 的相关实现：`x-formatter.ts`、`x-api.ts`、`x-oauth.ts`、`types.ts`、`README.md`。

### 3.1 直接值得借鉴

1. **加权字符校验，而不是按字符串长度粗略截断**
   - `countXText` / `parseTweet` 返回 `weightedLength` 和 `valid`，每条帖子按同一口径校验 280。
   - 预览里每条线程返回 `{ text, weightedLength, valid }`，错误是可定位的。

2. **面向 Markdown/富文本的推文正文提取**
   - `formatForX` 去掉编辑按钮、脚本、样式、callout 图标等界面噪音；
   - 按块级元素（标题、段落、列表项、引用、代码块）抽取文本并保持段落节奏；
   - 折叠多余空格与空行（`\n{3,}` → `\n\n`）；
   - 链接如果显示文字不等于 URL，自动在文字后补上真实 URL，避免推文丢来源；
   - 图片从正文文本抽取中移除，由媒体字段单独管理。

3. **超长段落先按自然边界切**
   - `splitOversizedBlock` 先在句子标点（中英文句号/问号/叹号、换行、空格）处切，且只在超过内容长度约 55% 的位置采用标点边界，避免把一大段切碎。
   - 单帖模式仍显示 `valid` 状态，不静默截断。

4. **线程分段策略**
   - 先按空行拆自然段；
   - 单段超限时先拆段；
   - 再把不超过 280 的段落贪心合并为尽量少的帖子；
   - 每条产出独立的加权长度与有效性。

5. **X Article 的语义化 HTML**
   - `formatForXArticle` 保留有限的语义子集（标题、段落、列表、引用、链接、图片等），移除 frontmatter 和界面 UI 节点。
   - Mosael 如果要把笔记/长文导入 X Articles，应该借鉴「先产出语义结构化内容，再交给编辑器」的思路，但要做更严格的标签/属性白名单清理。

6. **明确的平台能力与投递语义**
   - `PLATFORM_CAPABILITIES` 区分 `social-post / social-thread / social-article`；
   - `deliveryForMode` 区分 `direct`（API 直发）与 `manual-editor`（Articles 编辑器交接），不会把「打开了编辑器」误报为「已发」。
   - Mosael 也应把「直接发布 / 编辑器交接 / 仅浏览器」作为显式能力，而不是靠文案暗示。

7. **X 线程发送与失败语义**
   - 线程用首帖的 `reply.in_reply_to_tweet_id` 串联；
   - 中途失败时报「已发 N 条、首条 ID 是多少」，不把部分成功当整体成功；
   - 媒体只挂在首帖，后续是纯文本回复。

8. **X OAuth 与令牌生命周期**
   - OAuth 2.0 PKCE 浏览器授权 + refresh token，不要求 Client Secret；
   - scopes 为 `tweet.read`、`tweet.write`、`users.read`、`offline.access`；
   - 提供 OAuth 1.0a 备用方式（可作为可选，不作为默认）；
   - 回调使用本机 loopback + state 校验。

9. **文档级覆盖**
   - frontmatter 可用 `x_text`、`x_title`、`x_mode: post|thread|article`、`x_media` 覆盖自动生成结果。
   - Mosael 可对应到笔记/文档的 frontmatter 或发布草稿的覆盖字段。

### 3.2 不能照搬的部分

- `splitOversizedBlock` 的 `preferred` 索引基于字符串切片，存在拆断代理对/grapheme 的风险；Mosael 应按 grapheme/word 边界切。
- 线程没有给序号（`1/n`）预留字数预算；开启序号后应在分段前从 280 中扣除。
- `formatForXArticle` 只移除少数标签和属性，未做完整标签白名单/URL 协议校验；Mosael 不能直接信任其 HTML。
- `x-api.ts` 只上传图片（`tweet_image`），未覆盖视频；没有自动重试/幂等策略；令牌存在 Obsidian vault 的设置文件里（README 也提示了同步风险）。
- 固定回调端口 `48731` 可能冲突；新实现要考虑可用端口/冲突报错（X 要求登记精确 redirect URI，最终仍需定一个稳定端口或明确配置）。
- 浏览器 DOM 格式化只适合 Obsidian；Mosael 要从统一文本/Markdown 模型出发，不能复制 Obsidian DOM 逻辑。

## 4. 目标架构

### 4.1 一条内容计划，多个入口、一个执行器

```text
发布页 / 笔记导入 / 工作流 publish 节点 / 智能体工具 / AI 文案
                         ↓
             统一内容模型 PublishContent
        (kind + body + assets + tags + options + plan)
                         ↓
      X 文本规划器（加权计数、Markdown 清洗、线程拆分）
                         ↓  产出不可变 XPostPlan
                 start_publish（唯一校验/入队入口）
                         ↓
                 PublishTask（含 content_plan）
                         ↓
                 Electron publish worker
                    ├─ 浏览器 transport（现有内嵌 WebContents）
                    └─ （后续）X API transport（OAuth2）
                         ↓
          成功/部分成功结果：单条或线程多条 post ID/URL
```

核心原则：**格式化与拆分在规划器里完成一次，执行器只执行计划**。浏览器和 API 两条 transport 不各自再实现切分逻辑。

### 4.2 内容形状建议

在 `CONTENT_KINDS` / `PublishCreate` / 工作流节点 / 智能体工具中新增：

| kind | 语义 | 素材 | X 限制（计划值） |
| --- | --- | --- | --- |
| `text` | 纯文字单帖 | 不需要；不接受素材 | `body` 加权字符 ≤ 280 |
| `thread` | 长帖/线程 | 不需要；可选首帖 1–4 张图（P1） | 每条 280 加权字符；默认最多 20 条/可配置；总长上限按平台/产品定 |
| `image-text` | 现有图片+文字 | 1–4 张图，必填 | 修复为合并文本按 280 加权校验 |
| `video` | 现有视频 | 1 个视频 | 保持现有 512MB/时长/编码前置检查；标题+简介按 280 加权校验 |
| `article` | X Articles 长文 | 不需要封面 | 保持现有标题 ≤100；语义化富文本后续增强 |

不建议把 `text` 做成 `image-text` 的可空分支：两种形状的 UI、校验、测试与平台契约语义不同，显式 `text` / `thread` 更清楚。

### 4.3 X 文本规划器（建议新建独立模块）

拟放在共享算法层（具体目录按 Mosael workspace 结构决定），输出纯数据，不依赖 DOM/Electron：

```ts
interface XPostSegment {
  text: string;
  weightedLength: number;
  valid: boolean;
}

interface XPostPlan {
  mode: "post" | "thread";
  posts: XPostSegment[];
  media: { postIndex: 0; assetIds: string[] } | null;
  warnings: string[];
}
```

能力拆分：

1. **`normalizeXText(source)`**
   - 支持纯文本、Markdown 笔记、语义 HTML；
   - 去 UI 节点、frontmatter、脚本/样式；
   - 折叠多余空白，保持段落；
   - 保留/补全链接（当链接文字与 href 不同时追加 URL）；
   - 从内容里抽出图片候选为媒体列表（不把图片塞进正文文本）。

2. **`countXWeighted(text)`**
   - 固定依赖版本（TS 使用 `twitter-text` 的 `parseTweet` 或经核对的等价实现）；
   - 统一加权规则：URL、CJK、emoji/ZWJ、组合字符、换行；
   - 不直接用 `String.length` / `[...str].length` 作为平台上限；
   - 预览和校验共用同一个结果对象。

3. **`splitXThread(text, options)`**
   - 段落优先；超长段按句子标点/换行/空格边界；
   - 按 grapheme/word 边界，不拆 URL、不拆 emoji 组合；
   - 可选 `1/n` 序号需先预留加权预算；
   - 避免只留下一个很短的尾帖和孤立标点；
   - 超过 `maxPosts` 返回明确错误，不静默截断。

4. **`buildXPlan(source, { mode, media, numbering })`**
   - `mode=post`：单条校验；超长返回 invalid，不在后端偷偷切；
   - `mode=thread`：自动生成多条；也接受用户手动编辑的 segments（逐条重新加权校验）；
   - 返回媒体挂在首帖的计划。

5. **前端预览与后端权威校验**
   - 前端用 TS 规划器做即时预览和编辑（加权计数、分条、序号、媒体缩略图）。
   - 后端 `start_publish` 必须独立校验不能信任前端。建议维护 Python 侧等价实现，并用共享的 golden fixture（JSON 测试向量）同时跑 TS 和 Python 测试，覆盖：
     - 普通中英文、CJK、全角标点；
     - URL（长短链、带 query、短链）、`t.co` 权重；
     - emoji、ZWJ 家庭/肤色/组合字符；
     - 段落/标题/列表/引用/代码块；
     - 链接标签+URL 追加；
     - 超长段落自然边界、`1/n` 号、尾帖过短；
     - 280 边界前后 1 个加权字符。
   - 这是新的双实现契约；CI 用同一 fixture 比较两端输出，禁止两种长度规则漂移。

### 4.4 后端数据与流程

- `PUBLISH_PLATFORMS["x"]`：
  - `kinds` 与 `IMPLEMENTED_KINDS` 增加 `text`、`thread`；
  - `content` 声明 `text` / `thread` 的 `weighted_max: 280`、`max_posts`、媒体上限；
  - 移除/修正当前把 `title_max` 当帖子正文字符上限的误用：X 的文本限制由规划器按加权校验，字符数只用于非 X 平台字段。
- `PublishCreate` / 工作流 `publish` / 智能体工具请求增加 `content_plan` 或由 `body` 推导：
  - 推荐接口只提交源 `body` + 可选手动 `segments`/`numbering`；后端 `start_publish` 生成并持久化 `content_plan`；
  - 若提交已编辑 segments，逐条验证并保存，不再次自动改写。
- `PublishTask`：
  - 新增 `content_plan` JSON（`XPostPlan` 可序列化子集）；迁移提供默认值；
  - 允许 `text` / `thread` 的 `asset_ids=[]`、`asset_id=NULL`；
  - `asset_name` 为空时列表显示正文摘要/首条文本，不显示空素材名；
  - `job.payload` 的 `subject` 对无素材任务取首段文本摘要。
- `worker.claim_next_pending`：
  - `text` / `thread` 不要求素材文件存在；
  - claim 返回 `content_plan`（或 `posts` 数组）给执行器，`media_paths` 可以为空；
  - `video/image-text/article` 保持同一协议，不引入旧字段兼容分支。
- 结果模型：
  - 单帖保持 `post.post_id/url`；
  - 线程新增 `post.posts: [{id, text, url}]`，同时写兼容字段 `post_id = 首帖 ID`、`url = 首帖 URL`，并写 `post.ids` 便于查统计；
  - 失败时记录已发布部分并进入 `waiting_manual` / `failed`（见 §4.7），不自动重发整条线程。
- 工作流 `publish` 节点：
  - `content_kind` options 增加 `text`、`thread`；
  - `body` 对 `text/thread/article` 生效，`asset_id/asset_ids` 对 `text/thread` 不再 required；
  - 输出增加 `post_ids`、`post_urls`（`post_id/post_url` 保留首帖语义），下游作品分析可以按线程逐条取数。
- 智能体工具：
  - 现有 `publish_asset` 的命名/参数已不适合纯文字；建议统一为 `publish_content`（`content_kind`、`asset_ids?`、`title`、`body`、`description`、`tags`、`options`、可选 `segments`），或扩展 `publish_asset` 并在工具文档中改名为通用入口；本规划推荐**干净切换**，同步更新 MCP 文档、提示词与评测用例，不做长期双工具；
  - 确认卡必须完整显示：目标平台/账号、内容形状、每条推文正文及加权字数、媒体数量/缩略摘要、公开影响；
  - 智能体先读/生成再发布，不静默自动放行（沿用 `confirms` 效果与确认卡权限）。
- AI 文案：
  - `PublishCopyRequest` 增加 `content_kind`、`platform`、`source_text`（可为笔记 Markdown/纯文本）与 `mode`；`asset_id` 变为可选；
  - 提示词改成平台无关 + X 专项约束：钩子、段落、加权 280 预算、线程编号、不得编造；返回值先过规划器校验再给 UI；
  - 发布页对所有形状开放 AI 文案（纯文字/线程不依赖视频素材）。

### 4.5 X 浏览器适配器（P0/P1 主路径）

保持现有 `XAdapter` 浏览器执行方式，扩展：

- 合同新增 `text`、`thread` 的 `fields`、`entry`（同一 `/compose/post`）、`fileInput`（`text` 无文件框；`thread` 首帖可选文件框）与 `done`。
- `XAdapter.KINDS` 增加 `"text"`、`"thread"`；`PublishAdapter` 的 `uploadVideo` / `uploadImages` 改为可选能力（或拆出 `uploadMedia?`），文本类不发文件。
- 单帖流程：
  1. 打开 compose，清理浮层；
  2. 写入 `plan.posts[0].text`（含链接、标签；不再把 title/description 混成一个不透明字段）；
  3. 若有图片则按首帖媒体计划上传（≤4）；
  4. 等提交按钮可用 → 提交 → 按合同 `awaitResult`；
  5. 从平台响应读 `post_id`/URL；只记录计划中的正文。
- 线程流程（P1）：
  - 首选在 X 同一撰写页使用「添加另一条帖子」构建线程，逐条写入并校验（或按真机验证结果选择连续 reply 方式）；
  - 每条对应一个计划 segment，逐条等待提交完成、采集每条 ID；
  - 任意第 k 条失败：停止后续提交，记录已成功 `k-1` 条的 ID/URL 和失败原因；任务不回到 `pending`，不自动重试全线程；
  - `waiting_manual` 状态提供「查看页面 / 人工续发」入口（复用现有浏览器池前台槽）。
- 平台契约验证：
  - `platformContracts.pipeline.test.ts` 的假页面会自动展开新 kind，必须补齐 `text`/`thread` 的入口、字段、提交与 `formGone` 成功判定；
  - 真机验证记录进 `docs/validation/`，不拿真实账号刷屏；使用专用测试账号或删除测试帖后记录证据。
- 现有 `video` / `image-text` 也接入同一 X 文本规划器：
  - 图片+文字：标题+正文合并后重新按加权校验，修复目前 70+260 的字符口径；
  - 视频：标题+简介+标签合并后按加权校验；无加权超限才允许提交。

### 4.6 X API transport（后续可选路径）

目的：满足「应用关闭/纯自动调度/无浏览器」场景，同时复用同一 `XPostPlan`。

- 账号配置中新增 `transport: "browser" | "x_api"`（或按账号能力声明），不是替换现有浏览器账号；同一 workspace 可同时有浏览器登录账号和 API 授权账号。
- OAuth 2.0 PKCE：
  - 主路径：用户填 X Developer App Client ID → 打开授权页 → 本机 loopback 回调；
  - scopes：`tweet.read tweet.write users.read offline.access`；
  - 访问令牌/刷新令牌存 Mosael 加密 `PublishAccount.config`（`EncryptedJSON`），不进 renderer、不写日志；
  - 发布前自动校验到期并刷新；失败映射到 `login_required`，UI 提示重新授权；
  - OAuth 回调 state/PKCE 校验、只绑定 loopback；回调端口冲突要明确报错；
  - OAuth 1.0a 仅作为显式备用模式，不作为默认。
- API 发送：
  - 文本/线程：`POST /2/tweets`，线程用 `reply.in_reply_to_tweet_id` 串联；
  - 图片：首帖媒体上传（具体 media 端点按实施时 X 官方 API/权限核对，不直接照抄参考插件的字段猜测）；
  - 视频：单独评估 X 官方媒体上传/权限/处理耗时；P0 浏览器发布已覆盖视频，API 视频放后续；
  - `XPostPlan` 的每条文本必须由同一加权校验；服务端返回的 Tweet ID/URL 按顺序写入结果；
  - 创建推文没有幂等键：网络超时/5xx 后**不得自动重试创建**，标记部分成功/待确认；429 在未提交时退避，401/403 明确状态；错误分门别类并记录证据。
- 桌面端仍用 Electron 执行器即可运行 API 任务；如果未来要 Cloud 无客户端自动发布，再把 API transport 拆到云端 worker（届时同一协议和计划模型可复用）。这是架构边界，不在第一版偷偷加常驻云任务。

### 4.7 失败状态机与安全

- 发布仍遵循「公开副作用」确认原则：Agent 发布必须过确认卡；定时工作流按现有授权人和共享规则执行；X 账号私有共享规则不变。
- 线程部分失败：
  - 保存已发布条目的 ID/URL、失败步骤、计划哈希；
  - 状态为 `failed`（明确已完成数量）或 `waiting_manual`（需要人看页面/续发）；不自动重新 `pending`；
  - 重启后任务可追溯，不重复发已成功条目。
- 媒体/链接：
  - 本地素材路径沿用 `resolve_key`；若允许远程图片 URL，必须走 Mosael 出站检查（`outbound_guard`），拒绝私网/回环地址；
  - X Article 富文本必须用标签/属性/协议白名单清理（禁止 `iframe/form/script/on*`、`javascript:` URL 等），不能直接照搬参考插件只删属性。
- 日志与可观测性：
  - 记录不可变计划摘要（不含敏感 token）、每段加权长度、提交响应 ID、部分失败位置；
  - 浏览器失败继续产出页面状态截图/日志（ADR 0078）；API 失败脱敏响应。

## 5. 发布页与笔记体验

### 5.1 发布页（`PublishView`）

- 选账号后内容类型只列 `implemented_kinds`；X 新增「纯文字」「长帖」。
- 纯文字/长帖编辑器：
  - 正文输入 + 实时加权计数（`x / 280`），超限即红；
  - 长帖模式显示分段预览、每段加权长度、线程序号开关、最多 N 条限制；
  - 每条可单独编辑（编辑后仍是同一个 plan，逐条校验）；
  - 首帖图片/视频选择器（线程可先只支持首帖媒体；是否支持每条独立配图留作后续决定）；
  - X 时间线样式预览：账号、正文、段落、序号 1/2、前四张图片缩略图；
  - 「从笔记/Markdown 导入」入口（P2）：调用同一 `normalizeXText`，导入后可再编辑；
  - AI 文案按钮对 `text/thread` 可用，生成后先展示/校验，不直接提交。
- 发布记录行：显示「纯文字 / 长帖 N 条」、每条链接或首帖链接；部分失败展示已发条数和入口。
- 工作流节点和智能体工具卡片使用同一内容计划摘要，不各自拼一段说明。

### 5.2 笔记/Frontmatter 覆盖（P2）

对齐参考仓库的覆盖思路，但使用 Mosael 的笔记模型：

```yaml
x_text: "覆盖自动转换的推文正文"
x_mode: post | thread | article
x_title: "仅 Article 使用"
x_media: ["image-id-1", "image-id-2"]
```

- 笔记转推文时只读正文转换结果，媒体显式从 `x_media`/笔记附件中选；
- `x_text` 视为最终正文，仍过加权校验与分段；
- 不允许通过 frontmatter 绕过平台限制或账号归属检查。

## 6. 分阶段计划

| 阶段 | 内容 | 依赖 | 规模 |
| --- | --- | --- | --- |
| **P0：纯文字推文 + 格式化基础** | `text` 内容形状；TS/Python 加权计数与共享 fixture；Markdown/纯文本→推文清洗（去 UI/空白归一/链接补全/图片剥离）；发布页加权计数与文本编辑器；X 浏览器单帖发布；更新后端 `start_publish`、worker、平台契约、工作流节点、智能体工具；修 existing `image-text`/`video` 的加权校验 | 现有发布链路 | M–L |
| **P1：长帖/线程自动化** | `thread` 形状；分段算法（自然边界、grapheme/URL 保护、可选序号、尾帖控制）；分段预览与手动编辑；`content_plan` 持久化与 worker 传递；浏览器线程提交与逐条 ID；部分成功状态/恢复入口；工作流/智能体多 ID 输出；AI 线程文案 | P0 | L |
| **P2：笔记来源、富文本与 AI 文案** | 笔记/Markdown 导入（同一 formatter）；frontmatter 覆盖；X Article 语义化清洗与浏览器富文本交接增强；`generate_publish_copy` 支持无素材文本与线程，提示词平台化；修正 `PublishCopy` 对 text/thread 的可用性 | P0/P1 | M |
| **P3：X API transport（可选）** | OAuth2 PKCE + refresh token；加密凭据；API 文本/线程/图片发布；错误/限流/部分失败策略；账号能力与 transport 标识；浏览器/API 共享 `XPostPlan`；无客户端调度评估 | P1 | L–XL |
| **P4：排期与其他平台复用** | 如确认需要原生 `scheduled_at`，加任务时间字段和到期认领；将 `text/thread` 内容模型复用于未来微博/Bluesky/Mastodon 等文本平台 | P0–P3 | M |

建议顺序：**P0 → P1 → P2 → P3**；P3 只在确认「必须桌面应用不打开也能自动发」时提前。先用浏览器 transport 让现有 X 登录账号立即可用，避免一开始就强依赖 X Developer App/OAuth 配置。

## 7. 验收标准

### P0

- 发布页 X 可选「纯文字」，不选视频/图片也能提交；后端 `start_publish` 接受 `text` 且拒绝超 280 加权字符。
- 同一段含 CJK、emoji、URL 的文本，前端计数、后端校验、worker 执行结果一致；共享 fixture 在 TS/Python 全部通过。
- 纯文字帖子走现有浏览器适配器成功发布，确认卡/发布记录显示真实正文与目标账号；无素材不会触发「素材文件缺失」。
- 现有 `video`、`image-text` 通过加权校验回归；image-text 标题+正文合计超限被拦截。
- 发布页、工作流 `publish` 节点、智能体确认卡都走同一 `start_publish` 与同一内容计划。

### P1

- 长文本自动分段预览可编辑；每条加权 ≤280；序号/段落/链接/emoji 不被错误切分；超长返回明确错误。
- 浏览器线程逐条发布并记录每条 ID/URL；中间失败不自动重发已完成条目，记录已发数量并提供人工处理入口。
- 工作流输出线程 ID 列表；发布记录能展示每条推文。

### P2

- 笔记 Markdown 可导入纯文字/线程，链接与段落节奏符合参考仓库的优秀做法；UI 噪点、图片、frontmatter 不进入正文。
- AI 文案可面向纯文字/线程生成并通过加权校验；不依赖视频素材。

### P3（若做）

- OAuth2 PKCE 授权、令牌刷新、撤销/重新授权流程可用；令牌只密文存储、不出现在 renderer/日志。
- API 文本/线程/图片发布成功且结果记录完整；超时/限流/权限失败不会自动重复发帖；浏览器账号不受影响。

## 8. 测试与棘轮

- 后端：`test_publish_content_kinds` 扩展 `text/thread`；`test_publish_adapter_supports_match_registry` 自动盯住 X 三端对齐；新增加权 fixture 双端测试、迁移测试、线程部分失败、工作流节点与智能体确认卡测试。
- 执行器：`platformContracts.pipeline.test.ts` 自动展开 X × 新形状；补充假页面单帖/线程/部分失败；真实账号验证记录到 `docs/validation/`。
- 前端：加权计数、超长提示、分段预览、手动编辑、无素材提交、AI 按钮可用性、记录展示；至少浅色/深色和窄屏截图自查。
- 棘轮：任何 X 文本上限只能来自平台声明/规划器，禁止再出现 `len(title) <= 280` 或单独 `title_max/body_max` 绕开加权校验的路径。

## 9. 待确认决策（建议默认值）

1. **自动化第一版是否要求「客户端关闭也能发」？**
   - 建议：P0/P1 用浏览器 transport，客户端打开即可；若必须离线/无人值守，P3 API transport 提前并把 X Developer App 授权纳入需求。
2. **线程媒体策略**：第一版建议只在首帖挂图，后续每条配图/视频作为独立需求；避免 UI 与执行器复杂度过早膨胀。
3. **线程序号与总条数**：默认关闭序号（`1/n` 可选），默认最多 20 条；X Premium 长帖上限（如 25000 字符单帖）不默认启用，先按标准 280/条。
4. **`text` 与 `image-text` 的边界**：建议 `text` 严格无素材，`image-text` 继续负责带图推文；不在第一版引入「text + 可选媒体」双重语义。
5. **X Articles**：保留现有浏览器自动发布路径；若 API transport 上线，Articles 仍按 `manual-editor`/浏览器路径标注交付语义，不伪称 API 直发。
6. **原生排期**：先复用工作流定时任务触发 `publish` 节点；只有产品明确需要「发布页选未来时间」时再加 `scheduled_at`。
7. **Agent 工具命名**：建议用 `publish_content` 统一替代 `publish_asset`（一次性改完文档、提示词、评测与确认卡）；不做长期双工具兼容。

## 10. 风险与应对

- **平台 DOM 变化**：线程入口/回复按钮是新的选择器风险 → 平台契约 + fakePage 管道测试 + 真机验证记录；失败时保留现场截图/页面文本。
- **部分线程导致重复发帖**：任何第 2 条后失败都禁止自动重抢/重放；持久化已发 ID，状态 `waiting_manual`/`failed` 明确说明。
- **加权规则实现漂移**：TS/Python 两份实现必须共用 golden fixture，CI 对照；任何一边更新规则都要两边通过。
- **X API 权限/额度**：OAuth scope/开发者权限/媒体上传限制与费率可能变化；P3 单独验收，错误映射覆盖 401/403/429/5xx。
- **内容安全/误发**：纯文字推文也是公开不可逆操作；Agent 必须确认卡展示最终每段文本；定时任务继续遵守账号归属/共享授权；富文本清理和远程媒体 SSRF 校验不可省略。
- **现有账号兼容**：现有浏览器 X 账号继续可用；`video/image-text/article` 语义不破坏；新形状通过迁移默认值保持旧任务可读。
