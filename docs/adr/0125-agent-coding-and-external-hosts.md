# ADR 0125: 智能体会写代码，也能被别的宿主调用

## Status

Accepted — 2026-12-12。维护者拍板四件事：

1. 「编码」和「被外部宿主调用」正式是 Mosael 智能体的一部分能力;
2. 宿主命令**按命令前缀**授权，不按目录;
3. 外部宿主调用时，确认卡**可以由宿主代为确认**(MCP elicitation,见决定 3);
4. Computer Use 按 App、按任务授权一次;后台投递放在 ADR 0123 的 P3(见该 ADR 文末)。

修订 ADR 0007(权限模式多一档 `plan`)、ADR 0106(信任目录里的命令授权)。
依据：`.claude/reviews/2026-12-12/AGENT_GAPS.md`(对 omp 差距分析的逐条核实，不进公开仓库)。

## Context

核实后的现状：

- **编码的零件大半在**:信任目录里的 `host_list_dir` / `host_read_file`(带偏移)/ `host_search_files`(按文件名)
  免卡;`host_write_file` / `host_move_file` 免卡(`gate:trusted-paths`);`host_run_command` 走 `external` 卡，
  白名单里有 `python`、`node`、`npx`、`git` —— **白名单不是安全边界，卡才是**。缺的是:按内容搜索、局部修改、
  不用每条命令都点卡的授权方式、超过 120 秒的命令、「先想清楚再动手」的闸。系统提示词还写着「不要执行 shell 命令」,
  和工具表自相矛盾。
- **出口的零件也在**:工具登记处 `domain/agent/tools/catalog` 给每个工具记了名字、说明、JSON Schema、
  `effect` / `permission` / `cost` / `authorized_by`;所有批准收口在 `confirmations.authorize_and_approve`;
  会话、发消息、SSE、批卡都是 Bearer 令牌就能调的 HTTP 接口(Chrome 扩展、iOS 远程就是这么接的)。
  缺的是：一种代表「第三方应用」的令牌、一条「哪些工具能对外」的声明、MCP 服务端、命令行。
- MCP 服务端 7 月就有过，2026-09-29(`337a4d0ad`)因为「进程内调用不需要经 HTTP 回连」拿掉了 ——
  那是实现层的取舍，不是产品上不要出口。这次不是把旧文件找回来，而是在登记处上长一个新的适配层。

## Decision

### 1. 一个新主语：应用令牌(`AuthSession.kind = "app"`)

- 新表 `agent_apps`:一行代表用户授权过的一个外部宿主(Claude Code、Codex、脚本……)。
  字段：名字、属于谁(`user_id`)、限定的工作区、作用域(`scopes`)、**能代批的档位**(`approves`,一组,见下方「已交付 · 第 2 步」)、
  建立时间、吊销时间(「最近使用」读凭据行上的 `last_seen_at`,不另存)。令牌本身仍是 `auth_sessions` 里 `kind="app"` 的一行(只存摘要),
  `app_id` 指回 `agent_apps`。
- **只有坐在电脑前的人能建、能吊销**(`require_local_login`,和远程设备同一条规矩):手机、服务令牌、
  应用令牌自己都不能再发令牌。
- 作用域只有三个，够用再加：
  - `agent:run` —— 建会话、发一轮、收事件流、停止;
  - `tools:call` —— 不经智能体，直接调一个工具;
  - `cards:approve` —— 由宿主代为确认确认卡(决定 3),只限 `approves` 里的档位。
- 鉴权在 `api/deps/auth.get_current_user` 这一个收口点上加一条：`kind == "app"` 时按作用域放行路径
  (表驱动，和 `service_request_allowed` 同形状，但**是另一张表**)。**服务令牌一个字都不改** ——
  它故意不能批卡，放宽它等于拆墙。

### 2. 「能不能对外」是工具声明的一部分

- `ToolDefinition` 加一个必填语义的字段 `audience`:`"everyone"`(内外都给)或 `"in_app"`(只给 Mosael 自己的智能体)。
  缺省值由登记处按已有声明推出、并**由快照钉住**(`backend/tests/external_tools.json`,见下面「已交付 · 第 3 步」):
  - 依赖 Mosael 界面上下文的(ComfyUI 工作台、凭 Mosael 里打开过的会话免卡的、`ask_user` 这类停下来问人的)→ `in_app`;
  - 其余 → `everyone`,确认卡照常开。
  推导只是起点：哪个工具对外与否的变化都会出现在快照 diff 里，由人审，不靠读代码猜。
