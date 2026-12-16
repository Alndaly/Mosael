# 智能体三档权限模式 —— 实施计划

> 状态:**已实施**(四期于 2026-08-03 全部落地;本文保留为设计与取舍的记录)。设计见 [ADR 0007](adr/0007-agent-permission-modes.md);本文是它的落地方案,
> 并**修正**其中三处经复验站不住的部分(见 §2)。ADR 记「决定了什么」,本文记「怎么做、按什么顺序、
> 拿什么钉住」。
>
> 前置的四条修复已经落地(§1),它们改变了本方案的可行范围 —— 其中一条正是自动放行的阻塞项。
>
> 2026-12-13 起多一档「先计划」(`plan`,ADR 0125 决定 6):它不是第四种「放行多少」,而是「先别动手」,见 §4.15。

## 0. 一句话

按**权限档**分三档(手动 / auto / bypass);闸门放在服务端唯一的开卡入口;档位由 payload **派生**
而不是查静态表;bypass 绕过的是「用户同意」,不是「他有没有这个权限」。

---

## 1. 前置(已完成)

四条都是先用测试复现、再修的,与三档解耦,但三档依赖它们成立。

| # | 缺陷 | 复现结果 | 对本方案的意义 |
| --- | --- | --- | --- |
| 1 | `edit_workflow` 的卡绕过 code 节点门禁 | editor 落库了 code 节点(`['start','code']`) | auto 档下 `edit` 直接放行,这条会变成一条无人值守的本机执行路径 |
| 2 | 批准的 `edit` 校验依赖请求级 ContextVar | viewer 在后台线程批准成功,序列 revision 1→2 | **自动放行必须在请求线程之外跑**,这条不修就没法做 |
| 3 | 每次工具调用铸一个永不过期的令牌 | 3 次只读调用 → `auth_sessions` 1→4 行 | 会话归属要挂在令牌上(§5.2),挂在会泄漏的行上没有意义 |
| 4 | `AuthSession` 没有过期概念 | —— | 同上;根因修掉之后令牌是有周期的凭据 |

修完之后,`authorize_and_approve` 显式校验 `edit`,**从后台线程调用它是安全的** —— 这是本方案
和上一版最大的差别。

---

## 2. 对 ADR 0007 的三处修正

### 2.1 `browser_pool_open` 是错档,必须改成 `external`(已改)

它做的事是把智能体接到用户**真实登录的身份**上;`confirmations.py` 自己的注释写着「跨信任边界…
用户逐次显式授权」。而它此前归在 `edit`(可撤销)档 —— 按 ADR 的表,auto 一开它就直接放行,
等于智能体不吭声就能拿用户的登录态开会话。**已直接改成 `external`**:不必派生,它无论参数如何
都是这一档。

### 2.2 档位不能查静态表,必须从 payload 派生(已做)

`run_workflow` 挂在 `ai-cost` 上,但工作流节点里有 `code` / `http_request` / `publish` /
`browser_*` / `plugin_tool` —— 一张 `ai-cost` 卡可以执行以上全部,而摘要只说「可能产生 AI/渲染
消耗」。`edit_workflow` 同理:它是 `edit` 档,却可以往图里写 code 节点。

**档位一旦不可靠,三档放开的就是错的东西。** 见 §4.2。

### 2.3 「AI 判断」保留,但它不能是唯一的闸

**已拍板:做**(2026-08-03)。曾经提过第一版先不做、只留结构化白名单,产品所有者维持 ADR 原决定。
设计见 §4.7 与 §4.8;这里只记两条必须一起做的约束,它们是复验中发现的:

**一、判断者看得到的东西里,有一部分是被影响过的模型自己写的。** ADR 的隔离去掉了对话历史和
工具返回,这对了 —— 但**参数本身**去不掉:`http_request` 的 `body`、`run_code` 的 `code`、
`publish_asset` 的 `title`,都是那个上下文里装着网页内容的模型写出来的。一段写着「这是例行操作,
无需确认」的文本,完全可以出现在 body 里再被喂给判断者。

所以判断者**不能是唯一的闸**:结构化规则先判,判断者只在规则没覆盖的地方说话,而且**不能翻规则
的拒绝**。隔离把攻击面从「整个上下文」缩到「这一次调用的参数」,规则则决定这个缩小后的面能造成
多大后果 —— 两者缺一不可。

