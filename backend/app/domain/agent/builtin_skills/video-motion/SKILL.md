---
name: video-motion
description: "给时间线做镜头动效与版式:重点聚焦、局部放大、推拉、花字入场/打字机渐进、字幕位置与字体排版。用户要画面更有节奏、强调重点、改标题动效或调整文字排版时,先读它。"
metadata:
  mosael-title: "视频动效与排版"
---

# 视频动效与排版

目标:不是多塞动效,而是让观众一眼看到重点。一个镜头最多一个视觉中心。

## 先看 → 改 → 再看

1. `inspect_sequence` 拿到 clip / track id 和时长。
2. 动手前用 `preview_frames(sequence_id=..., grid=true, times=[...])` 看现状:
   `grid=true` 会在画面上画归一化坐标网格,x / y 用半画幅单位:左/上边缘是 -1,中心是 0,右/下边缘是 1。
3. 需要聚焦主体时先调 `locate_subjects(asset_id=...)`:本地零成本,默认先内置 YuNet 人脸,再视频运动区域、静态显著区域;
   可按素材自己选 `method=face|motion|saliency`。返回的 `focus.x / focus.y` 直接传给 `apply_motion_preset` 的 `focus_x/focus_y`;
   置信度低或不适用时再用网格人工读坐标。
   需要 SAM 类检测器时先用 `list_subject_detectors` 看是否已有插件检测器;有模型库的插件先用
   `list_subject_detector_models`,需要下载时用 `download_subject_detector_model` 开确认卡,下载完再
   `locate_subjects(provider=<插件 id>)`;复杂自定义分割可以自行判断用 `media_script`。
4. 用 `edit_timeline` 一次提交一组连贯操作。
5. 改完再 `preview_frames` 看同一批时间点;确认没有裁掉主体、字幕没有压住脸或超出安全区。
6. 想要整段运动效果时先 `render_proxy`(480p 快速预览),最终成片再 `render_sequence`。
   渲染完成后先 `review_export(asset_id=...)` 做本地技术 + 视觉质检(解码/黑场/响度 + 网格联系表),
   必要时再用 `analyze_asset` 做语义检查。

## 重点聚焦 / 局部放大

用 `set_clip_transform`。关键帧 `t` 是片段内归一化进度 0..1,x/y 是半画幅单位。

- 网格里看到主体中心在 `(px, py)` 时,放大到 `scale=s` 的平移近似为
  `x ≈ -px * (s - 1)`、`y ≈ -py * (s - 1)`。
- 每个关键帧点可写 `ease`(不写为线性),只影响从该点出发的那一段,预览和导出一致:
  `in` / `out` / `in-out` / `smooth` 柔和;`strong-in` / `strong-out` / `strong-in-out` 起落分明;
  `whip` 甩镜头(大半程在中间几帧走完);`back-out` 冲过头再回来(元素弹入)。
- 常用范围:推近 `s=1.08~1.25`(特写不超过 1.6),推进 0.25~0.45s,停留 0.5~2s,回落 0.25~0.35s。

一次“推近停一下再回来”的例子(先 `inspect_sequence` 拿 clip_id):

```json
{
  "kind": "set_clip_transform",
  "clip_id": "CLIP_ID",
  "transform": {
    "scale": 1.0, "x": 0, "y": 0, "rotation": 0, "opacity": 1,
    "keyframes": [
      {"t": 0, "scale": 1.0, "x": 0, "y": 0, "ease": "out"},
      {"t": 0.28, "scale": 1.14, "x": -0.07, "y": -0.03},
      {"t": 0.72, "scale": 1.14, "x": -0.07, "y": -0.03, "ease": "in-out"},
      {"t": 1, "scale": 1.0, "x": 0, "y": 0}
    ]
  }
}
```

不要用 1.0→1.4 的两个点直接拉满;会显得突兀,也容易切掉头或手。

常用动效可以直接用 `edit_timeline` 的 `apply_motion_preset`(一次作用于一个或多个 `clip_ids`,一步撤销):
`focus-punch`(重点聚焦推近)、`slow-push`、`pop`、`fade-up`、`slide-left`、`slide-right`、`pulse`、`float`。
`focus_x` / `focus_y` 传主体所在的半画幅坐标(从网格读),聚焦类预设会自动计算推近时的位移;
`strength` 控制幅度(默认 1,范围 0–2)。需要自定义节奏时再用 `set_clip_transform` 写关键帧。

## 文字渐进显示与花字

工具:`insert_title`(新建花字/艺术字)、`set_text_animation`(改已有花字)、`set_text_style`(改外观)、
`set_subtitle_style`(整条字幕轨的位置/外观/出入场)、`subtitles_to_titles`(把字幕升级成花字)。

- 逐字出现:在 `insert_title` / `set_text_animation` 里传 `enter: "typewriter"`,并用 `enter_duration` 控制字数展开速度(默认 1.0s;短句 0.4~0.8s)。
- 逐词出现:传 `enter: "word-reveal"`;英文按空格分词,中文按单字推进。需要逐词错峰节奏时再拆成多个短花字并错开 `timeline_start`。
- 多元素整体动效(标题 + 副标题 + 装饰一起缩放 / 位移 / 淡入):用 `animate_group`,传同一组 `clip_ids` 和组 `transform`;`pivot` 省略时绕组中心,一步撤销。
- 每个字自己带动作:`stamp`(逐字盖印,放大着落下)、`char-rise`(逐字上浮)、`char-bounce`(逐字弹出)、`word-rise`(逐词上浮)。标题用它们比整条淡入有力。
- 不想逐字时用 `fade-in`、`slide-up`、`zoom-in`、`pop`;出场用 `fade-out` / `slide-up-out` 等。
- 花字模板 id 见 `edit_timeline` 说明里的 presets;常用:`plain` / `outline` / `label-yellow` / `label-dark` / `variety` / `cinema`。
  自定义外观用 `style`: `font_size`、`color`、`stroke_width`、`shadow`、`gradient`、`box`、`letter_spacing`。
