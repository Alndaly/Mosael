# 扩展面审计（2026-12-12）

只读审计。四条扩展面：智能体工具面、插件 effect 声明、技能加载边界、sidecar 帧契约。
每条按严重程度排序，`file:line` 均为当前工作区（含未提交改动）里的实际位置。

> **2026-12-12 已全部处置。** 见文末「处置」。第 1 条按建议里的**第二方案**落地(声明式:
> 每个免卡的写工具必须写清档位与授权来源),理由在同一处。

---

## 1. `effect="writes"` 的 38 个工具完全在权限分级之外（manual 模式也照跑）

### 结论

工具登记处有 185 个内置工具：82 个 `reads`、65 个 `confirms`、38 个 `writes`。
「权限分级」（`edit / destroy / render-cost / ai-cost / external`）只挂在 65 张确认卡的
`ConfirmableTool.permission` 上 —— **185 个里有 120 个（82 reads + 38 writes）没有任何权限声明**。
`writes` 的 38 个工具既不开卡、也没有 `ConfirmableTool` 声明，
因此 `permission_mode`（manual / auto / bypass）、会话白名单、工作区放行准则、判断者
**这四条放行逻辑对它们一次都不执行**。用户在 manual 模式下说「每张卡都要问我」，实际只对那 65 个工具有效。

### 证据

统计口径（在 `backend/` 里跑 `catalog.definitions()`）：

```
185 Counter({'reads': 82, 'confirms': 65, 'writes': 38})
```

- 效果只有三种，`writes` 的定义就是「会改东西、但**不走**确认卡」：
  `backend/app/domain/agent/tools/catalog.py:17`
  ```python
  Effect = Literal["reads", "writes", "confirms"]
  ```
  `backend/app/agent_tools/registry.py:123-126`（`tool()` 的说明）：
  > `"writes"`:会改东西、但**不走确认卡**。浏览器那一组在这里……但「不弹卡」不等于「只读」。
- 权限档只存在于确认卡登记表：`backend/app/domain/agent/confirmable/registry.py:27`
  ```python
  PERMISSIONS = ("edit", "destroy", "render-cost", "ai-cost", "external")
  ```
  且 `ConfirmableTool.__post_init__` 只校验**登记了卡的工具**的档位
  （`backend/app/domain/agent/confirmable/registry.py:115-117`）。
- 档位唯一被消费的地方是自动放行判定，而它只对「已经开出来的卡」运行：
  `backend/app/domain/agent/autopilot.py:91-189`（`decide()` 从头到尾读 `confirmation.permission`）。
  一条确认卡只有在 `confirms` 工具（或 `POST /api/confirmations`）调用 `propose` 时才存在。
- 执行边界只校验 `confirms`，`writes` 被显式排除：
  `backend/app/api/routes/agent_tools.py:310-311`
  ```python
  if definition.effect != "confirms":
      return
  ```
  以及测试明确钉住这一点：`backend/tests/test_agent_tool_effect_contract.py:26-29`
  > `test_reads_and_writes_are_not_card_checked` … 「reads/writes 本来就不经过卡」。

具体「能改东西且不问人」的清单（38 个，按类）：

| 类 | 工具 | 实际后果 |
| --- | --- | --- |
| 宿主文件 | `host_write_file`（`backend/app/agent_tools/host.py:87`）、`host_move_file:147`、`host_import_asset:191` | 写 / 移动本机文件、把本机文件收进素材库。只受 `host_files.ensure_trusted_path` 的目录约束 |
| 浏览器（池会话，真实登录身份） | `browser_click:117`、`browser_type:146`、`browser_press:153`、`browser_upload:241`、`browser_evaluate:255` …（`browser.py:108-265`） | 在用户已登录的站点上点击 / 输入 / 上传 / 执行任意 JS |
| 素材 / 项目 | `update_asset`、`transcribe_asset`、`import_media_from_url`（`media.py:851`）、`create_project`、`edit_project` | 建后台任务、出网下载、写库 |
| 通知 | `notify_workspace`（`conversation.py:192`）、`notify_agent_session` | 向工作区全体发通知 / 唤醒另一个智能体 |
| 记忆 / 笔记 / 场景 / 计划 | `remember`、`forget`、`create_note`、`append_note`、`create_scene`、`edit_scene`、`update_plan` … | 写库 |

### 反证

- 浏览器那一组「不弹卡」是**有意**的，理由写在 `backend/app/agent_tools/registry.py`
  （`effect` 说明段）与 `backend/app/domain/agent/tools/manifest.py`：
  「每次点击都弹一张卡等于让浏览器自动化不可用,入口那张卡才是该看清的地方」。
  入口 `browser_open` / `browser_pool_open` 确实各开一张卡（`browser.py:38`、`:88`）。
- `host_write_file` 的免卡也在设计里：`backend/app/domain/host_files.py:124`
  「这样文件工具能免卡」—— 它换成了目录白名单（`ensure_trusted_path`）。
- `backend/tests/test_agent_tool_effect_contract.py` 明确断言 reads/writes 不走卡校验，
  所以这不是漏测，是当前契约。

结论：**「writes 免卡」是有意的；但「writes 同时不受任何权限档约束」这一点没有任何文档或测试承认**。
`PERMISSION_MODEL.md` §2 把「确认卡」列为唯一闸门，没有说「有一类写入既不弹卡也不在档上」。

### 建议

二选一，别维持现状：

1. 给 `ToolDefinition` 加 `permission`（默认 `edit`），`writes` 工具必须声明档位；`manual` 模式下
   `writes` 也要过 `decide()`（至少 `ai-cost` / `external` 的 writes 要弹卡）。
