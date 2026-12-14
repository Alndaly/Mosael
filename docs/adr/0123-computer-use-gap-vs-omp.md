# 0123 — Computer Use 实用性差距(对照 omp):诊断与改造方案

- 状态：**已采纳** — 2026-12-07 提出；同日维护者拍板问题 1、3「按建议来」；2026-12-12 拍板问题 2（按 App、按任务授权）、问题 4（后台投递放 P3），见文末；
  P0–P2 已交付（2026-12-07 / 12-12），P3 已交付（2026-12-14，真机验收见「真机验收 · P3」）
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
  （2026-12-14 已做：见「已交付 · 动作结果带图」。）
- 前端：卡上的开关是 `ComputerActPreview`（每一步已经在那一句里，不再画参数表）；工具行把 `grant` 写成「按你这一轮的授权放行」，和自动放行分开。

## P3 的落地设计（2026-12-14）

P3 = 上文 E。目标是「用户前台不被抢」:能在后台做的一律后台做，做不到的**明说接管**，接管完把前台和指针还回去。

**一步怎么投递，由驱动挑，不由模型挑**

| 投递 | 哪些步骤 | 怎么做 | 抢不抢前台 |
| --- | --- | --- | --- |
| `ax` | `click`(按 `ref`、左键单击、不带修饰键、元素有 `AXPress`) | `AXUIElementPerformAction(AXPress)` | 不抢 |
| `ax` | `type`(按 `ref`,元素的 `AXSelectedText` 可写) | 设 `AXFocused`、写 `AXSelectedText`(插在光标处);写前写后读 `AXValue` 核对，没变就算没成，退到接管 | 不抢 |
| `ax` | 新步骤 `set_value`(`ref` + `value`) | 写 `AXValue`,整格替换 | 不抢 |
| `ax` | 新步骤 `menu`(`path`: ["文件", "导出…"]) | 从应用的 `AXMenuBar` 按标题逐级 `AXPress` | 不抢 |
| `takeover` | 其余:像素 / OCR 落点、拖、滚、悬停、按键、没有控件树的界面(投屏、画布) | 激活目标、发 CGEvent(和 P1 一样) | 抢，**一次 act 一次** |

- **接管按一次 `computer_act` 算**:第一处要接管的步骤之前记下当时的前台应用和指针位置、激活目标;这一次 act 结束(做完、失败、急停)
  一律把前台还给原来的应用、指针放回原处。结果里每一步写 `via`,整次写 `takeover`,模型和卡上都看得到这一次抢没抢。
- **不做「投递到进程」的后台键鼠事件**(`CGEvent.postToPid`):对不在前台的窗口时灵时不灵，而且发出去无从知道收没收到;
  AX 动作有返回码、能读回核对。做不到就明说接管，比静默失灵好。
- `set_value` / `menu` 只对别的应用:Mosael 自己的窗口本来就是 `webContents` 的可信输入、不抢前台，开卡前就拒。

**ref 跨帧稳定，元素消失才失效**

- `ComputerSession` 给每个界面(Mosael / 一个 pid)一张登记表：元素的身份 → ref。身份 = `AXIdentifier`(有就用),否则「角色 + 标题 + 路径」;
  Mosael 窗口是「角色 + 名字 + 同名第几个」。同一个元素在后面的帧里还是同一个 ref。
- 执行时按身份在当前的控件树里找回元素、用它**现在**的位置 —— 挪了、滚了照样点得中;找不到(消失了、改了名)才拒。
  P1 那份「角色 + 标题 + 位置」的指纹不再用：窗口里一滚动它就全失效了。
- 登记表每个界面最多 2000 条(最久没出现的先忘),ref 号只增不减;形状放宽到 `e` + 最多 6 位。

**输入方式:`type` 的 `via`**

`auto`(缺省)| `ax` | `keys` | `unicode` | `paste`。`auto` 由驱动按**能力**挑，不按应用名特判:

1. 有 `ref` 且元素能 AX 插入 → `ax`;
2. 界面没有控件树(投屏、自绘)→ 全是键盘上敲得出来的字用 `keys`(真实键码，带 Shift),否则 `paste`;
3. 其余 → `unicode`(P1 的做法)。

`paste` 先把剪贴板的全部内容(每一项的每一种类型)存下、写入文字、⌘V、再原样还原 —— 用户刚复制的东西不丢。
驱动在 `capabilities()` 里报它支持哪几种。

**帧的尺寸：各家看图接口「不再缩」的交集**

