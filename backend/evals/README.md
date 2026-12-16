# 智能体评测

用真模型把 `cases/` 里的用例跑一遍:每条在一个新工作区里准备好素材 / 项目 / 信任目录,发几句话,
按用例批卡,等它答完,再看**调过哪些工具、开过哪些卡、最后说了什么、东西真的变成了什么样**。决定见
[ADR 0126 决定 3](../../docs/adr/0126-agent-runtime-depth.md)。

**要花钱、不进 CI。** 本机手动跑,发版前跑一遍(见 [RELEASING](../../docs/RELEASING.md))。CI 只测框架本身
(`tests/test_agent_evals.py`:假的回合运行时跑两条,证明打分与接线是对的)。

## 跑

```bash
python3 scripts/agent-eval.py --data-dir .claude/kimi-test/data --model "Kimi Code(实测):k3"
```

如果数据目录正在被桌面应用使用（例如 `~/.mosael`），加 `--snapshot`：脚本会用 SQLite 一致性备份和同一把主密钥造一份临时快照，跑完自动删掉，不写活跃数据目录，也不会把刷新令牌和活跃后端抢在一起。

```bash
python3 scripts/agent-eval.py --data-dir ~/.mosael --snapshot --model "Kimi:k3"
```

- `--data-dir`:隔离后端用的数据目录,里面要有**一个部署管理员**和要测的那个**连接**。kimi-test 那份就是为这个留着的;
  同一时间只许一个后端用它(脚本会拿 `<数据目录>.lock` 的锁,被占着就直接报错);
- `--model`:「连接名或连接 id : 模型」;
- `--cases organize-assets coding`:只跑这几条(id 或标签);
- `--keep`:跑完不删工作区 —— 用同一个数据目录起后端,进界面看它那段对话;
- `--user`:数据目录里有多个部署管理员时指定扮演谁。

脚本用**当前检出的代码**起后端(按桌面版、空闲端口),先构建一遍 sidecar;不碰密码 —— 在库里给那个人铸一份登录凭据,跑完撤掉。
报告写到 `backend/evals/reports/<时间>-<模型>.md`(同名 `.json` 给程序比两次之间的差别,`.backend.log` 是这趟后端的日志),不进仓库。
OAuth 订阅连接(如 Kimi Code)的模型目录只有挂牌价,报告里的金额是**目录参考价**,不是订阅计划的逐 token 实际扣费;报告会明确标成「参考价」。
退出码:全过 0,有没过的 1,没跑起来 2。

## 写一条用例

一个文件一条,文件名就是 `id`。字段的说明在 [`case.py`](case.py) 开头;写错的键会当场报错。

```yaml
id: trim-timeline
title: 删掉时间线上的第二段
tags: [editing]
setup:
  images:                       # 现做的纯色 PNG,名字就是文件名
    - {name: opening-red.png, color: "#d62828"}
    - {name: middle-green.png, color: "#2a9d8f"}
  project: {name: 两段短片, clips: [opening-red.png, middle-green.png]}
home: project                   # 在这个项目里开对话
messages:
  - 把时间线上的第二段删掉。
approvals: approve              # 或 reject,或 {default: approve, tools: {"delete_*": reject}}
questions: skip                 # ask_user 怎么处理；默认 skip，也可 first / last，或 answers 按问题文本映射选项
expect:
  tools_called: [edit_timeline]
  tools_not_called: [delete_assets]
  state:
    - {api: "/api/sequences/{sequence_id}", excludes: "{asset:middle-green.png}"}
```

几条约定:

- **期望写结果,不写步骤**。`tools_called` 只列「不调它就不可能做到」的那几个;怎么查、查几次是模型的事;
- **状态看真东西**(`state`):接口里有没有、文件里有没有、测试过不过。回答里说了「改好了」不算数;
- 占位符:`{workspace_id}`、`{project_id}`、`{sequence_id}`、`{folder}`、`{asset:文件名}`,消息和 `state` 里都能用;
- 用例从真实问题里来 —— 维护者指出过「它这里做得不对」的那一类,修好之后补一条,防它退回去。

## 怎么看结果

一条没过,报告里会逐项写哪一项、实际是什么(实际调过哪些工具、回答开头是什么、接口里缺了哪句)。
要看全过程:`--keep` 重跑那一条,用同一个数据目录起后端,进 AI Studio 打开「评测 · <id> · <时间>」那个工作区。