- 对外的工具清单 = 登记处 ∩ `audience == "everyone"` ∩ 令牌作用域。MCP、命令行、HTTP 三条出口共用这一个函数
  (`domain/agent/tools/exposure.py`),不各抄一份。

### 3. 确认卡可以由宿主代为确认(MCP elicitation)

确认卡的**判定**不变(`autopilot.decide`、规则、判断者都照旧),变的是**谁能点「同意」**。

- 批准链路加一个入口:`confirmations.approve_via_host(db, app, confirmation, choices)`。它和桌面、飞书、手机一样，
  最终调 `authorize_and_approve` —— 批准只有一份实现。多出来的三道闸：
  1. 令牌有 `cards:approve` 作用域;
  2. 卡的档位在 `agent_apps.approves` 里(用户建应用时自己勾，缺省勾编辑 / 渲染成本 / AI 成本;`external`、`destroy` 要显式勾选);
  3. 工具没有声明「每次都问」(`always_asks`,如改技能)—— 这类永远只在 Mosael 里点。
  留痕:`decision_mode = "host"`,`decided_by` 是令牌的主人，另记 `decided_via = app_id`。
- MCP 侧的流程：工具调用开了卡 → 服务端发 `elicitation/create`(卡的摘要、档位、可选开关)→ 宿主的用户点同意 →
  `approve_via_host` → 工具执行，结果作为这次 `tools/call` 的返回。
- 三种情况卡会**留在 Mosael 里等人点**,MCP 返回「待确认 + 卡 id + 去哪点」:宿主不支持 elicitation、
  档位超过上限、`always_asks`。这不是兼容分支，是能力协商：同一张卡，换一个能点它的人。

### 4. MCP 服务端:`app/mcp/`

- 用官方 `mcp` Python SDK(已是后端依赖)。两种传输：
  - **Streamable HTTP**,挂在 FastAPI 的 `/mcp`,应用令牌做 Bearer;
  - **stdio**,`mosael mcp`(见决定 5)起一个薄进程，转发到本机后端的 `/mcp`,令牌从环境变量 `MOSAEL_TOKEN` 取。
- 暴露两层：
  - 工具层：决定 2 的对外清单，参数 schema 直接用登记处的那份;
  - 智能体层：一个 `mosael_agent` 工具，把一件事交给 Mosael 自己的智能体，回结论和产物(作用域 `agent:run`)。
- 布局:`app/mcp/server.py`(装配)、`app/mcp/tools.py`(登记处 → MCP 工具)、`app/mcp/approval.py`(决定 3 的 elicitation)、
  `app/mcp/transport_http.py`。领域里不出现 MCP 的类型。

### 5. 命令行:`mosael`

- `mosael agent run "<任务>" [--json]`(交付时去掉了 `--workspace`,见「已交付 · 第 5 步」):建会话、发一轮、流式打印事件(`--json` 是一行一个事件)、
  遇卡按决定 3 的规则处理(终端里问，或提示去 Mosael 点);退出码表达结局(完成 / 失败 / 被停 / 有卡没批)。
- `mosael mcp`:决定 4 的 stdio 入口。
- 实现在后端的 `app/cli/`(现有 `cli.py` 拆成包，按子命令分文件);桌面版提供「安装命令行工具」,在 PATH 里放一个
  指向随包后端的小 shim。

### 6. 编码：长在现有的闸里，不开无闸 shell

- **两个新工具**(信任目录内，免卡，和 `host_write_file` 同一道 `gate:trusted-paths`):
  - `host_grep(path, pattern, glob, context)`:按内容搜，有 `rg` 用 `rg`,没有就退到纯 Python 实现;
  - `host_edit_file(path, edits[])`:精确替换，每段 `old` 必须恰好出现一次，否则整次不写 —— 和编辑器里的局部改同一种语义。
- **命令前缀授权**(修订 ADR 0106):卡上多一个选项「本会话允许 `<前缀>` 在 `<信任目录>` 里运行」,
  记成 `{tool: "host_run_command", prefix: ["pnpm", "test"], root: "<信任目录>"}`。`decide()` 里只认三条都满足的调用：
  命令 + 参数以该前缀开头、`cwd` 在那个信任目录下、仍在本会话。前缀至少要有命令名之后的一段(`git` 不行，`git status` 可以),
  `python` / `node` / `npx` 只能整行精确匹配 —— 它们的下一个参数就是任意代码。