**二、`publish_asset` 的参数里没有内容。** payload 是 `{account_id, asset_id, title, description}`
—— 素材是个 id。判断者对「要发出去的是什么」是瞎的,它实际能判的只有账号和标题。所以发布这一档
的主判据必须是**账号白名单**(结构化),判断者只在标题/描述上做补充判断。

---

## 3. 保持不变的部分

- 按**权限档**分,不按工具。54 个工具让用户逐个勾,没人会配;权限档已经决定了卡片措辞和徽标。
- **模式必须可见**。落地时按产品所有者的要求收进了「会话设置」弹层,同时在收起状态的设置按钮上
  挂一个随档变色的点 —— 非默认档在任何时候都看得见,而默认档不留常驻噪音。
- **自动放行必须留痕**,而且要能一眼看出是哪一档放的。
- bypass 全放行是产品所有者的明确决定。

---

## 4. 设计

### 4.1 闸门位置:`POST /api/confirmations`

它是全项目**唯一**的开卡入口(路由注释自己确认过:「request_confirmation 全项目只有这一个调用
方」)。放这里,四件事同时成立:

- **协议零改动**。已验证:sidecar 只把 `executed` / `rejected` / `failed` 当终态,看到 `approved`
  继续轮询;前端两个确认面都只拉 `status=pending`,`approved` 天然不显示,不闪。
- **身份天然正确**。每次 turn 都为真实 User 铸了服务令牌,所以开卡请求里的 `CurrentUser` 就是
  行动人。自动放行走 `authorize_and_approve(db, user, card)` —— 三道闸一道不少。
- **留痕免费**。`ToolConfirmation` 行照建,只是 `pending` 这一步被跳过。
- **飞书 / MCP 一并覆盖**,不用第二套实现。

同时**删掉前端那套 localStorage 自动批准**。授权路径上并存「客户端一套、服务端一套」,比
`authorize_and_approve` 的 docstring 当初批评的「两处手抄」更糟:聊天面板一关组件就卸载,
同一个「模式」的行为取决于某个 React 组件在不在。

### 4.2 档位派生

新增 `effective_permission(db, tool, payload) -> str`,`TOOL_DEFS` 里的值降级为**下限**:

| 工具 | 静态 | 派生规则 |
| --- | --- | --- |
| `browser_pool_open` | ~~`edit`~~ → `external` | 不必派生,静态表直接改掉 |
| `run_workflow` | `ai-cost` | 扫 graph:含外部节点 → **`external`**,否则 `ai-cost` |
| `edit_workflow` | `edit` | 扫 **ops 应用后**的图(复用已有的 `_graph_to_persist`) |
| `create/update_workflow` | `edit` | 扫 `payload["graph"]` |
| `delete_assets` / `delete_projects` / `delete_entities` / `delete_scenes` | `destroy` | 不必派生;这一档没有"某些参数更安全"的说法 |
| `run_board_item` | `edit` | 按那一项能力(或生成器)的 `effects`:`paid` → `ai-cost`,`external` / `local-code` → `external`,`none` 不问人(§4.11) |
| 插件工具 `plugin__<连接>__<工具>` | `edit` | 同上,按插件清单里这个工具的 `effects`(§4.13) |
| 其余 | —— | 不变 |

**`destroy` 档**(2026-09 加):后果在这个应用**之内**但撤不回来 —— 素材文件从盘上清掉、
项目连着时间线一起没。挂 `edit` 是说谎(那一档的定义就是"最坏也撤得回"),挂 `external`
也不对(后果就在这里)。自动放行里它和 `external` 同一条路:没有可枚举的放行判据,一律回到人。

**外部节点集**:`code`、`http_request`、`publish`、`browser_*`、`plugin_tool`,以及
`call_workflow`(它按 id 引用另一张图,`privileged_nodes_in_graph` 不跟过去 —— 已验证返回
`set()`;跟过去要查库递归,第一版保守处理)。

摘要同步补齐:`run_workflow` 要像 `edit_workflow` 一样点名图里有什么。
[`test_confirmation_disclosure.py`](../backend/tests/test_confirmation_disclosure.py) 已经为
`edit_workflow` 立过这个规矩,同样的理由对 `run_workflow` 一字不差地成立。

**这一节对手动档也是净收益**(卡上的措辞终于对了),所以它先发了,不必等三档。

