# 基准数据

这里记的是**能重复跑出来的数字**,不是「应该很快」。每一条都附上怎么跑、跑在哪台机器上 —— 换机器、
换 ffmpeg、换 Cloud 的数据库,数字就变,方法不变。

## 机器

- Apple M4 Max(macOS 27.2,arm64),32 GB
- FFmpeg 9.1(Homebrew)
- Python 3.14.7(后端与 Cloud 都用仓库里的 `.venv`)
- Node 24.21.0

## 导出渲染

跑法:

```bash
backend/.venv/bin/python scripts/bench/render.py --seconds 60 --runs 3            # 1080p30,硬件编码
MOSAEL_HW_ENCODE=0 backend/.venv/bin/python scripts/bench/render.py --seconds 60 --runs 3   # 强制 libx264
backend/.venv/bin/python scripts/bench/render.py --width 1280 --height 720 --seconds 60 --runs 3
backend/.venv/bin/python scripts/bench/render.py --layers --seconds 60 --runs 3   # 每段再叠一个画中画和一条花字
```

脚本走**真实的 `render_film`**([ADR 0132](adr/0132-the-film-is-drawn-by-the-preview-painter.md)):画面由随包的 Chromium 一帧帧画,
ffmpeg 混音、编码。1080p30、每段 5 秒从同一份 lavfi 素材不同位置切、带音频。「倍速」= 时间线时长 ÷ 墙钟,取两轮中位数。

| 输出 | 编码器 | 时间线 | 墙钟(中位) | 倍速 | 成片码率 |
| --- | --- | --- | --- | --- | --- |
| 1920×1080@30 | libx264 veryfast crf20 | 60 s | 6.1 s | **9.8×** | 6.4 Mbps |
| 1920×1080@30 | h264_videotoolbox | 60 s | 10.9 s | **5.5×** | 8.1 Mbps |
| 1280×720@30 | h264_videotoolbox | 60 s | 6.1 s | **9.9×** | 4.1 Mbps |
| 1920×1080@30 + 画中画 + 花字 | h264_videotoolbox | 60 s | 11.4 s | **5.2×** | 9.2 Mbps |

读法:

- **叠多少层几乎不影响速度**:画一帧只要几毫秒,时间花在解码和编码上。改成这支画笔之前,同一台机器上 ffmpeg 滤镜图合成
  纯切片片子要 2.4–4.3 秒,比现在快;一部一分钟、字和图层多的推广片要 103 秒,现在 16 秒。
- 这台机器上 **libx264 veryfast 比 VideoToolbox 快**,短时间线(< 30 秒)本来就走软件编码(见 `video_encoding`)。
  硬件编码按码率而不是 CRF 控质量,成片码率更高;选哪条是「速度 / 体积 / 画质」的取舍。

## Cloud 中转吞吐

跑法:

```bash
cloud/.venv/bin/python scripts/bench/relay.py --mib 32 --rounds 3
```

真实 uvicorn + 真实 WebSocket,两头都连本机回环;账号、设备令牌、主机登记全走真实 HTTP 接口(发信换假实现)。
每个方向搬 32 MiB、64 KiB 一帧,测的是 `RelayHub.pipe` 那条「只搬帧、不解析」的路径。

| 方向 | 吞吐(三轮中位) | 首轮(冷) |
| --- | --- | --- |
| 手机 → Cloud → 主机 | **159 MiB/s** | 72 MiB/s |
| 主机 → Cloud → 手机 | **160 MiB/s** | 114 MiB/s |

读法:

- 回环上没有公网 RTT 与丢包,这是**中转自身的上限**,不是用户实际看到的速率;真实链路由两端网络与
  Noise 加解密决定,Cloud 在这一层只做搬运。
- 首轮偏慢是小样:第一帧要等两端握手完成、事件循环预热。评估容量看中位数。
- 单进程 uvicorn 下这些连接共享一个事件循环;并发路数上来之后每路会分到更少的时间片 ——
  这个基准量的是单路,不是总容量。

## 其它已测(方法在别处)

- **时间线虚拟化**(`frontend/src/features/editor/timeline/Timeline.perf.dom.test.tsx` 就是可重跑的棘轮):
  300 段与 3000 段都只画视口里的 84 段、735 个 DOM 节点、161 根刻度;拖动 3.4 / 3.8 ms,点选 3.1 / 2.8 ms,
  缩放 12.6 / 12.7 ms。修复前同一台机器:拖动 ~270 ms、点选 ~210 ms、缩放 ~445 ms、18878 个节点。
- **波形按视口取**:200 条有声片段(跨度 400 秒)在视口回退宽度下只发 41 次请求;旧行为 200 次。
- **3D 视口空闲**:真机 Chrome(WebGL2)hook `drawElements/drawArrays`,空闲 3 秒 181 帧、**0 次绘制**;
  拖动环绕 1 秒 72 帧、159 次绘制。方法是一次性 CDP 计数,没有落成脚本。