- **后台命令**:`host_run_command(background=true)` 变成任务总线上的 `host_command` 任务(超时上限 30 分钟、日志落盘、
  可取消),配一个只读的 `host_command_output(job_id, offset)` 跟日志。前台调用的 120 秒上限不变。
- **`plan` 权限档**(修订 ADR 0007):只放行 `reads`;`writes` 和确认卡一律回「先提计划」。模型用 `propose_plan`
  开一张卡，用户批了才回到原来的档位。这是权限层的事，不是提示词里的一句请求。
- **提示词**:「不要执行 shell 命令」那句换成一节「在信任目录里写代码」:先读后改、局部改优先、命令走前缀授权、
  改完跑测试。具体做法进内置技能 `coding`(遵守 ADR 0040 的提示词字数上限)。

### 7. 不在这一轮做的(记下来，免得以为忘了)

会话回退 / 分支、子智能体可选模型与 thinking 档、提示缓存按供应商配置、智能体评测集与过程导出、
hooks 与自定义命令、可写挂载的编码沙箱、大结果落盘回查。2026-12-13 维护者拍板：会话回退 / 分支不做，其余六项合写成一份并推进:
[ADR 0126](0126-agent-runtime-depth.md)。

## 已交付 · 第 2 步(决定 1 + 决定 3 的批准闸)

- **表与凭据**:`agent_apps`(`app/db/model_slices/agent_apps.py`);凭据是 `auth_sessions` 里 `kind = "app"`、`app_id` 指回应用的一行,
  原文带 `mosael_app_` 前缀、只在建好那次响应里出现。周期九十天、被用着就往后续(`APP_SESSION_TTL`,`renew_if_stale`)。
  迁移:`auth_sessions.app_id`、`tool_confirmations.decided_via` 两列(启动时自动加)。
- **作用域 → 路由**:`app/core/app_scopes.py`,和 `service_request_allowed` 同形状的另一张表;服务令牌的表没动。
  表里没有的路由一律 403 —— 工作区清单、素材、设置、建应用都不在里面。
- **工作区限定**:`app/core/credential_scope.py`。收口点认出应用后把这次请求限定在它的工作区;工作区闸
  (`domain/permissions._member_row`)是唯一的成员查询,限定在 A 的令牌问 B 得到的就是「不是成员」(404)。
  用一个可变的盒子(中间件 `ScopeCredentials` 放进去)而不是直接 `ContextVar.set`:同步的鉴权依赖和路由各在一份复制出来的上下文里跑,
  依赖里 set 的值路由看不到。
- **建与吊销**:`app/domain/agent_apps.py` + `POST/GET/DELETE /api/agent-apps`,全部 `require_local_login`。吊销写 `revoked_at`、删凭据行,
  应用行留着(卡上的 `decided_via` 还指着它)。
- **代为确认**:`confirmations.approve_via_host` / `reject_via_host`,批卡路由按 `calling_app` 分入口,最终都落到 `authorize_and_*`。
  留痕 `decision_mode = "host"`、`decided_via = app_id`;时间线上写「由外部应用代为确认」。
- **设置页**:「智能体 → 外部应用」(`frontend/src/features/settings/AgentAppsSection.tsx`),建好直接弹出令牌,只这一次。
- **改**(2026-12-13 补,维护者要):`PUT /api/agent-apps/{id}` 改名字、作用域、档位,同样 `require_local_login`;令牌不变,
  两个鉴权入口每次都现读应用行,所以改动在**下一次请求**生效(收回的作用域当场收回)。工作区不能改 —— 令牌就是那个工作区的钥匙,
  换工作区是吊销重建。设置页建和改共用一张表(`AppDialog`)。

**和上面原文不同的一处:代批档位是一组勾选，不是一个上限。** 五档里前三档(改内容 / 花渲染 / 花模型调用)一档比一档重，
但「对外生效」和「永久删除」之间没有谁大谁小 —— 想让脚本能代批删除、却不能代批往外发，一个上限表达不了。

**边界(留给第 4 步)**:应用发起的一轮对话，在 sidecar 里仍用那一轮自己的回合令牌调工具 —— 回合令牌绑在那次会话上，而会话在应用的工作区里;
工具调用不会因此越出工作区，但回合令牌本身不带「这是哪个应用发起的」。MCP 服务端落地时再决定要不要把 `app_id` 带进回合。