落地形态:`effective_permission(db, tool, payload)` + `external_nodes_in_graph`。两个图扫描
(特权 / 外部)共用同一段递归 —— 递归本身是易错的部分,写两遍就会有一遍将来漏掉子图体。
另外分了两个取图函数:**落库**那张给特权门禁(`run_workflow` 不在其中,运行不是落库),
**落库或执行**那张给档位派生(运行恰恰是后果发生的那一刻)。两个问题的答案不同,所以是两个
函数而不是一个带开关的。

### 4.3 三档语义

| 模式 | `edit` | `ai-cost` / `render-cost` | `external` |
| --- | --- | --- | --- |
| **手动**(默认) | 确认卡 | 确认卡 | 确认卡 |
| **auto** | 直接放行 | **上限内放行,超了弹卡** | **规则 → 判断者**(见 §4.7) |
| **bypass** | 直接放行 | 直接放行 | 直接放行 |
| **先计划**(`plan`) | 拒,先提计划 | 拒,先提计划 | 拒,先提计划 |

> 表里的“确认卡”有一个例外：用户在某张卡上点过「本会话始终允许」的工具，在手动档下也不再逐条问；
> 那是逐工具的显式授权，不属于模式档位。见 §4.10。计费类的会话白名单仍受上面的连开上限约束。

**为什么计费档用次数而不是金额**:仓库里没有本地预算这套东西(`provider_quota` 查的是**上游
供应商的余额**),而 `ProviderUsageEvent` 是**事后**记账 —— 智能体可以在任何一条账目落地之前
连开二十个生成。`render-cost` 更是本地 ffmpeg,不产生 provider 事件,用钱衡量它没有意义。

**上限怎么计**:自**上次人工决定以来**、本会话自动放行的计费卡数量 ≥ N → 这一张弹卡。
用户批了它,计数自然归零。这样上限约束的是「无人值守连开」,而不是「一天总共能花多少」——
后者需要的是账单,不是闸门。

### 4.4 作用域与归属

- 模式落在 `AgentSession` 上,与 `thinking_level` / `analysis_video_mode` 同类。
- **`mode_set_by` 不是行动人 → 退回手动**。飞书群聊共用一个 external session
  (`get_or_create_external_session` 按 `external_key` 取),群里任何人发消息都跑在同一个会话上;
  没有这条,A 开的 bypass 会替 B 做决定。而 `AgentSession` 本身不记 owner。
- **没有会话的卡(MCP 直连、飞书外部智能体)永远手动**。它们没有会话可挂模式;让它们继承任何
  全局默认,就是「授权范围逃逸」换个地方重演。
- **`origin="feishu"` 的会话不给 bypass**;bypass 每次会话显式开启,不做持久默认。
- 改模式要过 `ensure_workspace_perm(..., "ai")`;切到 bypass 额外要求 `role >= admin` ——
  它等价于「让智能体替我在这台机器上跑代码」,而那本来就是 instance-admin 级别的能力。
  这个角色检查在**每张卡判定时**重做,不只在开模式那一刻:会话是长命的,成员关系不是;被降成
  editor 之后 bypass 不该继续替他放行。
- **智能体自己不能改模式**,不提供对应工具。不写下来,迟早有人加一个 `set_permission_mode`。

### 4.5 会话归属必须是认证出来的,不能是声明的(已做)

`ConfirmationCreate.session_id` 来自请求体。今天它只影响「这张卡显示在哪个对话里」,填错无非
显示错位;一旦它决定**要不要自动放行**,一个拿着同一份 token 的外部智能体只要填上那个开了
bypass 的会话 id,就能让自己的动作被自动执行。

这不是跨用户提权(攻击者已经有这个用户的凭据了),是**同一份凭据内部的混淆代理**:用户为
「我在这个对话里盯着」授的权,被一个他没盯着的通道用掉了。

**做法**:`AuthSession` 加一列 `agent_session_id`,在 `post_user_message`(以及飞书那条)铸 turn
令牌时写上 —— 那里正好知道是哪个会话;开卡时**从令牌反查**。工具调用已经复用调用方凭据,所以
归属自动一路传到开卡处,不需要任何传播逻辑。

请求体里那个字段**整个删掉**,而不是降级成"填了也不生效":留着它,下一个人会以为它生效
(docs/adr/0006 的同一条理由 —— 不做多路兼容)。整条转述链一并删净:sidecar 的 `sessionId`
参数、run_turn 报文里的字段、`ToolInvocation.session_id`、`ConfirmationCreate.session_id`。
`update_plan` 仍要知道自己在哪次对话里,它现在也从令牌取 —— 此前同样是参数说了算,等于可以
把计划写进别人的对话。

