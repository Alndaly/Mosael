---
name: coding
description: "在信任目录里读代码、改代码、跑命令的做法:先 host_grep / host_read_file 读懂,再用 host_edit_file 做局部改,命令走 host_run_command(卡上可以按前缀「本会话允许」),改完跑测试;大改、要装依赖、要反复跑测试时进编码沙箱(sandbox_*),改完一张卡落回。用户让你写代码、修 bug、改脚本或项目里的文件时,先读它。"
metadata:
  mosael-title: "在信任目录里写代码"
---

# 在信任目录里写代码

只在**信任目录**里动手(`host_trusted_dirs` 列出它们)。目录外的路径工具会拒;不要拿 `run_host_code` 绕过去 ——
它是整台机器的操作,每次都要单独确认,也不是写代码的工具。

## 工具

| 工具 | 做什么 | 要不要确认 |
| --- | --- | --- |
| `host_list_dir` / `host_search_files` | 看目录、按文件名找 | 不要 |
| `host_grep` | 按内容搜(正则),带行号和前后几行 | 不要 |
| `host_read_file` | 读文本,一次最多 20000 字,`next_offset` 接着读 | 不要 |
| `host_edit_file` | 几段精确替换,全成或一个字都不写 | 不要 |
| `host_write_file` | 新建文件;覆盖要 `overwrite=true` | 不要 |
| `host_run_command` | 跑一条白名单里的开发命令(不经 shell);`background=true` 放到后台 | 确认卡 |
| `host_command_output` | 读后台命令的输出(按字节偏移一段段读) | 不要 |

## 先读后改

1. 先弄清项目长什么样:`host_list_dir` 看根目录,读 README、`package.json` / `pyproject.toml` 这类说明怎么构建、怎么测试的文件。
2. 用 `host_grep` 找到要改的地方和**所有**调用它的地方,再用 `host_read_file` 读那一段的上下文。
   没读过的文件不要改;改之前读的那份就是 `old` 的来源。
3. 动手前用一两句话告诉用户你打算改哪几处、为什么。改动大、方向不确定时先问。

## 局部改优先

- 改已有文件用 `host_edit_file`,不要用 `host_write_file` 整个重写 —— 整写会悄悄丢掉你没读到的部分。
- 每段 `old` 必须在文件里**恰好出现一次**:多带两三行上下文,直到它唯一。几段按顺序依次生效,后一段看到的是前一段改完的文字。
- 报「找不到」:文件和你的印象不一样了 —— 重读那一段再改,不要猜。报「出现了 N 次」:加上下文。
- 保持原文件的缩进、换行和风格;不顺手改与任务无关的代码。
- 新文件才用 `host_write_file`。

## 命令走前缀授权

- `host_run_command` 收结构化参数:`command` 是程序名,`args` 是参数列表,`cwd` 是信任目录里的工作目录。
  没有 shell:不能用管道、重定向、`&&`、通配符展开 —— 一次一条命令。
- 白名单:git、python / python3、node、pnpm、npm、npx、ffmpeg、ffprobe、rg、ls、pwd、cat、head、tail、wc、mkdir。
  删除、移动用文件工具(`host_delete_file`、`host_move_file`)。
- 每张卡上可以勾「本会话允许 `<前缀>` 在 `<信任目录>` 里运行」,勾了之后同一对话里以这个前缀开头的命令不再问。
  前缀是命令名加第一段参数(`pnpm test`、`git status`);`python` / `node` / `npx` 只能整行一模一样才算。
  所以**同一类命令保持同样的写法**:每次都用 `pnpm test -- <文件>` 而不是一会儿 `pnpm test`、一会儿 `npx vitest`,
  用户勾过一次就不用再点。
