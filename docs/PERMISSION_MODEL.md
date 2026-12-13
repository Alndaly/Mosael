# 资源与权限:现状盘点

> 这份是**盘点**,不是设计。每一条都对着代码核过,能跑的都跑过 —— 结论后面括号里是复现方式。
> 目的是把「什么东西属于谁、谁能动它」摆平在一页里,再判断哪些地方对不上。
>
> 结论先行：最初盘点发现的实例管理员推断和共享供应商凭据已经修复。部署级配置由
> `User.is_deployment_admin` 守卫；供应商连接、凭据、模型和默认选择归用户。下面保留问题的来历，
> 同时标出当前状态，避免旧结论继续指导新代码。

## 1. 资源挂在哪一层

按**有效归属**（含父表归属，不只看本表有没有某个列）分类：

| 层 | 有哪些 |
| --- | --- | --- |
| **工作区级** | 素材、序列、片段、项目、工作流、智能体记忆、确认卡、用量事件、通知、字体、LUT、声音… |
| **放在工作区里、但归人** | 发布账号、浏览器池档案、智能体会话、生成会话、定时任务 —— `owner_user_id` 说是谁的,`resource_shares` 说主人把它共享进了哪个工作区(见 `domain/sharing`) |
| **用户级** | 登录会话、第三方身份、供应商连接与凭据、连接下的模型、每项能力的默认模型 |
| **实例级** | 网络配置、TTS/ASR 运行时配置、插件包与启用状态、部署管理员身份等 |

两点值得先注意:

- **供应商连接归人。** `ProviderProfile.owner_user_id` 决定端点和非密配置属于谁；
  `ProviderCredential` 用 `(profile_id, owner_user_id)` 保存同一人的 API Key、OAuth 与密字段。
- **读取只返回已解析连接。** `ResolvedConnection` 是稳定连接 + 动态秘密的运行时快照；
  `resolve_connection` / `require_connection` 按 owner 过滤，不跨用户找“第一条能用的”。

## 2. 当前闸门

