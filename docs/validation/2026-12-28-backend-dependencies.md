# 后端依赖与引擎安装核验 · 2026-12-28

在[上一轮全仓升级](2026-12-28-dependencies.md)的提交 `14bb1dce4` 上继续核查。范围包括桌面后端、Cloud、共享格式包、按需安装的语音和分离引擎，以及测试和打包用的 Python 工具。同期[供应商能力核查](2026-12-28-provider-coverage.md)单独列出端点、模型和限制。

## 三个 Python 项目

按项目分别核对运行时和开发组声明、应用实际导入、锁文件与当前可解版本。使用隔离安装的 uv 0.14.0 重新解析，使用仓库环境的 uv 复查。下表按每个项目内的唯一名称计数，包含项目间本地依赖和开发工具。

| 项目 | 直接声明数变化 | 提高版本要求 | 新增直接声明 |
|---|---:|---:|---|
| [桌面后端](../../backend/pyproject.toml) | 38 → 44 | 35 | aiohttp、anyio、ifaddr、mcp-types、pydantic-core、starlette。httpx2 从开发组移动到运行时 |
| [Cloud](../../cloud/pyproject.toml) | 16 → 18 | 15 | botocore、starlette |
| [共享格式包](../../packages/mosael-formats/pyproject.toml) | 2 → 2 | 2 | 无 |

- 共更新 52 处版本要求，新增 8 处直接声明，另有 1 处从开发组调整到运行时。与本次开始时的三个锁文件逐项比较，包名与版本集合均没有变化。上轮已经升级了锁定版本，本轮使直接声明、新环境安装和打包阶段与这些版本一致。
- 主要版本为 FastAPI 0.169.0、Starlette 1.11.2、Pydantic 2.14.4、SQLAlchemy 2.1.10、MCP 2.4.1、Playwright 1.66.1、OpenCV 5.1.0.95、Pillow 13.0.0、NumPy 2.5.5。Cloud 使用 Alembic 1.20.1 和 psycopg 3.3.11。
- 飞书 [lark-oapi 1.10.0 的发行元数据](https://pypi.org/pypi/lark-oapi/1.10.0/json)要求 `websockets>=11,<16`。保留已验证的 15.0.1，未强行覆盖到 [17 系列](https://pypi.org/project/websockets/)。待上游放开后再复验飞书长连接、实时语音和播客。
- 测试及发布配置统一到 [setup-uv v10.4.2](https://github.com/astral-sh/setup-uv/releases/tag/v10.4.2) 的完整提交哈希。测试安装使用 `uv sync --locked` 检查锁文件，后续使用 `uv run --frozen`。发布构建继续使用固定依赖。

## 按需安装的模型引擎

按引擎隔离环境，使 WhisperX 的 Torch 约束与 Qwen 的 Transformers 约束各自生效。安装要求影响新建或重新安装的引擎。没有自动替换已下载的权重或用户的私有虚拟环境。

| 功能 | 新安装要求 | 核查重点 |
|---|---|---|
| 转写 | [FunASR ≥ 1.5.0](https://pypi.org/project/funasr/1.5.0/)、[sherpa-onnx ≥ 2.0.4](https://pypi.org/project/sherpa-onnx/2.0.4/)、[WhisperX ≥ 3.8.6](https://pypi.org/project/whisperx/3.8.6/)、[Qwen-ASR ≥ 0.0.6](https://pypi.org/project/qwen-asr/0.0.6/) | WhisperX 由自身约束选择匹配的 Torch 与 torchaudio |
| 配音与复刻 | [F5-TTS 1.2.1 至 1.3 之前](https://pypi.org/project/f5-tts/1.2.1/)，Qwen-TTS 维持已核验版本 | F5 使用内部接口，因此限定补丁版本范围。Qwen 两个 Base 规格的实测见上一轮报告 |
| 分离 | [audio-separator CPU ≥ 0.49.2](https://pypi.org/project/audio-separator/0.49.2/)、[Demucs ≥ 4.1.0](https://pypi.org/project/demucs/4.1.0/) | 使用提供 `demucs.api` 的版本，Hugging Face 和 Torch 缓存均落在当前引擎目录 |

- 用 Python 3.13.18 检查了 8 组安装要求。在 Apple Silicon、Windows x64 和 Linux x64 目标上可解析。在 Intel Mac 目标上只有 sherpa-onnx 能解析，其他组缺少合适的 PyTorch 发行包。跨平台解析没有覆盖真机驱动或 GPU。
- 独立安装 Demucs 及其依赖共 29 个包，用未训练的 HTDemucs 和合成输入离线走通实际应用的分离进程，得到两条 44.1 kHz 双声道 WAV。该验证只评价处理流程和产物格式。另测 HDemucs 的 LSTM 时遇到 oneDNN 运行错误，禁用后可跑通，未为该独立实验改动全局设置。未用该次实验评价分离音质。
- 在 Homebrew 的 Python 3.14.11 下复现了服务接回失败。[CPython 的 macOS 启动器](https://github.com/python/cpython/blob/3.14/Mac/Tools/pythonw.c)会将启动路径改写到框架内的 Python.app。只允许同版本框架的已验证可执行文件，其余参数仍逐字核对。Homebrew 和 uv Python 3.14.7 分别通过 64 项本地服务回归。

## 审计和验证

三个全新环境使用 CPython 3.14.11，现有项目环境另做一次锁定安装和 `uv pip check`。两个环境组均通过。用 `uv audit --frozen --python-version 3.14` 检查了桌面后端 103 个包、Cloud 60 个包、共享格式包 7 个包。Cloud 和共享格式包未报告已知漏洞。

**仍需跟进 Pillow。** 审计报告 [GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)。核验时 Pillow 13.0.0 仍受影响，公告尚未列修复版本。在桌面与 Cloud 应用代码中未找到直接调用 `ImageMath` 的位置，未排除间接调用。保留该项报告，待修订版本发布后升级并复查。

### 本地复查方式

在每个 Python 项目内执行以下命令。完整桌面测试还使用仓库构建的影片页面、Chromium 和 Docker，测试数据与本机正式环境分离。

```sh
uv lock --check
uv sync --locked
uv pip check
uv run --frozen python -m pytest -q
```

### 综合回归结果

- 桌面后端全量运行收集 13,168 项，通过 13,166 项。两个失败分别为 `SpeechTargetOut` 漏导出和回归测试从非定义模块导入模型表。修正后重跑 22 个测试文件共 499 项全部通过，其中包括两项原失败和 3 项新增语速回归。按 JUnit 类名和用例名核对两份结果，13,171 项不同用例均有通过记录。未将两轮数量直接相加，最后两处导入修正后未重跑其他模块。后端有 pypinyin 弃用警告，Cloud 有 SQLite 日期时间适配器弃用警告。
- 桌面前端 1,077 个测试文件共 7,996 项通过，类型检查和构建通过。更新 MiniMax 控制台地址后，设置、配音和设计规范相关 214 项通过。
- Cloud 443 项、共享格式库 208 项、官网 192 项及发布脚本 30 项通过。官网另在隔离目录完成生产构建。
- 根目录静态检查、接口定义快照、跨模块约束和冲突标记检查通过。未发布新包或部署到线上。
