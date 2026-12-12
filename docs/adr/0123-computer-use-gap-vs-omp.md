# 0123 — Computer Use 实用性差距(对照 omp):诊断与改造方案

- 状态：**已采纳** — 2026-12-07 提出；同日维护者拍板问题 1、3「按建议来」；2026-12-12 拍板问题 2（按 App、按任务授权）、问题 4（后台投递放 P3），见文末
- 日期：2026-12-07
- 相关：[ADR 0075](0075-computer-use.md)（三层边界与安全模型）、[ADR 0081](0081-desktop-driver-and-model-driven-web.md)（DesktopDriver 端口、L3 自研）、
  [ADR 0112](0112-agent-tools-on-demand.md) / [ADR 0119](0119-capability-catalog-and-progressive-disclosure.md)（按需工具、能力目录）
- 对照对象：omp（oh-my-pi）18.13.3，本机 `~/.bun/install/global/node_modules/@oh-my-pi/pi-coding-agent`：
  `src/tools/computer.ts`、`src/prompts/tools/computer.md`、`src/prompts/system/computer-use.md`

## 背景

维护者反馈：「mosael 实际使用 computer use 的能力完全不及 omp，怎么回事」。

现场是 AI Studio 对话「iPhone镜像微信搜索邵逸夫」（会话 `89bce26d…`，模型 CommandCode · deepseek）。
用户的话是「我打开了 iphone mirror，请你打开该应用内的微信并搜索邵逸夫」。从本机库里取出的工具时间线如下：

| 轮 | 实际调用 | 结果 |
| --- | --- | --- |
| 1 | `capability_search` ×2 → 按名字查 6 个工具的 schema → `computer_desktop_windows` → `computer_desktop_full_screenshot` | 全屏截图因「屏幕录制」权限失败；之后搜「iPhone Mirroring」「launch app」都是空 |
| 2 | 又搜一遍、**又按名字把同样 6 个 schema 查一遍**（13 次 `capability_search`）→ `computer_desktop_screenshot(1922)` | 截图成功，但模型收到的是「工具返回了图片，但当前模型不支持看图，未发送」 |
| 2 | `computer_desktop_ocr(1922)` | 28.5 s；只有文字、**没有坐标**；中文全错（「微信(3)」识成 `11(3)`，「七月」识成 `₺7฿`） |
| 2 | `computer_desktop_accessibility` | 辅助功能权限没开，失败 |
| 2 | `run_host_code` ×3 | 自己用 `screencapture` + PyObjC/JXA 调 Vision 拿**带框的中文 OCR**，桥接参数传不过去，又打算装 tesseract 中文包 |
| 3 | `ask_user` → 用户开了辅助功能 | AX 树里只有窗口本身（iPhone 镜像是视频流），又回到 OCR 那条路 |

35 次工具调用里 **24 次是 `capability_search`**，没有一次点击真正发出去。模型最后去 `run_host_code` 里做的事，
其实就是**自己重写一个「带坐标、认中文的 OCR」**——那正是我们桌面工具该给、却没给的东西。

## 根因（按影响排序）

### 1. 模型其实看得见图，却被当成看不见；看不见图时又没有能用的文字通道（直接导致退回 `run_host_code`）

- **误判看不见图**（维护者 2026-12-07 指出「我用的 deepseek 是支持视觉的」）：CommandCode 上的
  `deepseek/deepseek-v4.1-flash-fast` 收图片（pi 的目录里 vercel-ai-gateway 同名型号、omp 的 commandcode 目录都写着
  `input: ["text", "image"]`），但 CommandCode 的 `GET /models` 只报 id 和窗口，不报模态；模型行上的「看图」没填，
  运行时按保守值当成纯文本（`agent-sidecar/src/pi.ts:427`），sidecar 于是把截图换成占位文字（`agent-sidecar/src/toolImages.ts:21`）。
  这是**能力识别的缺口**，不是模型的限制。已修：见下文「已交付 · 看图能力识别」。
- 唯一的文字通道 OCR 把 Vision 给的框丢了：`electron/computerUse/macosWindowTools.swift:130` 只取
  `topCandidates(1).first?.string`，`boundingBox` 只拿来排序；`desktopDriverMac.cjs:180-191` 也只回 `{text, lines}`。
