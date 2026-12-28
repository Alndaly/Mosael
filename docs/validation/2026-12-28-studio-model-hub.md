# AI Studio 模型市场检索与下载验证

2026-12-28 在本机 macOS 使用独立数据目录，直接调用后端 `app.domain.studio_models.hub` 的公开入口。未传入任何模型平台账号或令牌。这里记录的是检索、选包、续传、校验和原地导入。耗时是单次观察，包含人工触发中断的流程，不含引擎安装、首次加载和推理。

## 实测结果

| 来源与模型 | 搜索 | 选定内容 | 结果 |
| --- | ---: | --- | --- |
| [魔搭 Qwen2.5-0.5B-Instruct-GGUF](https://modelscope.cn/models/Qwen/Qwen2.5-0.5B-Instruct-GGUF) | 0.35 秒 | 9 个规格中选 Q2_K，415,182,688 字节 | 4 MiB 处取消，再次下载从断点继续。累计 29.48 秒完成 |
| [Hugging Face 同型号 GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF) | 0.73 秒 | 同名 Q2_K，415,182,688 字节 | 同一断点取消并恢复。累计 54.25 秒完成 |
| [Hugging Face Qwen2.5-0.5B-Instruct-4bit](https://huggingface.co/mlx-community/Qwen2.5-0.5B-Instruct-4bit) | 0.60 秒 | MLX 根目录 9 个文件，289,598,797 字节 | 首次遇到 HTTP 429 后保留 286,814,656 字节。补上限流处理后再次执行，按平台提示等待并自动重试，补齐余下 2,784,141 字节，重试阶段共 60.13 秒 |

两站的 `qwen2.5-0.5b-instruct-q2_k.gguf` 最终 SHA-256 均为 `9ee36184e616dfc76df4f5dd66f908dbde6979524ae36e6cefb67f532f798cb8`。离线检查可识别完整 GGUF 文件和 MLX 目录。再次安装魔搭相同版本时已完成文件校验通过，未重新下载权重。魔搭详情显示 `apache-2.0`。

| 来源 | 锁定的提交 |
| --- | --- |
| 魔搭 GGUF | `4537f71740dd2c56a15ffa12e5fbb9f15095f20c` |
| Hugging Face GGUF | `9217f5db79a29953eb74d5343926648285ec7e67` |
| Hugging Face MLX | `a5339a4131f135d0fdc6a5c8b5bbed2753bbe0f3` |

## 安装流程与边界

1. 调用 `search` 查询公开仓库，默认最多 20 条，每次最多 50 条。通过 `details` 查看锁定版本、作者、许可和可选文件集。许可字段可能为空，使用前仍需查阅原仓库说明。接口参照 [Hugging Face Hub API](https://huggingface.co/docs/hub/api) 和 [魔搭公开检索接口](https://github.com/modelscope/modelscope_hub/blob/main/src/modelscope_hub/_openapi.py)。
2. 选择 GGUF 文件或一组 MLX 权重所在的目录。GGUF 分片只选第一片，后端自动补齐，其余分片及投影、适配器不会单独显示。MLX 只接收标准模型权重、配置、分词器、索引及必要辅助文件，根目录选择值为 `.`。不下载仓库脚本，拒绝声明自定义加载代码的配置。文件完整性检查不能保证引擎支持具体模型架构。
3. `plan` 按入选的提交与文件重新读取元数据，构建只读清单。仅接收官方域名的 HTTPS 下载和跳转。省略无可验证摘要的文件，拒绝不完整分片和可能被截断的[魔搭文件清单](https://github.com/modelscope/modelscope_hub/blob/main/src/modelscope_hub/_legacy_api.py)。单次响应上限为 4 MiB。
4. 将 `download` 指向该安装独占的目录。同一清单重复执行会校验已完成文件并复用同路径、同摘要的半成品。按字节范围继续，若服务器忽略断点则从头写入。校验大小和 SHA-256 或 Git blob ID 后才交付成品。取消、网络中断和限流均可保留进度。提供等待回调时，单次安装最多按[平台限流提示](https://huggingface.co/docs/hub/rate-limits)自动等待 300 秒并重试一次，等待期间可以取消。
5. 已有文件可直接调用 `inspect_local`，传入 GGUF 首片或完整 MLX 目录的绝对路径。只读检查格式、分片、索引和配置，不复制权重。移动原文件后需要重新选择位置。

## 离线回归

在 `backend` 目录运行 `.venv/bin/python -m pytest -q tests/test_studio_model_hub.py`。测试通过模拟平台应答覆盖公开检索、固定版本、文件集、取消与续传、响应范围、服务限流、摘要、磁盘不足、路径冲突、跳转边界和本机导入。测试不依赖远端服务或真实模型。
