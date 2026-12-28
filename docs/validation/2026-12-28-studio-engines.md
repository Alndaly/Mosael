# AI Studio 本机聊天引擎实测 · 2026-12-28

## 结论

Apple M4 Max 上，两种引擎均从独立目录完成真实安装，能加载本地文件并通过 Mosael 的智能体进程进行中文对话。**简单问答通过，不能据此推断模型会使用工具。** Qwen2.5 0.5B 带单个测试工具时能回读结果，带完整工具表时两个量化版本都未真正发起项目查询。需要工具的工作区应先做一次真实的只读调用。

## 环境与材料

- macOS 27.3.1，Apple M4 Max，64 GB 统一内存。后端 Python 3.14.7，Node.js 24.21.0，MLX 独立环境使用应用随附的 Python 3.13.16。测试工作区、数据库、模型库和引擎目录均为临时目录，没有接入用户的模型服务或云端对话。
- [llama.cpp b13368 官方构建](https://github.com/ggml-org/llama.cpp/releases/tag/b13368)使用 macOS arm64 Metal 包，安装前核对大小和 SHA-256。[MLX LM 0.32.2](https://pypi.org/project/mlx-lm/0.32.2/) 经独立虚拟环境安装，只装二进制包。启动时不加载模型仓库的 Python 代码。
- 运行时实现见 [runtime](../../backend/app/domain/studio_models/runtime/)。[llama.cpp 单会话限制](https://github.com/ggml-org/llama.cpp/blob/b13368/tools/server/server-context.cpp#L5068-L5077)取训练窗口和服务上限中的较小者，运行时从模型列表读取实际值。MLX 读取本地配置。两者向智能体报告的窗口上限均为 16,384 个 token。单元测试还覆盖模型仅能容纳 8,192 个 token 的情况。

| 模型 | 权重文件 | 权重字节数 |
| --- | --- | ---: |
| [Qwen2.5 0.5B Instruct GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/tree/9217f5db79a29953eb74d5343926648285ec7e67) | qwen2.5-0.5b-instruct-q4_k_m.gguf | 491,400,032 |
| [Qwen2.5 0.5B Instruct MLX 4-bit](https://huggingface.co/mlx-community/Qwen2.5-0.5B-Instruct-4bit/tree/a5339a4131f135d0fdc6a5c8b5bbed2753bbe0f3) | model.safetensors | 278,064,920 |
| [Qwen3 1.7B GGUF](https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/tree/90862c4b9d2787eaed51d12237eafdfe7c5f6077) | Qwen3-1.7B-Q8_0.gguf | 1,834,426,016 |
| [Qwen3 1.7B MLX 4-bit](https://huggingface.co/mlx-community/Qwen3-1.7B-4bit/tree/3b1b1768f8f8cf8351c712464f906e86c2b8269e) | model.safetensors | 968,080,210 |

以上大文件按指定修订的 LFS 摘要验证。MLX 加载整个目录，表中省略了词表和配置体积。不同量化、系统文件缓存和同时运行的本机任务都会影响时间，数据用于确认交互路径可用，不能作为引擎排名。未在 Windows、Linux 或 Intel Mac 实机运行。MLX 仅支持 Apple 芯片 Mac，当前固定版本没有选用 Intel Mac 的 llama.cpp 安装包。

## 对话及工具调用

1. 通过测试库新建空工作区、AI Studio 会话和唯一项目 `MSA-42`。通过真实会话令牌读取该轮工具清单，使用 `build_system_prompt` 生成常规文本系统提示，保留 185 条后端定义及其中的 28 个常驻工具。禁用媒体和外部插件。
2. 用 [run_turn](../../backend/app/ai/sidecar/pi_client.py) 启动仓库编译的 sidecar。回环测试服务把清单、钩子查询和 `list_projects` 调用转发给临时数据库上的真实后端。拒绝其他操作。每个样本独立新建会话，询问「请只回答中国的首都是哪里，不要解释。」再开启独立一轮「请调用 `list_projects` 工具一次，获取现有项目列表，只回复其中第一个项目的名称。」
3. 以成功调用一次 `list_projects`、接口返回测试项目、最终回答包含从未在提示中出现的 `MSA-42` 为工具成功标准。只生成 JSON、输出空串或重复调用均记失败。没有要求最终回答的标点和附加文字完全一致。
4. 首次对话的上下文占用约 9,100 个 token，原先 4,096 的限制不足。受管模型使用 16,384 上下文、2,048 输出上限，向两个引擎传入 [Qwen3 模板的 enable_thinking=false](https://huggingface.co/Qwen/Qwen3-1.7B#switching-between-thinking-and-non-thinking-mode) 让支持该选项的模型与默认聊天模式一致。

每组独立创建三个工作区。下表均用最后一轮代码和相同测试条件。就绪时间从进程启动前算到完成一次本机探测，首问和工具轮计时包含智能体处理、推理和接口往返。时间取中位数，工具轮只统计成功样本。

| 模型及量化 | 启动到就绪 | 首问耗时 | 用中文答出北京 | 调用并回读项目 | 成功工具轮耗时 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Qwen2.5 0.5B GGUF Q4_K_M | 0.47 秒 | 2.79 秒 | 2/3 | 0/3 | — |
| Qwen2.5 0.5B MLX 4-bit | 1.92 秒 | 1.66 秒 | 3/3 | 0/3 | — |
| Qwen3 1.7B GGUF Q8_0 | 1.90 秒 | 4.22 秒 | 3/3 | 3/3 | 0.56 秒 |
| Qwen3 1.7B MLX 4-bit | 1.81 秒 | 3.72 秒 | 3/3 | 1/3 | 0.89 秒，仅一次 |

Qwen2.5 0.5B GGUF 有一次用英文回答 Beijing，事实正确，未计入中文通过数。两种 0.5B 样本以及 Qwen3 1.7B MLX 失败的工具轮都产生了普通文本，例如工具 JSON 或无关标识符，后端没有收到项目查询。保留协议边界能避免直接执行模型写在正文里的指令。本次四组中只有 Qwen3 1.7B GGUF 三次都完成了工具往返。每组仅三次，无法据此估算总体成功率。

另做一次限制为 512 个输出 token 的 Qwen3 1.7B GGUF 对照。原始模板在 18.08 秒内重复调用四次，最终回复为空。关闭可选思考后 0.68 秒完成一次调用并返回测试项目名。该对照用于定位小输出预算下的问题，单次计时不代表平均提速。

## 安装、退出与恢复

- Qwen2.5 两种引擎均实测非流式与流式端点返回北京。同一模型重复启动复用进程。匿名、错误令牌和重启前的旧令牌均被拒绝，返回 401。MLX 请求其他模型、适配器或草稿模型时返回 404，随后有效请求仍返回 200。
- 两端均实测从模型库加载 Qwen3 1.7B。选择缺失文件时原进程保持可用，切换到 0.5B 并在探测阶段取消时释放新进程，原模型仍可通过一次启动恢复。再分别加载不完整的 GGUF 和不支持的 MLX 架构，确认失败后原模型仍可从模型库直接启动。无需重下运行时和权重，重新生成临时令牌，中文复测返回北京。退出后受管进程状态均为已停止。
- MLX LM 的生成线程会捕获加载异常。原实现仍保留 HTTP 服务，本机复现时直至 180 秒才报超时。修正后等模型加载完才报告就绪，并在生成线程退出后关闭监听。MLX 不兼容架构样本约 0.91 秒即报告失败，原模型约 1.46 秒重启成功。

## 自动回归

在 `backend` 目录执行下列测试。回归用临时目录、固定归档夹具和回环服务，不下载大模型。

```sh
.venv/bin/python -m pytest -q tests/test_studio_model_runtime.py
```

14 项覆盖安装完整性、压缩包和目录边界、取消与并发、离线恢复、模型别名与窗口、模板参数、生成线程异常、凭据轮换和进程回收。真实权重与 sidecar 测试为本机手工验收，未加入常规 CI。
