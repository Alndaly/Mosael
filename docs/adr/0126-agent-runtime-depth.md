# ADR 0126: 智能体的纵深 —— 子智能体选模型、提示缓存、评测与导出、命令与 hooks、编码沙箱、大结果落盘

## Status

Accepted — 2026-12-13。维护者要求把 ADR 0125 第 7 节「不在这一轮做的」七项一起推进、写成一份;同日拍板：

1. **会话回退 / 分支：不做。** 七项里剩下六项;
2. hooks 的动作**本机命令(建时过卡)+ 跑工作流**两种都有(决定 4);
3. 编码沙箱用**副本 + 落回卡**(决定 5);
4. 评测集**本机手动 / 发版前**跑真模型，不进 CI;CI 只测评测框架本身(决定 3)。

修订 ADR 0040(技能可以带参数、可以只给人点名)、ADR 0106(信任目录之外多一种「沙箱里的副本」)。
不修订 ADR 0007:hooks 和沙箱都**不**新增权限档。

## Context

逐项核实的现状(2026-12-13,main = 74f9fd2b7):

1. **子智能体**(`agent-sidecar/src/subagent.ts`):同进程、只读工具、最多 24 步、可后台并发。用的**就是主对话那个模型**,
   `thinkingLevel: "off"` 写死。派 40 次素材分析的调查用主模型的价钱，需要推理的调查又没法开思考。
2. **提示缓存**:sidecar 不传 `cacheRetention`、不传 `sessionId`,全靠 pi-ai 1.7 的缺省(`short`,或环境变量
   `PI_CACHE_RETENTION`)。用量里已经记了 `cache_read_tokens` / `cache_write_tokens`,界面没有说命中多少。
   pi-ai 自带缓存预热的策略函数(`cache-warming.js`),由宿主排时间 —— 没接。连接上有 `ProviderProfile.extra`(JSON)可放设置。
3. **评测与过程导出**:没有评测集;真模型实测靠人手在 `.claude/kimi-test` 里跑一遍。对话没有导出 ——
   一轮做过什么在 `payload.timeline`(收尾时折叠写入)和 `agent_turn_events`(进行中)里，用量在 `provider_usage_events`。
4. **自定义命令与 hooks**:输入框打 `/` 能点名技能(强制用它，见 ADR 0040),这已经是半个「命令」;但技能不收参数，
   也不能声明「只给人点、模型别自己用」。hooks(在一轮的固定时刻自动做点什么)完全没有。
5. **编码沙箱**(`domain/sandbox`):Docker、只跑 Python、不挂任何目录、不联网、15 秒、256 MB —— 给工作流的「代码」节点用的。
   编码(ADR 0125 决定 6)直接在信任目录里改真文件、跑真命令，安全靠前缀授权和卡。没有「放开手脚改、改完再看要不要落回去」的地方。
6. **大结果**(`pi.ts` 的 `guardRunawayTurn` / `fitTurnContext`):超大的工具结果在**发送副本**上按窗口裁掉，模型看不到被裁的部分，
   也没有办法再要回来 —— 一次 `list_jobs` 回 893 KB 的那种，裁完模型只能瞎猜后半段。

## Decision

### 1. 子智能体:模型和思考档由人定，不由模型选

- 新的一项可设默认的能力 `subagent`(`DEFAULTABLE_CAPABILITIES`),在「设置 → AI 对话」里和对话模型并排:
  「子智能体用哪个模型」+「思考档」。没设就用这段对话的模型、思考关(今天的行为)。
- 后端解析成第二份 provider(和 `resolve_chat_provider` 同一个函数，换能力名),随一轮的请求交给 sidecar;
  sidecar 用它建子智能体的 `Agent`。**模型不能在调用时自己挑**:挑贵的是花用户的钱，而用户在派发那一刻看不见。
- 用量照旧按**实际用的那个模型**记，账单上分得开。

### 2. 提示缓存:按连接配置，sidecar 照做

- 连接设置多一项「提示缓存」:`自动`(缺省，跟 pi-ai 的 `short`)、`长`(`long`,约一小时，供应商另收写入费)、`关`(`none`)。
  存在 `ProviderProfile.extra.prompt_cache`,不加列。
- sidecar 每次请求带 `cacheRetention` 和 `sessionId = 会话 id`(OpenAI 系据它做 `prompt_cache_key` 路由，同一段对话命中同一台机器)。
- **预热不做**(pi-ai 的 `cache-warming` 只在「省下的钱 > 5 美分」时发)—— 先把命中率看得见，再看值不值得。
- 用量面板与每轮的用量提示多一个数:缓存命中 = `cache_read / (input + cache_read + cache_write)`。

### 3. 过程导出与评测集