## 已交付 · 第 3 步(决定 2)

- **声明**:`catalog.Audience` 与 `ToolDefinition.audience`(必填,登记装饰器 `@tool(audience=…)`,不写就由 `catalog.derived_audience` 推)。
  推导三条:`awaits_answer`、`kit == "comfyui"`、`authorized_by` 含 `gate:opened-session` 或 `tool:`(入口卡)→ `in_app`;其余 `everyone`。
- **显式 `in_app`**(推不出来、要人判断的,每一族前写一句理由):`computer_*`、`host_*` 与 `run_host_code`、浏览器入口卡与只读、
  Blender 的看与执行、对话内部的(`update_plan` / `show_widget` / `sleep` / `get_answer` / 串会话的两个)、记忆三件、技能一族。
  162 个内置工具里对外 91 个。
- **对外清单**:`domain/agent/tools/exposure.py` —— `external_tool_specs`(清单)、`ensure_exposed`(调用前的闸)。
  `GET /api/agent/tools` 与 `POST /api/agent/tools/{name}` 按 `CallingApp` 分流:外部应用拿对外清单,调只给内部的工具是 403,话里指向 `agent:run`。
- **快照**:`backend/tests/external_tools.json` 记对外的每个工具和它的后果(`reads` / `writes:<档>` / `confirms:<档>`),
  `tests/test_external_tools_are_pinned.py` 守着;确实要变跑 `python -m tests.freeze_external_tools`。
- **工作区列表也限定**:`members.workspaces_of` 只列凭据被限定的那个工作区 —— 第 2 步只守了「按 id 碰」(`_member_row`),
  `list_workspaces` 这类列表会把别的工作区的名字交出去,没给工作区的工具也会回落到别的工作区。

**和上面原文不同的三处:**

1. **推导不按「`kit` 不为空」。** `kit="canvas"` 说的是「ComfyUI 工作台里不发」,画板、时间线、工作流本身是数据,
   外部宿主按 id 改它们和 Mosael 自己的智能体没有区别;真正离不开这个应用窗口的是工作台(`comfyui`)和「打开过的会话」。
2. **快照不进 `contracts/`。** 那里放的是两个运行时必须字面一致的语义(覆盖棘轮要求至少两侧);对外清单只有后端一份实现,
   MCP 服务端和命令行都调 `exposure`,不是另一份实现。它和迁移指纹一样,是后端测试旁边的一份冻结记录。
3. **能力目录不对外。** `tools:call` 的路由表去掉了 `/api/agent/capabilities`:那是 Mosael 智能体按需搜工具用的,里面有插件工具和只给内部的;
   外部宿主一次拿全对外清单就够了。

**插件工具不对外**:它们随人、随连接变,快照钉不住;要对外得先有插件工具自己的 `audience` 声明,留到有人需要时再定。

## 已交付 · 第 4 步(决定 3 + 4)

- **`/mcp`**:Streamable HTTP,挂在 FastAPI 上(`app/mcp/transport_http.McpEndpoint`)。**只认外部应用的令牌**,每个 POST 都认一次
  (`app/mcp/auth.admit`:有效、没过期、应用没吊销),认不出是 HTTP 401 带 `WWW-Authenticate: Bearer` —— 吊销在下一次请求就生效,
  不等 MCP 会话结束。登录令牌、回合令牌不认。
- **工具层**(`app/mcp/tools.py`):清单就是 `exposure.external_tool_specs`,`read_only` 翻成 `readOnlyHint`;调用前 `ensure_exposed`,
  然后走 **`app/agent_tools/invocation.invoke`** —— 从 `/api/agent/tools/{name}` 的路由里抽出来的那份(参数对齐、身份、回执、后果契约),
  HTTP 与 MCP 两条通道共用。卡上「谁请求的」写应用的名字。
- **智能体层**(`app/mcp/agent.py`,作用域 `agent:run`):`mosael_agent(task, session_id)` 在应用的工作区里开一段工作室对话
  (标题「应用名:任务」,AI Studio 里看得见)、发一轮、等到它做完(最多 10 分钟),回 `{session_id, status, reply, actions}`;
  `actions` 是这一轮开过的卡和结局。等不完回 `running` + `session_id`,带着它、`task` 留空再调就接着等;带 `session_id` 加任务就是接着那段对话说。
