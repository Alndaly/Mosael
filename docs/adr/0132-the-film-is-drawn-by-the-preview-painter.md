# ADR 0132: 成片由预览的那支笔来画

## Status

Accepted — 2026-12-20(维护者:「正式替换」)。已实现。

取代 [ADR 0004](0004-preview-export-parity-by-contract.md) 里「放弃方案 Y」那一段和「调色以 ffmpeg 为准」;取代
[ADR 0130](0130-every-layer-lands-on-its-exact-pixel-and-frame.md) 的实现(它要的结果还在:每一层落在准确的位置和帧上);
落实 [ADR 0048](0048-packaged-text-burn-in.md) 的 D12、D13(安装包带浏览器、前端构建放到 asar 外)。

## Context

同一条时间线有过两支笔:监视器用浏览器画(`paintScene` + `TextLook`),导出用 ffmpeg 滤镜图重画一遍。ADR 0004 靠共用用例让
两边一致,但用例只管得住「哪些层、什么参数」,管不住画出来的像素。之后几轮问题都出在这里:摆位取整、字的基线、暗角的形状、
颜色标记、画面淡变只有一边实现。每加一种效果都要写两遍、再对一遍。

ADR 0004 否掉「浏览器画、ffmpeg 只编码」有三个理由,现在都不成立了:

| 当年的理由 | 现在 |
| --- | --- |
| 丢掉曲线和 3D LUT | 一段 WebGL2 着色器全都做,3D LUT 和 ffmpeg `lut3d` 最多差 1 级(满分 255) |
| 帧由用户的浏览器产出,外派渲染失效 | 画的是**后端带着的无头 Chromium**,哪台机器认领都一样 |
| 十分钟 1080p 要跨进程传 149 GB 像素 | 在页面里先编成高码率 H.264 再传,边传边用、不落盘 |

### 实测(M4 Max;推广片 = 横屏 60 秒、14 个素材、大量动画和花字;口播 = 竖屏 41 秒、字幕加缓慢推近)

和**真剪辑台的监视器**逐帧比,均方根差(满分 255)。剩下的 1–4 级来自成片压缩,以及监视器播的是代理片。

| 片子 | 现在 | 滤镜图 |
| --- | --- | --- |
| 推广片,13 帧 | 1.4 – 3.3 | 2.8 – 15.5 |
| 口播,5 帧 | 3.9 – 4.2 | 4.4 – 15.7 |

导出用时:

| 片子 | 现在 | 滤镜图 |
| --- | --- | --- |
| 推广片 60 秒 | 16 秒 | 103 秒 |
| 口播 41 秒 | 11 秒 | 87 秒 |
| 60 秒纯剪切(没有动画、文字、特效) | 6.1 秒 | 2.4 秒 |

有动画或文字的片子快 6–8 倍;纯剪切慢一倍多,仍是播放速度的 10 倍。

## Decision

**画面只有一份实现。** 导出页(`frontend/film-export.html` → `features/editor/filmExport/`)逐帧调用监视器的同一套代码:选层
`sceneLayersAt`、取样、`paintScene`、`TextLook`。ffmpeg 只做三件事:把浏览器解不开的素材转一遍、混音、按用户选的格式和画质编码。
没有「浏览器起不来就退回滤镜图」的第二条路:起不来在建任务之前就说清楚。

### 后端(`backend/app/media/film/`)

| 文件 | 管什么 |
| --- | --- |
| `page.py` | 起无头 Chromium、打开导出页、把时间线和素材地址交给它;`ensure_film_can_be_drawn` 在建任务前真起一次 |
| `footage.py` | 备料:每段素材只搬用到的那一截,浏览器解得开的原样搬(不重编码),解不开的转成 H.264 |
| `render.py` | 整条:备料、混音、分几截同时画、接起来。报阶段和进度 |
| `stills.py` | 只看几个时刻:取当前帧、智能体看画面和量版面 |
| `work.py` | 这次导出起的所有进程。取消就是 `kill()` 它 |

声音在 `media/sound_mix.py`,编码参数在 `media/video_encoding.py`。`RenderPlan` 里画面原样交给前端(`PictureSource`),后端不再
解读;声音仍由后端展开成一段段的 `SoundItem`。

### 几条规则