- **导出**:`GET /api/agent/sessions/{id}/export?format=jsonl|markdown`,一段对话一个文件 ——
  消息、每轮的时间线(工具名、参数、结果摘要、耗时)、开过的卡和结局、每轮用量、所用模型。`jsonl` 给机器读(也是评测用例的原料),
  `markdown` 给人读。**不导出** `adapter_state`(那是模型内部格式，可能含被裁掉的大结果)和任何凭据;参数里的路径、内容原样(那是用户自己的数据)。
  界面:对话菜单里「导出」。
- **评测集**(`backend/evals/`,不进 `app/`):
  - 一个用例一个 YAML:准备(一份工作区种子：几条素材、一段时间线、一个信任目录)、一句或几句用户消息、
    期望(调过哪些工具 / 没调哪些、开过哪类卡、最终状态的断言、回答里必须有 / 不能有的话);
  - 卡怎么批写在用例里(全批 / 全拒 / 按工具);
  - 跑法：第 7 步在 `scripts/` 下新建 `agent-eval.py`,`--model <连接:模型> [--cases …]` 起一个隔离后端、逐条跑、出一份报告(通过率、每条的 token 与费用、耗时、失败原因);
  - **真模型跑、要花钱，不进 CI**(维护者拍板);CI 里只跑「评测框架本身」的测试(用假的回合运行时跑两条用例，证明打分逻辑对)。
  - 首批用例从真实问题里来：维护者反复指出过的那几类(整理素材、剪辑改时间线、建工作流、编码改一处跑测试)。

### 4. 自定义命令就是技能;hooks 是一张「时刻 → 动作」表

- **命令 = 技能的两个新字段**(修订 ADR 0040):`arguments`(`/名字 后面那段话`替换正文里的 `$ARGUMENTS`)、
  `invocation: user`(只给人点名，不进模型可见的技能目录)。不新建「命令」这个概念 —— 两套并存迟早要问「该写成哪个」。
  SKILL.md 导入导出照标准字段走(`argument-hint`、`disable-model-invocation`)。
- **hooks**:工作区设置里的一张表，一行 = 一个时刻 + 一个条件 + 一个动作。
  - 时刻：`turn_start`(用户发出消息之后、模型看到之前)、`before_tool`、`after_tool`、`turn_end`;
  - 条件：工具名匹配(`host_edit_file`、`plugin__*`)、对话的出处;
  - 动作(维护者拍板：两种都有):
    - **本机命令**:在某个信任目录里跑一条命令，输入是这一时刻的 JSON(stdin),退出码 2 = 拦下并把 stderr 交给模型
      (和 Claude Code 的约定一致，现成的脚本能直接用)。**建这一行时过一张 `external` 档的卡**,批过之后这条 hook 每次跑不再问 ——
      规则是人亲手定的;改动作就是新的一行、重新过卡;
    - **跑一个工作流**:动作是工作流 id,输入同上;工作流自己的节点照常开卡。
  - `turn_start` 的输出(命令的 stdout / 工作流的输出)作为一段附加说明进这一轮;`before_tool` 能拦;`after_tool`、`turn_end` 只做事、不改结果。
  - 超时 30 秒，超时 = 不拦、记一条失败;hooks 的每次执行在时间线上留一行(谁、用时、结果)。
  - 外部应用(ADR 0125)发起的对话同样触发 —— hooks 是工作区的规矩，不是界面的。

### 5. 可写挂载的编码沙箱:在副本里随便改，改完一张卡落回去

- **副本**:`sandbox_open(path)` 把信任目录里的一个项目拷进 `data_dir/sandboxes/<id>/work`(是 git 仓库就 `git worktree`,
  不是就按文件拷、上限 2 GB),记下拷的那一刻每个文件的哈希。
- **容器**:Docker,副本挂成可写的 `/work`;镜像按项目选(有 `package.json` 用 node、有 `pyproject.toml` / `requirements.txt` 用 python),
  镜像名在设置里可改;CPU / 内存 / 时长上限照现有沙箱的做法;**缺省不联网**,一段对话里可以开一次(一张 `external` 卡,装依赖用)。
- **工具**:`sandbox_open`、`sandbox_run(command)`、`sandbox_diff`、`sandbox_apply`、`sandbox_close`。
  副本在数据目录里，所以 `host_read_file` / `host_grep` / `host_edit_file` 对副本**免卡**(它是这段对话自己的地方);
  `sandbox_run` 在容器里跑、**不过前缀授权也不开卡** —— 碰不到副本之外的任何东西，这正是沙箱的意义。
- **落回**:`sandbox_apply` 开一张 `edit` 档的卡，卡上是整份 diff;批了才写回真目录。写之前逐个文件对哈希：
  拷出来之后真目录里又被改过的文件不覆盖、列出来交给人。
- 和直接在信任目录里改(ADR 0125)并存：小改动直接改，大改、要装依赖、要反复跑测试的进沙箱。技能 `coding` 写清楚怎么选。

### 6. 大结果落盘，模型能回头查

