"""hooks:工作区的规矩 —— 到了一轮里的某个时刻、满足条件,就自动做一件事(ADR 0126 决定 4)。

一条 hook 是 `agent_hooks` 里的一行(见 app/db/model_slices/agent.AgentHook):时刻 + 条件 + 动作。

| 模块 | 管什么 |
| --- | --- |
| `catalog` | 四个时刻、一次触发带的事实(`HookEvent`)、哪几条 hook 认这一次(`hooks_for`) |
| `actions` | 两种动作怎么做:本机命令(无 shell、stdin 进 JSON、退出码 2 = 拦)、起一次工作流运行 |
| `firing` | 一次触发:挨个跑、在时间线上留行、归纳出「拦不拦」和「给模型的附加说明」 |
| `use_cases` | 设置页的增、列、开关、删;本机命令这一行在这里过「人亲手批」那一道 |

**谁在哪个时刻叫它。**

- `turn_start` / `turn_end`:后端自己(`domain/agent/host` 的 `_run_turn_thread`,一轮的准备之后、收尾之前);
- `before_tool` / `after_tool`:sidecar 在每个工具的出口(`agent-sidecar/src/hooks.ts`)经 `POST /api/agent/hooks/fire` 叫 ——
  工具有的在后端跑、有的(子智能体、能力目录)在 sidecar 里跑,出口只有那一处。这一轮哪几个时刻有 hook,sidecar 开轮时问一次,
  没有就不发请求。

hooks 是工作区的规矩,不是界面的:飞书、外部应用(ADR 0125)发起的对话走的是同一条 turn 管线,同样触发。
"""