- 帧的长边 ≤ 1280、短边 ≤ 768(Anthropic:长边 1568 以内且不超过约 115 万像素;OpenAI:短边 768)。超过就会被服务端再缩一次，
  模型给的坐标就不是我们的像素了。**不按这一轮的模型分**:同一段对话里换了模型，旧帧的坐标照样作数。
- OCR 改在**原尺寸**的截图上做，框按比例换算到帧像素 —— 帧缩小了，小字照样认得出。

**验收**:Finder(按 ref 点按、选菜单)、备忘录(AX 输入、整格替换)、iPhone 镜像(接管 + `keys` / `paste`)三个真机场景;
前两个全程不抢前台，第三个抢一次、做完还回去。

## 已交付 · P3（2026-12-14）

照上面的设计做完，实现时改了两处、多定了几处：

- **身份不用路径，用「角色 + 标题 + 同角色同标题里的第几个」**（有 `AXIdentifier` 仍优先）：旁边多出一行，路径就整串变了，
  按路径认等于又回到「一滚动就失效」。Mosael 窗口和别的应用用同一个 `identities()`（`electron/computerUse/refRegistry.cjs`），
  只是标题取的字段不同（DOM 的 `name` / AX 的 `title`）。身份按**整棵树**算，执行时重读整棵树用同一份算法找回 —— 帧里过滤掉的节点不会让序号错位。
- **`auto` 按「接收者」挑，不按「界面有没有控件树」**：接收者 = 按 ref 找到的控件 / 落点下最深的那个控件 / 应用当前的焦点；
  它是原生文字控件（`AXTextField` / `AXTextArea` / `AXComboBox` / `AXSearchField`）就 `unicode`，否则只认真实按键 ——
  敲得出来 `keys`、敲不出来 `paste`。iPhone 镜像这类有窗口框架、但内容区没有控件的界面，按「有没有树」会误判成 `unicode`。
- **AX 失败分两种**：应用拒了（`ax_failed`）或接了没反应（`ax_no_effect`）就退到接管，步骤结果写 `ax_fallback`；
  元素没了（`ax_stale_element`）、被禁用（`ax_disabled`）照实报 —— 换一种方式按下去只会按错。模型点名 `via: "ax"` 时不退，做不到就报错。
- **`open` 改成后台启动**（`open -g`）：开一个应用不该把它推到用户面前；之后要接管的步骤会自己激活它。
- **还原失败不算动作失败**：前台应用在这期间退出了之类，结果里写 `restore_error`，步骤照实报成没成。
- **帧预算在一个模块里**（`electron/computerUse/frameBudget.cjs`）：两个驱动共用；回放小图另有一份只限长边的预算（不给模型看）。
  OCR 在驱动里做（`captureWindow({ocr: true})`），失败不拖垮这一帧，原因写进 `notes`。
- Swift 侧：控件树每个节点报 `identifier` / `press` / `settable` / `insertable` / `focused`；新子命令 `ax-act` / `front` / `restore`；
  错误带 `code`，JS 原样带出。去掉了 P1 每次快照的 `snapshot_id` 与节点 `id`（没人再用）。
- 后端：`SetValueStep` / `MenuStep` / `TypeStep.via`，`Ref` 放宽到 6 位；`set_value` / `menu` 落在 Mosael 上开卡前就拒；
  卡上的话：「把 『X』 的内容换成『…』」「选菜单 文件 › 导出…」，点名 `paste` 时写明「经剪贴板粘贴(粘贴完还原剪贴板)」。
  两种新步骤只对别的应用，档位本来就是 `external`，不另加升档规则。

## 真机验收 · P3（2026-12-14）

用开发版 Mosael（`dev.mosael.app.dev`，维护者给了辅助功能与屏幕录制权限）跑一个一次性测试驱动：载入仓库里的 `ComputerSession` +
`DesktopDriverMac`，每一步前后记前台应用与指针，执行期间每 50ms 采一次前台；先空采 1 秒当底噪（用户在动就不作数）。