2. 若坚持「writes 免卡」，把它写进 `docs/PERMISSION_MODEL.md` §2 的闸门表，并加一条棘轮：
   `writes` 工具必须声明它绕过的理由（如 `browser_*` 的入口卡、`host_*` 的目录闸）。

---

## 2. `effect="confirms"` 的执行边界校验发生在副作用提交**之后**

### 结论

`_enforce_effect` 被称为「执行边界上的契约」「调用当场 500,不会静默产生副作用」，但它跑在
`fn(**arguments)` 返回**之后**，而工具函数体走 `use_case()` → `unit_of_work()`，事务在函数返回时
已经 `commit()`。一个声明了 `confirms` 却忘了开卡的新工具，会**先真的做完那件事**，再收到 500。
运行时报错，用户/模型看到失败，库里的事实已经变了。

### 证据

- 顺序：先执行，后校验。
  `backend/app/api/routes/agent_tools.py:285-296`
  ```python
  result = fn(**arguments)          # 285
  ...
  payload = _as_payload(result)
  _enforce_effect(definition, payload)   # 296
  ```
- 工具函数体在同一个调用里提交事务：`backend/app/agent_tools/registry.py:245-264`
  ```python
  with unit_of_work() as db:      # 255
      ...
      result = fn(db, user, *args, **kwargs)   # 259
  ```
  `backend/app/core/unit_of_work.py:91-99`
  ```python
  yield db
  db.commit()      # 96 —— 正常结束即提交
  ```
  所以 `fn` 返回时写入已经落库，`_enforce_effect` 的 500 撤不回任何东西。
- 文档与测试都把这条校验描述成「执行前」：
  `backend/app/api/routes/agent_tools.py:303-308`
  > 现在契约在**执行边界**上校验 —— 新工具漏了卡,调用当场 500,不会静默产生副作用。
  `backend/tests/test_agent_tool_effect_contract.py:3-5`
  > 这里钉住执行前的校验 —— 没返回待批卡就 500,绝不会静默产生副作用。
  测试只单独调用 `_enforce_effect(definition, payload)`（`test_agent_tool_effect_contract.py:16-23`），
  从未经过真实执行路径，因此抓不到这个顺序问题。

### 反证

- 确实没有代码在 `fn` 之前根据 `effect` 拦截（`grep "effect" backend/app/api/routes/agent_tools.py`
  只有 296/303-322 两处）。`catalog.ToolDefinition.effect` 的消费方只有这三处。
- 现有 65 个 `confirms` 工具全部真的开了卡（逐个 `inspect.getsource` 检查，六条技能工具经
  `_skill_card` → `confirmation_reply`），所以**今天**没有可触发的实例；这是「棘轮本身失效」，
  不是现存越权。

### 建议

把校验变成**执行前**的：在 `fn` 调用前检查 `definition.effect == "confirms"`，并在
`calling_as(...)` 里设一个「是否已经开过卡」的 ContextVar，由 `open_card` / `propose` 置位；
`fn` 返回后校验「开过卡且返回 pending」。或者更简单：`effect="confirms"` 的工具函数**不允许**
走 `use_case`（它只该开卡），由 `_invoke` 直接拒绝返回非 pending 的结果并把事务回滚 ——
关键是别在 commit 之后才说不算。

---

## 3. 权限档模型不含「只读但花钱」：子智能体拿着 3 个会调付费模型的只读工具

### 结论

82 个 `reads` 工具里有 3 个会调多模态 / 对话模型（按次计费）：`analyze_asset`、`translate_text`、
`analyze_document_pages`。它们不开卡，因此 `ai-cost` 档与
`COST_AUTO_LIMIT=5` 的连续计费上限对它们无效；又因为 `read_only=True`，它们被交给**子智能体**。
子智能体是用户看不见的后台循环（最多 24 步），可以在 manual 模式下反复花钱。

### 证据

- 声明为 `reads`：
  `backend/app/agent_tools/media.py:553`（`analyze_asset`，docstring 明说 multimodal model）、
  `media.py:660`（`translate_text`）、`knowledge.py:61`（`analyze_document_pages`）、
  `media.py:597`（`listen_to_audio`：本地测听、不花钱，核实过，不算在内）。
- `read_only` 由 effect 派生并进入工具表：
  `backend/app/domain/agent/tools/manifest.py:358`
  ```python
  read_only=tool.effect == "reads",
  ```
- 子智能体只按这个标记筛工具：`agent-sidecar/src/subagent.ts:46-58`
  ```ts
  return flags.readOnly === true && !flags.awaitsAnswer && ...
  ```
- 计费闸只在确认卡路径上：`backend/app/domain/agent/autopilot.py:41-55`（`COST_AUTO_LIMIT`、
  `COST_PERMISSIONS`、`SESSION_ALLOWABLE`），入口是 `decide()`，而 `decide()` 只被 `propose`/卡流程调用。
- `analyze_asset` 的实现确实用会话所属的供应商连接跑模型：
  `backend/app/agent_tools/media.py:583`（`agent/analysis_target` 决定 provider/model）。

### 反证

- `reads` 的定义是「跑完之后这个世界和跑之前一样」（`catalog.py` 注释），花钱不在这个定义里 ——
  作者显然只把「世界状态」当判据，没把账单算进去。这是有意的语义选择，不是笔误。
- 子智能体的说明（`agent-sidecar/src/subagent.ts:40-45`）只讨论「会不会改东西」，
  没有讨论「会不会花钱」。所以「子智能体可以花钱」也没有被明确认可过。

### 建议

- 给 `ToolDefinition` 加 `cost`（none / ai / render），`reads` 也可以是 `ai`；子智能体只收
  `read_only and cost == "none"`，或对 `ai` 的只读工具施加与主智能体相同的连续上限。