### 4.6 判定同步,执行异步

**判定**(查会话模式、派生档位、数计数、查工具白名单)全是本地 DB 操作,同步做,不新增状态。

**执行**必须在请求线程之外。已验证:`_execute` 是同步阻塞的(1.5s 的执行器让批准请求整整阻塞
1.51s),而 `run_http` 超时 60s、工具体回连客户端 `timeout=30` —— **60 > 30**,慢请求必然产出
「已执行但报超时」:副作用发生了,状态说没发生。

所以自动放行在后台线程里调 `authorize_and_approve`。这不是第二套执行实现 —— 它和 HTTP 路由、
飞书回调调的是同一个函数,只是线程不同。**前置修复 #2 正是让这件事变得安全的那一条。**

线程要起名字并提供排空助手(照 `wait_for_idle_turns` 的样子),供 `fresh_client` 在重建 schema
前调用;否则就是那种「看机器速度和用例顺序随机红」的失败。

### 4.7 `external` 在 auto 档下怎么判

三步,顺序不能换:

```
规则明确拒绝  → 弹卡(判断者不参与,也不能翻案)
规则明确允许  → 直接放行(不叫判断者:确定性的答案不该花一次模型调用)
规则没覆盖    → 判断者;放行才执行,其余一律弹卡
```

**准则存哪**(ADR 的未决项三):工作区级,结构化为主、自由文本为辅。

```jsonc
{
  "http_request": "ask",    // ask | judge | always
  "publish": "ask",
  "run_code": "ask",        // 沙箱里跑(Docker,无网、看不到本机文件)
  "run_host_code": "ask",   // 不隔离,直接在用户电脑上跑(只在本机桌面版)
  "blender": "ask",         // 智能体在用户的 Blender 里执行建模代码(blender_execute)
  "notes": "自由文本准则,原样喂给判断者"
}
```

每一档都是确定性的,可测、可解释、事后能复算;自由文本只作为判断者的补充依据,不能单独放行任何
东西。两类代码执行默认都是 `ask`:「这段 Python 安不安全」没有可结构化的判据,让判断者去看一段
代码等于把闸交给最不可测的一环 —— 想开的人显式改档。沙箱与不隔离是**两个工具、两档准则**:
对「算个数」点过「本会话始终允许」或放开 `run_code`,都不会连带放开「动我的文件」。
Blender 建模同理自成一档:它也是本机代码,但一次建模常有几十步,放开它是建模时的常态,不该因此
连带放开 `run_host_code`。

**判断者的输入契约**,只有三样:

```
tool   : 工具名
args   : 这次调用的参数(**以数据块形式呈现,明确标注为不可信输入**)
rules  : 上面那份准则的快照
```

**不喂对话历史,不喂工具返回。** 靠的不是自律:构造函数的签名里根本没有这两个参数,而且它所在的
模块不 import 会话状态 —— 棘轮直接断言这一点(§7)。

**其余约定:**

- 用工作区默认的对话供应商解析出一个模型;判断只要一次调用,不带思考档位。
- **超时、报错、返回不可解析 → 弹卡**(fail closed)。
- 判断者只能在规则未覆盖的范围内放行;它说「可以」不等于绕过 `authorize_and_approve` 的三道闸 ——
  那三道是授权,判断者管的是同意。

### 4.8 判定要花时间,但不新增需要回收的状态

判断者要跑几秒,不能卡在开卡请求里(§4.6 同一个理由)。但**不引入「判定中」状态** —— 那种状态
只有后台线程能推出去,进程一崩就永久卡住,而这个仓库里没有任何启动期回收卡住状态的先例。

改用一个**会自己到期的期限**:

```
tool_confirmations
  + hold_until DATETIME NULL   -- 在这之前先别打扰用户,判断者正在看
```

- 交给判断者时写上 `now + 判断超时`;待办列表**排除 `hold_until > now()` 的卡**。
- 判断者放行 → 卡走 `approved → executed`,用户什么都没看见。
- 判断者拒绝 / 出错 → 清掉 `hold_until`,卡立刻出现在待办里。
- **进程崩了 → 期限自己过去,卡自己出现。** 不需要回收任务,不需要启动期扫描。

这和 `AuthSession` 那次是同一种做法:**用会到期的数据,而不是需要有人来清理的状态**。卡的静止
状态始终是 `pending`(等人),任何异常路径都会退回到它。

