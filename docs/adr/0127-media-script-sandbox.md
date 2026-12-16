# ADR 0127: 受控媒体脚本执行（media_script）

## Status

Accepted — 2026-12-16。Phase 3 同步落地：`media_script` 工具、`external` 确认卡、
Docker 运行时（`domain/media_script/container.py`）与输入快照/输出登记（`domain/media_script/sandbox.py`）。
默认使用内置 `mosael-media-script:py3.14-ffmpeg` 镜像（首次运行由内置 Dockerfile 自动构建）；
可通过部署环境变量 `MOSAEL_MEDIA_SCRIPT_IMAGE` 覆盖。没有 Docker 时工具不出现。

本 ADR 是 Phase 3「可组合执行」的设计边界；同日已落地的本地反馈工具是 `probe_media`、
`preview_frames`、`render_proxy`（见 `docs/design/2026-12-16-agent-harness-optimization.md`）。
本 ADR 本身不改变当前权限模型。

## Context

智能体能用固定工具组合大部分剪辑动作，但长尾媒体需求（批量转码、抽帧分析、复杂 ffmpeg
滤镜图、音频处理、时间线离线检查）仍无法表达。现有执行原语都不适合直接复用：

- `domain.sandbox.run_code` 只能跑 Python stdlib，不挂任何目录，没有 ffmpeg/ffprobe；
- `domain.coding_sandbox` 面向代码项目，挂载的是项目副本，不提供当前项目的只读媒体视图与产物登记；
- `host_run_command` 是宿主命令，依赖信任目录与桌面管理员确认，不具备“当前素材只读挂载 + 隔离输出”的语义；
- 直接放开宿主 shell 会把“生成一段剪片脚本”变成不受控的任意代码执行，且绕过现有确认卡与审计边界。

因此需要一个新的、受限的媒体脚本原语：让模型能把多个已有素材和当前时间线当作输入，写出可复现的
脚本，在隔离环境中运行，把明确声明的输出登记回素材库；所有步骤有审计记录，但不改变现有权限档位。

## Decision

### 1. 独立领域：`domain/media_script`

不把媒体脚本塞进 `coding_sandbox`（项目副本/落回语义）或 `domain/sandbox`（无文件输入的短 Python）。
新领域只负责：收集输入快照、写脚本工作区、调用隔离运行时、登记产物、管理脚本生命周期。

复用底层 Docker 运行时模式，但拥有独立的资源上限和镜像选择；它不读写宿主项目文件。

### 2. 输入快照：显式、只读、最小化

每次执行必须显式指定输入，不存在“默认看到整个数据目录”：

- `asset_ids: list[str]`（最多 20 个）——只能是当前用户可读、当前工作区内的素材；
- 可选 `sequence_id: str` ——渲染计划/时间线快照以只读 JSON 写入 `/input/sequence.json`；
- 输入文件按原始字节复制或硬链接到本次运行的只读目录，挂载为 `/media:ro`；不挂载数据目录、
  素材目录、用户主目录、凭据目录或 Electron host bridge 文件；
- 素材列表、大小、哈希、时间线修订号写入本次运行的 audit 记录；
- 单次输入总量上限（初始 4 GB，超限在开卡前拒绝）；不得跟随符号链接逃逸。

### 3. 隔离运行时

- 镜像：默认是 `mosael-media-script:py3.14-ffmpeg`（`python:3.14-slim` + `ffmpeg`/`ffprobe`，首次运行时由内置 Dockerfile 构建并缓存）；
  可用部署设置 `media_script_image` 替换为自定义镜像。没有可用 Docker 运行时工具不出现在工具表，不假装可用。
- 容器参数：`--network=none`、只读根文件系统、非 root（尽量沿用宿主 uid/gid）、
  CPU/内存/进程数上限、`--cap-drop ALL`、`no-new-privileges`、清空代理变量；
- 只读挂载 `/media` 与 `/input`，只写 `/out`（隔离的临时目录）；输出限制文件数、单文件大小和总大小；
- 超时：默认 120 秒，上限 300 秒；超时/取消会杀掉整个进程组；
- 返回：exit code、截断后的 stdout/stderr（开头 + 结尾）、耗时、输出文件清单；
- 不把任何宿主环境变量（API Key、Cloud token、publish worker key、host bridge token）带进容器。

### 4. 权限与确认：独立的 `external` 卡

`media_script` 是执行代码的动作，沿用 `run_code` 的权限档思路：

- 卡上显示脚本全文摘要（首行、字符数、输入素材数量/名称、是否包含时间线、预计超时），用户批准后才运行；
- 权限档 `external`（不是 `edit`）；不因为脚本只写 `/out` 就当作普通编辑；
- 脚本不能直接修改时间线、素材、插件或宿主文件；如果模型想改时间线，输出只作为参考/新素材，
  修改时间线仍走 `edit_timeline` 确认卡；
- 产物登记：批准运行后，`/out` 中明确列出的媒体文件经现有 `register_file_asset` 入库，
  来源记为生成产物并带脚本哈希；未声明的输出不自动入库；
- 脚本保存/复用（如需要）只保存到当前会话自己的目录，有 SHA-256，执行历史写进会话/任务审计；
  跨会话共享脚本必须经过显式导出/导入，不自动成为系统工具或外部 MCP 工具。

### 5. 审计与清理

- 每次运行记录：会话 id、用户 id、脚本哈希、输入素材 id/哈希、时间线修订、镜像摘要、退出码、
  耗时、输出文件清单、取消/超时状态；不记录凭据；
- 脚本工作区跟随会话生命周期清理（和 `coding_sandbox` / 工具结果落盘同一条规则）；
  删除会话时一并删除；
- 输出 asset 的 `derived_from` 记录输入素材 id，保持现有资产血缘与删除行为一致。

### 6. 不做的

- 不开放宿主 shell，不挂载宿主项目目录，不允许容器访问网络（需要联网的依赖安装不属于本原语）；
- 不允许脚本直接调用 Mosael HTTP API、Electron IPC、host bridge 或发布 worker；
- 不把脚本自动注册成插件工具或对外的 MCP 工具；
- 不做任意长运行的编码代理沙箱复用（那是 `coding_sandbox` 的职责）。

## 实施拆分

1. **运行时与隔离测试**：新增 `domain/media_script` 的 Docker 运行时替身测试、路径/挂载/输出上限、
   超时/取消、无网络和无凭据继承测试；
2. **输入快照与产物登记**：asset/sequence 快照、哈希、`register_file_asset` 接入、审计记录；
3. **确认卡与工具**：`media_script` 工具、`external` 卡、`available()` 门控；
4. **可选脚本保存/复用**：会话级脚本目录、SHA-256、清理；
5. **安全评审**：路径逃逸、符号链接、资源耗尽、网络外泄、提示注入、输出污染；
6. **评测与文档**：加入视频任务评测集，更新 `docs/MCP.md`、权限文档与 CHANGELOG。

## Consequences

- 智能体可以把长尾媒体操作写成可复现脚本，同时保留数据边界和确认门槛；
- 需要维护一个带 ffmpeg 的固定沙箱镜像及其摘要；
- 每次脚本运行多一次确认卡，换取代码执行的可审计性和可回滚产物；
- 现有 `coding_sandbox`、`domain.sandbox` 与 `host_run_command` 的职责保持不变。