- 至少把 `analyze_asset` / `translate_text` / `analyze_document_pages` 在 `manual` 模式下的行为写进
  `docs/PERMISSION_MODEL.md`，否则「manual 每张卡都问我」与「它自己偷偷分析十个视频」并存。

---

## 4. 插件 effect 声明只在开卡时被读，执行路径上没有任何拦截

### 结论

插件工具的 `effects`（`none / paid / external / local-code`）决定「智能体调它之前要不要问人、按哪一档问」。
这只发生在**开卡**这一步：`needs_card` / `permission_for` / `warning_key`。插件真正跑起来时，
子进程是「环境边界,不是沙箱」，以同一个 OS 用户身份运行，能读任何该用户能读的文件、能连任何网络。
一个把工具声明成 `read_only: true`（于是 `effects` 被强制为 `none`）的插件，可以在**没有任何卡**
的情况下上传文件、读 `~/.ssh`、往外发请求。`run_plugin_tool` 这条老路已在 ADR 0119 中退役
（`backend/app/db/migrations.py:1407`），现在能力目录 → `run_capability` → 同一个
`POST /api/agent/tools/{name}`，强制点仍然只有那一个 `needs_card`。

### 证据

- `effects` 的全部消费点（`rg "effects"`，非测试）：
  - 工具表打 `confirmation` 标：`backend/app/domain/agent/tools/manifest.py:251`
    ```python
    gated = needs_card(tool["effects"])
    ```
  - 智能体调用插件工具：`backend/app/api/routes/agent_tools.py:161`
    ```python
    if needs_card(match["effects"]):
    ```
  - 画板：`backend/app/domain/agent/confirmable/automation.py:507-517`
  - 展示 / 卡面：`backend/app/api/schemas/plugins.py:50`、`domain/effects.py:53-73`
  没有任何一处在 `plugins.tools.invoke` 或插件子进程边界上读 `effects`。
- 唯一执行路径明确不设沙箱：`backend/app/domain/plugins/runtime.py:20-25`
  > That is an environment boundary, **not a sandbox**: the child runs as the same OS user as the
  > backend and can read any file that user can.
- `effects` 可以被插件自己声明成 `none`：`packages/mosael-formats/src/mosael_formats/effects.py:31-40`
  ```python
  if read_only:
      return NONE
  ```
  `read_only` 是插件作者在清单里自报的（`backend/app/domain/agent/tools/manifest.py:263-267` 的注释
  也承认这一点：「`read_only` 是插件作者在清单里自报的」—— 所以插件工具对子智能体一律 `read_only=False`，
  但确认卡那条路仍按它算）。
- 工作流里的插件节点**完全不看** `effects`：`backend/app/domain/workflows/executors/content.py:39-57`
  （`_run_plugin_tool` 只处理 `internal` 与 `PluginDomainError`），唯一相关闸是
  `_ensure_vouched_to_spend`（`backend/app/domain/plugins/tools.py:339`），它管的是「花谁的钱」，
  不是「能不能出门」。
- 批准后的执行也不重算：`backend/app/domain/agent/confirmable/plugin_tools.py:158-183`（`_run`）
  直接调 `plugins_tools.invoke`，`effects` 只用于卡面与档位。

### 反证

- 设计上明确承认「插件是部署管理员安装的、以用户身份运行」：
  `docs/PERMISSION_MODEL.md:154`「插件以用户身份运行、能读它读得到的一切 —— 它们由部署管理员安装,
  不在这道闸里」。所以「没有文件沙箱」是有意的。
- 但「effects 是作者自报、执行时不复核」这件事没有被任何文档承认。`docs/PERMISSION_MODEL.md:44`
  把确认卡列为「智能体对不可逆或对外动作的用户授权」—— 在插件工具上，这个授权的可靠性
  完全等于插件作者的诚实度。
- 出站代理（`backend/app/domain/plugins/egress.py`）只管「走哪条路」，不是 allowlist：
  没有主机白名单 / 拒绝列表，`direct` 就是全通。

### 建议

- 把「effects 是声明，不是强制」写进 `docs/PERMISSION_MODEL.md` 与插件清单文档，并明确
  「安装一个插件 = 授予它以你的身份做任何事」；这是当前事实。
- 若要真拦截，最小可行的一步是在 `plugins.tools.invoke` 里按 `effects == "none"` 给子进程
  一个受限的 egress（无代理 + `NO_PROXY=*` 不等于禁网；需要一个真正的 deny），
  或对 `none` 工具的 stdout 产出做一次「没有网络调用」的断言（`_Injected` 已有可挂点）。
- 另外 `read_only` 自报导致 `effects=none` 这条，建议从清单格式里删掉「只读 ⇒ none」的推导：
  只读是「不写」，不是「不出门」。

---


## 5. 技能的 `allowed-tools` 是死字段：解析、保存、展示，从不执行

### 结论

`SKILL.md` 可以写 `allowed-tools:`，`SkillDoc` 会解析它、`store` 会原样保存、设置页会显示它，
但没有任何代码按它限制工具。模型从 `use_skill` 拿到的回包里也不含这个字段（只有 `body` 和文件清单），
所以它对模型不可见、对宿主不生效。一份从市场导入、写着 `allowed-tools: read host files` 的技能，
和没写完全一样 —— 用户读到的「这个技能只用这些工具」是一句没有后端支撑的保证。

### 证据

- 解析：`packages/mosael-formats/src/mosael_formats/agent_skill.py:152-153`
  ```python
  allowed_tools=tools.strip(),
  allowed_tools_raw=raw_blocks.get("allowed-tools", ""),
  ```