| 闸门 | 唯一判据 | 用途 |
| --- | --- | --- |
| `ensure_workspace_access` | 是工作区成员 | 只读入口;非成员统一 404 |
| `ensure_workspace_member` | 是工作区成员 | 语义上只读、但传输层使用 POST 的检索入口 |
| `ensure_workspace_perm` | 操作名映射到最低角色 | 写入入口,调用点必须显式点名操作 |
| `ensure_workspace_role` | 角色不低于指定档 | 成员管理等明确需要 admin / owner 的入口 |
| `ensure_deployment_admin` | `User.is_deployment_admin` | 网络、插件、解释器和模型下载等整个部署的配置 |
| `require_asset` / `require_sequence_access` | 资源存在 + 上述读/写闸门 | 资源定位与授权收在同一领域入口 |
| `require_worker_key` | 数据目录下的进程密钥 | 本机卫星进程的 claim / report / heartbeat |
| 确认卡 | 工具 manifest 的 `confirmation` + 会话规则 | 智能体对不可逆或对外动作的用户授权;免卡的写工具见 §2.1,它们的档位与授权来源写在工具登记处,`manual` 模式不逐次拦它们(有意:见 §2.1) |
| `sharing.ensure_usable` | 是主人,或主人把它共享进了它所在的工作区 | **用**私有身份的那一刻:发布账号(`publish.start_publish`)、浏览器池档案(`browser.open_session` / `attach_session` / `usable_profile`)。`actor` 必填,None 被拒 |
| `sharing.ensure_manageable` | 是主人(`owner_user_id == actor`),工作区 admin 也不行 | **管**私有身份:发布账号的改名 / 停用 / 改代理 / 复检 / 删除(`publish.update_account` / `recheck_account` / `delete_account`),浏览器档案的改名 / 停用 / 改代理 / 删除(`browser.update_profile` / `delete_profile`)。`actor` 必填,HTTP 回 403 |
| 运行的授权(`domain/authority`) | 跑的人过得了闸,**且**被执行的每一版图(含子流程那一版)有一个担保人(作者或认可过它的人)也过得了 | 工作流节点调上面两道闸时,`actor=` 传 `workflows.authority.current_authority(db)`,不是 `current_actor`。见 §3.8 |
| `host_files.ensure_readable` | 是部署管理员,或路径(realpath 之后)落在管理员共享给成员的本机文件夹里 | **读一个用户给出的本机路径**的那一刻:工作流 `browser_upload` 的 `file_path`、智能体浏览器 upload 动作、按本机路径导入素材。放行得到 `HostFile`,`browser.upload_file` 只收它。`actor` 必填,None 被拒 |
| `host_files.ensure_whole_machine` | 是部署管理员 | 在这台电脑上**不隔离地跑代码**:`run_host_code`、`blender_execute` 确认卡(批准的人) |
| 命令前缀授权(`domain/agent/command_allowances`) | 同一对话、同一个批的人、命令以记下的前缀开头、工作目录在记下的信任目录里(此刻仍信任) | `host_run_command` 卡上「本会话允许 `<前缀>` 在 `<信任目录>` 里运行」(ADR 0125 决定 6):`external` 档里唯一能「本会话允许」的口子,只由人在 Mosael 里亲手批出来;规则见 `docs/AGENT_PERMISSION_MODES.md` §4.12 |
| 「先计划」档(`domain/agent/plan_mode`) | 对话的 `permission_mode == "plan"` | 工具入口(`tool_refusal`)只放行 `reads`、问人的选择卡与 `propose_plan` / `update_plan`,插件工具一律拒;开卡入口(`ensure_card_allowed`,在 `proposals.propose` 里)只开得出 `propose_plan`。计划卡 `always_asks`,批了回到原档。它在 `decide()` 之前,不是第四种放行档;见 `docs/AGENT_PERMISSION_MODES.md` §4.15 |
| 后台命令(`domain/host_command`,`host_command` 任务) | 与前台同一张 `host_run_command` 卡、同一套前缀授权 | 批了之后进任务总线:超时上限 30 分钟、日志 32 MiB 封顶(写满停下进程树)、可取消;`host_command_output` 只读,要 `ensure_whole_machine`,任务按 `job_center_use_cases.readable` 取 —— 看不见别人的任务 |

工作区只使用 `owner > admin > editor > viewer` 四级角色。`ensure_workspace_perm`
保留操作名是为了让调用点可读,而不是恢复可逐位覆盖的权限矩阵。

### 2.1 智能体工具:免卡的写工具凭什么被授权

智能体的 166 个内置工具分三种后果:`reads`(74)、`confirms`(53)、`writes`(39)(2026-12-13 数,含第 7 步的 `host_command_output`、`propose_plan`)。前两种在
上一张表里都有位置 —— `confirms` 就是「确认卡」那一行,`reads` 没有后果。`writes` 是**免卡的写**:
浏览器动作(每次点击弹卡等于让浏览器自动化不可用)、宿主文件、笔记/记忆/计划、素材与项目。
它免卡是有意的,但「免卡」不等于「没人同意过」:入口卡同意过一整段浏览器会话,宿主文件被用户
配置的可信目录圈住。为了让这件事可核对而不是靠读代码猜,每个 `writes` 工具必须在登记处写两项
(`backend/app/domain/agent/tools/catalog.py`):

| 项 | 取值 | 谁在守 |
| --- | --- | --- |
| `permission` | `edit` / `destroy` / `render-cost` / `ai-cost` / `external`(与确认卡同一份词表) | `tests/test_tool_consequences_are_declared.py`:缺了就红 |
| `authorized_by` | `tool:<确认卡工具名>`(入口卡)或 `gate:<id>`(结构性闸门) | 同上:`tool:` 必须指向 `effect="confirms"` 的工具,`gate:` 只能取闭集 |

结构性闸门(闭集,定义在 `catalog.GATES`):