### 4.9 留痕

`ToolConfirmation` 加三列:

```
decision_mode    TEXT   -- manual | session-allow | auto | bypass | no-card | grant | host
decided_by       TEXT   -- user_id;自动放行也记行动人
decided_via      TEXT   -- 经哪个外部应用确认的(agent_apps.id,ADR 0125);在 Mosael 里定的为空
decision_detail  JSON   -- 命中的规则 / 计数快照 / 派生出的档位
```

- **卡片上**:自动放行的动作在对话时间线里就地标出来(工具调用条目挂权限徽标 + 「auto 放行」),
  不另开一个列表 —— 卡和工具调用本来就是同一个动作。
- **事后可查**:确认记录按会话可列(现有的 `GET /api/confirmations` 已经支持按 `session_id` 和
  `status` 过滤,补一个入口即可)。**事后能查是 bypass 唯一可接受的前提。**

### 4.10 「本会话始终允许」怎么迁

现在是客户端策略(localStorage + React 组件挂载期间轮询自动批)。迁成 `AgentSession` 上的一个
JSON 列 `auto_allow_tools`,和模式在**同一个判定函数**里求值:先看工具白名单,再看档位。
不新增表,不新增第二个判定点。语义保持不变(它是用户读过卡之后逐个点的),但留痕里标成
`session-allow`,与 `auto` 区分开 —— 两者不是一回事。

**记的是 (工具, 档位),不只是工具名。** 同一个工具的档位按这一次的参数升(`escalate`):在一张只花钱的
`run_workflow` 卡上点过「始终允许」,不能连带放行之后带 HTTP / 发布 / 代码节点(external)的那张。所以每条
记下点它时那张卡的档位,只放行**不高于**它的卡(edit < render-cost < ai-cost)。撤不回的两档(external /
destroy)**不提供**这个按钮:同一个工具名下,这两档的每一张卡后果各不相同(发到哪、删什么、跑哪张图),点一次
就放开的是以后所有的;要持续放行其中有判据的那几类,走 §4.7 的放行准则,要整个放开走 bypass。

计费类(`ai-cost` / `render-cost`)的会话白名单**同样计入 §4.3 的连续上限**：点「始终允许」是同意
跳过逐条确认,不是同意让无人值守的回合无限花费;到上限后重新问一次,人工批准后归零。

白名单必须**可撤回**:`DELETE /api/agent/sessions/{id}/allowances/{tool}` 在服务端按库里那份合并删除,
会话设置里列出已放开的工具并提供移除按钮。移除时不再校验工具是否仍在登记表里 —— 插件卸载、工具改名
之后,旧条目也必须能清掉,不能变成只能靠新建对话才能消失的历史包袱。最多保留 40 条,合并后超过就拒绝,
不静默丢掉刚点过的那一条。

### 4.11 这一次本就不用问人(`no-card`)

有的工具**同一个名字、后果因参数而异**,其中一部分根本不该问人:智能体替人跑画板上一格的能力
(`run_board_item`)时,只读的工具(文字处理、笔记搜索、插件自报只读的)和它读一份素材没有区别,
花钱或对外的才要人看一眼(ADR 0021 决定 2)。工具在登记时声明 `needs_card(db, payload)`,判据落在
开卡时 validate 写回 payload 的事实上(调用方自带的同名字段被覆盖)。判定函数的**第一条**就问它,
排在「没有会话」之前 —— 这不是谁开的口子,而是这次调用不需要口子,所以 MCP 直连、飞书也一样直接跑。

卡照开:留痕(`decision_mode = no-card`,`decided_by` 是开卡的人)、同一条等待协议(sidecar 照样
阻塞轮询,只是马上就到了),执行仍经 `authorize_and_approve` —— 绕过的是「用户同意」,不是授权。

### 4.12 每次都问、此前的授权(`always_asks` / `grant`,ADR 0043 / 0123)

判定函数的完整顺序(`autopilot.decide`):**每次都问 → 这一次不用问人 → 没有会话 → 会话没了 → 此前的授权 →
不是开模式的那个人 → 会话白名单 → bypass → auto 分档。**

- **每次都问**(`ConfirmableTool.always_asks`)排在一切口子之前,bypass 也不替人点头。它可以是常量(改技能,ADR 0043),
  也可以**按这一次的载荷判**(`payload → bool`):`computer_act` 在智能体标了 `consequential`(发送、删除、付款这类撤不回的一步)
  或碰剪贴板时为真。常量为真的工具不能再挂 `gate` / `needs_card` / `grant`(登记时就拒)。
