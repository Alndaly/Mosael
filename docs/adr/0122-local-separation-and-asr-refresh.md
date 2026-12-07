# 0122 — 本机人声分离与转写换代：BS-RoFormer 与 Qwen3-ASR

- 状态：已接受（2026-12-07，维护者「Do both」）
- 日期：2026-12-07
- 相关：ADR 0016（音频分离是一项能力）、ADR 0032（宿主能力与内置提供方）、ADR 0001（重活在子进程）、
  `backend/app/ai/runtime/{separation_models,asr_models}.py`、`backend/app/ai/runtime/workers/{separation,asr}.py`、
  `backend/app/ai/providers/adapters/local/`、`backend/app/domain/{asr,voices/transcription}.py`

## 背景

2026-12-07 把本机跑的模型过了一遍，看哪些已经落后：

| 能力 | 现在 | 上游现状 | 结论 |
|---|---|---|---|
| 人声分离 | htdemucs（2022） | BS-RoFormer / Mel-Band RoFormer 是 MVSEP 排行榜上人声一项的主流，SDR 高出 2–3 dB，伴奏里残留的人声明显更少 | **换** |
| 转写（高精度档） | SenseVoice-Small（2024-07）、WhisperX | Qwen3-ASR（2026-01-29，Apache-2.0）：1.7B 是目前开源转写里最强的一档，0.6B 在精度和速度之间折中；配 Qwen3-ForcedAligner-0.6B 出逐字时间戳 | **加** |
| 转写（轻量档） | sherpa-onnx + SenseVoice int8（239 MB） | 有 Fun-ASR-Nano int8（2025-12-30） | **不换**，理由见下 |
| 降噪 | DeepFilterNet 0.5.6 | 仍是最新；DPDFNet 非商用 | 不动 |
| 本机 TTS | F5 / Fish S2 Pro / Qwen3-TTS | F5（CC-BY-NC）、Fish S2 Pro 都是非商用许可；VoxCPM2、MOSS-TTS 可以以后再评估 | 不在本次范围 |

## 决策

### 1. 分离：新加 `roformer` 引擎，设为默认，demucs 保留作备选