- OCR **没设识别语言**（`macosWindowTools.swift:118-120` 只设了 `.accurate` 和 `usesLanguageCorrection`），
  Vision 默认按英文认，中文界面基本不可读。
- OCR 结果**不带 `capture_id`**：即使有坐标，也没法交给 `computer_desktop_click(capture_id, x, y)`，
  因为点击只认「某一张截图」的像素（ADR 0081 决定 2）。
- 模型在开工前并不知道自己看不见图，第一次截图之后才发现，于是临时改路。

### 2. 桌面工具藏在能力目录里，而且永远进不了工具表

- `computer_` 整族被前缀规则排除在主工具表外（`backend/app/domain/agent/tools/manifest.py:107`、`:387-389`；
  `agent-sidecar/src/tools.ts:43`）。模型要先 `capability_search` 搜、再按名字取 schema、再经 `run_capability(name, arguments)` 转手。
- **用过也不升级**：插件工具「这段对话调过 / 查过」下一轮就进工具表（`manifest.py:100-103` 的 `Turn.called`），
  桌面族没有这条，`visible_tool_specs` 无条件剥掉。所以第 2 轮把第 1 轮查过的 6 个 schema 又查了一遍。
- `run_capability` 的参数是一个自由的 `arguments` 对象（`tools.ts:542-564`），模型拿不到目标工具的强类型 schema，
  对较弱的模型尤其吃亏。
- 中文搜索靠一行写死的同义词（`backend/app/domain/agent/tools/capabilities.py:28`），「iPhone」「微信」「打开应用」都搜不到。
- ADR 0112 的「后果」一节自己写过：「如果某类工具需要经常用，应该进主表（或按地点成为 kit），而不是让模型每轮都搜一次」。

### 3. 系统提示词把桌面能力「说没了」，而 `run_host_code` 是唯一自称「操作这台电脑」的常驻工具

- 提示词第一句是「你**唯一的**工作对象是 Mosael 里的素材、时间线与生成能力」（`backend/app/domain/agent/prompt.py:28`），
  末尾是「不要执行 shell 命令」（`:105`）。浏览器有一整段用法（`:85-99`），**桌面操作一个字都没有**。
- 常驻工具表里，`run_host_code` 的说明是「For work whose whole point is the local machine」（`backend/app/agent_tools/host.py:291-301`）。
  模型找不到桌面工具、或者桌面工具不好用时，它就是最自然的退路。
- omp 的系统提示词专门写了一条路由规则（`prompts/system/computer-use.md`）：桌面请求**禁止**用 Bash、AppleScript、
  `screencapture` 去替代，除非用户点名或 computer 报错；有 AX 的控件走 AX，画布 / **镜像设备**走截图像素；
  AX 里没有目标控件就立刻换像素，不要反复读同一棵树。它甚至点名了 iPhone Mirroring 的输入限制。我们没有任何一条。

### 4. 工具颗粒太细、引用一次性，每步都要重新观察

| | Mosael | omp |
| --- | --- | --- |
| 定位窗口 | `windows` → 拿 `id` / `pid` → 分别截图 / 读树 | `computer.window({app: "iPhone Mirroring"})` 一步拿到句柄 |
| 观察 | 截图、AX、OCR 三个工具，三套坐标 / 令牌 | `win.observe()` 一次给截图 + AX 文本树 |
| 元素引用 | 令牌**一次性**，动作一开始就作废（ADR 0081 P2） | `[ref=eN]` 跨多次读取稳定，元素真没了才 `StaleRef` |
| AX 树形状 | 最多 400 个节点的 JSON 扁平列表，只有 role / title / value / frame（`macosWindowTools.swift:76-109`） | 一行一个节点的文本树，带 ref |
| 多步 | `computer_desktop_batch` 最多 8 步，且 always-ask（`confirmable/computer_desktop.py:726`） | `computer.run(fn)` 一次批准跑一段脚本，内带 `wait(predicate)` / `assert` |
| 坐标系 | 截图像素（按 capture）、AX 全局坐标、OCR 无坐标 | 统一：指针坐标 = 同一目标最近一张完整截图的像素；zoom 不改帧 |