| `gate:` | 含义 |
| --- | --- |
| `gate:caller-scope` | 只写调用者自己工作区 / 这段对话里的数据(可撤回) |
| `gate:trusted-paths` | 宿主文件只能读写用户配置过的可信目录(`host_files.ensure_trusted_path`):写文件、挪文件、局部改(`host_edit_file`)、导入素材 |
| `gate:workspace-notice` | 通知只发给这个工作区的成员 |
| `gate:opened-session` | 动作发生在用户已经打开过的那段会话里(浏览器池 / Blender / ComfyUI 画布) |

三条随之成立的约束:

- **免卡的写工具不会交给子智能体**:子智能体只拿 `effect="reads"`,那一条由宿主声明。
- **付费的只读也不交给子智能体**:`cost != "none"` 的只读(`analyze_asset` / `translate_text` /
  `analyze_document_pages`)不再算 `read_only` —— 子智能体的中间过程用户不看,一次无人值守的回合
  替人花多少钱,没有人点头。
- **确认卡工具必须真开卡**:`tests/test_tool_consequences_are_declared.py` 按调用图检查每个
  `effect="confirms"` 的工具走得到 `open_card`。运行时的 `_enforce_effect`(`app/agent_tools/invocation.py`)是兜底 —— 它发生在
  工具返回之后,静态这条才拦得住「先做完、再 500」。

### 2.2 智能体工具:哪些交给外部应用(`audience`,ADR 0125 决定 2)

每个内置工具还声明**给谁**:`everyone`(内外都给)或 `in_app`(只给 Mosael 自己的智能体)。外部应用(带 `tools:call`
作用域的令牌)直接调工具时,只认 `everyone` 的那一份 —— 清单只在 `domain/agent/tools/exposure.py` 算一次,
HTTP(`/api/agent/tools`)、MCP 服务端(`/mcp`,`app/mcp/tools.py`)与以后的命令行都读它;调用本身也只有一份(`app/agent_tools/invocation.invoke`)。对外的工具照样开确认卡,卡由谁来点见 `docs/AGENT_PERMISSION_MODES.md` §4.14。

没写 `audience` 的由登记处按已有声明推出来(`catalog.derived_audience`):

| 声明 | 推出 | 理由 |
| --- | --- | --- |
| `awaits_answer=True` | `in_app` | 停下来在 Mosael 里问人 |
| `kit="comfyui"` | `in_app` | 改的是工作台里开着的那张 ComfyUI 图 |
| `authorized_by` 含 `gate:opened-session` 或 `tool:` | `in_app` | 凭 Mosael 里打开过的那段会话免卡 |
| 其余 | `everyone` | 确认卡照开 |

推不出来、要人判断的在登记处显式写 `audience="in_app"`,每一族前写一句理由:操作这台电脑(`computer_*`)、宿主文件与本机代码
(`host_*`、`run_host_code`,外部宿主本来就在这台机器上)、浏览器与 Blender 的入口和只读、对话内部的(计划、卡片、等待、串会话)、
记忆、技能。**插件工具不对外**:它们随人随连接变,快照钉不住。

| 谁在守 | 守什么 |
| --- | --- |
| `tests/test_external_tools_are_pinned.py` | 对外清单和每个工具的后果冻在 `tests/external_tools.json`:多放一个、收回一个、档位变了都红;确实要变跑 `python -m tests.freeze_external_tools` |
| `tests/test_external_tools.py` | 应用拿到的是对外清单、只给内部的与插件工具直接调是 403、能力目录不对外、工具里列工作区只列被限定的那一个 |

## 3. 已修复的历史问题

### 3.1 实例管理员曾可自助获得 — ✅ 已修复

它的实现是「遍历此人的所有成员身份,任意一处 role ≥ admin 且持有该权限 → 放行」。而**任何登录
用户都可以新建工作区,并在自己新建的工作区里是 owner**。

复现:

```
viewer(只在别人的工作区里是 viewer)改实例级网络设置  -> 403
他自己新建一个工作区之后,再改一次                    -> 200
```

