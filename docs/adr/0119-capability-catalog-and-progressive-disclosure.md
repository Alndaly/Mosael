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

`plugin_tools` / `run_plugin_tool` 不再发给模型（sidecar 过滤）；旧执行路径本身仍保留给 MCP 直连，不改它的权限语义。

`executeSpec` 仍是唯一的执行路径：补工作区、调用 `/api/agent/tools/{name}`、确认 / 选择卡阻塞协议、图片回包都在这一处。

### 3. 每轮预算

插件工具的完整定义最多 `MAX_EXPOSED_PLUGIN_TOOLS`（12）个进入工具表。超出的不丢弃：

- 仍在能力目录里，可搜到、可执行；
- 计入「未暴露」数量，下一轮 `plugin_tools` 式的说明不再需要；
- 内置工具的预算仍由 `test_tool_definitions_budget.py` 的固定开销上限守着。

先到先得不是完美策略；它保证的是**不会因为一个连接报了一百个工具就把请求撑爆**，同时不静默失去能力。

### 4. 健康

插件工具经 `run_capability` 执行时走的仍是 `invoke_tool`，所以 `PluginInvocation`（成功 / 失败 / 输出 / 输入）照旧在插件页的
「调用记录」里；新增的目录与搜索不产生第二套审计。内置工具的健康仍由对话时间线里的工具状态承担。

## 后果

- 模型只需要学一个入口；新增动态能力不用再改 sidecar 的候选名单。
- 搜索多一次往返，但只在工具不在当前工具表时发生。
- 插件工具的上限是 12 个；常用工具仍应通过「这段对话调用过 / 当前地点 / 用户点名」进入工具表，而不是每轮都搜。
- 旧的 `plugin_tools` / `run_plugin_tool` 不再是模型可见入口，清理它们时不需要保留别名。