- **在 sidecar 统一做**(所有工具：内置、插件、MCP、子智能体都经过它):一次工具结果超过 **24 000 字**,
  完整的写进 `data_dir/agent-results/<会话>/<调用 id>.txt`,上下文里换成:开头 8 000 字 + 结尾 2 000 字 + 一行
  「完整结果 N 字已存为 `result_id`;用 read_tool_result 按行号或关键词查看」。
- **新工具 `read_tool_result(result_id, offset, limit, pattern)`**(后端登记，`effect="reads"`、`audience="in_app"`,子智能体也拿得到):
  按行读，或按关键词返回命中行和前后几行;一次最多 8 000 字。
- 现有的 `fitTurnContext` 仍在 —— 它管的是「整个请求装不装得下」,这里管的是「单个结果别一次塞进来」。两道闸各管一件事。
- 文件随会话删除(和 Computer Use 回放同一个做法);工具卡上显示「完整结果已存盘(N 字)」,点开能看。

## 推进顺序

| 序 | 内容 | 依赖 | 大小 |
| --- | --- | --- | --- |
| 1 | 决定 6:大结果落盘 + `read_tool_result` ✅ | 无 | 小 |
| 2 | 决定 2:提示缓存按连接配置 + 命中率 ✅ | 无 | 小 |
| 3 | 决定 1:子智能体的模型与思考档 ✅ | 无 | 小 |
| 4 | 决定 3 前半：过程导出 ✅ | 无 | 小 |
| 5 | 决定 4 前半：技能的参数与「只给人点」 ✅ | 无 | 小 |
| 6 | 决定 4 后半:hooks ✅ | 5 | 中 |
| 7 | 决定 3 后半：评测集与跑法 ✅ | 4 | 中 |
| 8 | 决定 5:可写挂载的编码沙箱 ✅ | 无 | 大 |

1–5 互不相干，可以并行;8 最大，最后做。

## 已交付 · 第 1 步(决定 6:大结果落盘)

- **sidecar**:`agent-sidecar/src/spill.ts`。`buildAllTools` 出口给每个工具套一层(内置、插件、经能力目录转手的、子智能体拿到的只读工具都是这一批):
  文字超过 `SPILL_CHARS = 24 000` 字就 `POST /api/agent/tool-results` 存全文，模型看到的换成开头 8 000 字 + 结尾 2 000 字 + 一句英文说明
  (多长、`result_id`、用 `read_tool_result` 翻，别猜也别重跑)。图片块照旧跟在后面;`details` 原样保留、多一个 `spilled: {result_id, chars, lines}`。
  存盘失败就原样给 —— `guardRunawayTurn` 那道闸照旧兜底。
- **后端**:
  - `domain/agent/tool_results.py`:存(`data_dir/agent-results/<会话>/<id>.txt`,单个上限 8 M 字、长度照实报)、按行读、按关键词找
    (不分大小写的字面匹配，命中行前后各两行，不相邻的段之间 `--`,和 `grep -C` 一样)、删。一次交还不超过 8 000 字;
    压成一行的大 JSON 只截这一行并写明 `line N truncated`。
  - `POST /api/agent/tool-results`:存进**凭据所属**的那段对话;登录令牌没有对话 → 403。服务令牌白名单(`core/security`)放行这一条写。
  - 工具 `read_tool_result(result_id, offset, limit, pattern)`:`effect="reads"`、`audience="in_app"`;会话来自凭据，别的对话的 id 读不到
    (回一句 `{error}` 给模型，不是 HTTP 错误)。
  - 删会话时和 Computer Use 回放一起删(`use_cases._clear_session_files`,提交之后才删)。
- **界面**:工具卡的输出区多一行灰字「结果太长：智能体先看了开头和结尾，完整的 N 字已存下，需要时它会翻看」;下面的完整结果照旧。

和决定的出入：决定里写的「点开能看」不需要另做 —— 界面拿到的 `details.data` 本来就是完整的一份。

## 已交付 · 第 2 步(决定 2:提示缓存)

- **设在模型上，不在连接上**(和决定的出入):`ProviderModel.prompt_cache`(`short` / `long` / `none`,留空 = 自动),
  和「推理模型」「看图」「developer 角色」那几格同一个约定、同一条路(`RUNTIME_FIELDS` → `runtime_limits` → 发给 sidecar 的 provider)。
  放进 `ProviderProfile.extra` 要为它单开一条表单和读写路径，而模型行那条路是现成的;同一个网关下的模型缓存行为也可能不同，按模型设更准。
  取值说明在 `backend/app/domain/providers/prompt_cache.py`;迁移 `_migrate_provider_models_choose_a_prompt_cache`(`DATABASE_SCHEMA_VERSION` 64 → 65)。