当前 `ensure_deployment_admin` 只读取 `users.is_deployment_admin`；首个引导账号获得该事实，创建工作区
不会改变它。网络代理、插件启用、解释器路径和模型下载继续属于部署级设置。

### 3.2 供应商凭据曾可跨用户读取 — ✅ 已修复

旧实现的 `POST /agent/provider-credentials/{id}/acquire` 只要登录身份，并可能返回共享档案的明文
OAuth 凭据。当前连接与凭据都归用户：设置列表按 `ProviderProfile.owner_user_id` 过滤；acquire / commit /
release 同时验证连接 owner，并按 `(profile_id, current_user)` 读写。别人的连接统一表现为 404。

旧复现记录：

```
viewer 取供应商凭据 -> 200
响应里含明文 access token 吗:True
```

旧问题的根因不是少加一个 `ai` 权限检查，而是凭据没有 owner。现在由资源归属解决：即使知道 id，
也无法读取、刷新或给别人的连接写入自己的凭据。

### 3.3 写权限曾从 HTTP 方法推断 — ✅ 已修复

`ensure_workspace_access` 现在是纯只读闸门,不读 ASGI ContextVar。所有写入入口显式
调用 `ensure_workspace_perm`;非 HTTP 路径复用同一领域 Interface 时也不会默认放行。
`tests/test_write_permission_is_explicit.py` 防止新写入路由回到隐式推断。

### 3.4 逐权限覆盖曾与角色重叠 — ✅ 已修复

可编辑权限矩阵已删除,工作区只保留四级角色。供应商凭据不属于工作区权限,
而是由 Provider Profile 与 Provider Credential 的 owner 决定。

### 3.5 `code` 节点曾靠特权角色止血 — ✅ 已修复

`code` 现在是普通工作流内容,执行收口在 `app/domain/sandbox`。沙箱默认无网、
不继承后端环境,并在没有隔离后端时 fail closed。旧的 `ensure_graph_node_privileges`
和 `PRIVILEGED_NODE_TYPES` 已删除。

### 3.6 私有账号 / 档案曾可被同事拿去用 — ✅ 已修复

`sharing.may_use` 早就写好,但只挡住了列表:工作流发布节点、`browser_open` 池模式、`POST /publish/tasks`、
智能体的发布与池档案确认卡、定时任务和 webhook 触发的运行,全都只查「是不是这个工作区的人」。同事猜到 id,
或在工作流里填上别人的账号 id,就能拿别人的平台登录态发帖、在别人已登录的浏览器里取 cookie。

现在**私有的发布账号和浏览器池档案只有主人和被共享到的人能用**,在用的那一刻查,且只在一处:

- `publish.start_publish(…, actor=…)` —— 发布页、工作流发布节点、智能体 `publish_asset` 卡都经过它;
- `browser.open_session(…, actor=…)` / `browser.usable_profile(…, actor=…)` —— 工作流 `browser_open` 池模式、
  智能体 `browser_pool_open` 卡、从链接导入借 cookie(探测与下载);
- `browser.attach_session(…, actor=…)` —— 接着用一个开着的池档案会话(工作流下游浏览器节点、智能体内联动作):
  拿到会话 id 不等于有权用那个登录身份。

`actor` 是**必填**关键字参数,没有默认值;传 None 一律拒绝。谁是 actor:

| 入口 | actor |
| --- | --- |
| HTTP 路由 | 当前登录用户 |
| 手动运行的工作流 | 点运行的人(`Job.created_by`,节点里经 `jobs.current_actor` 取) |
| 定时任务 / webhook 触发的运行 | **任务主人**(`ScheduledTask.owner_user_id`,见 `scheduler.operations._open_run`)—— 与它用谁的钥匙、记谁的额度是同一条归属 |
| 子流程 | 父运行的 actor |
| 智能体确认卡 | 批准这张卡的人(`ToolConfirmation.decided_by`;自动放行记在会话主人头上) |
| 发布执行器(桌面端 worker) | 不重查 —— 认领的是建任务时已经过闸的任务 |

