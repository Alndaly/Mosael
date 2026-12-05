# 0119 能力目录与渐进披露:搜索、作用域与每轮预算

- 状态：已采纳
- 日期：2026-12-05
- 相关：ADR 0044（工具跟着地点走）、ADR 0112（按需工具）、`domain/agent/tools/capabilities.py`、`agent-sidecar/src/tools.ts`

## 背景

ADR 0112 把桌面 / 浏览器两族从主工具表拿掉，由 sidecar 的 `tool_search` + `run_tool` 按需找。插件那一路又维护了一套
`plugin_tools` + `run_plugin_tool`，两套搜索、两套执行说明、两套「没发出去的工具」计数。工具一多，模型要学两个入口，
代码里也要同步两份规则。

3.0 的连接可能一次报上百个工具。全部塞进工具表会挤占上下文、降低选择准确率；只塞一部分又必须保证剩下的**可发现、可执行**。

## 决定

### 1. 一份能力目录，从工具注册表派生

`domain/agent/tools/capabilities.py` 不保存第二份工具清单。它读 `manifest.all_agent_tool_specs` —— 和本轮工具表同一份注册表、
同一套插件暴露规则（启用、权限、凭据、`agent` 标记、按地点 kit）—— 只把完整定义压成轻卡：

```text
name + 一句话 + 来源 + 连接 + 是否已在工具表 + effects 摘要
```

完整 JSON Schema 只在按名取详情时给。插件工具的长说明、全部入参、某个下拉的可选值仍可继续往下查，但不会在目录列表里重复。

接口：

- `GET /api/agent/capabilities?query=&connection=&limit=`：轻量目录；
- `GET /api/agent/capabilities/{name}`：完整 `ToolSpec`；
- `GET /api/agent/capabilities/{name}/inputs?input=&query=`：插件工具的完整说明 / 全部入参 / 选项。

三者都用这一轮的 service token 认会话，因此作用域仍是「这一处、这一段对话、这个人接到的能力」。

### 2. 模型只看到一个搜索入口

sidecar 生成三个本地工具：

- `capability_search(query | name | input | connection)`：只读；搜索目录或取详情；
- `run_capability(name, arguments)`：执行目录里的任意工具；
- `run_read_capability(name, arguments)`：子智能体专用，目标必须是 `read_only`。

`plugin_tools` / `run_plugin_tool` 已整套移除（见下面「修订 2026-12-05」）：工具登记、`run_plugin_tool` 那张替别的工具开的卡、
确认卡上的 `allow_tool` 间接层都不再存在。插件工具一律按自己的名字直接调、开以自己命名的卡。

`executeSpec` 仍是唯一的执行路径：补工作区、调用 `/api/agent/tools/{name}`、确认 / 选择卡阻塞协议、图片回包都在这一处。

### 3. 每轮预算

插件工具的完整定义最多 `MAX_EXPOSED_PLUGIN_TOOLS`（12）个进入工具表。超出的不丢弃：

- 仍在能力目录里，可搜到、可执行；
- 内置工具的预算仍由 `test_tool_definitions_budget.py` 的固定开销上限守着。

先到先得不是完美策略；它保证的是**不会因为一个连接报了一百个工具就把请求撑爆**，同时不静默失去能力。

### 4. 健康

插件工具经 `run_capability` 执行时走的仍是 `invoke_tool`，所以 `PluginInvocation`（成功 / 失败 / 输出 / 输入）照旧在插件页的
「调用记录」里；新增的目录与搜索不产生第二套审计。内置工具的健康仍由对话时间线里的工具状态承担。

## 后果

- 模型只需要学一个入口；新增动态能力不用再改 sidecar 的候选名单。
- 搜索多一次往返，但只在工具不在当前工具表时发生。
- 插件工具的上限是 12 个；常用工具仍应通过「这段对话调用过 / 当前地点 / 用户点名」进入工具表，而不是每轮都搜。
- 旧的 `plugin_tools` / `run_plugin_tool` 已移除，没有保留别名。

## 修订 2026-12-05：旧元工具整套退场

第一版只是让 sidecar 不再把 `plugin_tools` / `run_plugin_tool` 发给模型，两者仍在后端登记、仍按旧参数认「用过的工具」。
架构体检发现这留下了三处实际问题，于是整套移除：

1. **「用过的工具」认错了入口。** `manifest.turn_of` 只认 `run_plugin_tool(tool=…)`，而模型实际调的是 `run_capability(name=…)`：
   经目录用过的插件工具永远进不了下一轮的工具表，每轮都要重搜。现在认 `capability_search` / `run_capability` /
   `run_read_capability` 的 `name`。
2. **报错把模型指向不存在的工具。** 「找不到这个插件工具」「没有这个入参」两句还在说「用 plugin_tools」，改为 `capability_search`。
3. **入参校验只挂在旧卡上。** 「认不得的入参名当场拒」原来只在 `run_plugin_tool` 的卡里做；挪到直接调用的路由和插件工具卡的
   校验里，开不开卡都先过这一道。

同时补上两处目录能力，替代旧元工具独有的便利：

- 能力卡带 `title`（插件清单里的 `label`，「配音」这类中文名），按它也搜得到；`ToolSpec.title` 不发给模型。
- 按名取详情认三种写法：完整名字、插件里的工具名（`list_workflows` 回的就是它）、工作流路径，回的总是规范的完整名字。

存量数据用一次性迁移 `run-plugin-tool-cards-name-their-tool` 改写：旧卡改成以那个插件工具命名的卡（载荷本来就是那张卡的形状），
会话白名单里残留的两个元工具名去掉。

## 修订 2026-12-05 之二：对外只报实际执行的工具

`run_capability` / `run_read_capability` 只是转手，但工具事件上报的是转手的名字：时间线上一行 `run_capability`，用户读不出这一步
调了什么；子智能体存档同样；后端认「用过哪些工具」也得再从参数里反解一次（上一条修订里 `turn_of` 认 `name` 的那部分就是这个补丁）。

改为**在唯一知道转手语义的地方**解开：sidecar 的 `capabilityCalls.invokedTool` 把转手调用换成被点名的工具与它的 `arguments`，
主循环（`pi.ts`）和子智能体（`subagent.ts`）上报工具事件时都经过它。于是：

- 时间线、子智能体存档、重启恢复用的过程快照记的都是实际工具；桌面和 iOS 不需要任何改动，也不认识这两个名字。
- 确认卡按 `toolCallId` 摆回这一行，与名字无关，不受影响。
- 后端 `turn_of` 只剩认 `capability_search(name=…)` —— 按名字查过说明也算用过；执行过的本来就在时间线上。
- 模型自己的历史（pi 的 messages / `adapter_state`）不经过这里，仍是它真正发出的 `run_capability` 调用。
- 名字记的是模型点的那个写法（可能是插件内部名或工作流路径）；`_plugin_tools` 三种写法都认，不需要在开始事件前解析成规范名。

存量数据用一次性迁移 `migrate-agent-timelines-name-the-invoked-tool` 改写成同一形状（消息时间线、老消息的 `tools`、子智能体存档、
`agent_turn_events` 快照）。