### 5. 授权粒度：每次点击一张 external 卡

桌面的点击 / 输入 / 滚动 / 拖拽 / 指针全是 `permission="external"`（`confirmable/computer_desktop.py:163` 等六处），
「规则 / 判断者 / 人都要过」，batch 还 always-ask。一个「打开微信 → 点搜索 → 输入 → 回车」的任务至少四张卡。
omp 是**按任务**授权：`computer.control.acquire({reason})` 一次人工确认，之后窗口内输入直接走；有后果的动作（发送、
支付、删除）由提示词要求逐次确认。这条是安全模型的改动，必须维护者拍板（问题 2）。

### 6. 缺高层动作、执行方式抢焦点

- 没有「列应用 / 打开应用」（这次搜 `launch app` 是空的）、没有「选菜单项」、没有 AX 原生动作：
  令牌只是被换成元素框的中心点再发 CGEvent（Swift 里没有 `AXUIElementPerformAction` / 写 `kAXValue`）。
- 每个动作先 `activate` 目标 App（`macosWindowTools.swift:312`），会抢走用户的前台；omp 默认后台投递、不动用户的指针和焦点。
- 输入走 `keyboardSetUnicodeString`（`macosWindowTools.swift:249`）。omp 的文档写明 iPhone Mirroring 只收**键盘布局上能敲出来的键**，
  中文这类字会被拒——「搜索邵逸夫」这一步按现有实现大概率打不进去（待真机验证）。
- 小问题：截图默认 `scale=1`，这次是 766×1576，超过 Anthropic 接口的长边上限会被服务端缩放、坐标就偏了；
  omp 对这类传输把帧限制在 1280×896 以内。

## 改造方案（按架构改，不打平台补丁）

ADR 0081 已经立了 `DesktopDriver` 端口（observe / act / verify / capabilities），并写明「上层模型不需要知道这次是网页
还是原生 App」。现在的问题是**模型看到的工具面没有跟着端口收敛**：端口是四个动词，暴露给模型的是 26 个工具。
方案就是把模型面也收敛成端口的形状。

### A. 感知：一次 `observe`，一个帧，三种证据同坐标

`computer_observe(target)` 一次返回同一帧（`frame_id`）上的：

1. 截图（模型看得见图时才附带）；
2. AX 文本树（一行一个节点、带稳定 ref，像 omp）；
3. OCR 文字框（Vision 的框换算到这一帧的像素，识别语言跟系统语言 + 英文；文字仍按「不可信的屏幕数据」标注）。

动作的坐标、ref、OCR 框都绑这个 `frame_id`；ref 改成「跨读取稳定，元素消失才失效」。
看不见图的模型照样能按「OCR 框的中心」或 AX ref 点，不需要任何特判——证据本来就同坐标。
`target` 同时覆盖 L1 与 L3：`"mosael"`、`{app: "iPhone Mirroring"}` 或窗口 id，由驱动解析。

### B. 工具面：26 个收成 3 个，常驻主表，删掉旧的

- `computer_observe(target)`：上面 A；
- `computer_act(target, frame_id, steps[])`：步骤是 click / type / press / scroll / drag / hover / **press_element**（AX 原生按）/
  **set_value** / **menu**（按路径选菜单）/ wait / verify，失败即停，结束时自动 observe 一次；
- `computer_apps(action: list | open)`：列、打开应用（打开文件或网址交给默认应用）。

三个工具的定义合起来比现在 26 个小一个数量级，可以**常驻主工具表**，`computer_` 从 `ON_DEMAND_TOOL_PREFIXES` 里拿掉，
`capability_search` 的写死同义词也随之删除。旧的 `computer_*` / `computer_desktop_*` 整套移除，不留别名（仓库规矩：不写兼容）。
确认卡、回放、急停、受保护应用这些都挂在 `computer_act` 一处，不再是六份。

### C. 提示词：一段路由规则 + 告诉模型它看不看得见图

在系统提示词里加「操作这台电脑」一节（和浏览器那段并列），并改掉「唯一的工作对象」那句：

