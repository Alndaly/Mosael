# 本机音色复刻选型与回归记录

2026-12-28 · 普通话 · Apple M4 Max，64 GiB，macOS 27.3.1 · 基线 `e1f12713a`

> 后续更新见[双规格复测与依赖核查](2026-12-28-dependencies.md)。0.6B 和 1.7B Base 已可独立安装、选择。本文保留初次选型时的实测数据与判断。

## 结论

**普通话默认保留 F5-TTS v1 Base**。两段参考声下，F5 的短句声纹余弦均值最高，持续合成也最快。新增 **Qwen3-TTS 12Hz 0.6B Base** 作为本机复刻选项。原有的 **1.7B CustomVoice** 继续提供 9 种预置音色。下载其中一款不会使另一款显示已安装。

**移除 Fish Speech S2 Pro 的本地安装、选择和执行入口**。它在这台 Mac 上生成 32 秒短句用了近 144 秒，长句也需要音频时长的 4.55 倍。它能读对测试文本，主要问题是持续合成太慢、进程占用大。这次没有把仍可用的模型仅按发布日期下架。

**为何选择 0.6B**。1.7B Base 的声纹相似度在两轮短句和长句中都更高，尤其是男声长句。0.6B 的权重仓库约 2.52 GB，比 1.7B 的 4.54 GB 小约 45%，实测进程峰值低约 1.96 GiB，两轮短句合并的热运行实时率也低约 11%。考虑普通话用户已有 F5，第二个本机复刻选项优先兼顾速度、体积和多语言覆盖。1.7B Base 仅作对照，未列入安装菜单。

## 官方能力与取舍依据