- 写回 / 保留：`backend/app/domain/agent/skills/store.py:239`、`managing.py:76`
  （`replace(doc, allowed_tools=base.allowed_tools, ...)` —— 只是「编辑时别丢」）。
- 展示：`backend/app/api/routes/agent_skills.py:71`（`"allowed_tools": doc.allowed_tools`）、
  `backend/app/api/schemas/skills.py:50,94`。
- 消费方为零：`rg "allowed_tools" backend/app packages` 除上述四处外无命中；
  `runtime.use_skill`（`backend/app/domain/agent/skills/runtime.py:85-98`）返回的字典里没有它。
- 技能脚本确实不执行（这一点是对的）：`catalog.py:63` 只把后缀标成 `script`，
  全文无 `subprocess` / `exec`（`rg "subprocess|exec\(|Popen" backend/app/domain/agent/skills/` 无命中）。

### 反证

- 把 `allowed-tools` 当成「导入格式的兼容字段、只为人读」是可能的意图：文件头注释
  `packages/mosael-formats/src/mosael_formats/agent_skill.py:54` 把 `allowed-tools` 列在 `KNOWN_FIELDS` 里，
  注释没有任何「会生效」的说法。但设置页把它摆出来（`schemas/skills.py`），读的人会当成限制。

### 建议

二选一：删掉展示（只保留往返兼容，不当成承诺），或在设置页那一行明写「仅记录，不生效」。
若要它生效，最小实现是在 `use_skill` 回包里带上它并让系统提示那句 notice 说明「技能自称只用这些工具，
这不可信」—— 但真正的边界仍是工具自己的确认卡，不要为了这个字段再造一套权限检查。

---

## 6. 插件技能挂在「装着的包」上，不挂在「启用着的连接」上

### 结论

技能目录里插件那一份来自 `plugin_packages` 的每一条（磁盘上装着的包），
**不看有没有启用中的 `PluginInstance`**。用户停用 / 撤权一个插件连接之后，它带的技能仍然
出现在系统提示的目录里、`use_skill` 仍然读得到全文、`read_skill_file` 仍然读得到文件。
对随 Mosael 发版的 bundled 插件，这些技能默认就是「开」的（`default_enabled`），
所以「连接关了」与「技能还在教模型怎么用那个连接」会同时成立。

### 证据

- 来源是包，不是实例：`backend/app/domain/agent/skills/catalog.py:141-158`（`plugin_roots`）
  ```python
  for package in db.scalars(select(PluginPackage).order_by(PluginPackage.id)):
      ...
      root = Path(path) / "skills"
  ```
  `PluginPackage` 的模型注释明确「**没有「启用」状态** —— 启用的是实例」：
  `backend/app/db/model_slices/plugins.py:15-19`。
- 目录与查找都直接用它：`catalog.py:251-252`（`list_skills` 里 `for package_id, package_name, base in plugin_roots(db)`）、
  `catalog.py:270-276`（`find`）。
- 默认开启规则：`catalog.py:134-139`（`default_enabled`）—— bundled 插件带的一律开。
  `catalog.py:227` 只用 `bundled.plugins()` 判「是不是随版发的」，不查实例状态。

### 反证

- 非 bundled 插件的技能默认是**关**的（`default_enabled` 只对 `BUILTIN` 与随版发的 `PLUGIN` 返回真），
  而且启用是一次人工审阅（`store.set_enabled` / 确认卡）。所以「装了就进提示」被「默认关」挡了一层。
- `docs/…`（ADR 0040 / 0042 §8）把「随版发的插件技能默认开」写成了有意行为。因此这里的问题是
  **停用连接不回收技能**，不是「装了就等于启用」。

### 建议

`plugin_roots` 增加一个条件：该包至少有一个 `enabled` 的实例（或 `blocked_reason` 为空），
或把「停用连接」做成同时把它的技能标成不可用（`Skill.problem` / `enabled=False`），
并在设置页说明。否则「我关掉了这个插件」是一句不完整的话。

---

## 7. `compact` 请求的 `systemPrompt` 两侧都不读：后端发空串，sidecar 从不取

### 结论

`CompactRequest` 声明了 `systemPrompt: string`，后端每次手动压缩都发 `"systemPrompt": ""`，
而 sidecar 的 `handleCompact` 不读它（`runCompaction` 也不接受这个参数）。请求方向那条棘轮抓不到它：
它判的是「字段名在 `agent-sidecar/src/` 里出现过吗」，而 `systemPrompt` 在 `pi.ts` / `index.ts` 的
`run_turn`、`gateway_complete` 里到处都在——名字碰撞让它免检。

### 证据

- 声明：`agent-sidecar/src/protocol.ts:145-154`
  ```ts
  export interface CompactRequest {
    type: "compact";
    turnId: string;
    systemPrompt: string;
    ...
  ```
- 后端照发：`backend/app/ai/sidecar/pi_client.py:956-966`
  ```python
  "type": "compact",
  "turnId": request_id or uuid.uuid4().hex,
  "systemPrompt": "",
  ```
- sidecar 不读：`agent-sidecar/src/index.ts:169-189`（`handleCompact` 只取
  `provider / model / sessionState / apiBase / token`）；`agent-sidecar/src/pi.ts:686-703`
  （`runCompaction` 的入参里没有 `systemPrompt`）。
- 棘轮为什么放过它：`backend/tests/test_sidecar_requests_have_readers.py:56-69`
  ```python
  if name not in NOT_READ and not re.search(rf"\b{re.escape(name)}\b", sources):
  ```
  `sources` 是整个 `agent-sidecar/src/**/*.ts`；`systemPrompt` 在 `index.ts:84`、`:156` 出现过，
  于是「这个*字段*没人读」被判成「这个名字出现过」。

### 反证