- 桌面 / App 请求一律用 `computer_*`；**不要**用 `run_host_code`、AppleScript、`screencapture` 替代，除非用户点名或 computer 报错；
- 有语义控件走 AX ref；画布、自绘控件、**镜像设备与远程屏幕**走截图 / OCR 坐标；AX 里没有目标就立刻换，不要重读同一棵树；
- 动作后用新的 observe 验证，不靠「固定等几秒」；
- 由后端按这一轮的模型能力写一句「本轮你看不到图片，桌面观察请依赖 AX 树与 OCR 文字框」——看不见图是**开工前**的事实，
  不该等第一张截图丢掉才发现。

### D. 授权：按 App、按任务授权一次（需拍板）

把「每次点击一张 external 卡」改成「这一轮第一次操作某个 App 时一张卡：允许操作 <App>」，之后对该 App 的动作直接执行；
可见性（红框、胶囊、光标）和急停原样保留；发送、提交、删除、支付这类有后果的动作仍要求逐次确认（提示词约束 + 卡片上点名）。
受保护应用照旧直接拒绝。

### E. 执行层（DesktopDriverMac）

- AX 原生动作优先：`AXPress`、写 `kAXValue`、选菜单；拿不到再落到 CGEvent；
- 后台投递（不 `activate`、不动用户指针）作为默认，做不到时由驱动显式升级为「接管」并在结果里说明；
- 文字输入按驱动能力选方式（Unicode 事件 / 粘贴板投递并还原），由驱动在 `capabilities()` 里报，不在上层按 App 名特判；
- 截图帧按传输能力限制尺寸，保证模型看到的像素就是点击用的像素。

## 分阶段

| 阶段 | 内容 | 做完的判据 |
| --- | --- | --- |
| P0 | C（提示词 + 盲模型告知）、OCR 带框 + 中文 + 绑帧 | 同一句话用 DeepSeek 重跑：不出现 `run_host_code`，能按 OCR 框点到「搜索」 |
| P1 | A + B（observe / act / apps，删旧工具，常驻主表） | 同一任务工具调用数降到个位数；L1 与 L3 同一套测试 |
| P2 | D（按 App 授权） | 一个任务一张授权卡；发送类动作仍逐次确认 |
| P3 | E（AX 原生动作、稳定 ref、后台投递、菜单、输入方式） | Finder / 备忘录 / iPhone 镜像三个真机场景跑通，用户前台不被抢 |

## 已交付 · 看图能力识别（2026-12-07）

- `scripts/sync-model-reference.mjs` 从 sidecar 依赖的 pi 目录生成 `backend/app/ai/model_reference.json`：
  同一个型号 id 在各家目录里**说法一致**才收（1221 个），有分歧的不收；升级 pi-ai 后重跑，sidecar 测试用 `--check` 盯着。
- 优先级：用户在模型行上显式设的 > 参考表 > 保守默认（不看图）。落在 `domain/providers/models.runtime_limits` 一处，
  运行时与设置页同一个答案：设置页的「看图」开关没填时显示参考表给的默认值（`known_vision`）。

## 已交付 · 「被控制中」的可见性（2026-12-07，维护者截图指出三处）

- 顶部胶囊显示的是文案 key（`computerUseActive`）：主进程的文案表里没有这两条，改为主进程自己的
  `computerUse_active` / `computerUse_hint` / `computerUse_stopAction`，并改成「Mosael 正在操作这台电脑」（它不只操作 Mosael）。
- 红边没有下沿：macOS 把窗口挤出菜单栏、按可见区域裁掉了下沿。改为 `enableLargerThanScreen` + 置顶后再按整块屏幕定位。
- 同一件事画了两遍：运行中窗口左下角还有一条一样的提示，并压住侧栏底部。现在运行中只有红边 + 顶部胶囊
  （胶囊带「停止」，窗口收紧到胶囊本身、不挡下面的点击）；窗口内提示条只在急停之后出现，带「恢复」，放在底部居中。

## 已交付 · 提示词路由与 OCR 文字框（2026-12-07，P0）

- 「唯一的工作对象」改成「主要的工作对象」；系统提示里只留一行路由（只用 `computer_desktop_*`，绝不拿 `run_host_code`、
  AppleScript 代替，动手前先 `use_skill("computer-use")`）。完整做法进内置技能 `computer-use`
  （控件走无障碍树 → 树里没有就立刻换 OCR 文字框 / 截图像素 → 每步确认），遵守 ADR 0040 的提示词 5000 字上限。