- **宿主代批**(`app/mcp/approval.py`):开了卡(工具层直接开的,或智能体这一轮里开的)→ 能交给宿主就问 → `approve_via_host` / `reject_via_host`。
  不问的三种原样留在 Mosael,回 `pending` + `confirmation_id` + 一句话说明为什么、去哪点(之后可调对外工具 `get_confirmation` 看结局):
  `confirmations.host_refusal` 判出来的(没 `cards:approve`、档位没勾、`always_asks`),和客户端没声明能弹表单的。
  对话框关掉(`cancel`)= 没答,卡照旧等着。卡上声明过的开关(`choices`,如「建好就启用」)作为表单里的布尔项,缺省是开卡时的值。
- **两种协议年代**:2025-11-25 及以前在调用中途发 `elicitation/create`;2026-07-28 起回 `InputRequiredResult`(SEP-2322),
  客户端问完带着答案重发原调用。`request_state` 是客户端回传的、不可信:工具层只用它认出是哪张卡(卡得是这个工具开的),
  智能体层还要过一次 `writable_session`;批的时候照样过全部的闸。
- **限定跟着处理函数走**:SDK 在会话自己的任务组里跑处理函数,看不到 HTTP 中间件放进请求上下文的那个盒子,
  所以每个处理函数自己开 `request_scope()` + `confine_to_workspace`(`auth.acting_for`)。
- **会话管理器跟着事件循环走**:第一次请求时起,关机时 lifespan 收(`McpEndpoint.aclose`);测试里每个 uvicorn 是新循环、不跑 lifespan,换了循环就起新的。
  DNS rebinding 由外层的 `TrustedHostMiddleware` 统一守,SDK 自带的那道关掉。
- **测试**:`tests/test_mcp_server.py` 真起 uvicorn、用官方 SDK 的客户端,两种协议年代各走一遍(认人、清单、工作区限定、同意 / 拒绝 / 留在 Mosael、
  智能体层与它这一轮里的卡、`request_state` 串卡)。

**和上面原文不同的三处:**

1. **布局多了三个文件**:`auth.py`(认人与限定)、`agent.py`(智能体层,和工具层平级)、`results.py`(我们的结果 → `CallToolResult`)。
   原文的四个都在,职责没变。
2. **回合令牌不带「这是哪个应用发起的」。** `mosael_agent` 这一轮里的卡由谁来批,看的是**批的那一刻**拿着哪个应用的令牌,
   而不是谁发起的这一轮 —— 卡本身不认发起方,批准的闸已经完整(作用域、档位、工作区、`always_asks`);再记一份发起方只是多一条留痕,
   要的时候加在 `AgentSession` 上,不进令牌。
3. **stdio 随命令行做**(第 5 步):`mosael mcp` 只是把 stdio 转发到 `/mcp`,和 `mosael agent run` 同一个包。

## 已交付 · 第 5 步(决定 5)

- **包**(`backend/app/cli/`,一条子命令一个文件):`agent_run.py`(`mosael agent run`)、`mcp_bridge.py`(`mosael mcp`)、
  `admin.py`(`reset-password`,原 `cli.py`)、`feishu.py`(`feishu-worker`)、`connection.py`(连哪台后端、拿哪把钥匙)。
  `COMMANDS` 仍是打包入口(`run_backend.py`)判断「这是命令、不是起服务」的那张表 —— 开发版 `python -m app.cli`,打包版就是 `mosael-backend`。
- **命令行是后端的客户端**:经 HTTP 和正在跑的后端说话,不碰数据目录。地址 `--url` > `MOSAEL_BACKEND_URL` > `127.0.0.1:${MOSAEL_BACKEND_PORT:-8800}`
  (和桌面壳同一套变量);钥匙**只从** `MOSAEL_TOKEN` 取(参数会进进程列表和 shell 历史)。终端的话跟着 `LANG` 走(`core/messages/cli.py`)。
- **`mosael agent run "<任务>" [--session ID] [--json] [--no-input]`**:在应用的工作区开一段工作室对话(或接着 `--session`)、发一轮,
  跟着 `/stream` 打新增的正文和工具进展;卡另开一个线程每秒看一次,判断和 MCP 那条同三条(`cards:approve`、档位勾过、不是 `always_asks`)
  外加「终端有人」—— 都满足就在终端里问 y/N,否则打一句「去 Mosael 里确认」接着等;批的那一刻后端照样过全部的闸,403 也只是退回提示。
  Ctrl-C 调停止接口。**退出码就是结局**:0 做完、1 失败、2 用法或钥匙不对、3 被停、4 有卡没人批(人拒绝的不算 —— 那是一个决定)。
  `--json` 一行一个事件(`session` / `text` / `tool` / `card*` / `done`),`done` 带 `outcome`、`exit_code`、`reply`、卡的结局。