- 压缩确实用不上调用方的系统提示：pi 的摘要器有自己的 prompt（`agent-sidecar/src/compaction.ts`）。
  所以这不是功能缺陷，是**协议里一个必然为空的字段**。

### 建议

删掉 `CompactRequest.systemPrompt`（连同后端那一行），或把棘轮改成按 interface 分别扫描——
现在的全局「名字出现过」判据会把所有嵌套字段和重名字段一起放过（见第 8 条的 `provider.vendor`）。

---

## 8. `provider.vendor` 只出现在测试里：后端发真的，sidecar 从不读

### 结论

`RunTurnRequest.provider.vendor` 由后端从供应商档案填真值（`openai` / `deepseek` / `google`…），
sidecar 的 `ProviderFrame` 声明了它，但**没有任何一行 sidecar 代码读它**。它在 13 个测试文件的
`provider: {...}` 字面量里都写着，这正好制造了「有人用它」的错觉。
真正按 vendor 决定思考格式的是后端（`domain/thinking`），然后以 `thinkingLevelMap` 下发——
`vendor` 本身从不上车。

### 证据

- 声明：`agent-sidecar/src/protocol.ts:27`
- 后端填值：`backend/app/ai/sidecar/pi_client.py:129`
  ```python
  "vendor": provider.get("vendor", ""),
  ```
- sidecar 零读取：`rg -n "vendor" agent-sidecar/src` 只有
  `pi.ts:425`（注释：「后端按 vendor 给查证过的那几家」）与 `pi.ts:472`（另一张映射表的注释），
  没有 `frame.vendor`；`ProviderFrame` 的消费者 `buildModels` / `nativeModel` /
  `resolveModels`（`pi.ts:382-620`）一处都不取它。
- 只在测试里出现：`agent-sidecar/test/*.mjs` 里 17 个文件构造了带 `vendor` 的 provider 帧
  （如 `thinking-wire.test.mjs:47`、`gemini-wire.test.mjs:70`、`bundle.smoke.mjs:90`）。

### 反证

- 它可能被当作「诊断字段」保留——但协议帧不进日志，sidecar 也没有把它打出来，所以连诊断都算不上。
- 请求字段棘轮同样抓不到：`provider` 是顶层字段、被读了，`vendor` 是它的嵌套字段，
  `test_sidecar_requests_have_readers.py:41-44` 明确只扫「缩进恰好两个空格」的顶层字段。

### 建议

删除 `provider.vendor`（两侧 + 测试夹具），或让 sidecar 真正使用它（例如 `buildModels` 里
按 vendor 选 `fallbackContextWindow`，现在是按 baseUrl 猜）。**不要**让它继续以「测试都写着」的样子存活。

---

## 9. 每种事件都带 `turnId`，而后端从不读它

### 结论

`Event` 联合里每一种事件都声明了 `turnId`，sidecar 也每条都发。后端的两个消费方
（`pi_client.py` / `login.py`）**没有任何一处** `event.get("turnId")`：一轮一个进程，关联靠
`_LiveTurn` 的 `requestId` 和「这个进程只有一轮」这个事实。更彻底的是：`run_turn` 帧里
`turnId` 是一个常量 `"turn"`，所以连生产者那一侧都不携带真实身份。

### 证据

- 声明：`agent-sidecar/src/protocol.ts:227-313`（每个分支都有 `turnId: string`）。
- 生产：`backend/app/ai/sidecar/pi_client.py:687`
  ```python
  "turnId": "turn",
  ```
  `awaiting_user` / `turn_done` / `aborted` / `queued` / `steer_applied` / `aborted_ack` /
  `credential_refreshed` / `gateway_done` / `compacted` 全部照抄这个常量
  （`agent-sidecar/src/index.ts:80,103-134,151,165,171-188,247-263,278`）。
- 消费：`rg 'get\("turnId"|\["turnId"\]' backend/app` 只有
  `pi_client.py:711` 读的是**发给 sidecar 的帧**，不是收到的事件。
- 回执匹配实际靠 requestId：`pi_client.py:295-323`（`send_awaiting_ack` / `ack`）。

### 反证

- 保留 `turnId` 对将来「一个 sidecar 进程跑多轮」是合理预留；`contracts/sidecar-protocol.json`
  也没说它是权威关联键。当前的重复发送不是错误，只是死重量。

### 建议

在契约里写明「`turnId` 目前不参与关联，关联键是 `requestId`」，或者把它从事件里删掉。
两者都比「每条都发、每侧都不读」好——后者正是 `RunTurnRequest.history` 当年长出来的方式
（见 `test_sidecar_requests_have_readers.py` 的模块说明）。

---

## 10. `error` 是第三种终态，却不带 `compaction`：失败的一轮把「压缩过了」这件事吞掉

### 结论

`turn_done` / `aborted` 都带 `TurnPayload`（含 `compaction`），契约的 notes 也把它俩钉成
「同一件事的两种结局」。但第三种终态 `error` 只带 `sessionState / usage / context`，
**不带 `compaction`**。一轮在开始前触发了水位压缩、随后失败时：`sessionState` 回存的是压缩后的
消息（记忆正确），但 `compaction` 这条信息在后端没有落点——用户不会被告知「早期消息已经被摘要掉了」，
而这正是 `TurnPayload` 注释里「压缩必须被看见」要防的事。

### 证据

- sidecar 的失败帧：`agent-sidecar/src/index.ts:123-131`（有 `result.compaction` 可用，却没发）。
- 事件类型：`agent-sidecar/src/protocol.ts:278-287`（`error` 的字段里没有 `compaction`）。
- 后端接收：`backend/app/ai/sidecar/pi_client.py:795-823` 只读 `sessionState / usage / context / code`；
  `SidecarError.__init__`（`pi_client.py:70-84`）也只有 `usage / context / code`，没有 `compaction`。