- 看不看得见图由 `providers.runtime.sees_images` 判定，和 sidecar 拼 `input` 同一条规则：显式值说了算；没带时
  原生 Provider 交给 pi 目录（不提），OpenAI 兼容端点按保守值（看不见）。看不见时 `build_system_prompt` 追加一段，
  开工前就讲明，而不是等第一张截图被换成占位字。
- `computer_desktop_ocr` 返回每行文字的框（截图像素，左上角原点）和这张截图的 `capture_id`；识别开自动语言检测并带上
  简繁中文。拿真机微信截图实测，读出了「微信（3）」和「搜索」框。
- P0 判据里的「同一句话用 DeepSeek 重跑」还要维护者在桌面版里重跑一遍；工具面收口（P1）接着做。

## 已拍板（2026-12-07）

- **问题 1 工具面**：按建议，收成 `computer_observe` / `computer_act` / `computer_apps` 三个、常驻主表，旧的整套删掉。
- **问题 3 看不见图的模型**：按建议，OCR 文字框作为正式感知通道，并在开工前告诉模型这一轮看不看得见图。
  同时修掉「看得见却被当成看不见」的识别缺口（上一节）。

## 已拍板（2026-12-12）

- **问题 2 授权**：同意「按 App、按任务授权一次，有后果的动作逐次确认」，修订 ADR 0075 决定 3。落地方式见下文「P1 + P2 的落地设计」。
- **问题 4 后台投递**：放在 P3，先把工具面（P1）和授权（P2）做稳。
- 同日的上位决定见 [ADR 0125](0125-agent-coding-and-external-hosts.md)（编码与外部宿主）。

## P1 + P2 的落地设计（2026-12-12）

P1 与 P2 一起做：授权就挂在 `computer_act` 这一个工具上，分两次改等于把卡写两遍。

**工具面（三个，常驻主表）**

| 工具 | 效果 | 做什么 |
| --- | --- | --- |
| `computer_apps()` | reads | 列出有可见窗口的应用（含 Mosael 自己）：应用名、pid、窗口（id、标题、大小）、是否受保护 |
| `computer_observe(target, include)` | reads | 拍一帧：截图 + 控件树（一行一个节点，`e<N>` 引用，框换算成这一帧的像素）+ OCR 文字框，三者同坐标、同一个 `frame_id` |
| `computer_act(target, frame_id, steps, consequential)` | confirms | 在这一帧上按顺序做最多 12 步，失败即停，做完自动再拍一帧 |

- `target`：`"mosael"`、`{"app": "<应用名>"}` 或 `{"window_id": <id>}`，由驱动解析；L1（Mosael 自己）与 L3（别的应用）同一个形状。
- 步骤：`click`（`x,y` / `ref` / `text` 三选一，`text` 必须恰好命中这一帧 OCR 的一行）、`type`、`press`、`scroll`、`drag`、`hover`、
  `wait`（毫秒或等到某段文字）、`verify`、`open`（启动或切到这个应用，可带文件或网址）、`clipboard_read`、`clipboard_write`。
- 和 ADR 草案的一处偏离：「打开应用」不在 `computer_apps` 里，而是 `computer_act` 的 `open` 步骤 —— 启动应用也是对那个应用动手，
  应该过同一道授权；`computer_apps` 因此是纯读。
- 合成一帧、执行步骤放在 Electron 的 `ComputerSession`（`electron/computerUse/computerSession.cjs`）；两个驱动退回底层能力
  （`DesktopDriverMac`：截窗口、AX 树、OCR、按 pid 投递输入；`OwnWindowDriver`：截 Mosael 自己、DOM 元素、CSS 坐标输入）。
  后端只做校验、开卡、记帧里元素的名字。宿主桥只剩 `computer:apps`、`computer:observe`、`computer:act`、`computer:end` 四条通道。
- 旧的 26 个 `computer_*` / `computer_desktop_*` 工具、它们的确认卡和 23 条桥通道整套删除，不留别名；`computer_` 从按需前缀里拿掉。

**授权（P2）**