| 场景 | 步骤 | 投递 | 前台 | 结果 |
| --- | --- | --- | --- | --- |
| Finder（窗口在另一个空间） | `open` 演示文件夹 | 后台 | 不变 | ✅ |
| | `menu` 显示 → 为图标 | 后台按时灰 → 接管 | 切过去、还回来 | ✅ 视图已切换 |
| | 按像素点标题栏 | 接管 | 切过去、还回来，指针回原处 | ✅ |
| 备忘录（同一空间） | `menu` 文件 → 新建备忘录 | 后台 AX | 不变 | ✅ |
| | 按 ref 在正文插字 | 后台 AX | 不变 | ✅ 读回核对 |
| | `set_value` 整格换正文 | 后台 AX | 不变 | ✅ 一字不差；跨帧 ref 不变 |
| | `set_value` 搜索框 | — | 不变 | ✅ 照设计拒（搜索框不收值） |
| iPhone 镜像 | `open` | 后台 | 不变 | ✅ |
| | ⌘3、`keys` 输入、`paste` 中文、⌘1 | 接管一次 | 切过去、还回来，指针回原处 | ✅ 剪贴板原样还原 |

**真机修出的问题**（单元测试替身发现不了的那一类，各补了测试）：

1. **看不到别的空间里的窗口**：用户的应用全屏时，别的应用开出的窗口都在另一个空间，而窗口枚举只取当前空间。改成取所有空间
   （`isAppWindow`：普通层、有大小；屏外的要有标题，屏外无标题的多是辅助窗口），`apps` 里标 `visible: false`。
   别的空间里的窗口拍得到、OCR 照常，但**系统不给它的控件树**：帧的 `notes` 写明「用菜单、文字或位置」。
2. **菜单栏把窗口挤出了控件树**：树深度优先、先走菜单栏，Finder 的菜单栏一项就占 363 个节点（上限 400）。菜单栏不再进树（选菜单走 `menu`）。
3. **深度优先把正文挤出了控件树**：备忘录的侧边栏和笔记列表走满 400 个，正文和工具栏一个都没进来。改成**广度优先**：浅层结构先收。
4. **树不按窗口分**：同一个应用叠在同一处的别的窗口，控件会按坐标混进这一帧，`verify` 也会读到它。改成只取框对上截图窗口的那个
   `AXWindow` 的子树（`windowBranch`）。
5. **标识不唯一**：备忘录给列表里每一格同一个 `AXIdentifier`，一帧里十几个控件同一个 ref。身份改成「标识（或角色 + 标题）+ 同基底里的第几个」。
6. **菜单项在后台是灰的**：菜单命令作用于应用的主窗口，应用不在前台时常是灰的。`menu` 灰着且应用不在前台 → 接管：切过去，
   等它处理完激活事件刷新菜单（最多 1 秒），按同一项，结束还回去。
7. **切前台 / 还原其实没生效**：一是命令行里干睡等，`NSWorkspace.frontmostApplication` 靠 run loop 收通知才更新，永远是旧值；
   二是 macOS 14 起激活是协商式的，后台进程调 `activate` / 设 `AXFrontmost` 常被忽略。改成 `bringToFront`：先试这两条快路，
   不行走 LaunchServices（`openApplication`，等于用户在程序坞点它），等的时候转 run loop，以实际结果为准；还原不成写 `restore_error`。
8. **每帧响一次快门、坐标偏一圈阴影**：`screencapture` 缺 `-x`（静音）和 `-o`（不带阴影）。带阴影的图比窗口大一圈，
   「图像素 / 屏幕点」按窗口宽算就偏了 —— 这个从 P1 起就在。
9. **动作后那一帧拍不出来**：还原时切回原来的空间、刚启动的应用窗口都有一段动画，动画里的窗口截不了图。还原后、`open` 后先等窗口停稳（连续两次位置一样，最多 1.5 秒）。
10. 控件树报 `subrole`：给模型看的角色有子角色就用子角色（`SearchField`、`CloseButton`），身份仍按主角色。

## 已交付 · 代理指针与逐字输入（2026-12-14，维护者提出）

维护者看完真机验收说：「mosael 的 computeruse 应该有着对应的操作标识吧，比如一个鼠标什么的 …… 然后编辑也应该是类似于真人 type 那样」。
原来的「指针提示」只在**接管**的落点亮一下（后台动作什么都不画），字也是一整段凭空出现 —— 后台做得越多，人越看不出它在干什么。

**代理指针**（`electron/computerUse/agentPointer.cjs`，取代原来只在接管时亮一下的「指针提示」模块）：

- 一枚标着「Mosael」的红色指针（和「被控制中」的红边同一种红），**先滑到落点、到了再动手**：从上一个落点沿直线滑过去，
  时长随距离 140–520ms、先快后慢；第一次出现在落点淡入，不从角落飞过来。落点上亮一圈。