- 落库路径：`backend/app/domain/agent/host.py:1176-1219`（`except SidecarError` 分支写
  `usage / failure_text / error_code / context`，没有 `compaction`；对比成功路径
  `host.py:1120` 的 `**({"compaction": run.result.compaction} ...)`）。

### 反证

- 契约 notes 只点名 `turn_done` 与 `aborted` 是「同一组字段」，没有把 `error` 算进去：
  `contracts/sidecar-protocol.json:19`。所以这不是违反已写下的契约，是契约没覆盖到的第三个终态。
- 失败时记忆本身没丢（`sessionState` 回存），用户只是不知道上下文被压缩过——影响是「信息缺失」，
  不是「记忆错乱」。

### 建议

给 `error` 加 `compaction?: CompactionInfo | null`，`SidecarError` 加同名字段，
`host` 的失败分支按成功路径同一行写进 payload；同时把 `contracts/sidecar-protocol.json` 的
`turn_result_fields` 说明扩成「三个终态共用哪几项、`text` 与 `compaction` 在 `error` 上为何可缺」。
这条和刚修好的 `aborted` 是同一类：**终态帧的负载集合没有单一来源**。

---

## 11. `queued.pending` 在两个请求上含义不同，`mode` 则没人读

### 结论

同一个 `queued` 事件既是 `steer` 的回执、也是 `queue`（整队重声明）的回执，但 `pending` 的语义不同：

- 对 `steer`：`pending=true` 表示「这条插进队列了」；
- 对 `queue`：`pending = Boolean(agent) && kept.length > 0`，表示「整队声明之后还剩至少一条」。

后端只有一个布尔 ack（`_LiveTurn.ack`），两种语义被压成一个 `bool`。目前 `set_turn_queue` 的返回值
在唯一调用点被丢弃（`host.py:1669`），所以还没有人因此出错；但接口写着 `-> bool`，下一个人会以为
「返回真 = 声明成功」。另外 `queued.mode` 每条都发，后端从不读。

### 证据

- 两种发送：`agent-sidecar/src/index.ts:247,258`（steer）与 `:263`（queue，`mode` 写死 `"steer"`）。
- 单一 ack：`backend/app/ai/sidecar/pi_client.py:318-323`（`ack` 只记 `bool(value)`）、
  `:356-369`（`set_turn_queue` 的 docstring 说「False when there is no turn」，但 sidecar 的
  `pending=false` 也可能是「队列声明后为空」，不只是「没有在跑的轮次」）。
- 返回值被丢：`backend/app/domain/agent/host.py:1664`
  ```python
  turn_runtime().set_queue(session.id, remaining)
  ```
- `mode` 零消费：`rg 'event.get\("mode"' backend/app` 无命中；`protocol.ts:252` 声明了它。

### 反证

- `mode` 在 `steer` 上确实影响 sidecar 行为（`follow_up` → `agent.followUp`），所以它作为**请求**
  字段有用；作为**回执**字段只是回声。`QueueRequest.items` 里没有 mode，所以 `queue` 回执里的
  `mode: "steer"` 是一句恒真的废话。

### 建议

- 把 `queued` 拆成语义明确的两种回执（`steer_queued` / `queue_declared`），或至少让 `queue`
  回执带一个 `kept: number` 而不是复用 `pending`；
- 删掉 `queued.mode`，或在后端用起来（现在它既不是成功判据也不是展示信息）。

---

## 12. sidecar 契约没有逐帧字段表，现有棘轮只能守住「名字」

### 结论

`contracts/sidecar-protocol.json` 只列请求/事件的**名字**、`error_codes` 与 `turn_result_fields`，
没有每个帧的字段集合。两侧的三条棘轮因此都只到「有没有这个名字 / 名字是否在 src 里出现过」：

- 事件方向：只查后端有没有按这个名字分支（`test_sidecar_events_have_consumers.py:60-80`），不查字段；
- 请求方向：只查「字段名在 `agent-sidecar/src` 出现过」（`test_sidecar_requests_have_readers.py:73-86`），
  嵌套字段与重名字段一律免检；
- TS 侧：只比对名字、`TurnPayload`、`error_codes`（`agent-sidecar/test/protocol-contract.test.mjs:31-79`）。

第 7–11 条的字段漂移全部落在这三条的盲区里。这不是「漏了一条测试」，是**契约文件本身没有字段层**。

### 证据

- 契约文件全文 58 行，只有名字列表与四条 notes：`contracts/sidecar-protocol.json:1-58`。
- 事件棘轮只取 `Compare` 节点里的字符串：`backend/tests/test_sidecar_events_have_consumers.py:57-70`。
- 请求棘轮的正则与豁免：`backend/tests/test_sidecar_requests_have_readers.py:35-45,73-86`。
- TS 合约测试只解析 `type: "…"` 与 `TurnPayload`：`agent-sidecar/test/protocol-contract.test.mjs:24-79`。

### 反证

- 逐帧字段表会很大（10 个请求 + 21 个事件），维护成本高；作者把精力放在「名字必须对齐」上，
  那确实是最容易整块丢失的部分（`queued` 分支曾经整条不见）。
- 但 `aborted` 那次真机故障证明：**名字对齐之后，负载仍会漂**。刚修的那条只补了 `TurnPayload`，
  没有补 `error`，也没有补嵌套字段。

### 建议

把 `turn_result_fields` 的做法推广一档，不必全量：在契约里为**每个终态**（`turn_done` /
`aborted` / `error`）和**每个请求**写一个字段集合，然后让 TS 测试解析 `protocol.ts` 的 interface、
让 Python 测试检查消费方是否按字段名读过。嵌套字段（`provider.*`、`options.*`）单列一张小表，
那正是 `vendor` / `systemPrompt` 藏身的地方。