拒绝是 `sharing.NotUsableError`(文案 key `shareErr_notUsable_*`,中英两份),HTTP 回 403,工作流与确认卡
把 key 原样记进失败原因。工作流字段下拉(`publish_accounts` / `browser_profiles`)、发布页账号列表、浏览器池
列表用同一个判据(`sharing.usable_filter`)—— 列出来的,选了就用得上。

老数据不做兼容:已经存在的工作流 / 定时任务如果引用了 actor 用不了的账号或档案,下一次运行会带着这句话失败,
由主人共享出来,或改用自己的。棘轮:`tests/test_private_identities_need_their_owner.py`。

### 3.7 本机文件曾对所有成员开放 — ✅ 已修复

后端跑在某一台电脑上。工作流 `browser_upload` 的 `file_path` 收这台电脑上的任意路径;智能体浏览器的
`/agent-browser/act` 把 upload 动作的 args 原样交给执行器;`navigate` 接受 `file://`;「本机执行代码」与
Blender 代码卡谁批准都跑。单机用时这台电脑就是用户自己的,没问题;同事经团队部署或远程访问进来之后,
填一个 `~/.ssh/id_rsa`,主人的私钥就被塞进了任意网页。

现在**这台电脑上的文件是部署主人的私有资源**,读的那一刻查,且只在一处(`domain/host_files`):

- 部署管理员(`User.is_deployment_admin`)整台机器都可以 —— 单机用时唯一的用户就是管理员,零摩擦;
- 其他人只有两种:素材库里的文件(`host_files.upload_source` 先按工作区校验素材),或落在管理员
  **共享给成员的本机文件夹**(部署级设置 `DeploymentConfig.shared_host_folders`,管理控制台里改,
  `ensure_deployment_admin`)里的路径。判断前一律 realpath —— 共享文件夹里的软链接、`..` 借不了道;
- 没权限的人拿到的是 403(`hostErr_notReadable`),**不存在也是 403**:探不出别人机器上有什么;
- 浏览器 `upload` 只能经 `browser.upload_file(…, HostFile)`,`run_action` 直接拒 upload;导航只认 http(s)。
- 素材、字体、LUT 等的**存储键只由服务端生成**(`media/paths` 的各个 `*_key`),客户端给不了;`resolve_key`
  拒绝绝对路径和 `..`。此前 `POST /assets` 收客户端给的 `file_key`,普通编辑者填一个绝对路径就能经素材的文件接口
  读到这台电脑上的任意文件 —— 那个接口没有产品调用方,已删除。

| 入口 | actor |
| --- | --- |
| `POST /assets/import-local`、`POST /agent-browser/act`(upload) | 当前登录用户 |
| 工作流 `browser_upload` | 这次运行的 actor(与 §3.6 同一条) |
| `run_host_code` / `blender_execute` 确认卡 | 批准这张卡的人 |

棘轮:`tests/test_host_files_belong_to_the_deployment_owner.py`(seam 的 `actor` 必填、调用点不写 None、
`HostFile` 只在 host_files 里构造、每个已知入口都过闸)。插件以用户身份运行、能读它读得到的一切 ——
它们由部署管理员安装,不在这道闸里。

### 3.8 同事改了图,主人的任务就替他用主人的东西 — ✅ 已修复

§3.6 挡住的是「以自己的身份用别人的」。可工作流是工作区内容、同事能改,而定时任务 / webhook 替**任务主人**跑:
同事改了主人的图,到点一跑,那次运行就以主人的授权用主人的私有账号 / 档案 / 本机文件 —— 借别人的任务用别人的东西。

现在一次运行的授权是两半的**交集**(`domain/authority`):

