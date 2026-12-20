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

## 跟着声音剪

先分清这支片子由谁带节奏。**有人说话时跟着话走**:切点落在句子、词的缝里,配乐垫在下面,不必踩拍。
**没人说话、由音乐带的段落跟着音乐走**:

1. 排时间线之前先 `listen_to_audio(expect="music")`。`rhythm` 给出每一拍在哪一秒(`first_beat + n × beat_seconds`)、
   最重的几下(`accents`),`sections` 给出哪里安静、哪里起来。先把最重要的几个画面对到最重的几下和段落起来的地方,再排中间。
2. 踩拍的是**观众看见变化的那一刻**:换画面、标题进来、元素弹出、镜头到位。标题比切点晚一点进来时,晚整整一拍或半拍,不要晚零点几秒。
3. 密度跟着音乐:安静的地方可以几拍才动一下,起来之后一两拍就该有新东西。音乐一直在推、画面停着不动,最像「没配合上」。
   画面不换也行:镜头推一下、换一句标题、指一处重点,都算。
4. 剪完看 `preview_frames` 返回的 `beats`:`off_beat` 是没踩上的和差多少(把它的 `timeline_start` 减去 `by`),
   `unused_accents` 是没用上的重音,`nothing_new` 是画面没动的长段。不用每拍都动,但每一处都该是你选的。

## 一块大画布上的镜头

「镜头在一大张版面上移来移去」的做法:每个场景的素材照常各占一条轨,再用 `animate_group` 给这一组片段同一套组变换当镜头。

- 镜头移动用 `whip`(0.4~0.7s)或 `strong-in-out`(0.8~1.2s);到位后停住,别一直漂。
- 画布底色用 `set_sequence_reframe` 的 `background` 定,不必垫一张纯色图。
- 截图只留要讲的那一块:`set_clip_effects` 里 `appearance.mask = {"shape": "polygon", "points": [[0.12,0],[1,0],[0.88,1],[0,1]]}`,
  点是素材自己的 0..1 坐标;`appearance.border = {"enabled": true, "color": "#…", "width": 8}` 勾边。两块斜边面板拼在一起就是分屏。
- 线稿变彩图、黑屏揭开画面:`effects.wipe_in` / `effects.wipe_out = {"duration": 0.4, "angle": 15}`(0 从左到右,90 从上到下)。
- 轨道越靠上越盖在上面,和谁先开始无关:要一直看得见的指针、角标放最上面的轨。

## 排版:先定主次,再量着摆

没有一套通用的版式。竖屏口播、课程、产品片、混剪各有各的摆法,由这支片子的画面、画幅和观众在哪儿看决定;下面是不管哪种都成立的判断。

**先想清楚三件事**
- 这一刻观众该先看什么?只有一个答案。别的要么小下去、淡下去,要么不放。
- 谁和谁是一组?同一组的挨近、共用一条边或一条中线;不是一组的明显隔开。间距说明关系,不用线和框再说一遍。
- 全片的规则是什么?几级字号、哪几种颜色、文字通常待在哪儿,动手前定下来,每个镜头照用。每一屏都换位置、换字号,看着就乱。

**字**
- 层级靠差距拉开:大小、粗细、深浅至少有一样差得一眼看出来。两级差不多大,等于没有层级。
- 字号按观众的屏幕想,不按画布想:手机上看的竖屏,字占画面宽的比例要比横屏大得多。
- 一行别太长,在意思断开的地方换行,不要让一个字单独掉到下一行。
- 强调色只给最该记住的那个词(`**词**` + `emphasis_color`),给多了就没有强调。
- 字压在画面上要看得清:先换到干净的地方,再考虑加深浅反差、投影、描边或底框。画面花的时候,只加投影通常不够。

**画面**
- 放进来的每张图、每段视频,先看它自己的宽高比和有用的部分在哪。只有一处要讲,就裁到那一处放大,不要把整张缩小了摆着。
- 界面截图里全是字,标题直接压上去就是两层字打架:给标题留一块空的地方,或者让截图让开。
- 主体、人脸、界面的关键处不被文字和别的层挡住;边上的东西要么留出呼吸的距离,要么干脆铺满出血,不要差一点点贴着边。
- 装饰(圆角、投影、描边、底框)是为了把一层和背景分开。已经分得开就不加。
- 图标、Logo 常自带一圈纯色底:画面底色和它不一致、或者加了投影,就会露出一块方板。让底色一模一样(差几级也看得出边界)、不加投影,或者先把那圈去掉。

**坐标**:`x` / `y` 是这一块的**中心**,半画幅为单位;`align` 只管文字块内部各行怎么对齐。字排出来多宽别估,量:

1. 先按想法放上去。
2. `preview_frames(sequence_id=..., times=[...])`,每个不同的版面至少看一个时刻,开头结尾有动画的多看一眼。返回的 `layout` 是**量出来的**每个元素的
   左右上下边(和 `x` / `y` 同一种单位)、实际字高、人脸的位置。想让两块左边对齐,把其中一块的 `x` 加上两个 `x1` 的差就行。
3. `layout.issues` 是量出来的问题:字出画、压脸、互相重叠、太小、和底图分不开、压在别的文字上、差一点没对齐、画面被放大到发糊。逐条改掉;
   有意为之的留下,但要说得出为什么。`layout_elsewhere` 是你没抽查到的时刻里的问题,带着从哪一秒到哪一秒:
   推拉的镜头走到后半段才碰到标题,多半在这里。改了字号或换了字,宽度就变了,之前算的对齐作废,重新量。
4. 没有 issue 不等于好看。看着图再问一遍上面那三件事,改完再量。

**字幕**用 `set_subtitle_style` 的 `place` 或 `x` / `y` + `anchor`。字幕是从头到尾都在的一层:标题、贴图、画中画都给它让位置。

## 任意脚本动效

`media_script` 可用时(默认镜像首次会自动构建),可以写 Python + ffmpeg/ffprobe 脚本做预置算子覆盖不了的
复杂动效(逐帧缓动、遮罩、粒子、复杂排版)。注意它的输出是**新素材**,不会写回时间线;需要可编辑的
时间线结果时仍用 `edit_timeline`。不要一开始就上脚本;预置 op 能表达时优先用 op,方便用户撤销和调整。