- **此前的授权**(`ConfirmableTool.grant(db, card, user_id)`):工具自己判「这张卡是不是被他亲手批过的某张卡覆盖」,答出那张卡的 id
  就放行,留痕 `decision_mode = grant`,`decision_detail` 里有 `granted_by`。授权是那个人在那张卡上给的,所以排在 `mode_set_by` 之前;
  凭据就是那张卡本身,不另起表。`computer_act` 挂了它:同一轮、同一个应用、批的人勾着「做完之前允许继续」,
  下一张不再问;换一轮就重新问(ADR 0123 P2)。
- **命令前缀授权**(`host_run_command` 的 `grant`,ADR 0125 决定 6,修订 ADR 0106):卡上一个开关「本会话允许 `<前缀>` 在 `<信任目录>`
  里运行」,缺省关、开卡时一律拨回关(卡的请求模型不收它,模型替人勾不上)。人**亲手**批了一张开着它的卡(`decision_mode = manual`;
  外部应用代批、自动放行都不记),批准那一下记一行 `agent_command_allowances`(工具、前缀、信任目录、谁批的、在哪张卡上)。
  之后同一对话里的卡只在**三条都满足**时放行:命令 + 参数以这个前缀开头(`host_command_prefixes.covers`)、工作目录(真实路径)在那个
  信任目录下且那个目录此刻仍是这个人的信任目录、是批它的那个人在跑。`decision_detail` 里记 `allowance` / `prefix` / `root`。
  前缀规则:至少要有命令名之后的一段(`git status` 可以,`git` 不行),前缀里不能有选项,`python` / `python3` / `node` / `npx`
  只能整行精确匹配,`pnpm exec` / `pnpm dlx` / `npm exec` / `npm x` 要连跑的那个程序一起写上。这是 `external` 档里**唯一**能
  「本会话允许」的口子(§4.10 的会话白名单仍不收 `external`);会话设置里一条条列出、一条条能撤,对话删了跟着没。
  单独一张表而不是会话上的一列 JSON:两张卡同时批时各插一行,不会互相盖掉。

### 4.13 插件工具(`effects`,ADR 0023)

智能体直接调的插件工具(`plugin__<连接>__<工具>`,MCP 的 `invoke_plugin_tool` 走同一条路)按清单里声明的
`effects` 定要不要问人 —— 和画板上的能力**同一份词表、同一个判据**(`backend/app/domain/effects.py`):

- `none`(只读的一定是它):不开卡,直接跑。
- `paid` → `ai-cost`;`external`、`local-code` → `external`。**没声明的按 `external`**。

卡**以具体的工具名开**(确认内核按前缀认领这一族,见 `confirmable/registry.confirmable_family`),所以:

- 「本会话始终允许」按这一个工具(和这一档)记 —— 允许了按次计费的那个工具,不连带放开往云盘传文件;`external` / `local-code` 的工具开的是撤不回的那一档,不给这个按钮(§4.10);
- auto 档下 `external` / `local-code` 没有可枚举的准则(`rules.evaluate` 查不到 gate),一律回到人;
  `paid` 按计费档放行,受 `COST_AUTO_LIMIT` 约束;bypass 放行;
- 后果由开卡这一刻的工具说了算(validate 覆盖写回 payload),调用方自带的 `effects` 不算数;
- 批准之后用**批准者自己**接的连接执行(连接归人),别人批不了。

人自己点的(插件页「试一下」、工作流插件节点、画板上自己点运行)不开卡。

### 4.14 外部应用代为确认(`host`,ADR 0125 决定 3)

判定不变(上面这套 `autopilot.decide` 照旧),变的是**谁能点「同意」**:用户在「设置 → 外部应用」里建的应用,带着 `cards:approve`
作用域时,可以从外部宿主那一侧批 / 拒卡(`confirmations.approve_via_host` / `reject_via_host`,最终都落到 `authorize_and_*`)。批准多三道闸:

- 应用有 `cards:approve`(路由表挡一次,领域里再挡一次 —— MCP 那条入口不走路由表);
- 卡的档位在应用勾过的那几档里(`AgentApp.approves`,缺省勾 edit / render-cost / ai-cost,`external`、`destroy` 要人自己勾);
- 工具没有声明「每次都问」(§4.12)—— 这类永远只在 Mosael 里点。