- **跑的人**:和以前一样(路由是当前用户,手动运行是点运行的人,定时任务 / webhook 是任务主人);
- **被执行的每一版图的担保人**:保存这一版的人(`WorkflowRevision.created_by`),加上事后「认可这一版」的人
  (`workflow_revision_attestations`)。`workflows.authority.current_authority` 沿 job 父链往上收:
  `call_workflow` 调起的子流程是一条子 job,它自己那一版也要有担保人。每一版都得有**至少一个**担保人
  自己也过得了闸。

作者因此必须记全:`create_workflow` / `update_workflow` / `edit_workflow_graph` / `commit_graph_revision` /
`create_initial_revision` / `restore_workflow_revision` 的 `created_by` 必填、没有默认值。画布保存、导入、官方
模板记点按钮的人;智能体改图记批准那张卡的人(自动放行记在会话主人头上);恢复旧版记恢复的人。老修订由迁移
`backfill-workflow-revision-authors` 补上:这条工作流最早一版有记录的作者,都没有时是工作区 owner。

挡下来时报 `shareErr_notVouched_*` / `hostErr_notVouched`(中英两份),说是哪条工作流的哪一版,失败现场带
`details.attest = {workflow_id, workflow_name, revision}`。工作流运行历史与定时任务的运行记录据此给「认可这一版」
(`POST /workflows/{id}/revisions/{n}/attest`);版本历史里当前版是别人存的、自己还没认可时也给。认可**不改图、
不增版**(修订不可变、执行语义相同不增版),只多记一个担保人;谁都能点,但只对点的人**自己用得了**的东西有用。

单机用时跑的人、作者、担保人永远是同一个人,零摩擦。棘轮:`tests/test_runs_act_with_the_revision_authors_authority.py`
(`created_by` 必填且调用点不写 None;执行器里调闸门的 `actor=` 不是 `current_actor(...)`)。

### 3.9 同事猜到 id 就能管别人的私有账号 — ✅ 已修复

§3.6 管的是「用」。改名、停用 / 启用、改代理、复检、删除仍只查工作区角色:同事看不到别人的私有账号,猜到 id
照样能停掉、删掉;共享进工作区的那些更是就摆在列表里。

现在**管只认主人**,且只在一处:`sharing.ensure_manageable(…, actor=…)`。私有的与共享进工作区的一视同仁 ——
共享是主人借出去**用**,不是交出去**管**;工作区 admin 也不行(他管的是工作区里的内容,和 `routes/shares` 同一条)。
管的动作收进领域函数(`publish.update_account` / `recheck_account` / `delete_account`、`browser.update_profile` /
`delete_profile`),`actor` 必填;路由回 403(`shareErr_notManageable_*`,中英两份)。「记下停在哪一页」
(`/browser/profiles/{id}/opened`)是用,不是管,仍按 `may_use`。退出登录 / 清除数据在桌面端主进程里做,不经后端 ——
浏览器池只给主人摆这些按钮,也只给主人摆登录 / 重新登录(登录是把这个身份换成某个平台账号,是主人的事)。

棘轮:`tests/test_private_identities_are_managed_by_their_owner.py`(闸门的 `actor` 必填、调用点不写 None、两张路由表里
每条带 `{account_id}` / `{profile_id}` 的写入路由都过闸)。

**定时任务同一条。** 它到点替主人跑、用主人的钥匙和额度(§3.6 那张「跑的人」表),却停在这一节之前的样子:改、停用 / 启用、
删、重置触发密钥、立即运行只查 editor,同事能把别人的任务改绑到自己的工作流再立即运行。现在这五样经
`scheduler.use_cases.manageable_task`(工作区 `schedule` 权限 + `ensure_manageable`),路由回 403
(`shareErr_notManageable_scheduledTask`)。webhook 触发密钥同时改成**只存哈希**(`scheduled_tasks.webhook_secret_hash`):
此前它明文躺在 `payload` 里、列表接口发给工作区里每个人,只读成员凭它不用登录就能触发、取消主人的运行。原文只在生成的那一次
响应里给主人(建 webhook 任务、重置、改成 webhook);老库的明文由迁移换成哈希,外部系统手上那串照样能用,界面提醒主人重置一次。
钥匙与额度本身纳入 §3.8 的担保人检查,见 §3.10。测试:`tests/test_scheduled_tasks_belong_to_their_owner.py`。