- **一帧是哪一刻。** 第 n 帧画素材的 n/fps 那一刻,「归哪一段」看这一帧的中点。剪口不在帧格上时,归离它最近的那一帧。
- **素材写着「画面晚开始」就晚开始。** MP4 的编辑表里,画面可以比声音晚零点几秒。读样本表时认它(`mp4Index.editShift`);
  此前监视器和导出都把画面提前画了。
- **带透明的视频拆成上下两半**(颜色、透明度)再交给浏览器:WebCodecs 不给透明度。预览代理和导出备料是同一种拆法
  (`media/transparency.py`),着色器合回去。
- **动图**按每一帧自己的时长播、循环,监视器和成片都是。
- **声音每条轨一路**,按采样对齐;只导出声音(mp3、wav、m4a)不起浏览器。
- **硬件编码**在开始前用小样试;编到一半才坏,换软件从头再画一遍。

### 调色

滤镜库、手动调色、曲线、LUT、颗粒、暗角全在一段着色器里(`features/editor/grade/gradeShader.ts`),监视器、缩略图、成片用同一段。
LUT 因此在监视器里看得到,「仅导出生效」的提示去掉了。「自然饱和度」的算法随之统一成一份,和旧成片略有不同。

### 只剩一份实现的用例,从 contracts 搬走

`contracts/` 只放真有两份实现的语义。画法只剩前端一份,九份语料搬到 `frontend/src/features/editor/cases/`,由前端自己测。
留在 `contracts/` 的:声音(预览 WebAudio、导出 ffmpeg)、字幕的框(后端把字幕转成花字时要算)、文字层、变换的范围与取样、文字样式的读法。

### 安装包

- 带 `chromium-headless-shell`(`pnpm fetch:film-browser` → `build/film-browser`),`PLAYWRIGHT_BROWSERS_PATH` 指向它;前端构建用
  `asarUnpack` 放到 asar 外,`MOSAEL_FRONTEND_DIST` 指向它。ADR 0048 定下这两条之后一直没做,安装包上这条路从没通过。
- `mosael-backend check-film` 起浏览器、画一帧、报版本。打包后的冒烟测试跑的就是它。
- 开发时导出页单独构建到 `frontend/dist-film`(0.3 秒),`pnpm dev` 会盯着改动重建。

### 删掉的

`render_executor.py`、`text_render.py`、`clip_shape.py`、`element_placement.py`、`filter_paths.py`,ASS 字幕,分块渲染,以及只为
对齐两支笔而存在的用例。**不再需要 libass**,任何带 H.264 的 ffmpeg 都能导出。

## Consequences

- 加一种效果只写一遍。「预览和成片不一样」这一类问题从根上没有了。
- 文档格式不变,已有项目不用迁移。重新导出时画面会有细微变化:变成和监视器里看到的一样。
- 安装包解开后多约 200 MB。
- 画文字用的 HTML-in-canvas 还是 Chromium 的实验特性。浏览器版本随包固定,升级 Playwright 时要重跑导出测试:Chromium 159 就把
  画布上的 `layoutsubtree` 换成了 `content="drawable"`、被画的元素还要写 `drawable`,旧写法直接报错(`frontend/film-export.html`)。
  它若被撤掉,退路是把文字先画成透明图再叠,同一份 `TextLook`。
- 没有显卡也能导出:画布和编码都有软件实现。HEVC 素材在没有硬件解码的机器上会先转一遍。
- 测试真画、真编、逐帧逐采样读回来看:`backend/tests/test_film_{picture,sound,footage,render}.py`,写时间线的小工具在
  `tests/film_timeline.py`。没有构建前端时它们跳过;CI 上由 `test_film_page_is_built_on_ci` 保证一定能画。

## Considered Options

- **继续对齐两支笔**:每种效果都要写两遍,已经证明对不齐的总在用例之外。
- **逐帧截图(HyperFrames 的做法)**:画法同样统一,但每帧要过一次进程边界。传一帧原始像素约 250 毫秒,而画一帧只要几毫秒。
- **换成 HyperFrames**:要把时间线改写成 HTML 工程,剪辑台、智能体工具和已有项目全部重来。
- **两条路并存,纯剪切走 ffmpeg**:能保住那一倍的速度,代价是两份实现继续存在。不取。