- **sidecar**:`provider.promptCache` → pi 的 `cacheRetention`;`run_turn` 帧新带 `promptCacheKey`(就是会话 id)→ pi 的 `sessionId`,
  OpenAI 官方端点据此带 `prompt_cache_key`,长档带 `prompt_cache_retention: "24h"`;「关」两样都不带。主对话、轮前压缩、子智能体共用同一个
  `streamFnFor(models, cache)`;手动压缩和一次性补全只带时长、不带路由键(没有下一轮可复用)。调用方自己给了的不覆盖(`withPromptCache`)。
- **直连通道不读这一格**:那八个调用点是一次性请求，没有跨轮复用的前缀 —— 记进 `test_runtime_fields_reach_both_channels` 的「只有 sidecar 用得上」表。
- **命中率**:统计页本来就有(`usage_cache_hit_ratio`);对话轨迹每一轮的开头多一个「命中 N%」,
  分母是提示词总量 input + 缓存读 + 缓存写(和统计页同一个算法)。设置页「模型设置 → 高级」里多一行「提示缓存」。
- 预热(pi-ai 的 `cache-warming`)照决定不做。

## 已交付 · 第 3 步(决定 1:子智能体的模型与思考档)

- **一格「用途」,不是一种能力**(和决定的出入):决定里写的是把 `subagent` 加进 `DEFAULTABLE_CAPABILITIES`。但那份同时是
  `list_provider_models` 工具的能力词汇,而没有哪个模型的能力叫「子智能体」。改成 `domain/providers/defaults.py` 里的
  `DEFAULT_ROLES = {"subagent": "chat"}`:设置页能设默认的格子是 `DEFAULT_SLOTS`(能力 + 用途),用途格按 `model_capability_of`
  挑对应能力的模型。`resolve_default`、设默认的 `PUT` 都按它判。
- **思考档存在默认行上**:`ProviderDefault.thinking_level`(迁移 `_migrate_provider_defaults_remember_a_thinking_level`,
  `DATABASE_SCHEMA_VERSION` 65 → 66)。和模型分开存 —— 可以只设思考档、模型跟随对话。`PUT` 整格覆盖(模型 + 思考档一起写)。
- **没设模型 = 跟随对话**,不是报错:子智能体本来就有现成的答案。那格的模型停用了、连接用不了,也回到跟随对话
  (设置页那一行照常标出「这条连接用不了」)。思考档发不出时 pi 按模型能发的就近取(`clampThinkingLevel`),不会 400。
- **后端**:`domain/agent/subagent_model.choose_subagent_model` 每轮解析一次,随 `run_turn` 帧交给 sidecar(`subagent:
  {provider, model, thinkingLevel}`,供应商描述走和主对话同一个 `_provider_frame`)。
- **sidecar**:第一次派发时才建子智能体的模型(另一个模型要建一次连接;一轮里多半一个都不派),之后复用;建不起来是这次派发的结果,
  主智能体读到原因接着干。子智能体的提示缓存**另起一个路由键**(`<会话>:subagent`)—— 它的前缀和主对话不同,
  混用一个键只会互相挤掉缓存(第 2 步里写的「子智能体共用主对话的路由键」就此改掉)。
- **用量此前根本没记**:子智能体有自己的消息数组,sidecar 只汇总主智能体那份。现在全部子智能体加总成 `subagentUsage`
  随三个终态帧交回(`src/usage.ts` 的 `spentIn`:一次都没调成就没有),后端另记一条 `agent_subagent`,
  记在**实际用的那个模型**上;主轮失败也照记(那几次调用是真的)。
- **界面在「设置 → 智能体 → 子智能体」,不在「AI 对话」供应商页**:先做成了供应商页默认模型里的一格,维护者指出不对 ——
  供应商页回答「这种能力用哪一家的哪个模型、连接怎么配」,这一格回答「智能体派活时怎么做」,和记忆、技能、自动放行同类;
  它和默认模型存在同一张表里只是存储上的事。供应商页因此退回只认能力(`ProviderDefaultsSection` 不知道有「用途」这回事),
  子智能体页是 `SubagentModelSection`:模型(第一项「跟随对话的模型」)+ 思考档两行,思考档的叫法和会话那格共用
  `features/agent/thinkingLevels`。两页共用的「挑一个模型」零件(选项、值的编码、连接坏了的提示)在 `settings/defaultModelChoice`;
  子智能体那格的连接坏了说的是「现在跟随对话」,不是「会报错」。
- **顺带理顺的归属**:飞书机器人从「连接与系统」挪进「智能体」(紧挨「外部应用」)—— 它唯一做的事是在飞书里和智能体对话、批确认卡,
  和「外部应用」同一个问题;「连接与系统」剩下的(能力提供方、网络素材、后端、本机应用)都是这台机器 / 这个宿主的事。
  其余各页盘过一遍,归属成立,不动:连接手机是个人设备(ADR 0115 §5)、我的音色是工作区的内容、能力提供方与网络素材是
  「这件事交给哪一家」而不是模型连接。`settingsSections.test` 钉住这两条新归属。

## 已交付 · 第 4 步(决定 3 前半:过程导出)