### 3.10 同事改了图,主人的任务就花主人的 AI 钥匙和额度 — ✅ 已修复

§3.8 只对私有身份关了「借别人的任务用别人的东西」。AI 供应商连接、插件连接同样归人(用它就是花主人的钥匙和额度),此前却只看
跑的人:同事改了主人的定时任务绑着的图,到点一跑,花的是主人的钱。

现在判据同一条([ADR 0047](adr/0047-scheduled-runs-need-a-voucher-for-provider-keys.md)):一次运行要用属于某人的连接,被执行的
每一版图都要有**连接的主人**做担保人。

- **开跑前查**(`workflows.engine.unvouched_spend`):图里(连同字面量调用的子流程)有会用到连接的节点(节点声明 `"spends"`,
  插件节点一律算)时,每一版都要有跑的人担保;过不了就不开跑,报 `wfErr_spendNotVouched`,失败现场带 `details.attest`;
- **执行时兜底**(`domain/authority.ensure_vouched_to_spend`):放在解析连接的那一处(`providers.credentials.resolve_connection`)
  和插件干活的两条路(`plugins.tools.invoke` / `invoke_host`),自己从任务上下文取这次运行的授权,报 `spendErr_notVouched`;
- **点运行即认可**:编辑器的「运行」、定时任务的「立即运行」、亲手点同意的智能体卡,记点的人为当前这一版的担保人 —— 实际只挡
  无人看着的运行(到点、webhook、自动放行);
- **只提醒、不拦**:别人存了一版被定时任务绑着的图,任务主人收到通知、任务上挂「待你确认」,编辑器里提醒改图的人;
- 升级时迁移 `migrate-scheduled-tasks-vouch-for-what-they-run` 给每个任务的主人对它此刻跑的那几版补一条认可。

棘轮:`tests/test_scheduled_runs_need_a_voucher_to_spend.py`(每个节点声明 `spends`、组装根把授权接进闸)。

## 4. 已经对上的地方

盘点不能只列问题,否则读的人会以为整套都在漏:

- **工作区边界是严的**:不是成员一律 404(不泄露存在性),35 张表全部按 `workspace_id` 过滤。
- **不可逆动作有专门的一档**:`external`(公开发布 / 对外写请求 / 本机跑代码),措辞和徽标都不同,
  三档权限模式下 auto 也不放行它 —— 要么规则命中,要么隔离判断者点头。
- **代码执行 fail closed**:`code` 节点只能通过隔离执行器运行,无沙箱时不回落。
- **凭据本身有周期**:`AuthSession` 现在会过期、会自清,服务令牌 30 分钟。
- **worker 通道不走用户身份**:本机 worker 用启动时下发的进程密钥,网页读不到那个文件。

## 5. 剩余差距

- 默认仍是本地单用户部署;远程多用户部署的全部路径需继续用隔离测试验证。
- `credentials` 这个词仍同时出现在 Provider Credential 和插件凭据中;它们的归属已分开,
  但 UI 文案和新文档必须继续明确区分「我的 AI 连接」与「工作区插件秘密」。
- worker key 证明的是卫星进程,不是最终用户;将 external job 放到其他机器前,
  需单独解决该部署的密钥下发与信任范围。

## 6. 这份文档怎么核对

结论都来自可复现的检查,不是通读印象:

- 表的作用域:对 `models.py` 做 AST 扫描,按有没有 `workspace_id` / `user_id` 分类。
- 路由闸门:对 `app/api/routes/*.py` 做 AST 扫描,收集每个路由函数体(含一层本地辅助函数)里
  调用到的 `ensure_*` / `require_*`。**先用正则做过一遍,结论是错的** —— 正则在第一个空行处截断
  函数体,把一批有闸门的路由报成没有。
- §3.1、§3.2 的结论各有一次实跑,输出原样抄在上面。