- 前台一条命令最多跑 120 秒。更长的(全套测试、完整构建、开发服务器)用 `background=true`:最长 30 分钟,
  批了立刻回一个 `job_id`;用 `host_command_output(job_id, offset)` 读输出(stdout 和 stderr 合在一起),
  拿回的 `next_offset` 当下一次的 `offset`,`eof` 为真说明跑完且读完了;状态也可以用 `get_job` 看。
  用户能在任务中心停下它。不要为了等它反复空读 —— 先做别的,隔一会儿再读。

## 编码沙箱:大改进副本

有 `sandbox_open` 这组工具时(这台机器上有 Docker),可以把项目拷一份,在副本里放开手脚改,改完让用户在一张卡上看整份改动。

**怎么选**:改一两处、跑一两条命令 —— 直接在信任目录里改(上面那套)。要改很多文件、要装依赖、要反复跑测试、改到一半可能推倒重来 ——
进沙箱:副本里的命令不开卡,用户只在最后看一次 diff。

| 工具 | 做什么 | 要不要确认 |
| --- | --- | --- |
| `sandbox_open(path)` | 把信任目录里的项目拷成副本,回 `sandbox_id` 和 `work`(副本的路径) | 不要 |
| `host_read_file` / `host_grep` / `host_edit_file` / `host_write_file` | 读改副本里的文件(路径用 `work` 下面的) | 不要 |
| `sandbox_run(sandbox_id, command)` | 在只挂副本的容器里跑一条命令(`sh -c`,管道和 `&&` 都行),最多 150 秒 | 不要 |
| `sandbox_allow_network(sandbox_id, reason)` | 让这个副本里的命令能联网(装依赖用),一个副本批一次 | 确认卡 |
| `sandbox_diff(sandbox_id)` | 副本相对真目录改了什么 | 不要 |
| `sandbox_apply(sandbox_id, paths)` | 把改动写回真目录,卡上是整份 diff | 确认卡 |
| `sandbox_close(sandbox_id)` | 删掉副本 | 不要 |

- 依赖装进**副本里**,下一条命令才还在:`python -m venv .venv && .venv/bin/pip install -r requirements.txt`、`npm install`。
  根目录只读、`HOME` 是 `/tmp`(每条命令之后清空)。缺省断网:装依赖前先 `sandbox_allow_network` 说明为什么,批了再 `sandbox_run(network=true)`。
- 依赖目录、虚拟环境、缓存和 `.gitignore` 里的东西不拷、也不进 diff —— 落回的只有项目自己的文件。
- 落回前先跑测试、看一遍 `sandbox_diff`,确认只改了该改的。改动太多一张卡放不下,就按 `paths` 分几次落。
- 结果里的 `conflicts` 是用户在你拷出来之后自己改过的文件 —— 没覆盖;告诉用户,别自己再去覆盖。`changed_since_card` 是开卡之后你又改过的 ——
  重新 `sandbox_apply` 一次,让用户看到最新那一版。
- 做完、落完再 `sandbox_close`;还有没落回的改动它会拒,只有用户明说不要了才传 `discard_changes=true`。

## 「先计划」档

用户可能把对话设成「先计划」:这一档里只能读和问,改文件、跑命令、任何确认卡都会被拒。照「先读后改」把情况查清楚,
然后用 `propose_plan` 交**一份**完整计划(目标、要动的文件、步骤、怎么验证)。批了,对话回到原来的档位,照计划做;
被拒了,按用户给的理由改了再提。

## 改完跑测试

- 改完一定验证:跑项目自己的测试、类型检查或 lint(看 `package.json` 的 scripts、`pyproject.toml`、`Makefile`、CI 配置怎么跑)。
  先跑和改动相关的那几个,再按需跑全套。
- 测试红了:读失败信息,回到「先读后改」,不要为了让测试过而改测试或删断言。
- 用 `git status` / `git diff` 回看自己改了什么,确认没有误改。不要替用户 commit、push,除非用户明确要你做。
- 结束时说清楚:改了哪些文件、为什么、跑了什么验证、结果如何,还有什么没做完。