- **`mosael mcp`**:一座桥,不是第二个服务端。两头都用官方 SDK 的传输(`stdio_server` ↔ `streamable_http_client`),消息原样搬。
  桥自己只做一件事:2026-07-28 起的协议每个请求要带路由头(`MCP-Protocol-Version` / `Mcp-Method` / `Mcp-Name`),stdio 上没有头,
  版本在 `params._meta` 里 —— 桥把它抄成 HTTP 头(`_routed`)。握手年代的请求原样过。
- **「安装命令行工具」**(桌面版 设置 → 外部应用 → 命令行;`electron/cli-shim.cjs`):在 `~/.local/bin`(Windows:`%LOCALAPPDATA%\Mosael\bin`)
  写一个两行脚本 `exec` 打包版的后端二进制 —— 不是软链(PyInstaller 的启动器按自己的位置找库,软链各平台解析不一)。不改 PATH,
  不在 PATH 上就告诉人加哪一行;同名文件不是我们写的就不动;Mosael 挪了位置显示「过期」,再装一次。开发模式不提供。
- **测试**:`tests/test_cli.py` 真起 uvicorn(夹具 `live_backend`,和 MCP 测试共用),命令行从进程外连进来:做完 / 失败 / 被停 / 有卡没批 /
  终端里批 / 钥匙不对各走一遍,stdio 桥两种协议年代各走一遍(确认卡的表单穿过桥问到宿主);`electron/cli-shim.test.ts` 跑真的脚本。

**和上面原文不同的三处:**

1. **没有 `--workspace`。** 应用的令牌本来就限定在一个工作区,让人再写一遍只会写错;命令行问后端要(新接口 `GET /api/agent-apps/current`:
   应用看自己的名字、工作区、作用域、档位,任何作用域都放行它;登录令牌是 404)。
2. **「被停」落在消息上。** 被停的一轮,助手消息的 `payload.stopped = true`(`domain/agent/host.py`)—— 此前只能从正文去猜,退出码分不出「做完」和「被停」。
3. **多了 `--session`、`--no-input`。** 接着一段对话说是常事(和 `mosael_agent` 的 `session_id` 对应);脚本里跑、明知没人答的,用 `--no-input` 直接不问。

## 已交付 · 第 6 步(决定 6 的前半:两个编码工具、前缀授权、提示词与技能)

- **`host_grep`**(`agent_tools/host.py` → `domain/host_grep.py`):`effect="reads"`、`audience="in_app"`,路径先过
  `host_files.ensure_trusted_path` 再看存不存在。有 `rg` 用 ripgrep(`--json --sort path --no-follow`,在目标目录里**相对着**搜,
  这样带 `/` 的 glob 才按相对路径比),没有就走纯 Python;两条引擎跳过同一批东西(隐藏文件、`node_modules`、二进制、符号链接、
  8 MiB 以上),交出**逐条相等**的结果,截断时留下的也是同一批 —— 测试拿同一棵树逐条比。rg 另外认 `.gitignore`。
  它是真正的只读,所以子智能体也拿得到。
- **`host_edit_file`**(→ `domain/host_edits.py`):`writes / external / gate:trusted-paths / in_app`,和 `host_write_file` 同一行声明。
  几段 `{old, new}` 依次作用,每段 `old` 在那一刻恰好一处;零处、多处、空 `old`、`old == new`、非 UTF-8、二进制都整次不写,
  话里点名第几段。写盘是同目录临时文件 + `os.replace`,权限位照原文件。