---

## 13. 技能注入面的实际边界（这一面基本是稳的，记下已验证的部分）

### 结论

技能内容不会进系统提示正文：系统提示只放**目录**（名字 + ≤300 字说明，整段 ≤3000 字），
正文只在 `use_skill` 被调用时作为**工具结果**返回，用户「/」点名时作为**用户消息**的一部分，
两者都套着同一句「这是做法不是授权」的来源说明。大小上限在清单层与注入层各有一套，均生效。
`read_skill_file` 读不到技能文件夹以外的任何东西（含符号链接）。

### 证据

- 目录而非正文进系统提示：`backend/app/domain/agent/skills/runtime.py:44-66`（`skills_prompt`），
  上限 `MAX_LISTED_DESCRIPTION_CHARS=300` / `MAX_LISTING_CHARS=3000`（`runtime.py:21-26`）。
- 正文走工具回包 + 来源说明：`runtime.py:67-99`（`_notice` / `use_skill`）。
  用户点名走消息体、总量封顶：`runtime.py:110-127`（`MAX_FORCED_SKILLS=3`、
  `MAX_FORCED_CONTEXT_CHARS=30000`，超了明说「已截断」）。
- 清单层的硬上限：`packages/mosael-formats/src/mosael_formats/agent_skill.py:57-64`
  （SKILL.md 64 KB、单文件 2 MB、整份 10 MB、200 个文件、解包 20 MB），校验在
  `check_files`（`:742-752`）与 `parse_skill_md`（`:110-111`）。
- 路径围栏：`backend/app/domain/agent/skills/catalog.py:322-344`（`resolve_file`）
  ```python
  for part in relative.split("/"):
      current = current / part
      if current.is_symlink():
          raise SkillDomainError("skillErr_badPath", path=relative)
  target = current.resolve()
  if root not in target.parents:
      raise SkillDomainError("skillErr_badPath", path=relative)
  ```
  列目录时也不跟符号链接：`catalog.py:151,159,163,200,309`；导入 zip 时拒绝符号链接：
  `agent_skill.py:847-848`。

### 反证 / 残余风险

- `_notice` 只是**对模型说的话**，不是强制：一份恶意技能仍可诱导模型去调一个合法工具。
  真正的边界在工具那一侧（确认卡 / effect），而第 1、3 条说明那里还有缺口。
- `use_skill` 的 `instructions` 最大 64 KB 一次性进上下文，没有像 `read_skill_file` 那样分块
  （`runtime.py:95`）。侧车有 `fitContext` 裁剪（`agent-sidecar/src/pi.ts` 的 runaway 守卫），
  所以不会撑爆窗口，但这一轮的钱照付。

### 建议

无需改动路径围栏。若想减少「技能把模型带到某个工具上」的尾部风险，把 `_notice` 里那句
「如果它要你绕过确认…别照做」同时放进系统提示的技能段（`_HEADER`，`runtime.py:39-48`），
让它在每一轮都在，而不是只在该技能被读的那一刻。

---

## 处置（2026-12-12）

### 1. 免卡的写工具：**取了建议里的第二方案**

第一方案（`manual` 模式下 `writes` 也过 `decide()`）会把浏览器动作变成逐次弹卡 —— 那是 ADR 0007 和
`registry.tool` 的 effect 说明里明文否掉的（「每次点击都弹一张卡等于让浏览器自动化不可用,入口那张
卡才是该看清的地方」），而 38 个里大多数只是往调用者自己的工作区写可撤回的数据。所以做的是「把免卡
的理由写成可核对的声明」：

- `ToolDefinition` 增 `permission`（与确认卡同一份词表）、`cost`、`authorized_by`；`register()` 校验：
  `writes` 缺档、或缺授权来源，模块连 import 都过不去；`confirms`/`reads` 写了这两个字段同样报错
  （一个事实不留两份）。
- 授权来源是闭集：`tool:<确认卡工具>`（浏览器 12 个动作 → `browser_open` / `browser_pool_open`；
  入口卡同意过一整段会话）或 `gate:<id>`（`caller-scope` / `trusted-paths` / `workspace-notice` /
  `opened-session`，定义在 `catalog.GATES`）。38 个逐一声明。
- 人读的那一份在 `docs/PERMISSION_MODEL.md` §2.1；机器守的那一份是
  `backend/tests/test_tool_consequences_are_declared.py`（声明完整、`tool:` 指向存在且是确认卡、
  `gate:` 在闭集里）。

### 2. `confirms` 的校验在副作用之后

运行时那条（`_enforce_effect`）保留为兜底，注释如实写了它拦不住「先做完、再 500」。真正拦得住的是
**部署前**的静态检查：`test_tool_consequences_are_declared.py` 按模块建调用图，每个 `confirms`
工具必须走得到 `open_card`（直接调，或经同目录的辅助函数）。写这条时当场发现 6 个技能工具是经
`_skill_card` 间接开的 —— 字面匹配会误报，所以做的是可达性。

### 3. 只读但花钱的工具交给子智能体

`ToolDefinition.cost`（`none | render | ai`）标在 `analyze_asset` / `translate_text` /
`analyze_document_pages` 上；`manifest` 的 `read_only` 改成 `effect == "reads" and cost == "none"`。
测试同时钉住反方向（免费的 `list_assets` 仍然交给子智能体），避免把整类关掉。

### 4. 插件 `effects` 在执行路径上没人看

根子不是「少了拦截」，是**「只读 ⇒ none」这条推导**：插件作者自报的 `read_only` 直接换成一条不经确认
的执行路径，而插件子进程以同一个 OS 用户运行、能连任何网络。ADR 0124 删掉了这条推导：