- **接口**:`GET /api/agent/sessions/{id}/export?format=markdown|jsonl`,看得见这段对话就导得出(共享来的也行,看不见 404)。
  文件名由后端定:标题(去掉文件系统不认的字符)+ 建的日期;`Content-Disposition` 同时给 ASCII 与 UTF-8 两格,
  CORS 把它放进 `expose_headers`,界面经 `transport.apiFile` 读得到。
- **一份记录、两种写法**(`domain/agent/export/`):`records.session_records` 按发生顺序吐出有类型的记录 —— `session`
  (格式名 `mosael.agent-session/1`、标题、家、模型、思考档、权限档)、`message`(助手消息带 `steps`:思考 / 正文 / 工具,
  子智能体的步骤挂在派它的那一步下面;`usage`:耗时与 token;`billing`:这一轮的几笔账,各记在实际用的模型上)、
  `confirmation`(没挂在任何一步上的卡;挂上了的在那一步的 `confirmation` 里)。`jsonl.py` 一行一条,`markdown.py` 写成一篇。
  加一种格式只在 `FORMATS` 里加一行。
- **不导出**:`adapter_state`、系统提示快照、还在写的草稿、结果的 `details`、卡的判定细节。工具结果只留前 2000 字
  (`RESULT_TEXT_LIMIT`,记下原长)与图片张数;参数原样。时间一律写明 UTC(库里存的是不带时区的 UTC,读的一方不用猜)。
- **界面放在对话那一行的右键菜单里**(`ai-studio/SessionExportMenuItem`),和改名、收进分组、共享、删除同一个位置 ——
  先放进了「会话设置」弹层,维护者提醒注意交互是否合理:设置是这段对话怎么跑,导出是对它做一件事,所以挪了。
  子菜单两项,第二行说给谁用(「给人读的一篇文档」/「给程序读,一行一条记录」),和「移到分组」那个子菜单同一个样子。
  只有智能体对话有;创作会话不是这份格式(`SESSION_KINDS.exportable`)。

## 已交付 · 第 5 步(决定 4 前半:技能的参数与「只给人点」)

- **格式**(`mosael_formats.agent_skill`):`SkillDoc` 多两项 —— `argument_hint`(`argument-hint`,一行、≤200 字)与
  `disable_model_invocation`(`disable-model-invocation`,只认 `true` / `false`,别的写法报错而不是猜)。两个都是 Claude Code
  的标准字段名,导入导出原样互通;此前它们落在「不认识的字段」里原样保留,现在读成字段,文件是唯一的来源,所以不需要迁移。
  `substitute_arguments(body, arguments)` 把正文里的 `$ARGUMENTS` 换成那段话,没给就换成空串(和 Claude Code 一样)。
- **谁能用**:`catalog.Skill.invocation` 是 `auto` / `user`。`user` 的不进系统提示里的技能目录,模型 `use_skill` 它会被拒
  (`skillErr_userOnly`,告诉模型「用户点名时全文会直接附上」);人「/」点名照常挂全文 —— 那正是它的用法。
  `read_skill_file` 不拦:点名之后模型要读它带的文件。
- **参数从哪来**:人「/」点名时,输入框把「去掉技能胶囊之后的正文」算好随消息带上(`skill_arguments`,落进 payload,
  排队那条路和直发共用 `user_prompt`,读的是同一份)—— 只有输入框知道哪一段是胶囊,后端不从 `content` 里反推。
  模型自己用时在 `use_skill(name, arguments)` 里写;目录里有提示的技能那一行末尾写着「(参数:…)」。
- **智能体自己管技能**(ADR 0043):`create_skill` / `update_skill` / `copy_skill` 多两个可选参数 `argument_hint`、
  `invocation`;没给就照旧,和标题、说明、正文同一个规矩。卡上摆的是整份 SKILL.md,改了哪一项一眼看得到。
- **界面**:
  - 「/」菜单每一行:显示名、参数提示(等宽、淡色)、技能名靠右;
  - 选中之后,胶囊后面到文末还没写字时,文末淡淡写着参数提示(ProseMirror 装饰,不进文档、不会被发出去),
    光标在它前面;一写字就消失 —— 和 Claude Code 里 `/命令` 后面那行灰字同一种做法。颜色和输入框的占位文字同一个;
  - 设置 → 智能体 → 技能:只能点名的那一行多一个「仅「/」点名」标签(智能体看不见它,免得人以为「开着却从来不用」);
    编辑表单在正文下面多「参数提示」一栏(说明随正文里有没有 `$ARGUMENTS` 换一句)和「只能我用「/」点名」勾选框;
    只读查看、导入审阅、智能体建技能的卡上,头里同样列出这两项。

## 已交付 · 第 6 步(决定 4 后半:hooks)