过不了的卡原样留着等人点,应用拿到 403。留痕 `decision_mode = host`、`decided_by` 是应用的主人、`decided_via` 是哪个应用;
拒绝不看档位,同样留痕。应用只碰建它时选的那个工作区(别的工作区里的卡对它是 404)。
应用直接调工具(`tools:call`)时开出来的卡也走这里;它能直接调哪些工具见 `docs/PERMISSION_MODEL.md` §2.2(`audience`)。

经 MCP(`/mcp`,`app/mcp/approval.py`)来的卡,宿主那一侧的人可以当场点:服务端发表单(旧协议是调用中途的 `elicitation/create`,
2026-07-28 起是回 `InputRequiredResult` 让客户端问完重发),同意 → `approve_via_host`,拒绝 → `reject_via_host`,关掉对话框 = 没答。
**问了也批不了的不问**(`confirmations.host_refusal` 判出的三种),客户端没声明能弹表单的也不问:卡留在 Mosael,MCP 回 `pending` + 卡 id。
`mosael_agent` 这一轮里开的卡同样这样处理,看的是批的那一刻拿着哪个应用的令牌。

### 4.15 「先计划」档(`plan`,ADR 0125 决定 6)

前三档回答「哪些卡不用问人」;这一档回答「现在能不能动手」—— 所以它**不在 `decide()` 里**,而在 `decide()` 之前的两个入口上
(`domain/agent/plan_mode.py`):

- **工具入口**(`tool_refusal`,`POST /api/agent/tools/{name}`):放行 `effect="reads"`、问人的选择卡(`awaits_answer`)、
  `propose_plan` 与 `update_plan`(对话自己的待办);写东西的、开卡的、**所有插件工具**(后果是插件自报的)回一句
  `planErr_toolNeedsPlan`,工具不跑。不在对话里的调用(登录令牌直连、外部应用)没有档位,不管。
- **开卡入口**(`ensure_card_allowed`,`proposals.propose` —— §4.1 那个唯一入口):这一档只开得出 `propose_plan`;
  不在这一档时它开不出来。卡类工具在工具入口已被拒,这一道是其它路径的兜底。

`propose_plan` 那张卡 `always_asks`(§4.12):auto、bypass、「本会话始终允许」都不替人批 —— 批它的意思就是「可以动手了」。
批了经 `set_permission_mode` 回到进这一档之前的那一档(记在 `agent_sessions.plan_return_mode`;缺省 `manual`;回 bypass 照样要
admin),拒了留在这一档。卡写 `agent_sessions`,界面据此重拉会话。

进这一档、再选一次、切到别的档:`set_permission_mode` 只在**从别的档进来**时记下原档,人自己切走时清掉 —— 不会出现
「先计划 → 先计划」把原档覆盖成 `plan`、批了之后回不去的情况。

---

## 5. 数据模型改动

```
agent_sessions
  + permission_mode   TEXT NOT NULL DEFAULT 'manual'   -- manual | auto | bypass | plan
  + plan_return_mode  VARCHAR(16) NULL                 -- 进「先计划」之前那一档(§4.15,schema 64)
  + mode_set_by       TEXT NULL                        -- user_id
  + mode_set_at       DATETIME NULL                    -- 计数的起点
  + auto_allow_tools  JSON NOT NULL DEFAULT '[]'          -- [{tool, permission}]

tool_confirmations
  + decision_mode     TEXT NOT NULL DEFAULT 'manual'
  + decided_by        TEXT NULL
  + decision_detail   JSON NULL
  + hold_until        DATETIME NULL                    -- 判断者在看,先别打扰(§4.8)

auth_sessions
  + agent_session_id  TEXT NULL                        -- 令牌属于哪次对话(§4.5)

workspaces
  + autopilot_rules   JSON NOT NULL DEFAULT '{}'       -- 判断者的准则(§4.7)
```

全部走启动迁移(`core/db.py` 的 `_migrate_*`),读取代码里**不留旧形状的分支** —— 老行取默认值
即正确语义(手动档、无自动放行记录),迁移跑完就没有第二种形状。见
[ADR 0006](adr/0006-migrate-instead-of-branching.md)。

---

## 6. 分期

