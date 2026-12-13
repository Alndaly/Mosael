"""Mosael 的 MCP 服务端(ADR 0125 决定 3 + 4):外部宿主(Claude Code、Codex、脚本)经 MCP 调 Mosael。

给出两层:

- **工具层**:对外清单里的内置工具(domain/agent/tools/exposure),参数 schema 就是登记处那一份;
- **智能体层**:一个 `mosael_agent` 工具,把一件事交给 Mosael 自己的智能体,回它的答复和这一轮做过的事。

调用开出确认卡时,能由宿主那一侧的人点「同意」(MCP elicitation,见 `approval`);点不了的卡留在 Mosael 里等人。

| 模块 | 管什么 |
| --- | --- |
| `transport_http` | `/mcp` 这条 Streamable HTTP 入口:认令牌(只认外部应用的)、托管 SDK 的会话管理器 |
| `auth` | 这一次是谁(`McpCaller`)、把这次调用限定在应用的工作区 |
| `server` | 装配:SDK 的低层 `Server` + 两个处理函数 |
| `tools` | 工具层:对外清单 → MCP 工具,调用走 app/agent_tools/invocation(和 HTTP 通道同一份) |
| `agent` | 智能体层:`mosael_agent` |
| `approval` | 确认卡交给宿主的人决定:两种协议年代(请求中途发 `elicitation/create`,或回 `InputRequiredResult` 让客户端重发) |
| `results` | 我们的结果 → MCP 的 `CallToolResult` |

**领域里不出现 MCP 的类型**:这一层只把 MCP 的请求翻成领域调用,把领域的结果翻回 MCP。
stdio 入口(`mosael mcp`)随命令行一起做(ADR 0125 决定 5),它只是把 stdio 转发到这里。
"""