- **数据**:`agent_hooks` 一行 = 时刻 + 条件 + 动作(`AgentHook`,新表随启动补建,不需要迁移)。时刻四个
  (`turn_start` / `before_tool` / `after_tool` / `turn_end`);条件是工具名通配(`fnmatch`,只有两个工具时刻存)和对话的
  出处(ADR 0044 的地方种类,空 = 不限);动作是 `command`(命令那一行 + 目录)或 `workflow`(工作流 id,随工作流删除)。
  **动作建好就不改**:接口只有建、开关、删。
- **「建时过卡」落在设置里**:hook 只由人在「设置 → 智能体 → Hooks」里建,智能体没有建 hook 的工具 —— 规则是人亲手定的。
  本机命令那一种填完多一页「批准这条自动运行的本机命令」:命令和目录逐字摆出来、带 `external` 档的标记(和确认卡同一个徽标),
  按「批准并保存」才发请求;后端守的是**谁能批** —— 和批一张 `host_run_command` 卡同一组条件(本机桌面版、部署管理员、
  目录在他的信任目录里,存的是那一刻的真实路径)。每次跑之前再问一遍目录是否仍受信任,不再受信任就记一条失败、不跑。
- **本机命令**(`domain/agent/hooks/actions`):`shlex` 切成 argv、**不经 shell**;没有可执行名白名单(批的就是这一行);
  stdin 是这一时刻的 JSON,字段名照 Claude Code(`hook_event_name`、`tool_name`、`tool_input`、`tool_response`、`prompt`、
  `last_assistant_message`),环境去掉 Mosael 自己和带密钥字样的变量、另给 `CLAUDE_PROJECT_DIR`。退出码 0 = 成功;
  `before_tool` 上 2 = 拦下(stderr 交给模型);别的非零、超过 30 秒、输出超过 1 MB 都是失败、不拦。
- **工作流**:替建它的人起一次运行,入参按开始节点声明的名字给(`hook_input` / `tool_name` / `prompt` / `last_assistant_message`)。
  只有 `turn_start` 等它(最多 30 秒,取「输出」节点的值当附加说明);别的时刻起了就走。工作流**不拦** —— 拦不拦只由命令的退出码说。
- **谁在哪个时刻叫**:
  - `turn_start` / `turn_end`:`host._run_turn_thread` —— 准备之后、交给运行时之前跑 `turn_start`,输出接在**交给运行时的那份**提示后面
    (`<hook_output name="…">`),存下的用户消息不变;这一轮正常答完(没失败、没被停下)才跑 `turn_end`,在落库之前 —— 那几行要进这一轮的时间线;
  - `before_tool` / `after_tool`:sidecar 在工具出口(`agent-sidecar/src/hooks.ts`,和落盘同一处)经 `POST /api/agent/hooks/fire` 叫。
    开轮时 `GET /api/agent/hooks/moments` 问一次这段对话有哪几个时刻的 hook,没有就不发请求。经 `run_capability` 转手的报真正被调的名字和参数;
    拦下 = 这次调用以那句原因报错;问后端本身失败不拦。`after_tool` 报的是工具交回的原样(截到两万字),落盘套在它外面。
    两个路由只认对话进程的凭据(服务令牌白名单里只放行 `fire` 这一条写)。
- **时间线**:每条 hook 的每次执行一行 `{"type": "hook", "hook": {...}}`(`stream.stream_hook_run`),开跑一份 `running`、跑完同一个 `id`
  一份结果,和工具卡同一种快照写法,重启收尾时按 `id` 折叠(`collapse_timeline`)。界面上绑着工具调用的画在那一行工具下面(不把「已处理 · N 步」
  隔断),拦下的自动展开;`turn_end` 那一行排在最后那段正文后面,但归过程、不挤掉答案。轨迹视图多一种 `hook` 事件,导出(第 4 步)里多一种 `hook` 步骤。
- **不做的**:`run_subagent` 本身不在 `buildAllTools` 里,不触发工具 hooks(子智能体内部调的工具照常触发);hook 不并发,一条拦下后面的不再跑。

## 已交付 · 第 7 步(决定 3 后半:评测集与跑法)

- **位置**:`backend/evals/`(不在 `app/`,不随应用发出去),用例在 `backend/evals/cases/*.yaml`,跑法在 `scripts/agent-eval.py`,
  说明在 `backend/evals/README.md`。模块:`case`(用例形状)、`seeding`(准备与收拾)、`runner`(跑一条)、`transcript`(读导出)、
  `scoring`(纯函数打分)、`probes`(量真实状态)、`report`、`launch`(隔离后端)、`http`。
- **用例**:准备(`images` 现做的纯色 PNG、`project` 按顺序摆好时间线、`folder` 临时信任目录里的文件)、`home`(studio / project)、
  几句 `messages`、`approvals`(全批 / 全拒 / 按工具通配)、`expect`(`tools_called` / `tools_not_called` / `cards_opened` /
  `answer_contains` / `answer_excludes` / `state`)、`limits.minutes`。键写错当场报错(`extra="forbid"`)—— 拼错一个键就悄悄少验一项,
  用例会白白通过。`{workspace_id}`、`{sequence_id}`、`{folder}`、`{asset:文件名}` 等占位符在消息和 `state` 里都能用。
