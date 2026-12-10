# P0 ComfyUI 工作流验证(多参考 / 蒙版 / 放大 / seed)

- 代码提交：`71c9cfe09d`
- 生产 Cloud：`71c9cfe09d` 容器
- 生产 ComfyUI：5090(`100.118.157.110:8188`)与 5080(`100.95.218.71:8188`)

## 工作流变更

- `Qwen Image 2.1 · 图像编辑` 的工作流从 1 个参考图槽位扩到 3 个；原有模型 ID 与价格不变。
- 新增 `Qwen Image 2.1 · 局部重绘`：原图 + 蒙版，`GrowMaskWithBlur` 羽化后经 `VAEEncodeForInpaint` 局部采样。
- 新增 `图像放大 · 4x UltraSharp`：无提示词，输入原图经 4x-UltraSharp 输出 4 倍图。
- 新增 `MiniMax H3 · 参考图生视频`：最多 3 张参考图，使用 `MiniMaxH3ReferenceToVideo`；与现有首尾帧 I2V 分开。
- 全部 ComfyUI 图像 / 视频 / 音频工作流保留内部 `seed` 绑定；两段式图像工作流把同一个内部 seed 写进两个采样器。
  `seed` 不进入公开描述符，桌面生成表单和 Cloud 用户参数面都不显示它。
- Cloud 输入契约新增 `mask`，并让模型描述符决定提示词是 required / optional / none；`seed` 只在绑定层内部随机。

## 真实任务

| 模型 | 任务 ID | 结果 | 用量 | 扣费 |
| --- | --- | --- | --- | --- |
| Qwen Image 2.1 · 局部重绘 | `b4fb104c54824885ab1286492c5a069f` | `succeeded` | `image: 1` | 4 |
| 图像放大 · 4x UltraSharp | `8836911b093c409184df8e3dc5fb7278` | `succeeded` | `image: 1` | 1 |
| Qwen Image 2.1 · 图像编辑(3 参考图) | `5ecae4f5f2a542eeacf378bb012e7b85` | `succeeded` | `image: 1` | 4 |
| MiniMax H3 · 参考图生视频(3 参考图) | `a246707916b14f88aa0534a232378f2f` | `succeeded` | `second: 5` | 60 |

产物：

- 局部重绘：1024×1024，蒙版外保留原图，蒙版内生成新内容。
- 放大：4096×4096。
- 多参考：1024×1024，三张参考图共同参与。
- H3 参考图视频：640×960，5.167 秒，H.264 + AAC。

## 契约验证

- `cloud` 全套：408 passed。
- 桌面端 MosaelCloud 适配器：67 passed，覆盖空提示词不发送、蒙版走素材角色。
- 生产描述符回读：
  - 局部重绘：`prompt: required`、`source_limits: {reference_image: 1, mask: 1}`、`requires_source` 同时包含原图与蒙版。
  - 放大：`prompt: none`、`source_limits: {reference_image: 1}`。
  - 图像编辑：`source_limits: {reference_image: 3}`。
  - H3 参考图生视频：`modes: [reference-to-video]`、`source_limits: {reference_image: 3}`、`requires_source` 含参考图。
  - 三个模型的 `parameter_keys` 都不含 `seed`。

## 清理

验证使用的设备令牌与测试账号临时积分已清理；测试素材仍保留在测试账号的云上传目录，未进入用户可见素材库。

## 生产补充：H3 参考视频（71465f3dc）

- 生产 Cloud 已从 `02d450104` 部署到 `71465f3dc`，`/api/cloud/v1/health` 返回 `{"status":"ok"}`。
- `ComfyUI 5090 / video-minimax-h3-ref` 在 `MiniMaxH3ReferenceToVideo` 上新增 3 个 `VHS_LoadVideo` 节点（130–132），分别接到 `ref_videos.ref_video_0..2`。
- 绑定新增：
  ```json
  "reference_videos": {"paths": ["130.inputs.video", "131.inputs.video", "132.inputs.video"], "required": false}
  ```
- `VHS_LoadVideo` 统一 `force_rate=24`、`frame_load_cap=360`，参考视频最长 15 秒；`check_workflow` 通过。
- 生产描述符：`parameter_keys` 包含 `reference_image` 和 `reference_video`，`source_limits` 为两者各 3，`modes` 仍为 `reference-to-video`。
- 变更前把 `cloud_upstream_providers` 备份到生产机 `/home/ubuntu/cloud_upstream_providers_before_h3_refvideo.dump`。
- 本次未提交真实生成任务；下次验证时应同时提交仅参考图、仅参考视频、图文视频混合三组，确认产物和积分。

## 生产独立模型：H3 纯参考视频（2026-12-10）

- 新增模型 `MiniMax H3 · 参考视频生视频`（id `5dbd55176a0c40db8105d53ce65f0250`），与「参考图生视频」是两个模型、两个 channel。
- 工作流键：`video-minimax-h3-ref-video`；从参考图工作流复制，删除 H3 节点上的 `ref_images.*`，只保留 3 个 `ref_videos.*`。
- 绑定：`reference_videos` 为必填，`paths = 130..132.inputs.video`；不声明 `reference_images`。
- 参数面：`reference_video` 必填，`source_limits.reference_video=3`，`requires_source=[["reference_video"]]`，不含 `reference_image`。
- 价格：`second = 12`，和 H3 参考图视频一致；预留 `second=5`。
- 生产模型目录、参数面和参数闸已读回验证；变更前备份在 `/home/ubuntu/cloud_h3_ref_video_before.dump`。
- 尚未提交真实生成任务；下一步应分别用纯参考视频、参考图+参考视频、三张参考图各跑一条并核对产物。