- 运行时用 [`audio-separator`](https://pypi.org/project/audio-separator/)（0.49），模型用它的默认
  `model_bs_roformer_ep_317_sdr_12.9755.ckpt`（BS-RoFormer Viperx-1297）。
  **这是一个双轨模型**：直接输出「人声 / 伴奏」两轨，正好对应契约里的 `vocals` / `background`，
  不用像 htdemucs 那样把鼓、贝斯、其他三轨再加回去。
- 和 demucs 一样跑在**自己的托管 venv** 和自己的 worker 里（`separation_models.ENGINES["roformer"]`），
  权重落在 `数据目录/separation/audio-separator/`。卸载时有一个地方可以整个删掉。
- **默认是靠排序给的，不靠迁移**：`SEPARATION_ADAPTERS` 里 roformer 排第一，而 `capabilities._automatic`
  会取第一个能用的内置提供方。已经点名用 `builtin:demucs` 的人还是用 demucs：那个 id 仍然有效，所以**不需要迁移，也不需要兼容分支**。
- 一个 worker 对应一个引擎（`workers/separation_roformer.py`），不在同一个文件里按引擎分叉：两个库的接口毫无共同之处
  （demucs 交回张量，audio-separator 交回文件），塞进一个文件只会多出一层 if。错误协议照旧
  （结果文件里写 `{"error": {"key", "params"}}`），文案 key 两边共用。

### 2. 转写：新加 `qwen3-asr` 引擎，分 0.6B / 1.7B 两档

- 运行时用官方的 [`qwen-asr`](https://pypi.org/project/qwen-asr/) 包（transformers 后端），放在自己的托管 venv 里：
  它钉了 `transformers==4.57.6`，和别的引擎放在一起一定会冲突。
- 目录里有两个条目：`qwen3-asr-0.6b`、`qwen3-asr-1.7b`。各自拉**自己的识别权重 + 同一份对齐器**
  （`Qwen/Qwen3-ForcedAligner-0.6B`）。对齐器是两档共用的子模型，所以**删其中一档时不能删掉另一档还在用的对齐器**
  （`asr_models.remove` 里会排除别的已装条目也列着的子模型）。
- **时间戳来自强制对齐器**：识别器只给文本，对齐器按词或按字给出起止时间。`qwen-asr` 会自己切块（不带对齐时每块最长 20 分钟，带对齐时 3 分钟），
  并把各块的结果合回去。worker 再按句末标点和停顿把这些逐字时间切成分段，形状和别的引擎交回的一样（`segments[].words[]`）。
- 语种：契约里用的是 ISO 代码（`zh`、`en`……），Qwen3-ASR 要的是英文全名（`Chinese`、`English`……）。
  映射表放在 worker 里；没在表里的语种交给模型自己检测。
- 设备：有 CUDA 就用 CUDA（bf16），Apple 芯片用 MPS（fp16），其余用 CPU（fp32）。
- 权重**由 worker 下**，方式和 whisperx 一样（HF 缓存），**但模型源要跟着走**：请求里带一份按顺序试的源名单
  `hf_endpoints`（配的源在前、官方源在后），worker 先看本地，没有再按名单 `snapshot_download(endpoint=…)`，然后从本地路径加载。
  不跟着模型源走的话，默认源是 hf-mirror 的那部分用户永远下不下来；官方源排在最后，是因为反过来的情形也实测到了：
  经代理出去时 hf-mirror 会 308 跳回 huggingface.co，而 huggingface_hub 的元数据请求不跟跨域跳转。
- **一个引擎有好几档权重，这件事不再只有 whisperx 一家**：此前 `domain/asr.whisper_model_size` 是专门给 whisperx 写的。
  这次把它换成一条通用的路：`asr_models.entry_for_transcribe(engine, model_id)` 选出这次用哪个目录条目
  （点名的条目属于这个引擎就用它；否则用这个引擎的默认档），**转写请求里引擎相关的字段一律从这个条目的 `request` 抄过去**。
  whisperx 的 `whisper_model`、qwen3-asr 的 `qwen_model`/`aligner_model` 都这样传，预热和转写读的是同一份。
- 排序：`LOCAL_ENGINES` 里 qwen3-asr 排第一。装好它的人默认就用它；没装的人行为不变（没装的引擎没有运行环境，不会被自动选中）。

### 3. 轻量档不换成 Fun-ASR-Nano

我们最初的建议是把 sherpa-onnx 上的 SenseVoice 换成 Fun-ASR-Nano。核对了上游实际的包之后，决定不换：

- `sherpa-onnx-funasr-nano-int8-2025-12-30` 一共约 **1.0 GB**（embedding 156 MB + encoder 238 MB + llm 600 MB +
  分词器 16 MB），是现在 239 MB 的四倍多；
- 它是 encoder + 0.6B LLM 解码，CPU 上的速度和「轻、快」这一档存在的理由正好相反；
- 识别结果带不带逐字时间戳，本次没有验证。而转写面板靠的就是时间轴。

需要更高精度的人，现在有 Qwen3-ASR 这一档可选，所以轻量档就不必再往精度上挤。sherpa-onnx 2.0 还支持 Qwen3-ASR 的 ONNX 导出，
但那条路没有对齐器、拿不到时间戳，**也不采用**。

## 后果

- 新装的机器第一次做人声分离时，会装 roformer 的运行环境并下载约 640 MB 权重；已经装过 demucs 的人，第一次使用时也会装一份新环境。
  这是有意的：默认就该用更好的那一个。
- 转写多了两档可选、可设为默认的模型；之前设了默认（funasr / sherpa / whisperx）的人不受影响。
- 删掉 `domain/asr.whisper_model_size`，引擎的分档统一走目录条目。

## 本机实测（2026-12-07，Apple 芯片，随包的 Python 3.13）

- **分离**：一段 8.7 秒的「中文人声 + 合成伴奏」，按已知的干净原轨算 SDR：
  BS-RoFormer 人声 30.2 dB、伴奏 32.1 dB；htdemucs 人声 15.0 dB、伴奏 17.0 dB。伴奏是合成的，比真实音乐好分，
  所以绝对值只作参考，但两者之间的差距是一致的。权重下好之后分离一次约 12–17 秒。
- **转写**：Qwen3-ASR 0.6B 走完整条链路（托管 venv → 下权重 → 常驻 worker → 分段 + 逐字时间戳）。
  中文段首次加载连识别约 14 秒，模型常驻后英文段 0.7 秒；语种、标点、按句分段、逐字时间都对。
  这段 macOS 合成中文语音上，它和 sherpa-onnx 的 SenseVoice 错的是同两个词，所以这段样本证明不了精度差距，只证明链路通。
- 实装时踩到、已经修掉的三处：
  1. audio-separator 0.49 实际 import 了 `audioread`，却没列进依赖。装完 import 探测会报缺模块，所以引擎目录里把它写上了，
     和 demucs 的 numpy 是同一种情形。
  2. hf-mirror 经代理时会 308 跳回官方源，huggingface_hub 不跟这个跳转，所以源名单里要排上官方源（见上文）。
  3. 先用 `local_files_only` 看本地的话，缓存里只要有这个仓库的随便一个文件（比如单独取过的 config.json），
     就会被当成已经下完。所以改成先联网核对，连不上网才用本地那份。
- **Python 3.14 上 BS-RoFormer 加载不起来**：audio-separator 钉死了 `beartype<0.19`，而这个版本不认 3.14 的注解写法。
  import 探测能过，但加载模型时会报错。随包的解释器是 3.13，所以用户那边没事；开发机要是退回用后端自己的 3.14 建 venv，
  就会撞上这个问题。等上游放开 beartype 的版本上限再看。