- [Qwen 官方推理接口](https://github.com/QwenLM/Qwen3-TTS)区分参考音色复刻和预置音色。复刻使用 [0.6B Base](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-Base) 的 `generate_voice_clone`，传入实际波形、采样率和对应原文。对照为 [1.7B Base](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base)。官方列出的十种语言是能力范围，本次真实音频质量评测只覆盖普通话。
- [F5-TTS 权重说明](https://huggingface.co/SWivid/F5-TTS) 和 [Fish S2 Pro 模型说明](https://huggingface.co/fishaudio/s2-pro)用于确认对比对象。下面的数字全部来自本机推理，不能外推至其他显卡、量化版本、云端或流式首包。
- [百炼音色复刻接口](https://help.aliyun.com/zh/model-studio/voice-clone-design-http-api)与[模型下线公告](https://help.aliyun.com/zh/model-studio/model-depreciation)用于核对已有云端路径。保留 CosyVoice，不把云端服务与本机模型混排。本次没有向云端发送参考音频，也没有评估付费接口的音质和延迟。

## 同一组短句

每个模型使用相同的两段参考声、三段文本和一条复读。每组 7 条，计入 120 个目标字。第一条单独计时。热运行总耗时和音频时长均取后 6 条。实时率 RTF 为耗时除以成品时长，低于 1 表示生成速度快于播放速度。

| 本机模型 | 首句含加载（秒） | 热运行耗时 / 音频（秒） | 热 RTF ↓ | 转写错误 ↓ | 声纹余弦均值 ↑ | 子进程峰值 RSS |
|---|---:|---:|---:|---:|---:|---:|
| F5-TTS v1 Base | 10.89 | 28.84 / 35.69 | 0.808 | 0 / 120 | 0.825 | 3.65 GiB |
| Qwen Base 0.6B | 28.05 | 32.57 / 30.48 | 1.068 | 0 / 120 | 0.749 | 3.35 GiB |
| Qwen Base 1.7B | 7.79 | 30.78 / 27.84 | 1.106 | 0 / 120 | 0.755 | 5.31 GiB |
| Fish Speech S2 Pro | 69.04 | 143.74 / 32.00 | 4.492 | 0 / 120 | 0.693 | 19.64 GiB |

首句包含进程启动、导入依赖、加载、初始化、合成和写盘。权重预先备好，未清空系统文件缓存。短句第一轮中 0.6B 先启动，加载阶段开始前已经耗时约 15 秒。为避免用单次冷启动选型，关闭进程再反转两款 Qwen 的顺序。

| 第二轮 | 首句（秒） | 热 RTF | 转写错误 | 声纹余弦均值 | 两轮合并热 RTF |
|---|---:|---:|---:|---:|---:|
| Qwen Base 1.7B | 7.89 | 1.112 | 0 / 120 | 0.783 | 1.109 |
| Qwen Base 0.6B | 5.72 | 0.904 | 0 / 120 | 0.732 | 0.988 |

## 长句补测

每个模型用一条短句预热，然后读带有多音字的路线说明和连续剪辑指令。两段共 88 字。下表排除预热句，使用原始时长计算比值。补测时本机也在跑其他测试，耗时只能用于观察趋势。

| 模型 | 路线耗时 / 音频（秒） | 剪辑耗时 / 音频（秒） | 热 RTF | 转写错误 | 两条声纹余弦均值 |
|---|---:|---:|---:|---:|---:|
| F5-TTS v1 Base | 10.22 / 14.46 | 9.95 / 13.02 | 0.734 | 0 / 88 | 0.873 |
| Qwen Base 0.6B | 13.58 / 10.00 | 12.52 / 12.72 | 1.149 | 0 / 88 | 0.734 |
| Qwen Base 1.7B | 15.02 / 11.60 | 16.86 / 12.88 | 1.302 | 0 / 88 | 0.811 |
| Fish Speech S2 Pro | 62.48 / 14.16 | 59.63 / 12.68 | 4.549 | 0 / 88 | 0.731 |

### 试听观察

抽听了两段参考声、四个模型的两段长句和剪辑短句。男声路线说明的区别较明显。F5 保留了更多示例中的重音和换气，Qwen 0.6B 读得更紧凑，同一段只有 10 秒。Qwen 1.7B 在转弯和施工两句之间保留了更明显的停顿。女声剪辑长句中，F5 在“是否同步”后留白更长，两个 Qwen 版本的两句衔接更快。这是单次样本的听感，不能推广到所有说话人。

另外用仓库内的生成和评分脚本独立复跑了一次 0.6B 长句组。含预热共 100 字，转写无误，两段长句热 RTF 为 1.244。这次用于复核脚本，没有混入上面四款模型的同轮比较。

### 质量指标的边界

- 音频统一解码至 16 kHz 单声道，使用 sherpa-onnx SenseVoice int8 中文模式，关闭逆文本规整。按 Unicode NFKC 和大小写归一化，去除空白与标点，求字符编辑距离。错误率按总编辑数除以总目标字数。识别器可能按上下文纠正发音，零错字不能证明多音字、语调和停顿完全正确。
- 用 FunASR CAM++ 中文模型（`iic/speech_campplus_sv_zh-cn_16k-common`）比较每条成品和对应原声的 192 维归一化说话人向量，取余弦均值。分值范围为 −1 至 1，不能解释为还原百分比或自然度评分。只保存分数，不落盘保存声纹向量。
- 只有一段公开示例男声和一段系统合成女声。未使用用户录音，未做多人盲听或 MOS 评分。没有固定随机种子，重复生成存在波动。长句只有两条，建议结合原始音频试听，尤其关注尾音、节奏和音色漂移。
- 峰值 RSS 用 macOS `getrusage(RUSAGE_CHILDREN)` 采集。该指标不涵盖全部统一内存和 GPU 占用，不能直接用作最低内存要求。

## 应用验证与升级

在独立临时数据目录和数据库中创建工作区、上传合成参考声与原文，使用真实本机解释器和权重。通过应用接口保存默认引擎为 `qwen-clone`，提交 `builtin:clone` 任务，核对实际引擎与资产文件。首次提交至入库 13.23 秒，成品 4.08 秒，17 字转写无误，声纹余弦 0.842。另一次验证保留 F5 为默认值，给临时工作区提供独立的 Qwen 解释器入口，校验真实权重后只在本次任务指定 Qwen。入库用时 9.82 秒，成品 4.16 秒，17 字转写无误，声纹余弦 0.814。两次均复用本机已有的推理依赖，未从空环境执行整套联网安装。计时包含应用调度，与上方工作进程计时分开。没有改动开发版或正式版数据。

- **安装与选择**。在「管理 → 引擎 → 本地语音合成引擎」下载 Qwen3-TTS Base。Base 与 CustomVoice 各有托管目录、解释器和固定版本。安装完成后验证主权重和声码器的 SHA-256，异常文件移至托管目录旁隔离以便重试。界面轮询不重复读取整份权重。
- **复刻与合成**。在「设置 → 我的音色」使用有权使用的 5 至 15 秒清晰人声，核对原文。剪辑配音和语音创作可按任务选择模型。Qwen Base 需要原文，F5 可以自动识别。选择模型后再检查语言、权重和参考资料，字幕整批在入队前校验。常驻进程只缓存模型，每次请求重新读取选中的参考声。Qwen 的非原速输出由合成后处理调速。
- **旧项目回读**。保留原来的任务、音色、音频、数据库路径和已有文件。仅在读取旧的 Fish 部署默认值时回退到 F5，原本未选默认引擎的保持为空。旧项目如果明确指定 Fish，重新生成前提示用户换模型，避免悄悄换声。

## 复现方法

基线使用 `e1f12713a` 的常驻 TTS 进程。F5-TTS 1.1.22 与 Qwen 使用 torch 2.14.1，Fish 使用 torch 2.15.0。Qwen 使用 qwen-tts 0.1.1、transformers 4.57.3、MPS float32。速度设为 1，语言为 Auto。推理和评分均使用本地模型，未计下载或安装耗时。

| Qwen Base | Hugging Face 修订号 | ModelScope 修订号 |
|---|---|---|
| 0.6B | `5d83992436eae1d760afd27aff78a71d676296fc` | `fda1995a3162ad0488393cc366b82ca59c91c08e` |
| 1.7B | `fd4b254389122332181a7c3db7f27e918eec64e3` | `dfb4a462f62f8f831ff0ffabf31189fc9d4344fd` |

[生成脚本](../../scripts/bench/voice_clone.py)包含原文、顺序和短句、长句两组用例。用 POSIX 环境和本机已安装的对应引擎，在仓库根目录运行。准备一个空目录 `$RUN`，将参考音频放在其中。模型和音频不纳入代码仓库。

1. `r2.wav` 使用 F5-TTS 1.1.22 包的 `f5_tts/infer/examples/basic/basic_ref_zh.wav`，时长 6.76 秒。
2. `r3.wav` 使用 macOS 的 Tingting 合成，时长 6.68 秒。系统语音版本可能影响输出。

```sh
say -v Tingting -r 177 -o "$RUN/t3.aiff" '雨过天晴，路旁的树叶上挂着水珠。远处的小船慢慢靠近了码头。'
ffmpeg -i "$RUN/t3.aiff" -ar 24000 -ac 1 -c:a pcm_s16le "$RUN/r3.wav"

python3 scripts/bench/voice_clone.py --engine qwen-clone --python "$QWEN_PYTHON" \
  --model-dir "$BASE_WEIGHTS" --references "$RUN" --output "$RUN/qwen-short"
python3 scripts/bench/voice_clone.py --engine qwen-clone --python "$QWEN_PYTHON" \
  --model-dir "$BASE_WEIGHTS" --references "$RUN" --suite long --output "$RUN/qwen-long"

"$SCORE_PYTHON" scripts/bench/voice_score.py --asr-dir "$SENSEVOICE_DIR" \
  --camp-dir "$CAMPPLUS_DIR" --references "$RUN" "$RUN/qwen-short" "$RUN/qwen-long" \
  > "$RUN/scores.json"
```

`QWEN_PYTHON` 是引擎解释器，`BASE_WEIGHTS` 指向包含 `speech_tokenizer` 的模型目录。比较 F5 时换用 `--engine f5-tts` 和对应解释器、权重目录，需预先缓存 Vocos。复测旧版使用 `git archive e1f12713a backend/app/ai/runtime/workers | tar -x -C "$RUN"` 导出完整工作进程目录，再指定 `--worker "$RUN/backend/app/ai/runtime/workers/tts.py"`。历史 Fish 基线还需要 `--engine fish-speech --source-dir "$FISH_SOURCE"` 及原环境和权重。

[评分脚本](../../scripts/bench/voice_score.py)需要 FFmpeg 和安装了 NumPy、torch、torchaudio、FunASR、sherpa-onnx 的独立解释器。SenseVoice 目录含 `model.int8.onnx` 和 `tokens.txt`，CAM++ 目录含 `campplus_cn_common.bin`。输出保留逐条结果。长句组的汇总转写与声纹包含预热句，重算长句表时仅用 `results[1:]`。