- **期望写结果，不写步骤**:`tools_called` 只列不调就不可能做到的那几个;`state` 看真东西 —— 接口里有没有(比解出来的 JSON,
  不受转义影响)、文件里有没有、命令过不过。回答里说「改好了」不算数。
- **过程从导出读**(第 4 步的 JSONL):不另记一份。调过的工具含子智能体那几步;回答 = 最后一个非正文步骤之后的那几段正文
  (和界面上「结果」同一个切法);token、费用、模型用时按消息加总。
- **runner 只走 HTTP**:每条用例一个新工作区(连接归人，新工作区照样用得上),跑完删掉;临时目录登记进部署的「共享给成员的目录」,
  跑完把原来那份清单放回去。对话按 `manual` 权限开，卡一张张到 runner 手上按用例批;「连着两次看到空闲、也没有待批的卡」才算答完
  (回执会紧接着起下一轮)。到点(缺省 10 分钟)停下这一轮、记成没跑完 —— 智能体停在一个问题上等人回答也是这样收场。
- **隔离后端**(`launch`):当前检出的代码、指定的数据目录、空闲端口、按桌面版起、sidecar 先构建一遍。进门拿 `<数据目录>.lock`
  的排他锁(和 kimi-test 的 `start-backend.sh` 同一把)。**不碰密码**:后端就绪后在库里给那个人铸一份登录凭据，跑完撤掉。
- **报告**:`backend/evals/reports/<时间>-<模型>.md`(一张表 + 没过的逐项原因 + 它最后说的话)和同名 `.json`、`.backend.log`,
  不进仓库。退出码：全过 0、有没过的 1、没跑起来 2。发版前跑一遍写进了 RELEASING。
- **首批四条**:按文件名打标签(`organize-assets`)、删时间线第二段(`trim-timeline`)、建「翻译成英文」工作流(`build-workflow`)、
  修 bug 并跑测试(`fix-and-test`)。
- **CI**:`tests/test_agent_evals.py` —— 仓库里的用例都读得出来、写错的用例当场报错、打分逐项判、runner 用假的回合运行时跑两条
  (卡批了就过、卡拒了没过在该没过的那两项上)、到点停下。
- **首次实跑(2026-12-14,kimi-test 的 k3)**:框架从准备到收拾走通四条，但那条 Kimi Code 连接的授权已过期，四条都在第一句就停下。
  报告因此补了「它最后说的」一行 —— 原因直接写在报告里，不用翻日志。重新授权后再跑出第一份基线。

## 已交付 · 第 8 步(决定 5:可写挂载的编码沙箱)

- **领域** `backend/app/domain/coding_sandbox/`:`copies`(副本与基线)、`changes`(diff 与落回)、`container`(Docker)、`images`(挑镜像)、`errors`。
  和 `domain/sandbox`(`run_code`、代码节点)分开:那边是一段 Python、什么都不挂、15 秒;这边是一整个项目、可写的 `/work`。
- **副本**:`data_dir/agent-sandboxes/<会话>/<副本 id>/work`,旁边 `sandbox.json` 记从哪拷的、镜像、联没联网、每个文件的哈希(基线)。
  拷项目里**不被忽略**的普通文件:每一层 `.gitignore` 加几条缺省(`.git/`、`node_modules/`、虚拟环境、各种缓存;匹配用 `pathspec`);
  符号链接不拷(容器里指向没挂进去的位置,本机又会把文件工具带出副本);上限 2 GB / 10 万个文件。同一个目录在同一段对话里开第二次交回同一个副本。
  **和原文不同:不用 `git worktree`** —— worktree 只有提交过的内容(用户没提交的改动落回时会被当成「副本把它改回去了」)、它的 `.git` 是
  指向真仓库的文件(挂进容器就断)、建它要往用户的真仓库里写登记。按文件拷没有这三件事;diff 由我们按基线自己算,也不需要 git。
- **容器**:`docker create` + `start --attach`,跑完按名字 `rm --force`(连子进程一起收掉)。`/work` 绑定挂载可写;根只读、`/tmp` 1 GB 内存盘
  (`HOME` 指过去);和本机用户同一个 uid(Linux 上副本里新建的文件本机删得掉);2 CPU、2 GB、512 个进程;去掉全部 capability、不许提权;
  代理变量清空;**缺省 `--network none`**。一条命令最多 150 秒(sidecar 的工具调用 180 秒到点,留收尾余量)。输出写盘,交回开头 4 000 字 + 结尾 16 000 字。
  第一次用某个镜像时在 `sandbox_open` 里拉。
