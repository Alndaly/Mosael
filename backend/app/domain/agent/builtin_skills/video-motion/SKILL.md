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
3. 用 `edit_timeline` 一次提交一组连贯操作。
4. 改完再 `preview_frames` 看同一批时间点;确认没有裁掉主体、字幕没有压住脸或超出安全区。
5. 想要整段运动效果时先 `render_proxy`(480p 快速预览),最终成片再 `render_sequence`。
   渲染完成后用 `probe_media(asset_id=...)` 看技术检查、用 `preview_frames(asset_id=...)` 抽帧验收。

## 重点聚焦 / 局部放大

用 `set_clip_transform`。关键帧 `t` 是片段内归一化进度 0..1,x/y 是半画幅单位。

- 网格里看到主体中心在 `(px, py)` 时,放大到 `scale=s` 的平移近似为
  `x ≈ -px * (s - 1)`、`y ≈ -py * (s - 1)`。
- 每个关键帧点可写 `"ease": "in" | "out" | "in-out" | "smooth"`(不写为线性);它只影响从该点出发的那一段,写入时会烘成线性中间点,预览和导出一致。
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

## 文字渐进显示与花字

工具:`insert_title`(新建花字/艺术字)、`set_text_animation`(改已有花字)、`set_text_style`(改外观)、
`set_subtitle_style`(整条字幕轨的位置/外观/出入场)、`subtitles_to_titles`(把字幕升级成花字)。

- 渐进出现:在 `insert_title` / `set_text_animation` 里传 `enter: "typewriter"`,并用 `enter_duration` 控制字数展开速度(默认 1.0s;短句 0.4~0.8s)。
- 不想逐字时用 `fade-in`、`slide-up`、`zoom-in`、`pop`;出场用 `fade-out` / `slide-up-out` 等。
- 想要逐词错峰又没有现成动效时,把一行拆成 2~3 个短花字,同一位置,`timeline_start` 依次错开 0.08~0.12s。
- 花字模板 id 见 `edit_timeline` 说明里的 presets;常用:`plain` / `outline` / `label-yellow` / `label-dark` / `variety` / `cinema`。
  自定义外观用 `style`: `font_size`、`color`、`stroke_width`、`shadow`、`gradient`、`box`、`letter_spacing`。
- 字体先用 `list_fonts` 查工作区里真实可用的 `font_id`,别编造;没有上传字体就用默认字体。
- 一个画面只保留一条主动画文字,持续 1.2s 以上才给观众读完;与字幕同时出现时把花字放在上方或侧边,别压住字幕。

## 排版调整

- 用 `preview_frames(..., grid=true)` 找安全区:主要文字中心尽量留在 x ∈ [-0.75, 0.75]、y ∈ [-0.75, 0.75]。
- 标题层级:主标题 56~88px,副标题 32~44px(以 1080p 为基准);深色画面上用亮色 + 轻阴影/描边,浅色画面上加底框。
- 字幕用 `set_subtitle_style` 的 `place: "bottom"` / `"center"` / `"top"` 或 `x` / `y` + `anchor`;
  不要遮住主体的脸,也不要把字贴到画面边缘。多行字幕注意底框宽度,别让框盖掉半个画面。
- 位置锁定后用 `preview_frames` 至少看开头、中段、结尾三帧。

## 任意脚本动效

如果系统有 `media_script` 工具且已配置媒体沙箱,可以写 Python + ffmpeg/ffprobe 脚本做预置算子覆盖不了的
复杂动效(逐帧缓动、遮罩、粒子、复杂排版)。注意它的输出是**新素材**,不会写回时间线;需要可编辑的
时间线结果时仍用 `edit_timeline`。不要一开始就上脚本;预置 op 能表达时优先用 op,方便用户撤销和调整。