- **对外清单不变**:两个工具都是 `in_app`,`backend/tests/external_tools.json` 没有 diff。
- **命令前缀授权**(修订 ADR 0106):
  - 规则在 `domain/host_command_prefixes.py`(纯函数):提议的前缀 = 命令名 + 第一段参数;第一段是选项就不提议;
    `python` / `python3` / `node` / `npx` 整行精确匹配;`pnpm exec|dlx`、`npm exec|x` 要连跑的程序一起写上;放行前再判一次规则,
    规则收紧之后老记录自动失效。
  - 卡(`confirmable/files.py`):开卡时把 `_cwd`(真实路径)、`_root`(工作目录所在、最深的那个信任目录)、`_prefix` 写进 payload;
    `choices=("allow_prefix",)`,开卡时一律拨回 `False`,卡的请求模型**不收**这个键 —— 模型替人勾不上。
  - 记录:表 `agent_command_allowances`(`model_slices/agent.py` 的 `CommandAllowance`;新表由 `create_all` 建,不改已有表,所以没有迁移),
    一行 `{tool: "host_run_command", prefix, root, granted_by, confirmation_id}`。只在人亲手批(`decision_mode == "manual"`)一张开着
    开关的卡时,由执行体在跑命令之前记下(`command_allowances.record_from_card`);外部应用代批、自动放行都不记。
  - 放行:工具的 `grant` → `command_allowances.covering`,`autopilot.decide()` 没有改一行。三条都满足才放:前缀覆盖、`_cwd` 在 `root` 下
    且 `root` 此刻仍是这个人的信任目录、同一对话 —— 外加 `granted_by` 是正在跑的这个人。留痕 `decision_mode = grant`,
    `decision_detail` 里有 `allowance` / `prefix` / `root`。
  - 看得见、撤得掉:`AgentSessionOut.command_allowances`(一次批量取,不按会话逐个查);`DELETE /api/agent/sessions/{id}/command-allowances/{allowance_id}`。
  - 前端:确认卡上 `HostCommandPreview` 画开关(后端没给 `_prefix` 就不画);会话设置里「已放开的命令」一条两行(前缀、信任目录),
    每条一个 ×。时间线上 `grant` 的说法从「按你这一轮的授权放行」改成「按你在之前那张卡上给的授权放行」—— 它现在也覆盖整段对话的授权。
- **提示词**:「不要执行 shell 命令;本机文件只在信任目录内操作;只用 mosael 工具与对话」换成一行「在信任目录里写代码:先读后改,
  局部改优先(host_edit_file),命令走前缀授权,改完跑测试;先 use_skill("coding")」。模板 4980 → 4993 字(棘轮 5000):
  为腾地方删了两处重复的半句(记忆那条的「后者不该占着每一轮」、`fetch_url` 后面的「随时可用」)。
- **内置技能 `coding`**(`builtin_skills/coding/SKILL.md`):工具表、先读后改、局部改的规矩(`old` 唯一、报错怎么办)、
  结构化命令与白名单、前缀授权怎么用(同一类命令保持同一个写法)、改完跑测试、收尾怎么说。

**和上面原文不同的一处:前缀授权记在自己的表里,不记在卡上。** 已有的 `grant`(Computer Use,ADR 0123 P2)把授权留在被批过的那张卡上、
「这一轮结束就失效」;前缀授权活过整段对话,得**看得见、能一条条撤**,而且两张卡同时批不能互相盖掉 —— 一行一条最直接。

## 已交付 · 第 7 步(决定 6 的后半:后台命令、「先计划」档)

- **后台命令**(`domain/host_command.py`):
  - 同一张 `host_run_command` 卡,多一个 `background`。卡上那句换成「在后台运行……」(`confirm_runHostCommandBackground`);
    前缀授权照样覆盖它 —— 同一条命令、同一个信任目录,前台后台只差超时和看输出的方式。
  - 批了之后不在请求里等:`start_job` 建一个 `host_command` 任务(`JOB_KINDS` 新增,前端图标 `SquareTerminal`),
    执行体跑在任务的取消开关里,`run_logged(..., group=True)` —— 取消一拉,整棵进程树停下。卡回给模型 `{job_id, status, log}`。
  - 上限:超时 `timeout_cap(background=True)` = 1800 秒(前台仍是 120);日志 `LOG_BYTES_CAP` = 32 MiB,一个看守线程盯文件大小,
    写过上限就停下进程树、任务落失败(`hostCmdErr_logTooLarge`),收尾再对一次大小,跑得快的命令也逃不过。
  - 日志在 `<data_dir>/host_commands/<job_id>.log`(stdout、stderr 合在一起),七天前的日志在下一次起任务时清掉。
  - 退出码不是 0 → 任务失败,`result.exit_code` 照样记下(模型读输出时要它)。
- **`host_command_output(job_id, offset, length)`**:`reads / in_app`,先过 `ensure_whole_machine`,任务按 `job_center_use_cases.readable`
  取(看不见别人的任务),只读 `host_command` 这一种。回 `{status, exit_code, text, offset, next_offset, size, eof}`,一次最多 64 KiB;
  一段只在**完整字符**的边界上结束(汉字三个字节,按字节切会劈成两半),`eof` 只在任务已经结束**而且**读到末尾时为真。