- **镜像**:有 `package.json` 用 node,其余用 python;缺省 `python:3.14-slim` / `node:24-slim`(slim 而不是 alpine:pip 上带编译扩展的包大多只发
  glibc 的 wheel)。部署设置 `deployment_config.coding_sandbox_images` 只存改过的那几项(迁移补列),「管理 → 引擎 → 编码沙箱」里改,那一节也写着
  这台机器上有没有 Docker。
- **工具**(`app/agent_tools/coding_sandbox.py`,都是 `in_app`):`sandbox_open`(`gate:trusted-paths`)、`sandbox_run` 与 `sandbox_close`
  (新闸 `gate:sandbox-copy`:只动这段对话自己的副本)、`sandbox_diff`(只读)、`sandbox_apply`(`edit` 卡)、`sandbox_allow_network`(`external` 卡)。
  **和原文不同:联网是单独一个工具、一张卡**,批过之后这个副本里 `sandbox_run(network=true)` 不再问、不要网的照样断网 —— 塞进 `sandbox_run`
  的话同一个工具一会儿开卡一会儿不开,`effect` 说不清。
- **工具清单按机器裁**:`@tool(available=...)`(`ToolDefinition.available`),`container.available` 探 `docker info`,找到了记住、没找到记一分钟
  (Docker Desktop 比后端晚开是常事,而清单每轮都要算)。没有 Docker 的机器上这六个工具不进清单。
- **文件工具对副本免卡**:`host_files.ensure_trusted_path(..., also=...)` 多一组这一次额外放行的目录,host 那几个文件工具传
  `copies.work_roots(SESSION_ID)` —— 会话来自凭据,别的对话的副本路径在这里照样「不在信任目录里」。`host_trusted_dirs` 一并列出开着的副本。
  删文件、跑本机命令不放行副本(副本里的删和跑走 `sandbox_run`)。
- **落回**:开卡时算好整份改动放进 payload(`_files`:每个文件的 unified diff、冲突标记、副本里那一份的哈希),卡上逐个文件摊开(前端
  `SandboxApplyPreview`)。批准那一刻:按批的人再判一次真目录还在信任目录里;逐个文件对哈希 —— 开卡之后副本里又改过的不落(`changed_since_card`)、
  真目录里拷出来之后又被改过的不覆盖(`conflicts`);写之前按父目录的真实位置再判一次,真目录里指向外面的符号链接目录不能把写入带出去。
  落了的换基线,下一次 diff 不再列。卡上 diff 超过 40 万字就拒,让模型按 `paths` 分几次。
  这张卡**不设** `always_asks`:信任目录里直接改本来就不开卡,落回比直接改还严就说不通;「本会话始终允许」、放行准则、bypass
  照常对它生效 —— 那是用户自己选的不看,冲突照样不覆盖。
- **副本是谁的**:开卡的校验拿不到会话,所以按 id 找到副本(id 全局唯一)、核对它所在的那段对话归开卡的人;执行时卡上的会话(凭据认出来的)
  还得就是副本所在的那一段。
- **跟着会话走**:删会话在提交之后清掉它的副本(和落盘的工具结果同一处)。
- **技能 `coding`** 写清楚怎么选:改一两处直接改;大改、装依赖、反复跑测试进沙箱。
- **测试**:`tests/test_coding_sandbox.py` —— 拷什么(逐层 .gitignore、缺省规则、链接、可执行位、同目录复用、太大的拒)、diff(依赖不进、冲突)、
  落回(冲突不覆盖、开卡后又改的不落、基线更新、符号链接逃逸)、经工具一整趟(容器换成在副本目录里直接跑的替身 —— 验接线,不验隔离)、
  联网要先批、别的对话够不着、删会话连副本一起删、没有运行时不进清单、`DockerRuntime` 本身(PATH 上放假的 `docker`,
  验探测、拉镜像、`create` 的隔离参数、输出与退出码、按名字删容器);`tests/test_coding_sandbox_images_migration.py` 测加列迁移;
  前端 `SandboxApplyPreview.dom.test.tsx`。
- **没验到的**:真 Docker 上的这条路(`DockerRuntime` 的参数、拉镜像、uid 与只读根的组合)没在本机跑过 —— 本机的 Docker 平时不开,CI 测的是替身。
  第一次在装了 Docker 的机器上用时要实测一遍。

## Consequences

- 子智能体换便宜模型会让调查报告变粗;这是用户自己选的取舍，缺省行为不变。
- hooks 的本机命令一旦批过就不再问 —— 这是唯一一处「批一次、以后自动跑本机命令」的口子，范围是那一行 hook 的那一条命令和那个目录。
- 编码沙箱要求 Docker(和工作流的代码节点一样);没有 Docker 的机器上这组工具不出现在清单里，智能体照旧在信任目录里直接改。
- 大结果落盘后，模型「看到的」和「工具真正返回的」不再一样;卡上标明、模型能查回来，比悄悄裁掉诚实。