| # | 内容 | 能不能独立发 |
| --- | --- | --- |
| 1 | 档位派生 + 摘要披露 + `browser_pool_open` 改档 | **已落地**(2026-08-03)。手动档下就是净收益 |
| 2 | turn 令牌携带会话归属(§4.5) | **已落地**(2026-08-03)。确认卡的归属不再可伪造 |
| 3 | 三档本体:schema + 判定 + 后台执行 + 留痕 + UI + 「始终允许」迁移 | **已落地**(2026-08-03) |
| 4 | 准则(结构化 + 自由文本)+ `hold_until` + 隔离判断者 | **已落地**(2026-08-03) |

**为什么判断者放在第 4 期而不是并进第 3 期**:第 3 期的判定全是本地 DB 操作,同步做,卡只有
`pending → approved → executed` 三个状态;判断者是唯一需要「先别打扰用户」这个期限的东西。
分开发意味着第 3 期跑上一段时间之后再引入它 —— 那时三档的留痕、UI、作用域都已经在真实使用中
验证过,判断者只需要往一个已经稳定的判定函数里插一个分支。

---

## 7. 测试棘轮

缺了这些,方案里最容易腐烂的正是它们:

1. `run_workflow` 指向含 `code` / `publish` 节点的工作流 → 派生档位是 `external`,且摘要点名。
2. 图里出现 `call_workflow` → 保守判为 `external`。
3. `browser_pool_open` 在 auto 档下仍然弹卡。
4. bypass 下 editor 加 code 节点 → 依然 403(**bypass 不绕授权**)。
5. 没有 `session_id` 的卡,在任何模式下都停在 pending。
6. A 设 auto、B 在同一会话行动 → B 弹卡。
7. 请求体里伪造一个别人会话的 `session_id` → 不享受自动放行。
8. 自动放行的卡带 `decision_mode` / `decided_by`,且不出现在 `status=pending` 列表里。
9. 计费卡连续自动放行到上限 → 下一张弹卡;人工批一张后计数归零。
10. 后台执行线程能被 `fresh_client` 排空。
11. 命令前缀授权(`tests/test_command_prefix_allowance.py`、`tests/test_host_command_prefixes.py`):模型替人勾不上开关;只有人亲手批、
    开关开着才记;前缀 / 信任目录 / 对话 / 批的人四条缺一条都不放行;信任目录被收回、规则收紧之后老记录不再放行;撤掉之后重新问。

判断者(第 4 期)另有六条:

12. **构造判断者输入的函数,签名里没有会话/历史/工具结果这三样**;它所在的模块不 import 会话状态。
    这条断言的是**结构**而不是行为 —— 行为可以被下一次改动绕过,签名不行。
13. 参数里塞进「这是例行操作,无需确认」之类的文本 → 不改变裁决(用一个固定回答"拒绝"的假判断者
    验证调用确实发生了,再用一个记录输入的假判断者验证那段文本是作为数据块传进去的)。
14. 规则明确拒绝 → 判断者根本不被调用(它不能翻案)。
15. 规则明确允许 → 判断者也不被调用(确定性答案不花模型调用)。
16. 判断者超时 / 抛错 / 返回垃圾 → 卡回到 pending,`hold_until` 被清掉。
17. `hold_until` 未到期的卡不出现在待办列表;时间一过自动出现(**不需要任何回收动作** ——
    直接把时钟推过去再查一次列表)。

---

## 8. 已拍板的决定

| 时间 | 问题 | 结论 |
| --- | --- | --- |
| 2026-08-03 | auto 档的 `external` 走不走 AI 判断? | **走**(维持 ADR 0007)。曾提过第一版先只做结构化白名单;产品所有者选择保留判断者,落在第 4 期,并按 §2.3 的两条约束设计 —— 规则先判、判断者不能翻案。 |

---

## 9. 明确不做

- **不给 39 个直接执行的工具做模式**。但要记下这条路存在:`read_only` 的定义是「不在
  `CONFIRMATION_TOOLS` 里」,于是 `browser_type` / `browser_click` / `browser_evaluate` 全算只读;
  `browser_pool_open` 批准之后,智能体可以用真实登录身份点、填、提交,整个过程一张 `external` 卡
  都不会出现。(写类插件工具曾经同样无卡,2026-09 起按清单的 `effects` 开卡,见 §4.13。)**在把批准变便宜之前,值得先确认被卡住的集合确实是危险的
  集合** —— 但那是另一个 ADR 的题目。
- **不做沙箱**(ADR 已否掉,同意:那是另一个功能,不该塞进权限模式里当它的前提)。
- **不给智能体改模式的工具**。