- **「先计划」档**(修订 ADR 0007):
  - `PERMISSION_MODES` 多一档 `plan`。进这一档时把原来那一档记在会话的新列 `plan_return_mode` 里(迁移
    `_migrate_agent_sessions_remember_the_mode_before_planning`,`DATABASE_SCHEMA_VERSION` 64);再选一次 `plan` 不覆盖它,
    人自己切到别的档就清掉。
  - 闸在权限层(`domain/agent/plan_mode.py`),两处:
    - **工具入口**(`tool_refusal`,接在 `POST /api/agent/tools/{name}` 上):放行 `reads`、问人的选择卡(`awaits_answer`)、
      `PLANNING_TOOLS`(`propose_plan`、`update_plan`);别的一律回 `planErr_toolNeedsPlan`。插件工具**一律拒** ——
      它们的后果是插件作者自报的,不由宿主声明。
    - **开卡入口**(`ensure_card_allowed`,在 `proposals.propose` 里):这一档只开得出 `propose_plan`;反过来,不在这一档时它开不出来。
      卡类工具在工具入口就被拒了,这里是另一条路(子流程、直接调用)的兜底 —— 变异检查里「工具入口放过卡类工具」存活,
      正是因为这一道接住了,是有意的双层。
  - `propose_plan(plan)`(`agent_tools/conversation.py` → `confirmable/plan.py`):Markdown 计划,两万字以内;卡 `always_asks` ——
    auto / bypass、「本会话始终允许」都不替人批(批它等于说「从现在起可以改东西了」)。批了经 `set_permission_mode` 回到原来那一档
    (缺省 `manual`;回 bypass 照样要 admin,过不了卡就失败),卡 `writes=("agent_sessions",)`,界面据此重拉会话、档位自己换回去;
    拒了留在这一档。
  - 系统提示在这一档多一段 `PLAN_MODE_NOTE`(不在模板里,不占 5000 字的棘轮)。内置技能 `coding` 多一节「先计划」档。
  - 前端:档位选择器把 `plan` 排在最前(图标 `ListChecks`,选了直接切,不弹二次确认);确认卡上 `PlanPreview` 把整份计划按 Markdown
    摊开(左边条、可滚动),不收进原始数据。新资源 `agent_sessions` → 查询键 `agent-session` / `agent-sessions`。

**和上面原文不同的两处。** 一是 `update_plan` 和问人的选择卡也放行:前者只动这次对话自己的待办,后者本来就是「问」;
二是工具入口那道闸眼下接在 `api/routes/agent_tools.py`,第 4 步把调用收进 `agent_tools/invocation.py` 时要一起搬过去,
MCP 那条路也要带上(外部应用的调用没有会话、没有档位,`tool_refusal` 对它们直接放行,所以眼下没有漏口)。

## 推进顺序

| 序 | 内容 | 依赖 |
| --- | --- | --- |
| 1 | ADR 0123 P1 + P2:Computer Use 收成 3 个工具、按 App 授权 ✅ | 无 |
| 2 | 决定 1:应用令牌、`agent_apps`、设置页 ✅ | 无 |
| 3 | 决定 2:`audience` + 对外清单 + 快照 ✅ | 无 |
| 4 | 决定 3 + 4:MCP 服务端与宿主代批 ✅ | 2、3 |
| 5 | 决定 5:命令行 ✅ | 4 |
| 6 | 决定 6:两个编码工具、前缀授权、提示词与技能 ✅ | 无 |
| 7 | 决定 6:`plan` 档、后台命令 ✅ | 6 |

## Consequences

- 一个外部宿主拿到 `cards:approve` 且勾了 `external`,就能替用户点有后果的卡。这是维护者选定的取舍;
  兜底是：档位由用户在 Mosael 里建应用时自己勾、每张卡都留痕 `decided_via`、令牌随时可吊销、`always_asks` 永远不外放。
- `audience` 的推导规则会把新工具默认放出去(确认卡照开)。快照让每一次「对外清单变了」都出现在 diff 里。
- 命令前缀授权是 `external` 档里**唯一**能「本会话允许」的口子，只对 `host_run_command` 开，范围被前缀和信任目录同时圈住。
- 旧的单条 `host_run_command` 行为不变;新能力都是加在旁边的、有声明的口子，没有兼容分支。