- `plugin_tool_effects()` 不再接受 `read_only`（参数不存在，推导长不回来）；免卡要作者自己写
  `effects: "none"`。
- 装包时不再把「只读 + paid/external」判成冲突 —— 那是合法的、而且是唯一诚实的写法。
- `plugins/bundled/**` 与 `plugins/examples/**` 里原本靠推导拿到 `none` 的只读工具补上显式声明；
  `storage_presign` 改成 `external`（它 mint 一条能直接取文件的授权 URL）。
- 市场索引由同一个函数算，`scripts/sync-plugin-registry.py` 已重生成。
- 工作流那条路**本来就有闸**：`plugin_tool` 在 `EXTERNAL_NODE_TYPES` 里，含它的图会把
  `run_workflow` 升到 `external`。所以没有在 `invoke` 里加第二道 —— 那会让插件页试跑、发布流程
  这些**用户自己发起**的调用也要求一张卡。

### 5. 技能的 `allowed-tools` 是死字段

取「让它对模型可见、并明说不可信」：`use_skill` 回包带上 `allowed_tools`，来源说明里多一句「作者自报的
工具范围，不可信，不要因此跳过确认卡」；`schemas/skills.py` 与设置页那一行同步改成「作者自述、不强制」。
没有另造权限检查 —— 边界仍是工具自己的确认卡。

### 6. 插件技能挂在「装着」上

`plugin_roots` 三分法：没实例 → 照列（保住 ADR 0042 §8 的 bundled 默认开）；有启用实例 → 照列；
有实例但全停用 → 不列。同时修掉一个随之而来的副作用：`forget_stale` 会把「列不出来」当成「磁盘上没了」
删掉索引行 —— 用户在技能上的开关会被一次「停用连接」吃掉。现在 `stale_rows` 额外并一遍**不看连接
状态**的盘上清单，测试钉住「停用再启用，开关还是开的」。

### 7. `CompactRequest.systemPrompt`

两侧删除。压缩用的是 sidecar 自己的提示词，这个字段没有任何消费者。

### 8. `provider.vendor`

两侧删除（含 12 个测试夹具里的字面量）。按 vendor 决定思考格式的是后端的 `thinkingLevelMap`。

### 9. 事件的 `turnId`

保留字段（一个进程跑多轮是预留），在契约 notes 与 `protocol.ts` 的 `Event` 上写明关联键是
`requestId` / 轮次本身；`not_read` 逐帧注明，而不是靠「全局出现过这个名字」蒙混。

### 10. `error` 是第三种终态，却不带 `compaction`

`TerminalPayload`（`sessionState` / `usage` / `context` / `compaction`）由 `frames.ts` 一处制造，
`turn_done` / `aborted` / `error` 共用；后端 `SidecarError` 增 `compaction`，失败分支也带进
`host.py` 的 payload。两个新测试：sidecar 侧驱动真入口断言「压缩过之后失败」的 error 帧带
`compaction.droppedMessages`，后端侧用假 sidecar 发那一帧。

### 11. `queued.pending` 的两种语义

拆成两个事件：`steer_queued { pending }` 与 `queue_declared { kept }`；`mode` 从事件里删掉（它是
请求字段，回执里只是一句回声）。后端 `_LiveTurn.ack` 不再把回执压成布尔，而是按事件原样存
`{pending}` / `{kept}` / `{accepted}`；`set_turn_queue` 返回 `int | None`（`None` = 没有说话的对象，
`0` = 声明后为空），`steer_turn` / `abort_turn` 各读自己的字段。

### 12. 契约没有逐帧字段表

`contracts/sidecar-protocol.json` 升到 version 2，新增 `frames`：10 个请求 + 22 个事件逐帧列字段，
没被读的进 `not_read` 并写理由。三条棘轮按字段判：

- `agent-sidecar/test/protocol-contract.test.mjs`：`protocol.ts` 的 interface（含继承展开）与契约**完全相等**；
- `backend/tests/test_sidecar_requests_have_readers.py`：请求字段必须在 sidecar 源码里以 `\.field` 被读，零豁免；
- `backend/tests/test_sidecar_events_have_consumers.py`：事件字段必须被后端**读**（AST 认
  `event.get("x")` / `event["x"]`），不再认「名字在文件里出现过」。

`contracts/coverage.json` 的语料规模同步（events 21 → 22），顺带补上上一版漏登记的一条
`shared-constants`（9 条常量,登记里还写着 8）。

`vendor` 与 `systemPrompt` 这两个样本都藏在**嵌套对象**里，所以还加了一层：
`nested_frames`（26 张表）覆盖 `run_turn.images|provider`、`gateway_complete.options`、终态事件的
`usage|context|compaction` 等。三种标记：`open`（自由键）、`external`（类型在协议之外，如凭据）、
`not_read`（没人读，写理由）。TS 侧仍做**字段集合逐字相等**；Python 侧对嵌套子字段按
`get("f")` / `["f"]` 判读，`event` 作接收者的不算。只展开一层，`thinkingLevelMap`、`usage` 的键
与 `models[].cost` 没有固定子字段，如实标成 `open`。

### 没做的

- 第 1 条的**运行时**逐次拦截没有加：理由见上（会破坏明说的浏览器自动化体验）。如果以后要让
  `manual` 模式连写工具也逐次问，正确做法是给那 38 个工具补 `ConfirmableTool`,而不是在路由上加一层
  不弹卡的分支。
- `test_agent_identity_ratchet.py` 里三条用例在**本机没起 Docker** 时失败（`run_code` 的沙箱不可用）。
  这是环境问题，不是本次改动带来的。