- **后台动作也画**：AX 按下、插字、整格替换前，指针滑到那个控件中心 —— 真鼠标一动不动，动的只是它。
  只在那一点**看得见目标窗口**时画（窗口在别的空间、或那一处被前面的窗口挡着就不画，免得指着别的东西）；判断用窗口清单的前后顺序。
- 接管时同样先滑到落点再真的点；拖动时指针和真拖同时走、同样长。Mosael 自己的窗口也走它（`OwnWindowDriver.screenPoint` 把 CSS 坐标换成屏幕点）。
- 打字期间胶囊写「Mosael · 正在输入」。一次 act 期间一直在，结束停 1.6 秒淡出；急停、「被控制中」熄灭时立刻收。
- 一块透明窗口盖住指针所在的那块屏：不接鼠标、不抢焦点、置顶、所有空间可见；换屏就挪过去。**不设 content protection**：
  模型的帧是按窗口拍的（`screencapture -l`、`capturePage`），本来就拍不进它；用户自己录屏时它在，录下来就是「它在操作」的样子。
- 谁来动指针：`computerSession` 一处说了算（两种界面、所有步骤），驱动只管动手 —— 原来散在 `ownWindowDriver` 各个动作里的指针调用都去掉了。

**逐字输入**（`electron/computerUse/typingCadence.cjs`）：一段字 → `[{text, delayMs}]`，所有送字的路都按它走 ——
AX 插字（一下写一次 `AXSelectedText`）、整格替换（一下写一次到这里为止的前缀，数值控件一次写好）、真实按键、Unicode 事件、
Mosael 自己的窗口（`insertText`）。只有 `paste` 是一下（人粘贴也是一下）。

- 按字形切（`Intl.Segmenter`）：中文一个字、emoji 一个；平均 38ms 一个字、上下抖 35%，空格和标点之后多停一下；
- 一段字最多打约 3 秒：更长就几个字一组，组数封顶。这也是急停的延迟上界 —— 急停在步骤之间生效，一次打字最长就这么久；
- AX 插字只在**第一下**之后核对值有没有变：没变就是一个字都没进去，退到接管不会重复打。

真机（备忘录，测试备忘录里逐字插一行）：27 个字 1.35 秒；前台不变、指针不动；读回一字不差；截一小块屏确认指针与「正在输入」胶囊画在控件上。

## 已交付 · 动作结果带图（2026-12-14）

此前 `computer_act` 的结果只有文字（控件树、OCR），模型要看做完之后的画面还得再 `computer_observe` 一次 —— 每一批动作多一轮模型往返。
原因在通道：确认卡的结果落库、sidecar 当 JSON 交回，图片只有读工具的 `images` 能带。

- **约定一处**（`backend/app/domain/agent/result_images.py`）：大图不进卡的结果、不进数据库；结果里只记一张**已入库截图**的素材 id
  （`screenshot_asset_id`，和 observe 的帧同一种素材：`source="captured"`，工具行里能点开）。`images_of(result)` 读回成视觉输入。
- **执行器**：动作之后那一帧的图存成素材（卡所在的工作区），结果里记 id；入库不成只少这张图，文字照常。
- **两条交回模型的路读同一份**：pi sidecar 等到卡执行完，取一次 `GET /api/confirmations/{id}/images`，有图就随工具结果当视觉输入发出
  （看不了图的模型由 sidecar 原有的规则换成一句说明；取图出错就只交文字，动作已经做完，不因图失败）；
  MCP 客户端轮询 `get_confirmation`，结果里有截图就带一个图片块（原来那段只认已删掉的批量工具的读图代码，改用同一个 `images_of`）。
- 代价：每批动作多一张图（帧预算长边 1280，约一千多 token）；sidecar 轮内只留最近 4 张工具图，轮末全部换成说明 —— 和 observe 的图同一套规则。

## 待维护者拍板（原文）

1. **工具面**：同意把 26 个 `computer_*` 收成 `computer_observe` / `computer_act` / `computer_apps` 三个、常驻主表、旧的整套删掉吗？
2. **授权**：同意从「每次动作一张 external 卡」改成「按 App、按任务授权一次，有后果的动作逐次确认」吗？（改 ADR 0075 决定 3）
3. **看不见图的模型**：OCR 文字框作为正式的感知通道（推荐），还是桌面任务直接要求切到视觉模型？
   （维护者答：用的同一个 DeepSeek，而它收图 —— 差距来自我们的能力识别，已在上文修掉。）
4. **后台投递**（不抢前台）放进 P3，还是更早？