- `computer_act` 的卡写清：操作哪个应用、这一次要做的每一步。卡上一个开关「这件事做完之前，允许继续操作『<应用>』」（缺省开）。
- 判定（`autopilot.decide`）新增一条「应用授权」：同一会话、同一 `turn_id` 里，已经有一张由人批准、开关打开、同一应用的 `computer_act` 卡，
  这一次就直接执行，留痕 `decision_mode = "grant"`。**授权凭据就是那张卡本身** —— 不加表、不加列，查得到也审得到；
  换一轮（用户发了下一句）就重新问。
- 有后果的动作（发送、提交、付款、删除、发布）由模型在调用上标 `consequential: true`，这类调用**永远开卡**，不吃应用授权；
  卡上点名是哪一步。提示词和技能 `computer-use` 写明这条规矩。
- 受保护应用（钥匙串、系统设置、密码管理器等，`PROTECTED_OWNERS`）照旧直接拒绝；红边、胶囊、急停原样保留。

## 已交付 · P1 + P2（2026-12-12）

照上面的设计做完，实现时多定了几处：

- **`open` 单独成一次调用、不要帧**：要开的应用可能还没有窗口，拿不出帧；`open` 之外的步骤都要 `frame_id`。`open` 等窗口出来（最多 5 秒）再拍一帧回来。
  `open` 的目标只能是 `{"app": 名字}`（窗口号对一个没开的应用没有意义）。
- **授权做成通用的 `ConfirmableTool.grant`**，不在内核里认 `computer_act`：`autopilot.decide` 在「会话还在」之后、「模式是谁开的」之前问一声工具的 `grant`，
  答「被哪张卡覆盖」就放行，`decision_mode = "grant"`（不叫 `app-grant` —— 别的工具以后也能挂自己的授权，判据各归各）。
  授权是那个人在那张卡上亲手给的，所以排在 `mode_set_by` 之前；`decision_mode` 必须是 `manual`、`decided_by` 必须是同一个人。
- **「每次都问」按这一次的载荷判**：`ConfirmableTool.always_asks` 可以是 `bool` 或 `payload → bool`。`computer_act` 在 `consequential` 或碰剪贴板时为真，
  排在一切口子之前（bypass 也不替人点头）。剪贴板并进 `computer_act` 的步骤后，读可能拿到密码、写会覆盖用户刚复制的东西，和原来那两张独立卡同一个判断。
- **档位按这一次落在哪儿**：只在 Mosael 自己的窗口里、不带 ⌘/⌃/⌥ 的步骤是 `edit`；落在别的应用上或带命令修饰键是 `external`（`escalate`）。
  别的应用照旧过「整台电脑」那道闸（部署管理员）。
- **卡上那一句写元素的名字**：模型写的是 `ref: "e12"`，人看不懂。后端记住最近 32 帧（observe / act 的回包）里每个 ref 叫什么，开卡时写进 `_labels`，
  卡上读成「点 『保存 (Button)』」。只为卡上那一句，执行时 Electron 按路径 + 指纹重新核对元素。
- **`computer_act` 的结果里没有图**：确认卡的结果以 JSON 交回模型（sidecar 的契约，图片只走读工具的 `images`），所以新帧只留 `frame_id`、控件树和 OCR；
  要看画面再 `computer_observe` 一次（纯读，不开卡）。卡结果也能带图是另一件事，留作后续。
- 前端：卡上的开关是 `ComputerActPreview`（每一步已经在那一句里，不再画参数表）；工具行把 `grant` 写成「按你这一轮的授权放行」，和自动放行分开。

## 待维护者拍板（原文）

1. **工具面**：同意把 26 个 `computer_*` 收成 `computer_observe` / `computer_act` / `computer_apps` 三个、常驻主表、旧的整套删掉吗？
2. **授权**：同意从「每次动作一张 external 卡」改成「按 App、按任务授权一次，有后果的动作逐次确认」吗？（改 ADR 0075 决定 3）
3. **看不见图的模型**：OCR 文字框作为正式的感知通道（推荐），还是桌面任务直接要求切到视觉模型？
   （维护者答：用的同一个 DeepSeek，而它收图 —— 差距来自我们的能力识别，已在上文修掉。）
4. **后台投递**（不抢前台）放进 P3，还是更早？