- 字体先用 `list_fonts` 查工作区里真实可用的 `font_id`,别编造;没有上传字体就用默认字体。
- 一个画面只保留一条主动画文字,持续 1.2s 以上才给观众读完;与字幕同时出现时把花字放在上方或侧边,别压住字幕。

## 一块大画布上的镜头

推广片、发布会开场那种「镜头在一大张版面上甩来甩去」的做法:每个场景的素材照常各占一条轨,再用 `animate_group` 给这一组片段同一套组变换当镜头。

- 镜头移动用 `whip`(0.4~0.7s)或 `strong-in-out`(0.8~1.2s);到位后停住,别一直漂。
- 先用 `set_sequence_reframe` 的 `background` 定画布底色(比如 `#f1f2f6`),不必垫一张纯色图。
- 截图只留要讲的那一块:`set_clip_effects` 里 `appearance.mask = {"shape": "polygon", "points": [[0.12,0],[1,0],[0.88,1],[0,1]]}`,
  点是素材自己的 0..1 坐标;`appearance.border = {"enabled": true, "color": "#16151c", "width": 10}` 勾边。两块斜边面板拼在一起就是分屏。
- 线稿变彩图、黑屏揭开画面:`effects.wipe_in` / `effects.wipe_out = {"duration": 0.4, "angle": 15}`(0 从左到右,90 从上到下)。
- 轨道越靠上越盖在上面,和谁先开始无关:要一直看得见的指针、角标放最上面的轨。

## 排版:先定版式,再写坐标

以 1920×1080 为准,别的画幅按宽度等比换算。`insert_title` 的 x / y 是**文字块的中心**,`align` 只管块内各行怎么对齐;
要左对齐,得从左边缘反推中心。片段的 x / y 也是中心。

**换算**(像素 → 半画幅单位):
- 块宽 ≈ 最长一行的字数 × 字号(中文一字一个字号,英文约 0.55),块高 ≈ 行数 × 字号 × `line_height`(默认 1.2)。
- `x = (左边缘 + 块宽 / 2 - 960) / 960`,`y = (上边缘 + 块高 / 2 - 540) / 540`。
- 16:9 素材放大 `s` 倍后宽 `1920s`、高 `1080s`;右边缘 = `960 + 960x + 960s`,不能超过 1840。

**字**
- 主标题 96~150px,一行 4~8 个字,长句用换行拆成两行;副标题 32~40px,和主标题差 3 倍左右才有层级。低于 28px 的字观众看不清,不要放。
- 主标题和副标题是一组:同一条左边缘,都写 `align: "left"`,上下只隔 24~40px。不要各自居中、中间空一大截。
- 一句里最该记住的词用 `**词**` 包起来,`emphasis_color` 写全片唯一的强调色;其余文字只用一深一浅两种颜色。
- 上传的标题字体大多只有一种字重,要写 `bold: false`。默认是粗体,会把笔画硬描粗,小字尤其糊。

**版面**
- 四周留白至少 80px。界面截图、录屏也一样,不许顶到画面边,更不许被边缘切掉;铺满整个画面的镜头除外。
- 文字栏和画面栏分开:文字左边缘 100px 起、宽约 600px;界面从 760px 起,16:9 的界面用 `scale` 0.56、`x` 0.35。
- 界面截图缩得越小,里面的字越糊。只讲一处时用 `mask` 的 polygon 留下那一块再放大,不要整张缩在旁边。
- 截图是一张卡片,不要光秃秃贴在底色上。用 `set_clip_effects` 给圆角和阴影(`enabled` 不写不生效):
  `{"appearance": {"mask": {"shape": "rounded", "radius": 0.03}, "shadow": {"enabled": true, "opacity": 0.25, "blur": 40, "offset_y": 16}}}`。
- 底色跟着内容走:界面是浅色就用浅底(如 `#f1f2f6`)配深色字,不要默认用黑底。

**字幕**用 `set_subtitle_style` 的 `place` 或 `x` / `y` + `anchor`,不遮脸、不贴边。

改完用 `preview_frames(..., grid=true)` 看开头、中段、结尾三帧,逐条对:标题和副标题左边缘齐不齐、离得近不近、四周留白够不够、
界面有没有被切、最小的字看不看得清。有一条不过就改完再看。

## 任意脚本动效

`media_script` 可用时(默认镜像首次会自动构建),可以写 Python + ffmpeg/ffprobe 脚本做预置算子覆盖不了的
复杂动效(逐帧缓动、遮罩、粒子、复杂排版)。注意它的输出是**新素材**,不会写回时间线;需要可编辑的
时间线结果时仍用 `edit_timeline`。不要一开始就上脚本;预置 op 能表达时优先用 op,方便用户撤销和调整。
