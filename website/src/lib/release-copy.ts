/** Bilingual highlights for major releases; publication status always comes from GitHub. */
export const releaseCopy: Record<string, { zh: string[]; en: string[] }> = {
  "v3.4.0": {
    zh: [
      "**在 AI Studio 里安装本机模型。** 管理员可以从草稿旁的模型中心搜索 Hugging Face 或魔搭，安装支持的 GGUF 或 MLX 对话模型，也可以直接导入已有文件。切换模型时保留草稿。",
      "**本机音色复刻新增两款 Qwen3-TTS Base。** 0.6B 和 1.7B 可以同时安装，在配音时按需切换。旧会话若指定了已下架的 Fish Speech，重新合成前请改选引擎，已有音频保留。",
      "**让智能体按你的要求处理字幕和配音。** 指定转写引擎、批量翻译字幕，再为不同角色选择音色和语速。也可以接入 Deepgram、DeepL 或 Azure Speech，按任务选择服务。",
    ],
    en: [
      "**Install local models in AI Studio.** Open Model center beside your draft. Admins can search Hugging Face or ModelScope for supported GGUF and MLX chat models or import existing files. Switching models keeps your draft intact.",
      "**Clone voices locally with Qwen3-TTS Base.** Install both 0.6B and 1.7B and switch between them as you dub a scene. For sessions that used the retired Fish Speech engine, choose another engine before generating again. Existing audio stays intact.",
      "**Ask the agent to subtitle and dub a clip.** Pick a transcription engine, translate captions in batches and choose a voice and speed for each character. You can connect services such as Deepgram, DeepL and Azure Speech for individual tasks.",
    ],
  },
  "v3.3.0": {
    zh: [
      "**导出沿用监看器的画法。** 在预览里就能检查 LUT 调色、淡入淡出、花字和图层顺序。符合条件的纯剪辑时间线可跳过逐帧合成，同一画面用作底图和画中画时也能复用解码结果。",
      "**直接在时间线上做动态设计。** 拖动多边形蒙版裁出截图中的一块面板，给它加描边和擦除入场，再设置画布底色。花字可以逐字或逐词入场，上传字体支持 WOFF 和 WOFF2。",
      "**让智能体检查排版和节奏。** 它能找出越界、压脸、对比度过低的标题，并根据配乐的节拍和重音，指出哪些切点或标题入场偏早或偏晚。",
    ],
    en: [
      "**Exports share the monitor’s rendering code.** Preview LUTs, fades, titles and layer order as you edit. Eligible cuts skip compositing, and a picture-in-picture overlay can reuse the same decoded frame as the background.",
      "**Design motion on the timeline.** Drag a polygon mask to isolate part of a screenshot, add an inside border and a wipe, then choose a canvas color. Animate titles by character or word and upload WOFF or WOFF2 fonts.",
      "**Ask the agent to check layout and timing.** It can flag titles that run off screen, cover faces or lack contrast, then compare cuts and title entrances with the beats and accents in your music.",
    ],
  },
  "v3.2.0": {
    zh: [
      "**发布链路接入公众号与多平台文章。** 文档编辑器可保存到公众号草稿（6 套主题、深浅预览、封面与正文图片、作者摘要、可选 API 直连）；工作流与智能体可发布无素材文章；X 帖子改为加权 280 单正文模型，小红书 / B站 / X 长文支持可选封面，抖音文章补齐封面、摘要与话题。",
      "**智能体内置 HyperFrames，技能可以执行脚本并自行管理。** 新增通用 `run_script`，支持从技能或绝对路径执行脚本；智能体可列出、启用、导入、更新、复制技能；技能详情变为双栏文件浏览器，带 Shiki 语法高亮与自动换行。",
      "**对话与浏览器体验更稳定。** 视频分析只保留抽帧与转写，每轮消息常驻显示时间；内嵌浏览器静音开关即时响应并归入工具栏图标组；修复 YouTube 登录前的内嵌视图身份切换时序。",
    ],
    en: [
      "**Publishing now covers WeChat Official Accounts and multi-platform articles.** The document editor saves directly to WeChat drafts with six themes, light/dark previews, cover and inline images, author and digest fields, plus an optional API channel; workflows and the agent can publish asset-less articles; X posts use a weighted 280 single-body model, Xiaohongshu, Bilibili and X articles support optional covers, and Douyin articles gain covers, summaries and topics.",
      "**HyperFrames ships built in, and skills can run scripts and manage themselves.** A general `run_script` runs scripts from a skill or an absolute path; the agent can list, enable, import, update and copy skills; skill details become a two-pane file browser with Shiki syntax highlighting and line wrapping.",
      "**A steadier chat and embedded browser.** Video analysis uses sampled frames and transcripts only, and every message shows its time; the embedded browser mute button responds immediately and sits with the page tools; YouTube sign-in now sets platform identity before the view is created.",
    ],
  },
  "v3.1.2": {
    zh: [
      "**剪辑页加载镜头不再闪错帧。** 新镜头底图解出前保留上一帧，首帧只在元数据到达时 seek 一次，开场不再等待或闪出别的帧。",
      "**3D 场景缩放更顺。** 轨道相机缩放、平移和旋转都会触发按需重绘；纯相机操作不再每帧重烘阴影贴图。",
      "**启动加载页品牌图标去掉外层白边。** 外围白底改为透明圆角，保留内部底色，加载时不再出现方形白框。",
    ],
    en: [
      "**Editor shots no longer flash a different frame.** The previous frame stays visible until the next shot's base image is ready, and the paused original seeks once after metadata instead of resetting playback every frame.",
      "**Smoother 3D scene zoom.** Orbit, pan and zoom now trigger on-demand redraws through OrbitControls changes, and camera-only movement no longer rebuilds the shadow map every frame.",
      "**The startup loading mark no longer has an outer white frame.** Its outside margin is transparent with rounded corners while the tile interior stays intact, so loading no longer shows a square white border.",
    ],
  },
  "v3.1.1": {
    zh: [
      "**智能体回复表格不再截断。** Markdown 表格按全高显示并跟随外层滚动；聊天内嵌 widget 高度上限提升到 800px，长图文卡片无需立刻展开全屏。",
      "**界面层级与对比度修正。** 笔记文档三栏 header 统一为 48px；引用条、标签/徽标与提示块在浅色、深色和选中背景上更易区分；输入框文本预览弹层的引用块改用左边条分组。",
      "**定时质量检查恢复。** 修复乱序测试里的两处竞态，以及平台冒烟在 Electron 下的入口识别与空参数问题。",
    ],
    en: [
      "**Agent replies no longer clip tables.** Markdown tables render at full height and scroll with the surrounding message; embedded chat widgets now allow up to 800px, so long visual cards do not need the full-screen view immediately.",
      "**Clearer interface hierarchy and contrast.** Note document column headers are aligned at 48px; quote bars, badges and notice blocks stand out on light, dark and selected surfaces; the composer text preview uses a left rule instead of a nested fill box.",
      "**Scheduled quality checks restored.** Fixed two race conditions in the shuffled tests and the platform smoke entry/empty-argument handling under Electron.",
    ],
  },
  "v3.1.0": {
    zh: [
      "**智能体提示更聚焦、工具更轻。** 系统提示压缩为策略核心，每轮只常驻常用核心工具；浏览器、插件与长尾能力由能力目录按中文/英文需求查找，完整工具手册不再每轮重发。",
      "**工具契约修正。** 确认卡语义统一在系统提示说明；内置工具入参详情不再报 500；`list_assets` 直接返回标签，并明确区分媒体资产与实体库。",
      "**评测基线补齐。** Kimi 与 DeepSeek 的 15 条创作评测均为 15/15；Kimi 总耗时 -16.6%、确认卡 -23.5%，DeepSeek 总耗时 -16.9%、确认卡 -13.3%。",
    ],
    en: [
      "**A sharper agent prompt and a lighter tool list.** The system prompt is now a compact policy core, and each turn keeps only the common core tools; browser, plugin and long-tail capabilities are found through the catalog by Chinese or English intent instead of resending every manual.",
      "**Tool contract fixes.** Confirmation semantics live in one place in the system prompt; built-in capability input details no longer return 500; `list_assets` returns tags and clearly separates media assets from entity-library cards.",
      "**Evaluation baseline completed.** Both Kimi and DeepSeek pass 15 of 15 creative tasks; Kimi wall time is down 16.6% with 23.5% fewer confirmation cards, and DeepSeek wall time is down 16.9% with 13.3% fewer cards.",
    ],
  },
  "v3.0.2": {
    zh: [
      "**智能体的视频制作闭环更完整。** 新增媒体探针、抽帧联系表、快速预览导出与受控媒体脚本沙箱；关键帧支持缓动，文字支持逐词显示与分组动画，字体排版补齐行高、最大宽度、自动换行与自动缩字号。",
      "**主体定位与检测器扩展。** 新增人脸、运动与显著区域主体定位，检测器可由插件提供，并能查询、受控下载模型。",
      "**导出自动质检与模型参数。** 渲染成片后自动做语义视觉质检；147ai 图像模型可配置尺寸、质量、背景、输出格式与审核强度。",
    ],
    en: [
      "**A fuller video-production loop for the agent.** Media probing, frame contact sheets, quick preview renders and a sandboxed media script runner are now built in; keyframes support easing, text supports word-by-word reveal and group animation, and typography adds line height, max width, auto wrap and auto-fit font size.",
      "**Subject location and pluggable detectors.** Find faces, motion and saliency regions as subjects; detectors can come from plugins, with model discovery and controlled downloads.",
      "**Automatic export review and model parameters.** Rendered videos get an automatic semantic visual review; 147ai image models expose size, quality, background, output format and moderation strength.",
    ],
  },
  "v3.0.1": {
    zh: [
      "**资产设定页签只留一条分割线。** 「设定」页签下首个设定组不再重复画页签栏已有的边框；角色等多组设定仍保留组间分隔。",
      "**卡片外框包住整张卡。** 资产详情的设定卡与变体、剪辑首页「最近编辑」的大卡、素材选择弹窗，统一用和素材库、画板同一套卡片外框，名字留在框里。",
      "**ComfyUI 工作流的控件值和新版页面一致。** 读写的同一份按名字保存的控件值，节点包升级后在中间加过控件的工作流不再错位；下拉里存着选项之外的数字时按节点默认值复位。",
    ],
    en: [
      "**A cleaner asset settings tab.** The Settings tab no longer draws a second divider on top of the tab bar; multi-group entities still keep their group separators.",
      "**Card frames wrap the whole card.** Setting cards and variants in asset details, the Recent edits cards on the editing home and the media picker now share the same card frame as the media library and boards, with the name inside.",
      "**ComfyUI workflow values match the new page.** The by-name widget values are read and written from one source, so workflows that gained a widget after a node-pack upgrade no longer shift; numeric values outside the choices reset to the node default.",
    ],
  },
  "v3.0.0": {
    zh: [
      "**智能体能操作这台电脑。** Computer Use 收成 apps / observe / act 三个工具：能在后台做的走辅助功能、不抢前台；标着「Mosael」的指针先滑到落点再动手，输入像真人一样逐字出现，做完的画面直接附在结果里。",
      "**外部宿主能把事交给 Mosael。** 新增 MCP 服务端和 `mosael` 命令行；外部应用拿一把限定工作区、按作用域放行的钥匙，确认卡可以在宿主那边当场点。",
      "**智能体能写代码。** 在信任目录里按内容搜、局部改，命令按前缀授权；也能在只挂项目副本的断网容器里跑，改完看整份 diff 再落回。",
      "**更长、更省的对话。** 超长工具结果落盘按需回查；提示缓存按模型设并显示命中率；子智能体单独选模型；对话能导出成 Markdown / JSONL。",
      "**技能与 Hooks。** 技能能收参数、能设成只给人用「/」点名；Hooks 在一轮里的四个时刻自动跑命令或工作流，调工具之前能拦下。",
    ],
    en: [
      "**The agent can operate this computer.** Computer Use is now three tools — apps / observe / act. Work that can happen in the background goes through Accessibility without stealing focus; a pointer labelled “Mosael” glides to each spot first, text is typed at a person's pace, and the window after the actions comes back with the result.",
      "**Other hosts can hand work to Mosael.** A new MCP server and the `mosael` command line; external apps get a key limited to one workspace and a set of scopes, and confirmation cards can be answered right inside the host.",
      "**The agent can write code.** Search by content and make targeted edits in trusted folders, with commands allowed by prefix; or run in an offline container that only sees a copy of the project, and review the whole diff before it lands.",
      "**Longer, cheaper conversations.** Oversized tool results are stored and read back on demand; prompt caching is set per model and shows its hit rate; subagents pick their own model; conversations export to Markdown / JSONL.",
      "**Skills and hooks.** Skills take arguments and can be reserved for people to invoke with “/”; hooks run commands or workflows at four points in a turn and can stop a tool call before it runs.",
    ],
  },
  "v2.17.4": {
    zh: [
      "**未知工具会自己改。** 工具分派层现在会列出本轮可用工具；模型猜错名字时能立刻看到正确选项，不再连续猜 `add_clip` / `set_bgm`。",
      "**素材和音频有明确入口。** 看画面用 `analyze_asset`，听音乐/声音用 `listen_to_audio`；时间线加 BGM 只走 `edit_timeline` 的 `insert_clip`。",
      "**助手用量页脚常驻。** 复制、保存到笔记、朗读、耗时、Token 与计费不需要悬停才出现；会话设置也不再显示自动放行历史流水。",
      "**ComfyUI 可选参考图更稳。** 没有参考素材时保留可选加载器和分支线，Krea2 文生图不再报 `switch` 缺失。",
      "**短信不再把受理当送达。** 新增腾讯云回执：管理台区分已提交、已送达、送达失败和待回执。",
    ],
    en: [
      "**Unknown tools self-correct.** The dispatch layer now lists the tools available this turn, so a wrong tool name immediately shows the valid choices instead of repeated guesses.",
      "**Assets and audio have clear entry points.** Use `analyze_asset` to see image/video content and `listen_to_audio` to judge music and sound; adding BGM to a timeline goes through `edit_timeline` with `insert_clip`.",
      "**The assistant usage footer stays visible.** Copy, save to note, read aloud, duration, tokens and billing no longer require hover; session settings also drop the auto-approval history.",
      "**ComfyUI optional references are stable.** Optional loaders and their branch wiring stay in the graph when no reference is supplied, so Krea2 text-to-image no longer fails with a missing `switch`.",
      "**SMS no longer treats acceptance as delivery.** Tencent Cloud delivery receipts now distinguish submitted, delivered, delivery failed and awaiting receipt in the admin console.",
    ],
  },
  "v2.17.3": {
    zh: [
      "**图片处理补齐了。** 新增图片背景移除、图片扩图和 2x / 4x 高清化；抠图输出透明 PNG，扩图四周各补 256px。",
      "**视频高清化到 1080p / 4K。** 5090 用 SeedVR2 分块放大并保留原音轨；4K 作为高质量档。",
      "**5080 也能分担扩图。** Qwen Image 2.1 Turbo INT8 作为扩图备用通道，显存不够时不必只等 5090。",
      "**没有出片参数的模型会说明。** 只收输入的模型不再留空标题，右栏明确写按默认规格生成。",
      "**管理台加载更完整。** 用户详情、短信模板等局部请求也补上 Skeleton，不再先露出空控件。",
    ],
    en: [
      "**Image processing is more complete.** Background removal, outpainting and 2x / 4x upscaling are now available; cutouts return transparent PNGs and outpainting pads 256px on every side.",
      "**Video upscaling reaches 1080p / 4K.** The 5090 uses SeedVR2 temporal chunking and keeps the original audio; 4K is the quality tier.",
      "**The 5080 can share outpainting.** Qwen Image 2.1 Turbo INT8 is a fallback outpainting route when the 5090 is busy or short on memory.",
      "**Models without output settings explain themselves.** Input-only models no longer leave an empty heading; the panel says they use their default size and duration.",
      "**The admin console loads more completely.** User details and SMS templates now use skeletons instead of exposing empty controls first.",
    ],
  },
  "v2.17.2": {
    zh: [
      "**H3 参考视频有独立入口了。** 新增「MiniMax H3 · 参考视频生视频」，只收参考视频，不再和参考图模型混在一起；参考图模型仍可继续用图或图+视频。",
      "**H3 也支持参考音频。** 参考图、纯参考视频两个模型都能附加最多 3 段参考音频，素材库和直链都行。",
      "**没给的参考槽位不会再拖垮整张图。** ComfyUI 提交前会剪掉未使用的参考图/视频/音频节点，空槽位不再让任务失败。",
      "**短信模板和邮件署名更完整。** 管理台可以维护多份腾讯云短信模板并按次选择；发件人署名改为「Mosael 团队」，验证码邮件不再重复发送。",
      "**随机种子退出公开表单。** 种子继续由服务端内部随机，用户表单里不再出现重复或无效的种子输入。",
    ],
    en: [
      "**H3 reference video has its own entry.** A new MiniMax H3 reference-video model accepts video only, separate from the reference-image model; the image model still accepts images or image + video.",
      "**H3 also takes reference audio.** Both H3 reference models can attach up to three audio references, from the asset library or a direct URL.",
      "**Unused reference slots no longer break the graph.** Before submitting, ComfyUI prunes unused reference image/video/audio nodes and their links, so an empty slot does not fail the whole job.",
      "**SMS templates and email signing are complete.** The admin console keeps multiple Tencent Cloud SMS templates and picks one per send; the sender is now “Mosael 团队” and verification emails are no longer sent twice.",
      "**Random seed leaves the public form.** The server still randomizes it internally; users no longer see duplicate or meaningless seed inputs.",
    ],
  },
  "v2.17.1": {
    zh: [
      "**像素量真的生效了。** Cloud 接受 `megapixels` 数值；Krea2 / Zimage 去掉隐藏的 1.5× 二段，选 1024 就出 1024，不再被 400 拒绝或悄悄放大。",
      "**H3 长片更好用。** 5090 的 H3 首段 / 续写加入注意力开关和 int8 VAE，像素量开放 0.25–1MP；续写提示词补上当前镜头，后续段落不再和首段脱节。",
      "**FLUX3 走正确采样。** 蒸馏版改为 16 步、CFG 1，并清掉跑不通的旧 SDXL / FLUX 入口。",
      "**管理台模型占比按积分聚合。** 概览里的模型占比图按实际扣费统计，成本口径不再和调用次数混在一起。",
    ],
    en: [
      "**Megapixels actually take effect.** Cloud accepts the numeric `megapixels` value; Krea2 / Zimage drop the hidden 1.5x second pass, so 1024 means 1024 instead of a 400 or a silent upscale.",
      "**Better H3 long takes.** The 5090 H3 open / continue workflows gain an attention toggle and int8 VAE, megapixels open from 0.25 to 1MP, and the continue prompt carries the current shot description.",
      "**FLUX3 samples correctly.** The distilled profile now uses 16 steps and CFG 1, and dead SDXL / FLUX entries are removed.",
      "**Admin model share is aggregated by credits.** The overview chart now reflects actual charges instead of mixing in call counts.",
    ],
  },
  "v2.17.0": {
    zh: [
      "**账号可以分组运营了。** 管理台新增用户组：一个账号可以属于多个组，账号编辑弹窗也能直接维护所属组。",
      "**邮件 / 短信群发和单账号私发进入管理台。** 可按用户组或具体账号发送，收件人入队时去重，逐条记录成功、跳过和失败原因。",
      "**短信通知模板自己配。** 管理台可维护多份腾讯云通知模板，发送时选用；只保存模板 ID，不保存 Secret。",
      "**桌面细节更整齐。** Dock 图标去掉外围白边并补回轻投影；生成配置弹窗拉开间距，行内文字动作不再带按钮式空白。",
      "**ComfyUI 工作流多开放一层尺寸控制。** `ResolutionSelector` 的像素量现在能单独选，官方图像 / 视频工作流同时给画幅比例和百万像素两档。",
    ],
    en: [
      "**Accounts can be grouped for operations.** The admin console adds user groups: one account can belong to several groups, and the account editor can maintain them directly.",
      "**Email / SMS broadcasts and direct messages live in the admin console.** Send by group or specific account, deduplicate recipients on enqueue, and record sent, skipped and failed recipients one by one.",
      "**Configure SMS notice templates yourself.** The admin console keeps multiple Tencent Cloud notice templates and picks one when sending; only ids are stored, never the secret.",
      "**Tidier desktop details.** The Dock icon loses its outer white edge and regains a soft shadow; the generation profile dialog gets proper section spacing, and inline text actions no longer carry button-like gaps.",
      "**ComfyUI workflows expose one more size control.** The ResolutionSelector's megapixels are now a first-class choice, alongside aspect ratio on official image and video workflows.",
    ],
  },
  "v2.16.3": {
    zh: [
      "**修好安装包里缺失的模型参考表。** 打包后的模型设置不再因为找不到 `model_reference.json` 报错；冻结后端会随包带上这张表。",
      "**品牌图标统一成浅色版。** 桌面安装包、浏览器扩展、网站 favicon 和管理台都使用同一枚浅色 Mosael 图标，深色模式不再换脸。",
      "**ComfyUI 图像编辑的参考图重新变成可选。** `reference_image` 绑定归一到 `reference_images`；带可选图片节点的编辑工作流可以在有图时参考、没图时直接文生图。",
      "**让 Mosael 装的那份 ComfyUI 跟到上游最新。** 自安装钉死版本从 0.45.0 推进到 0.47.0（上游 latest release），保留 0.45.0 作为离线降级路径。",
      "**支付下单防重复，对账不依赖生成 worker。** 同一用户 / 套餐 / 渠道复用未过期的待付款单；并发请求由数据库唯一约束兜住。关闭生成 worker 时，支付回调丢失仍会主动查单兜底。",
      "**年付 / 季付不再只显示一个月。** 订阅接口返回实际计费周期，设置页和管理台写明「月 / 季 / 年」，并优先展示到期最晚的有效套餐。",
    ],
    en: [
      "**The missing model reference table is in the bundle.** Model settings no longer fail with `model_reference.json` not found; the frozen backend ships the table.",
      "**One light brand mark everywhere.** The desktop installer, browser extension, website favicon and admin console all use the same light Mosael icon; dark mode no longer switches to another face.",
      "**Reference images are optional again in ComfyUI image editing.** The singular `reference_image` binding is normalized to `reference_images`; workflows with an optional image node can use a reference when supplied and fall back to text-to-image when not.",
      "**The ComfyUI Mosael installs now tracks upstream.** The pinned install moves from 0.45.0 to 0.47.0 (the upstream latest release), keeping 0.45.0 as the offline downgrade path.",
      "**No duplicate pending orders, and reconciliation no longer depends on the generation worker.** The same user / plan / channel reuses an unexpired pending order, and a database unique constraint stops concurrent requests. With the generation worker off, lost payment callbacks are still reconciled by polling.",
      "**Yearly and quarterly plans no longer read as one month.** The subscription API now returns the real billing period; settings and the admin console say month / quarter / year, and the active plan with the latest end date is shown first.",
    ],
  },
  "v2.16.2": {
    zh: [
      "**管理台能直接在账号行上处理了。** 搜索、状态 / 类型筛选和分页；封禁、删除、重置密码都在行内完成，详情补充创建时间、最近登录、验证、会话、设备和订单。",
      "**用量与账单更好核对。** 最近调用可按供应商、模型筛选、搜索和分页；订单时间精确到秒；「耗时」改名为「云端耗时」。",
      "**生成入口更直接，云端排队看得见。** AI Studio 生成输入框底部可直接选模型；MosaelCloud 生成任务显示排队位置与云端耗时，ComfyUI 产物文件名带服务器、工作流、时间和任务号。",
    ],
    en: [
      "**Manage accounts right from the row.** Search, status / type filters and pagination; ban, delete and reset password without opening the edit dialog, and details now include sign-up time, last login, verification, sessions, devices and orders.",
      "**Usage and billing are easier to audit.** Recent calls filter by provider and model with search and pagination; order times show seconds; Duration is now Cloud duration.",
      "**A more direct generation entry, and visible cloud queues.** Pick the model at the bottom of the AI Studio generation composer; MosaelCloud jobs show queue position and cloud duration, while ComfyUI artifacts carry server, workflow, time and job id in their names.",
    ],
  },
  "v2.16.1": {
    zh: [
      "**让智能体操作电脑更靠谱。** 看得见图的模型按型号参考表识别;截图文字带坐标、认中文，看不见图的模型也能照着点;桌面任务只走桌面操作工具。",
      "**被控制时看得清、停得下。** 每块屏幕一圈红边，顶部胶囊写明正在操作和 ⌘⇧Esc 急停。",
      "**统计实时走，输入框能缩回，竖屏视频不留黑边。** 会话统计在进行中的一轮里实时更新;创作会话的输入框发送后回到原高度;生成的视频卡贴着片子的比例。",
    ],
    en: [
      "**More reliable computer use.** Models that can see images are recognized from a built-in model reference; on-screen text comes with coordinates and Chinese support, so text-only models can click it too; desktop tasks stick to the desktop tools.",
      "**Clear while in control, easy to stop.** A full red border on every screen and a top pill that says Mosael is operating, with ⌘⇧Esc to stop.",
      "**Live stats, a composer that shrinks back, no black bars on vertical video.** Session stats update during a running turn; the creation composer returns to its normal height after sending; generated video cards fit the clip's aspect ratio.",
    ],
  },
  "v2.16.0": {
    zh: [
      "**单条字幕一键转成花字。** 某一条要单独变样时，在检查器里点「转成花字」,外观、位置和动效照搬，之后单独改，一步撤销。",
      "**网络素材可以标「场景示意」,署名清单单独下载。** 示意画面左上角一键压一行小字;导出后把素材署名存成能直接贴进简介的文本。",
      "**兼容方舟 /api/v3 的中转直接接。** 填中转地址和它自己的 Key 就能用 Seedance 等方舟模型;目录取不到时说明原因。",
      "**手机上直接批准确认卡，开着代理也能直连。** 长按通知即可批准或拒绝;打洞绕开代理 VPN 的隧道网卡。",
    ],
    en: [
      "**Turn a single subtitle into a title.** When one line needs its own look, click Turn into a title in the inspector: look, position and animation carry over, then style it on its own. One undo step.",
      "**Mark stock footage as illustrative, and download credits.** Put a small note in the corner of illustrative shots in one click; after export, save the media credits as text ready for a video description.",
      "**Ark /api/v3-compatible relays just work.** Enter the relay's address and its own key to use Seedance and other Ark models; when a catalog can't be fetched, the reason is shown.",
      "**Approve from the notification; direct connections work behind a proxy VPN.** Long-press a confirmation notification to approve or reject; hole punching avoids the proxy's tunnel interface.",
    ],
  },
  "v2.15.0": {
    zh: [
      "**资产是一张设定卡。** 参考图按角度和用途分组摆放，带关键词与配色;生成时在资产小条的预览里点名这次用哪套造型、表情或氛围，详情页一键「用它生成」。",
      "**模型跟上换代。** OpenAI 念字改走 Realtime、图像换到 gpt-image-2.6,Google 视频换到 Gemini Omni,新增可灵 4.0;即将停服的旧模型和音色升级时自动迁移。",
      "**方舟、百炼、Evolink 目录对齐官方。** 已关停的模型不再出现;修掉了参考图、首帧和参考音频被悄悄丢掉的几处问题。",
      "**本机模型更强。** 人声分离默认换成 BS-RoFormer,转写新增 Qwen3-ASR 高精度档和 WhisperX Turbo,F5-TTS 升到 1.2。",
    ],
    en: [
      "**Assets are character sheets.** Reference images are grouped by angle and purpose, with keywords and a palette; when generating, pick which outfit, expression or mood to use from the asset chip's preview, or start from the asset page with Generate with it.",
      "**Models keep up with their successors.** OpenAI speech moves to Realtime and images to gpt-image-2.6, Google video moves to Gemini Omni, and Kling 4.0 is added; retiring models and voices are migrated automatically on upgrade.",
      "**Ark, Bailian and Evolink catalogs match the vendors.** Retired models are gone, and several cases where reference images, first frames or reference audio were silently dropped are fixed.",
      "**Stronger local models.** Vocal separation now defaults to BS-RoFormer, transcription adds a high-accuracy Qwen3-ASR tier and WhisperX Turbo, and F5-TTS moves to 1.2.",
    ],
  },
  "v2.14.0": {
    zh: [
      "**手机在外也能点对点直连。** 打洞支持 IPv6:运营商的 IPv4 NAT 打不穿时，两头的公网 IPv6 直接连上，不经 Cloud 中转。",
      "**直连更稳，失败也说得清。** 修掉了让打洞时灵时不灵的两个问题；没打通时「我的」页写明卡在哪一步、每个地址停在哪。",
      "**系统通知说清是哪件事。** 推送写明任务、结果和来自哪台电脑，点开直达；通知内容端到端加密。",
      "**iPhone 端更顺手。** 素材本地缓存、离线先看上次的列表；创作页写字区撑满整页，空状态统一居中。",
    ],
    en: [
      "**Direct connections from anywhere.** Hole punching now works over IPv6: when the carrier's IPv4 NAT can't be crossed, the phone and computer connect over public IPv6 without going through the Cloud relay.",
      "**Steadier direct connections, clearer failures.** Two bugs that made punching hit-or-miss are fixed; when it fails, the Me tab shows which step stopped and where each address got stuck.",
      "**Notifications say what happened.** Pushes name the task, its result and which computer it came from, and open straight to it; contents are end-to-end encrypted.",
      "**A smoother iPhone app.** Assets are cached locally and lists show the last snapshot offline; the create page's writing area fills the screen and empty states are centered consistently.",
    ],
  },
  "v2.13.0": {
    zh: [
      "**统一能力目录，工具按需加载。** 桌面、浏览器和插件工具共用一个入口：模型先搜再调，一轮最多发 12 个插件工具的完整定义，其余留在目录里随时可用；用过的下一轮自动进工具表，按中文名、工具名或工作流路径都能找到。",
      "**DeepSeek 写在正文里的工具调用会真的执行。** 运行时在流里把 DSML 标记还原成真正的工具调用，不再把乱码印给用户；历史回复升级时自动清理。",
      "**时间线更可信。** 旁白、思考和工具卡按实际顺序排列，排队中的工具不再显示成功；中断时保留已经说出的内容，说明只出现一次。",
      "**本机代码可取消。** 本机代码改为后台任务，在任务中心里可见、可取消，出错时说清原因。",
      "**人像美颜内置 YuNet 人脸检测**，不需要额外下载模型。",
    ],
    en: [
      "**One capability catalog, tools loaded on demand.** Desktop, browser and plugin tools share one entry point: the model searches first and then calls. At most 12 plugin tools send full definitions per turn; the rest stay searchable and callable, a tool used once joins the next turn's list, and lookups accept display names, tool names or workflow paths.",
      "**DeepSeek tool calls written into the reply now run.** The runtime turns DSML markup in the stream back into real tool calls instead of printing it; stored replies are cleaned on upgrade.",
      "**A timeline you can trust.** Narration, thinking and tool cards appear in the order they happened, queued tools no longer show as succeeded, and an interrupted turn keeps what was already said with a single notice.",
      "**Host code can be cancelled.** Host code now runs as a background job, visible and cancellable in the task center, and failures say why.",
      "**Portrait retouching ships with YuNet face detection**, so no extra model download is needed.",
    ],
  },
  "v2.12.0": {
    zh: [
      "**Mosael iPhone 客户端首次发布。** 通过 TestFlight 分发，账号先于电脑，支持 MosaelCloud、扫码与服务器地址；同一 Wi‑Fi 优先局域网直连，不在同一网络时先打洞、再走 Cloud 中转。",
      "**连接路径可以手动固定。** 「我的 → 连接 → 连接路径」可在自动 / 仅局域网 / 仅点对点 / 仅中转之间切换；切换立即验证，失败恢复原连接。",
      "**移动端工作流补齐。** 四个分区、逐字流式对话、过程时间线、确认卡、素材全屏预览、相册式图片查看、分享扩展、推送与实时活动；视频支持左右 10 秒快退 / 快进和拖动进度。",
      "**剪辑与素材继续加厚。** 32 个分类滤镜、15 个艺术字模板与 20 个动效；字幕可放在任意位置，剪口去爆音、导出自检、字幕安全区；网络素材搜索与导入补齐。",
      "**智能体插话与工具按需发送。** 只有模型真正读到插话才切段，pending steer 可撤回；移动端继续电脑对话时按工作台继承工具，ComfyUI 工作流工具按需出现。",
    ],
    en: [
      "**The Mosael iPhone app is here.** Distributed through TestFlight, account-first, with MosaelCloud, QR code and server-address connections; the same Wi‑Fi prefers a LAN connection, while other networks try hole punching before falling back to the Cloud relay.",
      "**Connection paths can be pinned.** Me → Connection → Connection path switches between Automatic, LAN only, Direct only and Relay only. A switch is verified immediately and failure restores the previous connection.",
      "**The mobile workflow is complete.** Four tabs, streamed replies, the process timeline, confirmation cards, full-screen media, a photo-style image viewer, the share extension, notifications and Live Activities; video supports 10-second rewind / forward and scrubbing.",
      "**Editing and media keep growing.** 32 categorized filters, 15 artistic-text templates and 20 entrance / exit / loop effects; subtitles anywhere on frame, cut de-click, export self-check and subtitle safe areas; stock-media search and import.",
      "**Steering at the model boundary and on-demand tools.** An answer splits only when the model actually consumes a steer, and pending steers can be withdrawn; continuing a desktop conversation on the phone inherits the right toolset, with ComfyUI workflow tools loaded on demand.",
    ],
  },
  "v2.11.0": {
    zh: [
      "**MosaelCloud 接入 RTX 5080 官方 Workflow。** 新增 Qwen Image 2.1 Turbo、Krea2 Turbo 与 MiniMax Music 3；5080 使用独立清单，只包含这台机器实际能跑的节点和模型。",
      "**管理台更容易核对运行状态。** 新增调用、新增账号、收入和模型占比图表；账号详情补创建时间、最近登录、验证状态、有效会话、设备、订单与近 30 天用量。",
      "**成本规则显示模型名，官方积分价只读。** MosaelCloud 的规则显示目录里的模型名，不再显示 UUID；云端积分单价由目录同步，本地不能修改或删除。",
      "**Cloud 转发不再占满数据库连接池。** 社区页并发打开多张卡片时，转发等待云端期间会把请求连接还回池子，不再拖垮认证请求。",
    ],
    en: [
      "**MosaelCloud now runs RTX 5080 workflows.** Qwen Image 2.1 Turbo, Krea2 Turbo and MiniMax Music 3 are available through a dedicated 5080 manifest that only includes the nodes and models that machine can actually run.",
      "**The admin console is easier to audit.** New charts cover calls, sign-ups, revenue and model share; account details now include creation time, last login, verification, active sessions, devices, orders and 30-day usage.",
      "**Cost rules show model names, and official credit prices are read-only.** MosaelCloud rules use the catalog display name instead of a UUID; cloud credit prices are synced and cannot be edited or deleted locally.",
      "**Cloud relays no longer exhaust the database pool.** Waiting for Cloud now returns the request connection first, so opening many community cards no longer takes authentication requests down with it.",
    ],
  },
  "v2.10.3": {
    zh: [
      "**MosaelCloud 的官方 ComfyUI 生图补齐了。** 新增 Z-Image Turbo、MOSS-Image、Qwen Image 2.1 文生图与图像编辑；Krea2 换成新的两段式图，并支持可选参考图。",
      "**生图更快、结算更准。** Qwen 与 MOSS 使用 4 步加速 LoRA，Z-Image 与 Krea2 减少放大步数；视频按秒计费，每个工作流只返回一个成品。",
      "**Windows 顶栏的底边补齐了。** 系统按钮不再盖住顶栏分割线；官网管理台的供应商弹窗也改成头尾固定、内容单独滚动。",
    ],
    en: [
      "**MosaelCloud's official ComfyUI image lineup is complete.** Z-Image Turbo, MOSS-Image, Qwen Image 2.1 text-to-image and image editing are now available; Krea2 uses the new two-stage graph and accepts an optional reference image.",
      "**Faster images and correct billing.** Qwen and MOSS use 4-step acceleration LoRAs, while Z-Image and Krea2 take fewer upscale steps; video is billed by the second and every official workflow returns exactly one artifact.",
      "**The Windows title bar has its bottom border again.** Native window buttons no longer cover it, and the website's provider dialog keeps its header and footer fixed while the form scrolls.",
    ],
  },
  "v2.10.2": {
    zh: [
      "**Mosael Cloud 的模型名不再显示 UUID。** 智能体底部的对话模型选择器、右侧「智能体环境」、模型设置弹窗和生成引擎工具卡都读模型目录里的显示名；原始 id 只在排查时保留。",
      "**设置页和对话页对同一个模型说同一个名字。** 「AI 对话 → 默认模型」、会话里的模型选择器与工具卡不再一个显示 deepseek/deepseek-v4.1-flash-fast、另一个显示 95ca58f2…。",
    ],
    en: [
      "**Mosael Cloud models no longer show their UUID.** The chat model picker, the agent inspector, the model settings dialog and the generation-engine tool card all use the catalog display name; the raw id is kept only as a secondary line or hover hint for troubleshooting.",
      "**Settings and chat now use the same name for the same model.** The AI chat default model, the session picker and the tool card no longer disagree between deepseek/deepseek-v4.1-flash-fast and 95ca58f2….",
    ],
  },
  "v2.10.1": {
    zh: [
      "**同一份素材只存一次文件。** 重复导入同内容图 / 视频时复用已有文件；删除时最后一份才清目录，批量删除共享文件也不会留下空目录。通用上传与蒙版另有 2 GiB / 40 MiB 硬上限。",
      "**删除前先说清楚影响。** 素材详情列出画板、工作流和时间线引用；资产、3D 场景和导入模型仍被引用时直接拒绝并点名来源。外部参考库素材不会再被上传成公网直链。",
      "**变体按生效值继承。** 音色、真人 / 授权与参考图按角色合并：变体覆盖同角色，其余角度保留母体；素材详情补上出处和「用在哪里」。",
      "**列表更紧凑，画布浮窗更清楚。** 资产、参考库、素材库、画板、工作流与 3D 场景网格一起收紧；画布浮窗的阴影在图片上不再消失，图片格悬停也不再弹出整段提示词。",
    ],
    en: [
      "**Identical media is stored once.** Re-importing the same image or video reuses the existing file; deleting removes the directory only with the last copy, and bulk deletion no longer leaves empty shared directories. General uploads and masks now have hard 2 GiB / 40 MiB limits.",
      "**Deletion explains its impact first.** Asset details list board, workflow and timeline references; assets, 3D scenes and imported models still in use are refused with the sources named. External reference-library media is no longer uploaded to a public link.",
      "**Variants inherit effective values.** Voice, real-person / licensing and reference images merge by role: a variant overrides its own role while the parent keeps the other angles; asset details now show provenance and where it is used.",
      "**Tighter libraries, cleaner canvas windows.** Asset, reference, media, board, workflow and 3D scene grids are denser; canvas window shadows no longer vanish over images, and image-cell hover no longer opens the full prompt.",
    ],
  },
  "v2.10.0": {
    zh: [
      "**模型和节点是两个页签。** 「模型」是全局模型库，没选中节点也能按目录浏览、按名字/标题/触发词搜索、搜索下载和看详情；「节点」只讲当前节点。",
      "**节点参数可以直接改。** 节点页签与 AI Studio 右栏共用一套参数表单：文本和数字失焦或回车写回，下拉和开关立即写回画布；没有模型槽的自定义节点也能编辑。",
      "**模型卡是一张完整网格卡。** 3:4 封面撑满列宽，NSFW/来源角标和悬停解锁沿用模型库；缩略图骨架不再在数据回来后盖白整列。",
      "**打开模型详情不再闪背景。** 模型库按需加载，悬停卡片或下载按钮时先预取；右侧栏在模块到达前保留原来的模型网格。",
    ],
    en: [
      "**Models and nodes are two tabs.** Models is a global library that can browse by folder, search by name, title or trigger words, download and open details without selecting a node; Node only describes the current node.",
      "**Node parameters are editable.** The node tab uses the same parameter form as AI Studio's right rail: text and numbers commit on blur or Enter, while selects and toggles write back to the canvas immediately. Custom nodes without model slots can edit too.",
      "**Model cards are full grid cards.** A 3:4 cover fills each column, with the same NSFW and source badges and hover reveal as the model library; thumbnail skeletons no longer wash out the column when data arrives.",
      "**Opening a model no longer flashes the sidebar.** The model library loads on demand and prefetches on card or download-button hover, keeping the existing model grid until the module arrives.",
    ],
  },
  "v2.9.0": {
    zh: [
      "**ComfyUI 模型可以按名字找。** 下载框直接搜 HuggingFace、ModelScope、Civitai，候选带来源、文件名、大小和底模；只让选中那条转圈。",
      "**候选可按来源筛选。** 全部、HuggingFace、ModelScope、Civitai 分段切换，各来源数量一眼可见。",
      "**工具卡输入输出统一。** 展开固定为输入 → 输出，原始参数/原始输出各自收起；失败只出现一行，不再套一张和结果同等分量的卡。",
      "**插话和确认卡跟随真实轮次。** 模型真正读到插话才切段；确认卡只作废本轮，流式草稿不再藏住后台任务回执。",
      "**网格卡片是一张完整的卡。** 素材、实体、画板、3D 场景和工作流统一圆角外框，封面通栏铺满，骨架也同步同一套形状；表单输入框、下拉和文本域也统一了圆角与描边。",
    ],
    en: [
      "**ComfyUI models are searchable by name.** The download dialog searches HuggingFace, ModelScope and Civitai, showing source, file name, size and base model, and only the selected candidate spins.",
      "**Candidates filter by source.** Switch between All, HuggingFace, ModelScope and Civitai; each source shows its count.",
      "**Tool cards share one input/output layout.** Expanded cards read Input → Output, with raw input and raw output folded away; failures use one line instead of a card as heavy as the result.",
      "**Steering and confirmation cards follow the real turn.** A steer splits the answer only when the model consumes it, and confirmation cards expire per turn; streaming drafts no longer hide job receipts.",
      "**Grid cards are one solid card.** Assets, entities, boards, 3D scenes and workflows share a rounded outer frame with a full-width cover, and their loading skeletons use the same shape; form inputs, selects and textareas now share one radius and border too.",
    ],
  },
  "v2.8.1": {
    zh: [
      "**智能体工具按需检索。** 桌面控制与浏览器工具不再每轮全量发送，需要时由 `tool_search` 找到、`run_tool` 执行；子智能体也能安全地查只读工具。",
      "**项目与时间线更容易找。** 新增 `get_project` / `list_sequences`，一个项目下有多条时间线时能先列出来再编辑；`edit_timeline` 在 ComfyUI 工作台里也能用。",
      "**计划不再裂成两份。** 同一份任务计划有稳定 id，模型重写步骤文字时历史只保留最新状态；`new_plan` 才开启另一份计划。",
      "**工具报错更可恢复。** 未知工具会给出近似名称；被忽略的多余参数会回报给模型。",
    ],
    en: [
      "**Agent tools are loaded on demand.** Desktop-control and browser tools are no longer sent every turn; `tool_search` finds them and `run_tool` executes them, while subagents can still search and run only read-only tools.",
      "**Projects and timelines are easier to find.** New `get_project` and `list_sequences` tools expose every timeline in a project, and `edit_timeline` now works in the ComfyUI workbench too.",
      "**Plans no longer split in two.** A task plan keeps a stable id while it is updated; rewording its steps replaces the latest snapshot instead of adding another history entry. `new_plan` starts a different plan.",
      "**Tool errors are recoverable.** Unknown tool names come back with close matches, and unsupported arguments ignored by the server are reported back to the model.",
    ],
  },
  "v2.8.0": {
    zh: [
      "**任务进度出现在 macOS 原生灵动岛。** 独立 NSPanel 浮层显示运行中的进度,完成/失败在原位切换成对勾/叹号;Windows 仍保留任务中心转圈、数量和提示。",
      "**顶栏只放小元素。** 标题、详情与进度条从刘海下方展开,不再被中间硬件区域遮挡;多条任务超出最大高度时在面板内滚动。",
      "**形态随内容变化。** 单条约 380×60,多条最多 520 宽;顶部贴屏幕、只有底角圆,没有描边、阴影或第二层卡片。",
      "**官网支持 mosael.cn。** 与 mosael.com 同一份内容;备案号只在 .cn 显示,www.mosael.com 统一跳到主域。",
    ],
    en: [
      "**Task progress now appears in a native macOS Dynamic Island.** A separate NSPanel shows running progress and flips to a check or alert when a task finishes; Windows keeps the task-center spinner, count and toast.",
      "**The header only holds small elements.** Titles, details and progress bars expand below the notch instead of being covered by the center hardware area, and long lists scroll inside the panel.",
      "**The shape follows its content.** One task is about 380×60 and multiple tasks grow to 520 wide; the top is flush with the screen, only the bottom corners are rounded, with no borders, shadow or second card.",
      "**The website now serves mosael.cn.** It mirrors mosael.com, shows the ICP filing only on .cn, and redirects www.mosael.com to the primary domain.",
    ],
  },
  "v2.7.0": {
    zh: [
      "**图片格新能力：灯光、裁切、重绘。** 方向球定打光，拖框裁切，涂一块让模型重画、蒙版外一个像素都不变。",
      "**大操作直接是弹窗。** 裁切、灯光、重绘点开就是一个弹窗，不再先挂面板、再点开一层。",
      "**ComfyUI 工作流自己决定上不上画板。** 默认不上，在工作流库里打开「在画板上用」；操作条上的能力全部直接摆出来。",
      "**ComfyUI 只交回真正的结果。** 局部重绘工作流不再把中间那张「画着蒙版的预览」当成结果。",
    ],
    en: [
      "**New image abilities: Relight, Crop, and Repaint.** Set the light with an orb, drag a crop frame, or paint an area for a model to redraw while every pixel outside the mask stays the same.",
      "**Big controls open straight into a dialog.** Crop, Relight, and Repaint open one dialog instead of a panel with another dialog inside.",
      "**ComfyUI workflows opt in to boards.** They stay off by default; turn on Use on boards in the workflow library. Every ability now sits directly on the action bar.",
      "**ComfyUI returns only real results.** Inpainting workflows no longer hand back the intermediate mask preview as the result.",
    ],
  },
  "v2.6.15": {
    zh: [
      "**3D 场景在别处被改过之后还能保存。** 撞上新版本时换成最新那份并提示，不再从此存不上。",
      "**AI Studio 的图像模型也能选画幅。** 模型声明了的参数就能选，AI Studio、画板、工作流节点一套规则。",
      "**批量操作不再吞掉失败。** 有失败时说清成功几项、失败几项，勾选里只留失败的那几项。",
      "**确认卡先核对参数。** 智能体传错参数时当场拒绝并点名，不再悄悄用缺省值。",
    ],
    en: [
      "**3D scenes keep saving after an edit elsewhere.** A conflicting save now switches to the latest version and tells you, instead of failing from then on.",
      "**Image models in AI Studio can pick an aspect ratio.** Any parameter a model declares is offered, with one rule shared by AI Studio, boards, and workflow nodes.",
      "**Batch actions no longer hide failures.** You see how many succeeded and failed, and only the failed items stay selected.",
      "**Confirmation cards check their parameters.** Wrong arguments from the agent are rejected up front with the field named, instead of silently falling back to defaults.",
    ],
  },
  "v2.6.14": {
    zh: [
      "**Windows 滚动条不再挤占页面。** 改成悬浮滚动条，滚动条出现时页面不再变窄、跳动。",
      "**窄窗口里 AI Studio 不再被右栏盖住。** 右栏在窄窗口默认收起、点开才浮在上面，标题和输入框完整可见。",
      "**导航与选中态更清楚。** 900 高的窗口里导航放得下；亮色主题选中和悬停分得开；项目列表页侧栏亮「剪辑」。",
      "**控件高度和间距统一。** 管理页节头按钮与工具栏同高，笔记图标按钮回到统一刻度，成本规则价格贴住右边。",
    ],
    en: [
      "**Windows scrollbars no longer take up space.** Overlay scrollbars keep pages from narrowing and jumping when a scrollbar appears.",
      "**AI Studio's side panel no longer covers content in narrow windows.** It starts collapsed below 1180px and floats on top only when opened, so the title and composer stay visible.",
      "**Clearer navigation and selection.** The sidebar fits in a 900px-tall window, selected and hovered items are distinct in light mode, and the project list highlights Editor.",
      "**Consistent control heights and spacing.** Admin section buttons match the toolbar below, note icon buttons return to the shared scale, and cost-rule prices align to the right edge.",
    ],
  },
  "v2.6.13": {
    zh: [
      "**Cloud 生成不再重复扣费。** 提交使用稳定幂等键；后端重启后接着查同一个远端任务，取消会尝试取消上游，重复点击或重试不会再次提交。",
      "**提交中的任务有确定结局。** 提交前先落库，崩溃后收尾而不是自动重提；排队超过 1 小时会失败并释放预占积分，没有生成 worker 时直接拒绝新任务。",
      "**邮箱密码账号能在应用内开启 TOTP。** MFA 设置会带上当前密码，不再因为中继丢掉校验字段而失败。",
      "**智能体同时运行的回合有上限。** 最多 8 轮真正执行，其余排队；停止按钮可以撤回还没开始的一轮。",
    ],
    en: [
      "**Cloud generation no longer charges twice.** Submissions use a stable idempotency key; after a restart the backend resumes polling the same remote job, cancellation tries to cancel upstream, and repeated clicks or retries do not submit again.",
      "**Tasks in flight have a definite outcome.** Submission is persisted first, crashes are reconciled instead of resubmitted, jobs queued for more than an hour fail and release their reserved credits, and new jobs are rejected when no generation worker is available.",
      "**Email/password accounts can enable TOTP in the app.** MFA setup now forwards the current password instead of failing when the relay drops the verification field.",
      "**Running agent turns are bounded.** At most eight turns execute at once and the rest queue; Stop can withdraw a turn that has not started.",
    ],
  },
  "v2.6.12": {
    zh: [
      "**思考中停止不再留下空气泡。** 停在第一句回答之前会明确写「还没开始回答就停下了」，已经产生的思考内容照常保留。",
      "**失败卡显示真正原因。** 连接中断、授权过期和供应商错误不再被半截回答盖住；ComfyUI 工作台与普通对话使用同一份失败摘要。",
      "**ComfyUI 工作台复制不再变成 `Text`。** 复制右侧智能体回复时直接写入宿主选区，不再受底层画布文本节点影响。",
      "**Prompt 契约收紧。** 插件技能必须写明 `插件 id:技能名`；素材分析区分观察与推断；发布文案按平台、标题上限与事实边界生成。",
    ],
    en: [
      "**Stopping during thinking no longer leaves an empty bubble.** Stopping before the first sentence now says it stopped before answering, while keeping whatever thinking was already shown.",
      "**Failure cards show the real cause.** Connection loss, expired authorization and provider errors are no longer hidden behind a partial answer; the ComfyUI workbench and regular chat share the same failure summary.",
      "**Copying from the ComfyUI workbench no longer turns into `Text`.** Copying an agent reply writes the host selection directly, independent of the underlying canvas text node.",
      "**Tighter prompt contracts.** Plugin skills must be named `plugin id:skill name`; asset analysis separates observation from inference; publish copy follows the target platform, title limit and fact boundaries.",
    ],
  },
  "v2.6.11": {
    zh: [
      "**作答或首次发送后，进度立刻出现。** 选择卡点完、消息发出、语音说完，会话马上进入运行中并刷新对话与队列，不再等空闲轮询的那 10 秒。",
      "**Windows 全屏预览右上角不再被系统按钮压住。**「打开原图」、保存和关闭一起让开最小化/最大化/关闭，图片与视频的全屏查看不会再点不到。",
      "**自带 FFmpeg 安装源更新到 9.1。** 需要让 Mosael 安装完整版 FFmpeg 时，拿到的是当前发行构建。",
    ],
    en: [
      "**Progress appears as soon as you answer or send the first message.** A question choice, a sent message or a voice utterance immediately puts the session into running and refreshes the transcript and queue, instead of waiting up to 10 seconds for the idle poll.",
      "**Windows full-screen preview no longer sits under the system buttons.** Open original, save and close all move left of minimize/maximize/close, so image and video previews stay clickable.",
      "**The bundled FFmpeg installer source moves to 9.1.** Installing a full FFmpeg build now fetches the current release build.",
    ],
  },
  "v2.6.10": {
    zh: [
      "**Kimi Code 额度恢复正常显示。** 适配新的 5 小时 / 7 天聚合额度结构，月度窗口也有独立标签；额度怎么查、怎么显示不再受上游回包结构变化影响。",
      "**供应商错误保留真正原因。** 订阅刷新失败、上游 500、本机端点未启动等长错误不再只显示调用栈尾部，用户能直接看到「Refresh token expired」或「服务不可达」这类根因。",
    ],
    en: [
      "**Kimi Code quotas show up again.** The new 5-hour / 7-day aggregate usage shape is supported, with separate labels for monthly windows, so the quota card no longer depends on which response shape the upstream returns.",
      "**Provider errors keep the real cause.** Long subscription-refresh, upstream 500 and local-endpoint errors no longer show only the tail of a stack trace; the actionable cause such as “Refresh token expired” stays visible.",
    ],
  },
  "v2.6.9": {
    zh: [
      "**后台轮询更快，也更省内存。** 任务中心不再为了找几条运行中的任务扫描整段历史；用量统计和会话列表只读取需要的字段，真实工作区的任务列表中位耗时从约 24ms 降到约 3ms。",
      "**存储清理补上中断转码残片。** 管理页会列出素材目录里遗留的 `.part` 文件，可全选、确认并删除；正在写入的文件、素材原件、正式代理和缩略图都会保留。自动升级快照只保留最近三份，数据目录不再无限增长。",
      "**画板和工作流升级到新版画布引擎。** 节点选择、拖拽、删除、连线、提示线和工作流检查器的行为保持不变。",
    ],
    en: [
      "**Background polling is faster and lighter.** The task center no longer scans the whole history to find a few running jobs, while usage summaries and session lists read only the fields they need; the real-workspace task list went from about 24 ms to about 3 ms.",
      "**Storage cleanup now finds interrupted transcodes.** The admin page lists leftover .part files in asset directories and supports select-all, confirmation and rechecking; active writes, originals, published proxies and thumbnails stay. Automatic upgrade snapshots keep only the latest three, so the data directory no longer grows without bound.",
      "**Boards and workflows move to the new canvas engine.** Node selection, dragging, deletion, connections, reference hints and the workflow inspector keep their behaviour.",
    ],
  },
  "v2.6.8": {
    zh: [
      "**AI Studio 成为默认首页。** 剪辑项目有独立的项目浏览页；对话 / 创作 / 轨迹、左右侧栏与引擎参数统一为图标交互，分组会话不再额外缩进。",
      "**智能体知道你在操作什么。** 时间线片段、素材、笔记选区、画板格子和工作流节点都会进入当前会话上下文；这些选区只用于理解指代，不改变权限或项目归属。",
      "**智能体可以整理受信任的本地工作目录。** 支持列目录、读写、搜索、移动、删除和导入素材；本机命令使用结构化参数、工具白名单、信任目录与确认卡。",
    ],
    en: [
      "**AI Studio is now the default home.** Video projects have a dedicated browser; conversation/create/trace, both sidebars and engine settings share icon controls, and grouped sessions no longer add indentation.",
      "**The agent knows what you are working on.** Timeline clips, media, note selections, board cells and workflow nodes now enter the session context as references only — never as permissions or project ownership.",
      "**The agent can organize trusted local work folders.** It can list, read, write, search, move, delete and import media; local commands use structured arguments, an allowlist, trusted directories and confirmation cards.",
    ],
  },
  "v2.6.7": {
    zh: [
      "**Computer Use 补齐到可用的本地操作层。** L1/L3 都支持元素 token、拖拽、指针按下/抬起、中键/三击、修饰键、按住键、水平滚动、批量动作、等待与断言；截图、批量和 OCR 现在能直接回到模型上下文。",
      "**桌面敏感能力有硬边界。** 剪贴板读写要求部署管理员且每次确认；OCR 使用本地 macOS Vision；全屏截图遇到受保护应用直接拒绝。",
      "**从视频抽音轨。** 新增 `extract_audio`，链接只要求音频时也会自动处理带画面的回源文件。",
    ],
    en: [
      "**Computer Use now covers the local operation layer.** L1 and L3 support element tokens, dragging, pointer down/up, middle/triple click, modifiers, held keys, horizontal scrolling, batches, waits and assertions; screenshots, batch results and OCR come back into the model context.",
      "**Sensitive desktop capabilities have hard edges.** Clipboard access requires a deployment admin and explicit approval each time; OCR uses local macOS Vision; full-screen capture refuses protected apps.",
      "**Extract audio from video.** The new `extract_audio` tool creates a separate .m4a and keeps the original video; link imports that request only audio also handle video-only responses.",
    ],
  },
  "v2.6.6": {
    zh: [
      "**修复 MosaelCloud 任务模型定价缺单位导致的生图拒绝。** 图片 / 视频 / 音频能力显式记录，价格必须覆盖每个预留计量单位；管理台改为按单位填写价格，缺价格时给出可诊断的原因。",
      "**订阅 MosaelCloud 的弹窗更完整。** 套餐加载时显示骨架；没有在线套餐或支付渠道时显示空状态和下一步；Windows 上支付宝扫码区不再出现内嵌页滚动条。",
      "**管理台表单统一。** 输入框、下拉、按钮和弹窗统一到 shadcn 标准密度，不再混用官网营销页的大字段样式。",
    ],
    en: [
      "**Fixes MosaelCloud job pricing gaps that rejected every image.** Image, video and audio capabilities are now explicit, and a price must cover every reserved unit; the admin console edits prices by unit and reports the missing unit instead of only providerErr+cloudRejected.",
      "**The MosaelCloud subscription dialog is complete.** Plan loading uses skeletons, unavailable plans or payment channels show a real empty state with the next step, and the Alipay QR area no longer renders inner scrollbars on Windows.",
      "**Admin forms share one density.** Inputs, selects, buttons and dialogs now use the shadcn control scale instead of inheriting the marketing site's oversized fields.",
    ],
  },
  "v2.6.5": {
    zh: [
      "**屏幕 + 摄像头在 Windows 上不再丢摄像头声音。** 抓屏开始后重新采集麦克风，摄像头画面继续使用已预热的流；新麦克风打不开时退回纯画面，不取消整次双路录制。",
      "**屏幕 + 麦克风显示实时电平和设备选择。** 打开麦克风开关后，录制前就能看到电平、选择设备并在需要时申请授权；录制中继续显示同一条麦克风。",
    ],
    en: [
      "**Screen + camera no longer loses camera audio on Windows.** The microphone is re-opened after screen capture starts while the camera picture keeps its warmed-up stream; if the new microphone cannot open, the camera file falls back to video-only instead of cancelling both captures.",
      "**Screen + microphone now shows a live level and device picker.** With the microphone switch on, you can check the level, choose a device and request permission before recording; the same microphone stays visible while recording.",
    ],
  },
  "v2.6.4": {
    zh: [
      "**Windows 安装包改名为 Mosael-Setup-<版本>.exe。** 文件名不再带空格，GitHub、R2 下载源与更新元数据一致，修复配置了 R2 更新源时 Windows 应用内更新下载 404。",
    ],
    en: [
      "**The Windows installer is now named Mosael-Setup-<version>.exe.** With no spaces in the name, GitHub, the R2 mirror and the update metadata agree — fixing 404s for Windows in-app updates when the R2 update source is configured.",
    ],
  },
  "v2.6.3": {
    zh: [
      "**新模板「漫剧单集」。** 对白镜头由视频模型出片时一起念出台词，同一个角色全集用同一把嗓子。",
      "**关键帧不再画成几宫格。** 三视图、设计稿先拆成单张视图再交给出图模型；拿不到单张图时直接报错说明。",
      "**3D 白模同一个地点只搭一份布景。** 物体可以只属于某几个镜头，每镜只放自己的相机和人偶。",
      "**智能体能「听」音频。** 量出削波、断档、卡顿、硬切、响度、速度与音色，附频谱图，还能比较两个声音差在哪。",
      "**检查更新直接下载并安装。** 下载进度和「重启并安装」在同一条提示里更新，不再把人送去网页。",
    ],
    en: [
      "**New template: Drama episode.** Dialogue shots speak their lines as the video model renders them, and each character keeps one voice for the whole episode.",
      "**Keyframes no longer come out as grids.** Turnarounds and design sheets are split into single views before they reach the image model; if no single view is available, the run stops with a clear error.",
      "**One set per location in 3D blockouts.** Objects can belong to specific shots, so each shot adds only its own camera and figures.",
      "**The agent can listen to audio.** It measures clipping, dropouts, stutter, hard cuts, loudness, tempo and timbre with a spectrogram, and compares how two clips differ.",
      "**Check for updates installs in place.** Download progress and Restart and install appear in the same notice instead of opening a webpage.",
    ],
  },
  "v2.6.2": {
    zh: [
      "**修复 Windows 上支付宝二维码白屏。** 与 Revornix 对齐为纯二维码模式：`qr_pay_mode=4`、`qrcode_width=200`，界面只显示 200×200 正方形二维码，不再嵌入整页。",
    ],
    en: [
      "**Fixes the blank Alipay QR on Windows.** Payment now matches Revornix's QR-only mode: qr_pay_mode=4 with qrcode_width=200, rendered in a 200×200 square without embedding the full page.",
    ],
  },
  "v2.6.1": {
    zh: [
      "**管理台可以接入万相 Wan。** 阿里云百炼与千问 AI 使用同一套任务链路，支持 Wanx 图片、Wan3 / 2.7 视频、旧版参数映射、首尾帧与参考图。",
      "**复杂配置改用代码编辑器。** ComfyUI 工作流和价格分量获得与应用内一致的语法高亮、行号、括号匹配与折叠。",
      "**支付宝网页支付不再白屏。** 支付表单在本地生成并直接显示方形扫码区，CSP 只允许支付宝生产与沙箱收银台。",
    ],
    en: [
      "**The admin console can add Wan as an upstream.** Model Studio and Qianwen AI share one job pipeline, covering Wanx images, Wan3 / 2.7 video, legacy parameter mapping, first/last frames and references.",
      "**Complex configuration uses a code editor.** ComfyUI workflows and price components now have the same syntax highlighting, line numbers, bracket matching and folding as the desktop app.",
      "**Alipay web payment no longer shows a blank frame.** The form is generated locally and shows a square scan area, with CSP limited to Alipay production and sandbox cashiers.",
    ],
  },
  "v2.6.0": {
    zh: [
      "**MosaelCloud 支持异步图片和视频生成。** OpenAI 图片、可灵、火山 Seedance 与已部署的 ComfyUI 都接入统一任务管线，包含预占结算、取消、产物回传和桌面端调用。",
      "**ComfyUI 可以成为 Cloud 上游。** 一台部署保存多张 API 工作流，通道按名称选择；输入映射、图片上传、队列轮询和结果下载都有明确配置。",
      "**管理台补完运营与表单。** 账号、积分、封禁、套餐和 IP 管理集中处理；异步任务的计量预留改为可增删的单位与数量，不再要求手写 JSON。",
      "**R2 直传与支付宝网页支付上线。** 素材和生成结果走 Cloudflare R2；桌面订阅支持电脑网站支付，并兼容支付宝生产环境的收银台重定向。",
    ],
    en: [
      "**MosaelCloud now runs async image and video jobs.** OpenAI Images, Kling, Volcengine Seedance and deployed ComfyUI servers share one pipeline for reservation, settlement, cancellation, artifact delivery and desktop access.",
      "**ComfyUI can be a Cloud provider.** One deployment holds multiple API workflows, selected by channel name; input bindings, image uploads, queue polling and result downloads are explicit.",
      "**The admin console completes operations and forms.** Accounts, credits, bans, plans and IP rules are managed in one place; async reservations use editable unit-and-quantity rows instead of hand-written JSON.",
      "**R2 direct transfer and Alipay web payment land.** Inputs and generated artifacts use Cloudflare R2, while desktop subscriptions support computer website payment and Alipay's production cashier redirect.",
    ],
  },
  "v2.5.1": {
    zh: [
      "**子画布里的节点会实时亮起。** 内嵌子图和循环体的事件带上容器路径与循环轮次，节点角标、边着色和检查器共用同一份状态；多轮运行时只要有一轮在跑就仍然显示运行中。",
      "**失败的那一轮保留已经说出的正文。** 正文照常按 Markdown 读，失败原因单独放在错误卡里；后端重启接管时也一样，不再把整段回答塞进红色错误卡。",
      "**中间栏头部不再重复「N 个子代理」。** 右侧「智能体环境」保留完整的子代理区块，头部只留对话 / 轨迹与布局切换。",
      "**官网可以退出登录了。** 点开头像即可去控制台或退出；退出会清掉站头与未读缓存，并回到登录页。",
    ],
    en: [
      "**Nodes inside subgraphs light up live.** Inline subgraph and loop events carry the container path and loop round; node badges, edge colouring and the inspector share one state, and a node still shows running while any round is active.",
      "**A failed turn keeps what was already said.** The answer renders as normal Markdown while the failure reason stays in its own error card; a backend restart no longer stuffs the whole reply into the red card.",
      "**The middle header no longer repeats “N subagents”.** The Agent environment panel keeps the complete subagent section; the header is left to the conversation / trace and layout switches.",
      "**The website can sign out.** Open the avatar to reach the dashboard or sign out; signing out clears the header and unread caches and returns to the login page.",
    ],
  },
  "v2.5.0": {
    zh: [
      "**H3 Image 有了正式的质量路径。** 新范例先用 Qwen3.5-9B 扩写提示词，再按 16MP（4096×4096）出图；可关掉扩写或改画幅，官方范例更新也会标出「有更新」。",
      "**数字人按配音实际长度生成。** 「让它说话」会认 H3 数字人工作流，按配音剪短、清掉驱动音频里的长静音；默认模型直接预选，不再显示占位项。",
      "**没有旁白的镜头保留环境声。** 雨声、水滴不再被整段静音；环境声也不会触发配乐闪避，配乐垫底不会被错误压低。",
      "**整片、连续剧和飞书继续补完。** 角色按自己的嗓子配音、系列设定模板、白模关键帧、2K/4K 超分，以及飞书卡片 JSON 2.0 与素材图片发送都已落地。",
    ],
    en: [
      "**H3 Image gains a real quality path.** The new example expands the short prompt with Qwen3.5-9B, then renders at 16 MP (4096×4096); the enhancer and canvas are both switchable, and updated official examples are marked “Update available”.",
      "**Digital humans follow the actual voice length.** “Make it speak” recognizes the H3 digital-human workflow, trims the video to the voice and removes long silences from the driving audio; the default model is preselected instead of a placeholder.",
      "**Shots without narration keep their ambience.** Rain and water drops are no longer muted with the whole clip, and ambience no longer ducks the music bed.",
      "**Full videos, series and Feishu keep filling in.** Character voices, the series-setup template, blockout keyframes, 2K/4K upscaling, Feishu card JSON 2.0 and asset-image sending all land here.",
    ],
  },
  "v2.4.4": {
    zh: [
      "**ComfyUI 工作台新增「工作流」页签和官方范例安装。** 当前连接的工作流可直接打开/新建，官方范例吸底收起、点击展开，每张单独安装；切换工作流直接走现有画布桥，不再整页重开。",
      "**侧栏快捷方式可配置。** 设置 → 侧栏快捷方式按页面、插件、能力、连接逐级选择，数量变化自动分栏；ComfyUI 工作台也能直接从侧栏打开。",
      "**工作流与范例卡片统一。** 去掉列表视图、卡片补改动时间，范例与已有工作流共用边框、底色和动作区，加载与空态统一居中。",
      "**插话在模型消费边界切段。** Steer 只有在真正进入模型上下文时才切 assistant 段，避免点击时提前切段；AI Studio 继续 ComfyUI 对话时也能调用 ComfyUI 和画布工具。",
    ],
    en: [
      "**ComfyUI workbench gains a Workflows tab and official example installation.** Open or create workflows on the current connection, expand the official examples at the bottom, and install each card individually. Switching workflows uses the existing canvas bridge instead of reopening the whole workbench.",
      "**Sidebar shortcuts are configurable.** Choose page → plugin → capability → connection in Settings; the grid expands with the number of shortcuts, and a ComfyUI workbench can be opened directly from the sidebar.",
      "**Workflow and example cards share one layout.** List view is removed, cards show modification time, examples and existing workflows use the same border, background and actions, and loading/empty states stay centered.",
      "**Steering splits at model consumption.** Assistant segments split only when a steer message actually enters model context; continuing a ComfyUI conversation in AI Studio still exposes ComfyUI and canvas tools.",
    ],
  },
  "v2.4.3": {
    zh: [
      "**引擎可以删、下载可以停。** 管理 → 引擎里已安装的转写模型和语音引擎能直接删除，ASR/TTS 下载中可以取消；取消后先等进程停下再允许重试，并清理半截 venv 与权重。",
      "**F5-TTS 不再被 FFmpeg 卡住。** 参考音频改用 soundfile 读取，不再要求用户机器上有一套共享 FFmpeg；普通用户装完就能合成。",
      "**MFA 不再假装可用。** Cloud 没配置 `CLOUD_MFA_KEY` 时不再显示「开启双因素认证」；OpenAI 兼容连接创建时「初始模型」也改为可选。",
    ],
    en: [
      "**Engines can be removed and downloads stopped.** Installed transcription models and speech engines can be deleted, and ASR/TTS downloads can be cancelled; retry waits for the process to stop and partial venvs or weights are cleaned up.",
      "**F5-TTS no longer depends on a shared FFmpeg.** Reference audio is read through soundfile, so ordinary installs can synthesize without Homebrew FFmpeg.",
      "**MFA no longer pretends to be available.** The enable button stays hidden when Cloud has no `CLOUD_MFA_KEY`; the initial model on an OpenAI-compatible connection is now optional.",
    ],
  },
  "v2.4.2": {
    zh: [
      "**引用图片发不发，生成前就告诉你。** AI Studio 与画板的 `@资产` / `@素材` 小条会在参考图没名额、只发一部分、模型不支持姿势参考时直接标出原因；点小条还能先看素材预览。",
      "**参考图名额按真实顺序分配。** 多个资产共用一张参考图时，按正文先后轮流占名额，不再把后一个资产误报成还能发；封面已作为素材发送时也不会重复警告。",
      "**参考库与 3D 场景补完。** 没接参考库时也能从资产页进入并看到插件入口；「存为资产」按每个视角各取一张；导入的 3D 模型现在能在场景里找到并删除。",
    ],
    en: [
      "**Know before generating whether a reference will be sent.** @asset and @media chips in AI Studio and boards now explain when a reference has no slot, will only be partly sent, or the model has no pose-reference input; clicking a chip also previews it.",
      "**Reference slots follow the real order.** When several assets share one reference image, they take turns in prompt order, so a later asset is no longer wrongly reported as still having room; a cover already sent as media no longer triggers a duplicate warning.",
      "**Reference library and 3D scenes filled in.** Without a reference library connected, the Assets page still exposes the plugin entry; “Save as asset” fetches every view; imported 3D models can now be found and deleted from a scene.",
    ],
  },
  "v2.4.1": {
    zh: [
      "**资产引用更好用。** `@资产` 小条里的「按普通参考图发送」收进姿势引用内部；模型不收姿势参考时换成琥珀警告图标，悬停说明风险。",
      "**点引用先看预览，图还能放大。** 点 `@资产` 小条看到封面、描述、提示词和参考图；封面与参考缩略图接上全局图片灯箱，可在同一组参考图里左右翻。",
    ],
    en: [
      "**Asset references are easier to use.** “Send as a regular reference” now lives inside the pose chip; when the model does not accept pose references it becomes an amber warning icon with the trade-off on hover.",
      "**Preview before you commit, and zoom into the images.** Clicking an @asset chip shows its cover, description, prompt descriptor and references; covers and thumbnails open in the global image lightbox, with the reference set paged left and right.",
    ],
  },
  "v2.4.0": {
    zh: [
      "**参考库上线，内置 PoseAtlas 姿势与服装图鉴。** 资产页多了「参考库」：浏览、搜索多机位人台线稿和服装，「存为资产」后生成时就能 @ 它；只引用原站、不带图，取进来的素材记着原作者与许可。智能体也能替你在里面找，取哪一张要你在确认卡上点头。",
      "**资产库新增「姿势」和「服装」。** 能套在任何人物身上的参考：姿势按镜头机位挑图、单独作为姿势参考发送，只约束体态和构图，不把线稿画风带进成片。",
      "**每个配音引擎都能调语速。** Fish Speech S2 Pro、本机 Qwen3-TTS、百炼 qwen-tts 合成后由应用变速（音高不变）；Fish Speech 缺依赖、F5 念长文本中途崩溃也一并修好。",
      "**中文输入法更顺手。** 组词后光标不再停在字前面，退格不再留下裸拼音，组完字立刻点「生成」也不会少最后一个词；生成键灰着时悬停会说清原因。",
    ],
    en: [
      "**A reference library, with the PoseAtlas pose and outfit atlas built in.** The Assets page gains a Reference library: browse and search multi-angle mannequin line art and outfits, then save one as an asset to @ it while generating. It only links to the original site and ships no images; anything you take in keeps its author and licence. The agent can search it for you, and you approve each pick on a confirmation card.",
      "**Assets gain Pose and Outfit kinds.** References that fit any character: a pose is picked by camera angle and sent as a dedicated pose reference, constraining posture and composition without carrying the line-art style into the result.",
      "**Every voice engine now has speed control.** Fish Speech S2 Pro, local Qwen3-TTS and Bailian qwen-tts are time-stretched by the app after synthesis, keeping pitch; a missing Fish Speech dependency and F5 crashing midway through long text are fixed too.",
      "**Chinese input methods behave.** The caret no longer lands before freshly composed characters, Backspace no longer leaves stray pinyin, and clicking Generate right after composing keeps the last word; a greyed-out Generate button now explains why on hover.",
    ],
  },
  "v2.3.1": {
    zh: [
      "**MosaelCloud 管理台成为完整运营入口。** 供应商、模型、通道和套餐都能新增、编辑与启停；连接测试会显示上游原文；模型价格可查看历史；订单、用量与审计集中在一处。当前分区写进地址，刷新不会跳回概览。",
      "**供应商和模型分开管理。** 同一供应商的多个模型共用一把 Key，换 Key 只改一处；模型 ID 由系统生成 UUID，界面只显示名称，同名模型自动用 (1)/(2) 区分。",
      "**供应商没有模型时不再是一片空白。** 展开后直接显示空状态和「添加第一个模型」，打开的就是现有添加模型弹窗；支付方式选择铺满整行。",
      "**官网通知改用 Sonner。** 跟 shadcn/ui 当前推荐和 Mosael App 保持一致：成功、失败和连接测试都用轻提示，不占版面。",
    ],
    en: [
      "**The MosaelCloud admin console is now a complete operations surface.** Providers, models, channels and plans can be created, edited and toggled; connection tests show the upstream message; model prices keep a history; orders, usage and audit live in one place. The active section is stored in the URL, so a refresh stays put.",
      "**Providers and models are managed separately.** Multiple models on one provider share a single key, so rotating it happens in one place; model IDs are server-generated UUIDs, the UI shows names, and duplicate names get (1)/(2) suffixes.",
      "**A provider with no models no longer opens into blank space.** It shows an empty state with “Add first model”, opening the existing add-model dialog; the payment-method selector now fills its row.",
      "**Website notifications now use Sonner.** This matches current shadcn/ui guidance and the Mosael app: success, failure and connection-test results are lightweight toasts instead of inline text.",
    ],
  },
  "v2.3.0": {
    zh: [
      "**官方 MosaelCloud 成了一条能直接用的连接。** 安装版默认接上官方 Cloud；登录后，供应商列表顶上的「Mosael Cloud」列出官方提供的模型和剩余积分，默认模型、AI Studio、智能体、画板和工作流都能直接选，不用填任何密钥；用量按积分单独记。",
      "**桌面端改用设备令牌登录 MosaelCloud。** 令牌不会像会话那样 30 天过期，登出时在 Cloud 上吊销。升级后已登录的需要在设置里重新登录一次。",
      "**在 Mosael 里订阅。** 「Mosael Cloud」那一行有「订阅 / 续费」，支付宝或微信扫码预付；同一套餐顺延，换套餐并行生效、积分合在一起用。",
      "**「在 ComfyUI 工作台里打开」更可靠。** 画板节点一键进工作台，表单入口直接停在那张表单；按钮不再时有时无或一直转圈，ComfyUI 连不上时置灰并说原因。",
    ],
    en: [
      "**Official MosaelCloud is now a ready-to-use connection.** Installed builds connect to the official Cloud by default; once signed in, the \"Mosael Cloud\" row atop the provider list shows the official models and your remaining credits, selectable in default models, AI Studio, agents, boards and workflows with no keys to enter; usage is recorded in credits.",
      "**The desktop app signs in to MosaelCloud with a device token.** Tokens don't expire after 30 days like sessions, and are revoked on the Cloud when you sign out. If you were signed in before upgrading, sign in again once in Settings.",
      "**Subscribe inside Mosael.** The \"Mosael Cloud\" row has Subscribe / Renew with prepaid Alipay or WeChat Pay QR codes; buying the same plan extends it, a different plan runs alongside and its credits pool together.",
      "**\"Open in ComfyUI workbench\" is more dependable.** Board nodes jump straight into the workbench and form entries land on their form; the button no longer flickers or spins forever, and is disabled with the reason when ComfyUI is unreachable.",
    ],
  },
  "v2.2.4": {
    zh: [
      "**ComfyUI 智能体能补全并运行工作流了。** 缺的模型可以搜索、核对后下载；缺的节点包会先查注册表和依赖风险再安装并重启；画布上已保存的工作流可以运行，也可以只运行指定输出节点及其上游，每一步都有确认卡。",
      "**R2 成为正式下载主源。** 官网、应用内更新和插件市场使用 `dl.mosael.com`；更新失败自动回退 GitHub，百度网盘保留人工备用，应用内更新支持差分下载。",
      "**工作台浮层与工具行修复。** 模型详情和图片预览会正确让开内嵌画布；弹窗和重启服务不再把右侧栏宽度重置为零；超长插件工具名会省略，不再挤出耗时。",
      "**音色选择只有一种形状。** 默认配音、语音对话、人物资产和创作页记录都存同一个音色选择，连同绑定的模型一起校验；音色目录带上语言与性别，旧数据升级时自动迁移。",
    ],
    en: [
      "**The ComfyUI agent can now complete and run workflows.** Missing models are searched and verified before download; missing node packs are checked against the registry and dependency risk, installed, then followed by a restart; saved canvas workflows can run whole or target one output node and its upstream, with confirmations at every step.",
      "**R2 is now the primary download channel.** The website, in-app updates and plugin market use `dl.mosael.com`; updates fall back to GitHub automatically, with differential downloads and a manual Baidu mirror.",
      "**Workbench overlay and tool-row fixes.** Model details and image previews correctly yield the embedded canvas; closing overlays or restarting the service no longer resets the sidebar width; long plugin tool names ellipsize instead of pushing out the duration.",
      "**One shape for a chosen voice.** The default voice, voice chat, character assets and studio records all store the same voice choice, validated together with its bound model; voice catalogs now carry language and gender, and existing data migrates on upgrade.",
    ],
  },
  "v2.2.3": {
    zh: [
      "**应用内更新能真正完成安装了。** 安装包现在内嵌 `app-update.yml`，下载不再因配置缺失报 `ENOENT`；macOS 在 Squirrel 安装前退出托盘常驻拦截，旧进程可以正常关闭、替换并重启。",
      "**发布冒烟覆盖更新链路。** 打包检查会核对更新源和缓存目录，并继续验证数据库升级、渲染桥与 WebAuthn；回归测试覆盖任务运行时延迟安装和退出时窗口关闭。",
      "**Windows 完整版 FFmpeg 构建更新。** 一键安装使用上游 `autobuild-2026-10-25-13-00`，下载地址与 SHA-256 清单已重新校验。",
    ],
    en: [
      "**In-app updates now finish installing.** Packages embed `app-update.yml`, so downloads no longer fail with `ENOENT`; on macOS, tray residency is disabled before Squirrel installs, allowing the old process to close, be replaced and relaunch.",
      "**Release smoke covers the update path.** Packaged checks verify the update source and cache directory alongside database upgrades, the renderer bridge and WebAuthn; regressions cover deferred installs with running jobs and window close during quit.",
      "**Refreshed full FFmpeg for Windows.** One-click installation now uses upstream `autobuild-2026-10-25-13-00`, with download URLs and SHA-256 manifests revalidated.",
    ],
  },
  "v2.2.2": {
    zh: [
      "**应用内自动更新。** 新版本可以直接在「本机应用」里检查、下载、显示进度并重启安装；macOS 用已签名、公证的 ZIP，Windows 用 NSIS，不再要求手动下载安装包。",
      "**更新不打断正在跑的任务。** 有生成、发布或转写任务时不强退，等任务结束再重启；后端、发布器和托盘照常完成退出收尾。",
      "**发布产物带完整更新元数据。** `latest-mac.yml` / `latest.yml` 从最终二进制生成，sha512 与安装包逐一对应，开发模式仍可直接打开发布页。",
    ],
    en: [
      "**In-app automatic updates.** Check for a new release in Local App, download it with progress and restart to install; macOS uses a signed, notarized ZIP and Windows uses NSIS — no manual download-and-reinstall.",
      "**Updates do not interrupt running jobs.** Generation, publishing and transcription jobs finish before restart; the backend, publisher and tray shut down cleanly first.",
      "**Complete update metadata in every release.** `latest-mac.yml` / `latest.yml` are generated from the final binaries, with sha512 matching each installer; development mode still offers the release page directly.",
    ],
  },
  "v2.2.1": {
    zh: [
      "**Computer Use 真正可用了。** 补齐 macOS 辅助功能 / 屏幕录制权限引导；点击、输入、滚动都走确认卡，按 AX 元素或截图像素操作，受保护应用直接拒绝；每次动作前后留证据图，可回放、可停止，主屏常驻急停提示。",
      "**飞书对话也能做选择题。** `ask_user` 以单选 / 多选 / 自由文本表单卡回到原会话，答案唤醒同一条 Mosael 会话；确认卡和问题卡补齐事务、幂等、消息 id 生命周期与跨重启收件箱。",
      "**智能体环境更顺手。** AI tab 默认展开右侧栏；后台任务按运行中优先排序，题目和动作都是悬停下划线文字按钮；最近工具整行可点；全部工具弹窗加宽并排成响应式卡片，显示只读 / 需确认 / 会提问 / 插件来源与参数数量。",
      "**会话设置的确认框不再被挡住。** 「全部放行」确认框抬到设置浮层之上；思考档位字段撑满整行。",
      "**依赖整体升级。** Electron 45、Next 16.4、FastAPI 0.162 等全量更新，测试与双平台安装包重新验证。",
    ],
    en: [
      "**Computer Use is now usable.** macOS Accessibility and Screen Recording permission guidance is in place; click, type and scroll go through confirmation cards and operate by AX token or captured pixel, while protected apps are refused. Every action keeps before/after evidence that can be replayed, and a global emergency-stop indicator stays visible.",
      "**Feishu conversations can ask questions.** `ask_user` returns single-choice, multi-choice and free-text form cards to the same Mosael session, and answers wake that session. Confirmation and question cards now have transactional, idempotent, message-id lifecycles plus a restart-safe inbound inbox.",
      "**A more usable agent inspector.** The AI tab opens with the right sidebar visible; background jobs sort running first, with hover-underline title and actions; recent tools are one clickable row; the All tools dialog is wider and uses responsive cards showing read-only, approval, asks, plugin source and parameter counts.",
      "**The bypass confirmation is no longer covered.** “Allow all” confirmation sits above the settings popover, and the thinking-level field fills its row.",
      "**Dependencies upgraded across the board.** Electron 45, Next 16.4, FastAPI 0.162 and the rest were refreshed; tests and both platform installers were re-verified.",
    ],
  },
  "v2.2.0": {
    zh: [
      "**发布矩阵补上图文与长文。** 抖音图文 / 文章、小红书图文 / 长文、X 图文 / 长文、TikTok 图文、B 站专栏、视频号图文都接上了；发布页和工作流的发布节点共用同一套「内容类型 + 素材 + 正文 + 平台选项」，封面要不要给由平台声明(required / optional / none)，而不是写死在表单里。七家平台的入口、成功信号和真机核对过的上限收进站点契约，每天用不登录的浏览器冒烟一次。",
      "**首页并进剪辑页，项目只有一个入口。** 没有选中项目时「剪辑」就是项目浏览器，选中后才进入时间线；从别的 tab 回来仍是刚才那条时间线，顶栏面包屑的「剪辑」才回项目列表。新建项目统一建完直接打开，不再一处留在原地、一处跳走；项目被删后也不会静默换成另一个。AI Studio 移到剪辑上方，并有一条分组线。",
      "**说话输入有实时音量。** 录音时那颗胶囊旁多一条三格电平：麦克风选错、静音、离太远、系统输入为 0，不用录完再猜；按 dB 映射、上升立刻跟上、间隙缓降。",
      "**Computer Use 去掉一条永远走不通的分支。** 不存在的「publish 发布器窗口」从契约、主进程、后端到测试整个删掉，同时修掉渲染层截图接线里漏改的旧签名。内嵌网页仍走 `browser_screenshot`；ADR 0075 改为决定书，L2 / L3 与全量回放另列 ADR 0081，未实现的部分不冒充已交付。",
      "**飞书与界面收尾。** 机器人可编辑、删除先确认、重启立即进入「连接中」并转圈；打包版长连接不再走不存在的 `python -m`，凭据解不开时说清要重填 App Secret。深色阴影改成大模糊低 alpha，图片加载失败各处都有兜底；发布列表、字段皮肤和文档同步到同一版。",
    ],
    en: [
      "**Publishing gains image-text and long-form posts.** Douyin image-text and articles, Xiaohongshu image-text and long-form, X image-text and Articles, TikTok photo carousels, Bilibili columns and WeChat Channels posts are all wired. The publish page and the workflow publish node share one content-kind + assets + body + options form, and whether a cover is required is declared per platform (required / optional / none) instead of hard-coded in the form. Site contracts now carry entry points, success signals and real-machine-verified limits, with a daily unauthenticated smoke run.",
      "**Home is folded into the editor, leaving one project entry.** With no project selected the Editor page is the project browser; selecting one opens the timeline, and returning from another tab brings back that same timeline. The Editor breadcrumb is what takes you back to the project list. Creating a project opens it immediately, and deleting one no longer silently drops you into a different project. AI Studio moves above Editor with a divider.",
      "**Live input level while recording.** A three-segment meter sits next to the recording capsule: a wrong microphone, mute, distance or a zeroed system input no longer looks identical to a good take. Levels map by dB, rise immediately and decay slowly in the gaps.",
      "**Computer Use loses an impossible window.** The non-existent `publish` publisher window is removed from the contract, main process, backend and tests, and the old-signature call left behind in the renderer screenshot path is fixed too. Embedded pages still use `browser_screenshot`; ADR 0075 is now a decision record, with L2 / L3 and full replay moved to ADR 0081 — unimplemented parts are not presented as shipped.",
      "**Feishu and polish.** Bots can be edited, deletion asks first, and restart shows “connecting” with a spinner immediately. The packaged long-connection worker no longer invokes `python -m`, and an undecryptable secret tells you to re-enter the App Secret. Dark-mode shadows are now large-blur, low-alpha, and broken images have fallbacks everywhere; the publish list, field skins and documentation are synced to this release.",
    ],
  },
  "v2.1.1": {
    zh: [
      "**录屏幕时也能同步录麦克风。** 屏幕那一档多一个「麦克风」开关(默认关、记住选择):打开后系统声音和你的解说会混成一条音轨。此前只能二选一——要么录系统声音,要么切到「麦克风」只录人声,讲课时两样都要。麦克风取不到时只降级成「没有解说」,录屏照常进行。",
      "**录制中看得见音频电平。** 画面左下角浮一条电平柱:带了麦克风显示麦克风,只录屏幕显示屏幕里的系统声音——最该确认的就是「声音到底有没有进来」。外接/iPhone 麦克风此前一直不动,原因是换设备时分析图挂在旧轨道、`AudioContext` 挂起、个别设备 byte 读法恒为静音值,三处都已修好。",
      "**计时器只在这真的录的时候走。** 取消或失败后不再留着上一轮的秒数(此前会出现「黑着画面、按钮还是『开始录制』、时间却走到 00:04」),不在录就显示 00:00。",
    ],
    en: [
      "**Record the microphone together with the screen.** The screen source now has a microphone switch (off by default, remembered): turn it on and the system audio and your narration are mixed into one track. Before this you had to choose — either device audio, or the “microphone” source with voice only; a walkthrough needs both. If the microphone cannot be opened, the recording still proceeds without narration.",
      "**A live audio level while recording.** A meter floats in the lower-left of the preview: the microphone when one is included, otherwise the screen's own audio — which is exactly what you want to confirm has arrived. External and iPhone microphones used to show nothing; the analyser was bound to a stale track after a device switch, the AudioContext could stay suspended, and some devices report silence through the byte read-out. All three are fixed.",
      "**The timer only runs while it is really recording.** Cancelling or failing no longer keeps the previous take's seconds (the dialog used to show a black preview, a “start recording” button and a timer at 00:04); idle now reads 00:00.",
    ],
  },
  "v2.1.0": {
    zh: [
      "**Computer Use 真正能操作窗口了。** 此前点击 / 输入 / 滚动一律落在左上角 —— 截图给的是 Retina 物理像素,而输入事件认 CSS 像素;换算修好后坐标对得上。一轮结束自动退出「被控制中」,动手时窗口里亮一枚指针(点了哪里、滚了哪里都看得见),四角描边只画边。「本会话始终允许」与自动放行 / bypass 对这一组动作都生效。",
      "**答案区是智能体自己的文档。** 回答 = 它写的 Markdown + 它主动给你看的小界面;工具产出的截图不再被自动织进正文(那是过程里的一眼),做出来的图仍可按素材引用放进正文。此前小界面被塞进折叠的过程里,你翻不到真正要的结果。",
      "**微信视频号登录修好了。** 三个独立原因:`weixin://` 交给系统(否则「微信快捷登录」点了没反应);撤掉「把 OAuth 回调提到顶层」(那一步依赖 `window.parent`,挪走就是白页);`chrome` 身份改走 CDP 对齐 —— UA、`Sec-CH-UA`、`navigator.userAgentData` 说的是同一件事。只洗 UA 会「自称 Chrome、信号是 Chromium」,扫码成功、`sessionid` 种下也会被判无效。同一账号两份分区的老账也一并清掉。",
      "**内嵌浏览器更结实。** 让位协议改成声明式(浮层只说「要哪种让法」,折算只在一处,四条手工通道删除),四套坐标系的换算收成一个模块(此前三次点击脱靶都在这里),登录失败会自己留证据(停在哪一页、cookie 名字、认了几次未登录)。",
      "**发布有了「站点契约 + 每日冒烟」。** 七家平台的入口、冒烟断言与已核实的上限写成数据,每天用不登录的浏览器确认「站还认得出来」;平台改版当天就能看见,而不是等某次真发布停在上传之后。ADR 0076 的真机核对(抖音 35 张图 / 文章 20000 字、小红书 18 张 / 1000 字 / 长文标题 64 字、TikTok 35 张、YouTube 10 张)也一并落地。",
      "**两处体验修正。** 本机 / LAN 回退上下文窗口 64K → 128K;ComfyUI 里被 ⌘B 全旁路的工作流不再被说成「空的」—— 它只是现在没有会跑的节点。",
    ],
    en: [
      "**Computer Use now actually drives the window.** Clicks, typing and scrolling used to land in the top-left corner — screenshots came back in Retina physical pixels while input events take CSS pixels. With the conversion fixed the coordinates line up. A turn clears the “being controlled” state when it ends, a pointer cue shows where it clicked or scrolled, and the corner outline draws edges only. “Always allow for this session”, auto-approve and bypass all apply to this family of actions.",
      "**The answer is the agent's own document.** The reply is the Markdown it wrote plus any widget it chose to show you; screenshots from tools are no longer woven into it automatically (they are a glance from the process), while images it produced can still be placed inline as asset references. Widgets used to be buried in the collapsed process, so the result you asked for was hard to find.",
      "**WeChat Channels login works again.** Three independent causes: `weixin://` now goes to the system (otherwise the WeChat sign-in button does nothing); the “promote the OAuth callback to top level” change was reverted (that step relies on `window.parent`, so promoting it produced a blank page); and the `chrome` identity now goes through CDP so UA, `Sec-CH-UA` and `navigator.userAgentData` agree. Stripping only the UA string made the app claim Chrome while its client hints said Chromium — the QR login succeeded, the session cookie landed, and the platform still rejected it. The duplicate-partition legacy (one account with two cookie jars) is migrated too.",
      "**A sturdier embedded browser.** Yielding to overlays is declarative now (a layer states which kind of yield it needs and the composition happens in one place; the four hand-written channels are gone), the four coordinate spaces convert through one module (all three click-miss bugs lived there), and a failed login records its own evidence — which page it stopped on, cookie names, how many times it was judged signed-out.",
      "**Publishing has site contracts and a daily smoke.** Entry points, assertions and verified limits for all seven platforms are data, and an unauthenticated browser checks every day that each site still looks like itself — a redesign shows up the same day instead of after a failed upload. The real-machine facts from ADR 0076 (Douyin 35 images / 20,000-character articles, Xiaohongshu 18 images / 1,000 characters / 64-character long-form title, TikTok 35 images, YouTube 10) land with it.",
      "**Two smaller fixes.** The local/LAN fallback context window moves from 64K to 128K, and a ComfyUI workflow whose nodes were all bypassed with ⌘B is no longer reported as “empty” — it simply has nothing that runs right now.",
    ],
  },
  "v2.0.1": {
    zh: [
      "**X(Twitter)接进发布体系。** 用已登录的 X 账号发帖(文案 + 视频):「标题」写帖子第一行、「简介」接在下面、标签接在末尾;视频超限或编码不被接受时,报错带上平台自己的那句话,并写明 X 的要求(MP4 H.264+AAC、≤2:20、≤512MB)。",
      "**发布列表变成一份能直接干活的清单。** 顶部能搜(标题 / 简介 / 标签 / 成片 / 账号)、能排(最新发布 / 最早发布 / 按名称,并记住选择);每行直接给出简介、标签、作品状态与失败原因,成片名点开素材预览,「查看页面 / 删除」就在行内;整行点击不再弹任何东西,提交后也不再自动弹进度窗 —— 每天一张圆角白卡,行分割线内缩。",
      "**内嵌浏览器如实声明 Electron。** 此前为了让 X 的登录过,把 UA 和 client hints 伪装成 Chrome,代价是 X 的帮助页(Cloudflare Turnstile)无限循环验证;现在不再伪装。X 登录能通,真正靠的是修掉账号视图里的假指纹 —— `navigator.plugins` 报「Plugin 1/2/3」、在 Apple Silicon 上谎报 Intel 的 WebGL、伪装成 PermissionStatus 的普通对象,都改回 Chrome 真实的样子,别的平台登录也顺带受益。",
      "**两处交互修正。** 弹窗开着时收起悬浮浏览器面板(原生面板永远画在渲染层之上,任务运行中打开发布详情会压在弹窗上);确认卡的「拒绝」不再推到行尾,和两颗允许同排成组,靠实心/描边区分主次。",
    ],
    en: [
      "**X (Twitter) joins publishing.** Post with a signed-in X account (text + video): the title becomes the first line, the description follows it, and tags are appended; if the video is too long or its codec is rejected, the error carries the platform's own wording plus X's requirements (MP4 H.264+AAC, at most 2:20 and 512MB).",
      "**The publish list is now a worklist you can act on directly.** Search (title / description / tags / asset / account) and sorting (newest / oldest / by name, remembered) live at the top; each row shows the description, tags, post status and failure reason, the asset name opens a preview, and “view page / delete” sit inside the row. Clicking the row no longer opens anything, and submitting no longer pops a progress dialog — one rounded white card per day with inset row dividers.",
      "**The embedded browser now declares itself as Electron.** Spoofing UA and client hints as Chrome was what made X login pass, but it left X's help pages looping forever on Cloudflare Turnstile; now the browser states what it is and Turnstile accepts it. What actually fixed X login was repairing the fake fingerprints in the account view — `navigator.plugins` reporting “Plugin 1/2/3”, WebGL claiming Intel on Apple Silicon, a plain object posing as PermissionStatus — all restored to what Chrome really reports, which helps other platforms' sign-ins too.",
      "**Two interaction fixes.** Floating browser panels now hide while a dialog is open (native views always paint above the renderer, so they used to cover the publish detail dialog mid-run); and the confirmation card's “reject” no longer sits alone at the far end — the three actions line up, with solid versus outlined buttons carrying the weight.",
    ],
  },
  "v2.0.0": {
    zh: [
      "**桌面端接上 MosaelCloud。** 设置里多一块「MosaelCloud 账号」,和本地账号**是两套身份、可以单独登录**:桌面端自己转发票据、云端密码不落本机、登录后的会话只存在这台机器上。接入点写在 `MOSAEL_CLOUD_URL`(要带 `/api/cloud/v1`),没接时那块说清要设什么,而不是给一颗点了才报错的按钮。",
      "**官网多了一整个社区。** `/community` 是社区首页(插件 / 工作流 / 创意画板三段),三个市场页各自能搜、能筛、能排序;官方内容由官方账号发布(中英各一份),用户也能上传自己的 `.json`。分享详情页有**内容预览**:工作流和画布画成结构图,还能在**无限画布里浏览**(平移缩放、只读)。",
      "**创意画板能导出和导入了。** 打开画板从「更多」里导出 `.mosael-board.json`(素材仍是引用),清单里导入一份就多一张板;导出的就是能直接传社区的那一份,两个方向都不用手工拼。",
      "**工作台能打开 ComfyUI 上的工作流。** 选中某台机器上的一张工作流时多一颗「在工作台里打开」,进去就是画布 + 模型库 + 缺失项。连接重建之后它会按**同一份模型自动接回**并说明一句,不再像凭空消失。",
      "**智能体跑一半断掉,已经说过的话还在。** 此前一轮的正文只在内存里、跑完才落库:后端重启或失败,那些字就没了,界面上只剩工具步骤。现在正文**边流边写**进库,中断时接一句说明、步骤照留。",
      "**官网表单控件换成 shadcn/ui。** 下拉、输入、标签全站统一(下拉是真 Radix Select,键盘全支持),不再有各系统长得不一样的原生控件;模块的字段高度、圆角、字号写回组件本身,业务代码不再各处覆盖。",
      "**工作流执行历史重排。** 「等人确认」的审批卡挂在它实际卡住的那一步里就地展开 —— 标题、正文、备注、确认/拒绝都在那一步内,不再在面板顶部另起一段把同一件事说三遍;步骤是一行行的状态清单,和运行列表同一套图标语言。",
      "**智能体的回答是一份文档。** 做出来的图、截下的屏幕、画出来的小界面(地图)按时间线顺序织在正文该在的位置 —— 先截图后总结,图就在总结上面,「上面这张」指得上;不再统一垫在消息末尾。computer use 的窗口截图除了在回答里直接看得见,还自动存进素材库。",
      "**免提语音不再被一点声音打断。** 它念的时候,检测阈值抬到回声档 —— 自己的回声、键盘声顶不破,人凑近说话照样立刻打断;发送消息的那一小窗也不再闪一屏骨架。",
    ],
    en: [
      "**The desktop app connects to MosaelCloud.** Settings has a MosaelCloud account block that is **a second, separately signable identity**: the desktop app relays the credentials itself, the cloud password is never stored locally, and the session lives only on this machine. The endpoint is `MOSAEL_CLOUD_URL` (with the `/api/cloud/v1` suffix); when it is not configured the block says so instead of offering a button that only fails.",
      "**The website gained a whole community.** `/community` is the landing page (plugins, workflows, boards), and each market page has its own search, filters and sorting. Official content is published by the official account (once per language) and anyone can upload their own `.json`. Share pages now **preview the content** — workflows and boards are drawn as structure diagrams — and boards can be explored in an **infinite, read-only canvas** with pan and zoom.",
      "**Boards can be exported and imported.** Exporting from a board's “more” menu writes a `.mosael-board.json` (media stays referenced), and importing one in the list adds a board. The exported file is exactly what the community accepts, so neither direction needs hand-assembly.",
      "**The studio can open a workflow that lives on ComfyUI.** When the selected model is a workflow on one of your machines there is now a “open in studio” entry that lands on the canvas with the model library and missing items. After a connection is rebuilt it re-attaches by the **same model** and says so, instead of appearing to vanish.",
      "**A turn that dies mid-way keeps what the model already said.** Previously a turn's text only lived in memory and was written when the turn finished, so a backend restart or a failure erased it and only the tool steps remained. The text is now **persisted as it streams**, and an interrupted turn appends an explanation while keeping the steps.",
      "**Website form controls are shadcn/ui.** Selects, inputs and labels are consistent across the site (the select is a real Radix Select with full keyboard support), the native controls that looked different on every OS are gone, and field height, radius and type size live in the components rather than being overridden per call site.",
      "**The workflow run history is rearranged.** The approval card for a step that is waiting for you expands inline at the step that is actually paused — title, body, note and approve/reject all live inside that step instead of a third repetition at the top of the panel — and steps are a plain list of rows sharing the same icon language as the run list.",
      "**The agent's reply is a document.** Produced images, captured screenshots and drawn widgets (a map) are woven into the reply at their place in the timeline — screenshot first, summary after, so “the image above” really points at it — instead of being stacked at the end of the message. A computer-use window screenshot is both visible in the reply and saved to the asset library.",
      "**Hands-free voice no longer breaks at the slightest sound.** While it speaks, the detection threshold moves to an echo-proof tier — its own echo and keyboard clicks stay below it, while a person leaning in still interrupts immediately. The moment after sending a message no longer flashes a full skeleton either.",
    ],
  },

  "v1.9.10": {
    zh: [
      "**智能体不再被「600 秒」掐断。** 超时从「总时长」改成「连续没进展」—— 正文、思考、工具的开始与结束、子智能体的每一步都算进展,一直在干活就一直跑;另加 2 小时硬上限,失败卡写清卡在哪一步(调了哪个工具、返回了什么)。",
      "**检查器里「任务计划」和「后台任务」用同一套行语法。** 状态只在左边那一圈(两边的 done / in_progress / succeeded / queued 归成同一个状态),右侧只放动作,进度 / 用时 / 失败原因留在下方的说明行;类型图标和右侧重复的那句「成功」都撤下了。",
      "**你选的那一项记在你自己的消息里。** 选择卡答完之后记录回到用户那条消息,助手侧只剩一行「已选 先暂停」/「已跳过」—— 不再把用户的选择塞进助手的话、由助手用第一人称转述。",
      "**翻译引擎名对不上不再报 502。** 早期 id(`google` / `ai`)在能力表一处归一;智能体点名 AI 或翻译插件原样生效、不再被悄悄落回 Google,真不认识的会列出这台机器上现在能用的引擎。",
      "**笔记顶栏更安静。** 「AI 助手」只剩图标(和剪辑页同一个入口);「已保存」变成一颗四状态图标 —— saved / saving / draft / error 四颗不同图形、各带中英说明、读屏念得到,状态位从 88px 收到 30px。",
      "**完整版 FFmpeg 的构建清单刷新。** Windows 的上游换到 autobuild-2026-10-19-13-06,macOS / Linux 的 9.0.2 未变;这一条上次没进 1.9.9,从这一版起生效。",
    ],
    en: [
      "**The agent is no longer cut off at 600 seconds.** The timeout measures how long nothing has progressed instead of total runtime — text, thinking, tool start and finish, and every sub-agent step count as progress, so an agent that keeps working keeps going; a 2-hour hard cap remains, and the failure card says which step it stopped at (which tool, and what came back).",
      "**The inspector's task plan and background tasks share one row syntax.** Status lives only in the circle on the left (done / in_progress / succeeded / queued all collapse into one state), actions sit on the right, and progress, elapsed time and failure reasons stay on the note line below; the type icon and the repeated “succeeded” label are gone.",
      "**What you picked is recorded in your own message.** Once a choice card is answered the record belongs to the user message, leaving one noun-like line on the assistant side (“Picked …” / “Skipped”) instead of the assistant restating your choice in its own words.",
      "**A stale translation engine id no longer 502s.** The early ids (`google` / `ai`) are mapped to their canonical ids in one place; naming the AI engine or a translation plugin now really takes effect instead of being silently rewritten to Google, and an unknown id lists what this machine can actually use.",
      "**The notes top bar is quieter.** The AI assistant is an icon now (the same entry as the editor's top bar), and “Saved” became one four-state icon — saved, saving, draft and error each with their own glyph and hint, readable by a screen reader — in a 30px slot instead of an 88px label.",
      "**The full FFmpeg build list is refreshed.** Windows moves to upstream autobuild-2026-10-19-13-06 while macOS / Linux stay on 9.0.2; this missed 1.9.9 and takes effect from this release.",
    ],
  },

  "v1.9.9": {
    zh: [
      "**ComfyUI 的大机器不再「输出超限」。** 目录类操作(工具、模型、工作流库、节点包、音色)的输出预算从 1 MB 放宽到 8 MB;插件侧也不再静默截掉模型清单 —— 以前只列出前 N 个,现在整份放不下就不收,并说清是哪一步超了。插件版本 1.23.5。",
      "**模型下载能接着下。** 下载支持断点续传(Range / 206 / 200 / 416,并用 sidecar 对账);取消或失败会保留半截文件,下次从 N 继续,也可以显式「删除没下完的部分」;7 天没再动的孤儿自动清理。进度、百分比和速度改成结构化的字节数,总量未知就留空,不再去解析人话;刷新页面后状态不丢,还能继续。",
      "**远端连接显示版本,也能直接打开工作台。** 「打开工作台」入口不再依赖整份工作流库,网页版也有它;没有地址时入口照样摆着,但会说清为什么点不了。连接卡显示远端那台自己报的版本号,四种情况各说一句,不猜。",
      "**缺失项先说真话。** 12 条修复:离线也能按图上写的 cnr_id / aux_id / ver 归因;产物「对不上」不再冒充「没搜成」;没有目录的声明不会丢;版本不符会说清该升级还是降级;同名的文件不再冒充同一个文件;校验错误的主句改成白话。缺的模型显示真实下载地址,多平台来源只在哈希对得上时才给,并按工作流声明的 SHA256 下载核对,对不上就删掉并说清。",
      "**URL 导入补上三道闸。** 2 GiB 上限、整个请求的 wall-clock 总超时、落地文件头嗅探(HTML 改名成 .mp4 会被拒);新增 resolve() 站点适配器接缝和图片直链导入入口;MissAV 站点适配(解析并登记,只对实测可用的 missav123.com 与 missav.live;.ai / .ws 被 Cloudflare 拦,不用)。AES-128 的 HLS 不再一律标「受保护」,地区受限的文案指向真正管用的出站代理。",
      "**剪辑页:不再多一路声音,也不再卡住。** 灯箱修掉库渲染相邻项带来的第二路声音;字幕翻译有超时、能取消,不再永远停在 0/1039;字幕与逐字稿的动作改成图标 + Hint(带读屏名,口癖计数留角标)并按语义分组;翻译弹层主按钮铺满,右侧统计与设置跟着钉住;配音模型下载失败或被杀都说明原因并能重试;画布 0×0 时的 NaN SVG 修掉。",
    ],
    en: [
      "**A big ComfyUI no longer hits “output too large”.** Directory operations (tools, models, workflows, node packs, voices) got an 8 MB output budget instead of 1 MB, and the plugin side no longer silently trims a model list — it used to list only the first N; now an oversized reply is refused whole, with a clear message. Plugin version 1.23.5.",
      "**Model downloads resume.** Downloads support ranged resumes (Range / 206 / 200 / 416, reconciled with a sidecar file); cancelling or failing keeps the partial file, the next attempt continues from N, and you can explicitly delete the unfinished part; orphans untouched for 7 days are cleaned up. Progress, percentage and speed are structured byte counts now (null when the total is unknown) instead of parsing prose, and reloading the page no longer loses state or the ability to continue.",
      "**Remote connections show their version and open the workbench directly.** The Open workbench entry no longer depends on the whole workflow library — it exists on the web build too — and it stays visible without an address while saying why it cannot be used. The connection card shows the version the remote machine reports, with one sentence for each of four cases and no guessing.",
      "**Missing items tell the truth first.** Twelve fixes: attribution from the graph's own cnr_id / aux_id / ver works offline; an output that “doesn't match” no longer poses as “nothing found”; declarations without a catalogue are not dropped; a version mismatch says whether to upgrade or downgrade; same-named files no longer pose as the same file; validation errors lead with plain language. Missing models show their real download URL, multi-platform sources appear only when the hash matches, and downloads verify the workflow's declared SHA256 — a mismatch is deleted and explained.",
      "**URL import gains three gates.** A 2 GiB limit, a wall-clock timeout for the whole request, and sniffing the landed file header (an HTML page renamed to .mp4 is refused); plus a resolve() site-adapter seam and an image direct-link import entry; MissAV is adapted (parsed and registered) only for the two domains verified working, missav123.com and missav.live (.ai / .ws are behind Cloudflare). AES-128 HLS is no longer always labelled protected, and the region-restricted copy points at the outbound proxy that actually works.",
      "**Editor: no second audio track, no stuck progress.** The lightbox no longer plays a second audio track from the library's neighbouring item; subtitle translation has a timeout and can be cancelled instead of sitting at 0/1039 forever; subtitle and transcript actions became icons with hints (screen-reader names, quirk counts as badges) grouped by meaning; the translation dialog's primary button is full width and the right-hand stats and settings stay pinned; dubbing model downloads say why they failed or were killed and can be retried; the NaN SVG at a 0×0 canvas is fixed.",
    ],
  },

  "v1.9.8": {
    zh: [
      "**Edge 免费语音修好了。** 微软 2026-10-13 换了令牌校验,旧版一律 403;这一版跟上新规则,免提浮标和配音里的 Edge 都能正常念。失败时也不再甩一整串 wss 地址和令牌,而是说清是谁拒了、怎么办;这类拒绝不再白重试十几秒。",
      "**说话输入可以单独选引擎。** 设置 → 智能体 → 语音对话新增「说话输入用哪一家」,默认跟随转写,只列已经就绪的;选中的引擎用不了会直接说明缺什么,不会悄悄退回转写默认。",
      "**免提浮标看得出在干活。** 从停止录音到识别回来显示「转写中…」并转圈,首次载模型也等得到;等待中关掉浮标就是取消,不再把已录的那句发出去;识别失败或什么都没听到也会说一句。",
      "**念回复首句更快出声。** 对话类语音改成按句流水线:第一句合成完就播,本机真 Edge 实测首句 3.285s → 1.567s(约 2.1×);想要更好的音质可以在设置里改回「等整段」,工作流、画板、笔记存成音频仍然是整段一次。",
    ],
    en: [
      "**The free Edge voice works again.** Microsoft changed its token check on 2026-10-13 and older builds got a 403 on every request; this release follows the new rules, so Edge speaks again in the hands-free dock and in dubbing. Failures no longer dump a whole wss URL and token — they say who rejected it and what to do — and a rejected token is no longer retried for a dozen seconds.",
      "**Speech input can choose its engine.** Settings → Agent → Spoken replies gains Speech input engine, defaulting to Follow transcription and listing only ready engines; if the chosen engine becomes unavailable you are told exactly what is missing instead of it silently falling back to the transcription default.",
      "**The hands-free dock shows it is working.** From stopping the recording to the transcript arriving it shows Transcribing… with a spinner, so a first model load stays visible; closing the dock while waiting really cancels (the recorded sentence is not sent), and a failed or empty transcription says so.",
      "**Spoken replies start sooner.** Conversation speech is now a per-sentence pipeline: the first sentence plays as soon as it is synthesized — measured on real Edge here, first-sentence latency dropped from 3.285s to 1.567s (about 2.1x). Switch back to Wait for the whole reply in settings for best quality; workflows, boards and saving a note as audio still render whole.",
    ],
  },

  "v1.9.7": {
    zh: [
      "**飞书这一版修到能用了。** 绑定按应用分家(飞书的 open_id 按应用隔离,同一台工作区接两个机器人时,每个人在每台上各绑一次;扫码建机器人后自动绑定创建者;换过应用、删过机器人留下的旧绑定在升级时删掉,重绑一次即可)。「在线」由真的连上了驱动,起不来显示出错和原因;审批等待被取消或超时,群里那张卡就地收回,on_timeout=remind 也会在飞书提醒一句;并行分支上的两个「等人确认」会在开跑前拦下,串联的多道门不再重跑中间的节点。",
      "**飞书里的消息和文件能触发工作流了。** 群里丢一条视频,自动跑一条工作流,结果发回群;触发器是一等数据,命中即认领(不再同时喂给会话,不再双倍花费),去重靠数据库的唯一约束,重启后飞书重放不会把同一条消息再付费跑一遍。",
      "**新的「本机应用」设置页,素材表单也只有一个格子了。** 开机自启、打开外部文件、版本和检查更新搬到「本机应用」,「后端」只剩服务器切换、API 地址、工作区 id 三行;大模型节点要模型看的图片、AI 生成素材的输入素材、资产库的保存/打标签/更新,现在都是同一个声明驱动的格子,瓦片行在同一行内尽量满宽。",
      "**转写多了个轻引擎,ComfyUI 少了猜。** sherpa-onnx 用同一个 SenseVoice 模型但不装 torch,冷启动约快 9 倍、常驻热跑约快 32 倍(默认仍是 FunASR,它没有说话人分离);ComfyUI 缺插件先读工作流自己写的出处,断网、Manager 不在也说得清,下载地址分三档置信度,只有哈希对上的才给「直接下载」。",
    ],
    en: [
      "**Feishu is finally dependable in this release.** Bindings are per application (Feishu open_ids are scoped to the app, so with two bots in one workspace each person binds once per bot; creating a bot by QR code now binds its creator; bindings left behind by a replaced app or a deleted bot are removed on upgrade, and those people bind once more). Online is driven by the connection actually being up, with an error and reason when it cannot start; a cancelled or timed-out approval takes its card back in the group, on_timeout=remind now also nudges in Feishu, two simultaneous approval gates are refused before the run starts instead of failing halfway, and chained gates no longer re-run the nodes between them.",
      "**Messages and files in Feishu can start workflows.** Drop a video into a group and a workflow runs and posts its result back; triggers are first-class data and a matching message is claimed outright (it is no longer also sent to the conversation, so no double spend), with deduplication on a database unique constraint so a Feishu replay after a restart never pays for the same message twice.",
      "**A new Local app settings page, and one grid for every asset field.** Startup at login, opening external files, the version and update check move to Local app, leaving Backend with the server switch, API address and workspace id; the images a model should look at, AI Studio's source assets and the asset library's save/tag/update fields are now the same declaration-driven grid, whose tile row fills the row as far as it can.",
      "**Transcription gains a light engine and ComfyUI stops guessing.** sherpa-onnx runs the same SenseVoice model without torch — about 9x faster cold and 32x warm (FunASR is still the default; sherpa-onnx has no speaker diarization) — and ComfyUI reads a workflow's own declared source before asking anyone, so it works offline and with no Manager, ranks download candidates in three confidence tiers, and only offers Direct download when the hash matches.",
    ],
  },

  "v1.9.6": {
    zh: [
      "**插件页不再反复崩溃。** 打开插件页(尤其 ComfyUI 连接)过一会儿整个界面崩掉、反复崩,删掉连接重建就好一阵——原因是宿主每刷一次 ComfyUI 的工具清单/模型清单都留一条带整份清单(约 1MB)的调用记录,一个连接攒下上千条、七百多 MB,插件页拉调用记录时不分页、一次全拿,界面解不动就崩。现在问目录不再留调用记录,调用记录一次最多拿最近十条;升级时自动清掉已经攒下的目录记录,别的记录不动。",
      "**剪辑导出能选格式、能只导出声音,视频轨空着也不再报错。** 导出框里先选「视频/音频」再选格式:视频 MP4/MOV/WebM,音频 MP3/WAV/M4A;选音频时分辨率、帧率、画质不摆。只有配音、音乐没有画面时导出不再报「Sequence has no clips to render」,整条是黑场、声音照常混进去,导出框会先说一句再让你换只导音频。",
    ],
    en: [
      "**The plugins page no longer crash-loops.** Opening the plugins page (especially a ComfyUI connection) would crash the whole UI a few seconds later and keep crashing, and deleting then recreating the connection made it fine for a while. The cause: every refresh of a ComfyUI tool or model list left one invocation record carrying the whole list (~1 MB), so one connection accumulated thousands of records and 700+ MB, and the plugins page fetched them all at once without pagination. Directory refreshes no longer write invocation records, invocation records fetch at most the latest ten, and upgrading automatically clears the accumulated directory records (other records are untouched).",
      "**Editing exports choose a format, can export audio only, and no longer fail on an empty video track.** The export dialog now asks video or audio first, then the format: MP4/MOV/WebM for video and MP3/WAV/M4A for audio, and the resolution, frame-rate and quality rows disappear for audio. Exporting with only voice and music but no picture no longer fails with \"Sequence has no clips to render\": the result is a black frame with the audio mixed in, and the dialog says so first and offers to switch to audio-only.",
    ],
  },

  "v1.9.5": {
    zh: [
      "**工作台顶栏顺手了。** 画布操控钮(触控板/鼠标)写上现在那一种的名字,和「保存」「运行」同有边框;拖右边列宽时画布边完全跟手,中间不再多出一截空白;助手的诊断没查出问题时不再单出一行——工具行已证明跑过,回答由智能体自己说。",
      "**Windows / Linux 的滚动条也是悬浮的了。** 此前悬停显形在这两个平台上会把内容挤窄再弹回(原生滚动条占布局宽度);现在桌面壳给 Chromium 打开悬浮滚动条,全平台一致,不再有任何宽度跳变。",
      "**库详情页顺眼了。** 模型库、工作流库详情页左栏的预览从顶对齐改成上下左右居中,内容比栏高时仍从顶部起正常滚动。",
      "**检查更新失败会说真实原因。** 代理挂了、限流撞上和「已是最新」不再长一个样;失败写进 main.log,后台静默检查也留痕。另有八处静默失败补上留痕(清理没删干净、订阅令牌后台刷新、缩略图、sidecar 坏行等)。",
    ],
    en: [
      "**The workbench top bar is tidier.** The canvas-input button now names the current mode (trackpad/mouse) and shares the outlined frame with Save and Run; dragging the right column's edge keeps the canvas edge exactly under your pointer with no extra blank strip; and a diagnostic that finds nothing no longer adds its own row—the tool row already proves it ran, and the agent answers in its own words.",
      "**Scrollbars overlay on Windows and Linux too.** Hover-to-reveal used to squeeze content narrower and back on those platforms (their native scrollbars take layout width); the desktop shell now enables Chromium's overlay scrollbars there, so behaviour matches macOS with no width jumps.",
      "**Library detail pages look right.** The preview in the left pane of model and workflow detail pages is now centred both ways instead of stuck to the top, and still scrolls normally from the top when the content is taller than the pane.",
      "**Update checks say the real reason they fail.** A dead proxy or a rate-limit collision no longer looks identical to “you're up to date”; failures are written to main.log, including the silent background checks. Eight more silent-failure paths now leave a trace (incomplete cleanups, background token refresh, thumbnails, sidecar lines and more).",
    ],
  },

  "v1.9.4": {
    zh: [
      "**设计语言定稿,全站照它改完。** 按钮、输入框、下拉同一把尺;「开着」的状态只有一个样子(按下态落进基础组件,画布工具条、编辑器、画板不再各写各的颜色);设置页、AI Studio、ComfyUI 工作台、搜索框都换成了这套。失败也长一个样子:智能体、画板、工作流、任务详情、发布、定时任务共用同一张失败卡,写着「那一句 · 原文 · 原因和怎么修」。",
      "**智能体更听得懂「停」。** 按了停止,排在后面的那句不再自己接着跑;批完一张卡后界面刷新什么由工具自己声明;每一次创作会话记着是从哪儿开的(画板、工作流、资产、定时任务……),一处一条、能回去。技能可以建、改、复制、开关、删、从链接导入,每一样都过你的眼。",
      "**ComfyUI 一连串修复。** 在工作流库里改名、挪文件夹,Mosael 里用着它的地方跟着改;从老版本升上来的旧格式表单不再悄悄按完整工作流跑;一张工作流的名字到处一致;经端口转发(UU 远程、frp、SSH)连 ComfyUI 不再时好时坏;插件页上 ComfyUI 那一行叫「工作流」,连不上时说清列着的是上一次的清单。",
      "**权限与记账收紧。** 只读成员不再到处看得见写按钮、点了才挨一句报错;「清空已结束」只收拾你自己的任务中心,不再删掉整个工作区的历史,花的钱记得是谁花的;定时任务要花别人的连接时,先让主人认可;订阅连接的授权失效了,设置页和对话里都会说。",
      "**其余修复。** 出站代理「留空」说对了:跟随系统代理,本机地址始终直连;「添加节点」里有表单的工作流每个入口一行、各自能选;编辑者自己发起的「在 Civitai 上找」能看到结果;带字的导出被拒时说清原因和怎么办。",
    ],
    en: [
      "**The design language is final, and the whole app follows it.** Buttons, inputs and selects share one ruler; the on state has exactly one look (pressed states live in the base components — canvas toolbars, the editor and boards no longer paint their own); settings, AI Studio, the ComfyUI workbench and search boxes all moved over. Failures look the same everywhere too: agent, boards, workflows, task details, publishing and scheduled runs share one failure card with the message, the original text, the reason and how to fix it.",
      "**The agent actually stops when you say stop.** Queued messages no longer run on their own after you stop; which parts of the UI refresh after a card is approved is now declared by the tool itself; every creative session remembers where it was opened (boards, workflows, assets, scheduled runs…), one entry each with a way back. Skills can be created, edited, duplicated, toggled, deleted and imported from a link, each with your review.",
      "**A string of ComfyUI fixes.** Renaming or moving a workflow in its library updates everywhere Mosael uses it; old-format forms from older versions no longer silently run as the full workflow; a workflow's name is consistent everywhere; connecting through port forwarding (UU, frp, SSH) works reliably; the ComfyUI row on the plugins page is called Workflows, and a broken connection says the list shown is from last time.",
      "**Permissions and billing tightened.** Read-only members no longer see write buttons everywhere only to be rejected on click; Clear finished only tidies your own task center instead of wiping the whole workspace's history, and spending remembers who paid; scheduled runs that would spend someone else's connection first ask the owner to vouch; when a subscription connection's authorization expires, both settings and the chat say so.",
      "**More fixes.** An empty outbound-proxy field now tells the truth (follow the system proxy, local addresses always direct); workflow entries with forms in Add node each get their own selectable row; Civitai searches started by editors themselves show results; and when a watermarked export is rejected, the error says why and what to do.",
    ],
  },

  "v1.9.3": {
    zh: [
      "**ComfyUI 可以装在 Mosael 里了。** 自己装过的,选目录、指一个 Python,Mosael 替你起停、看日志,用到时自动启动,闲置一会儿自动停下释放显存;没装过的,选「让 Mosael 装」,先看安装计划(这台机器装哪种 PyTorch、要多大空间、从哪儿下、走不走代理),再一步步装,能取消、能接着装。支持 Apple 芯片 Mac、Windows 和 Linux + NVIDIA,装好的能更新、能回到上一版,卸载时可以留下模型;别处已有的模型文件夹也能直接共用,不拷第二份。升级后 ComfyUI 连接要先在插件页授予三项新的联网权限才恢复。",
      "**Gemini 能当智能体的对话模型了。** 在「Google AI Studio」连接里填一把 API Key,智能体、画板和工作流的大模型节点都能选 Gemini;调工具时 Gemini 3 的思考签名原样回传,思考档位按型号对上,花费照 Google 官方价记。Google 不许第三方应用借用 Gemini 订阅登录,所以这里只收 API Key。",
      "**ComfyUI 用起来更顺。** 工作台点「运行」照 ComfyUI 的设置换种子;「在 Civitai 上找」查到后原链接和示例图当场出来;ComfyUI 就在这台电脑上时下载直接写进它的模型目录,看得到进度、能取消;本机 NSFW 识别看原图;子图里的模型照实际选的算,rgthree 这类节点包缺了也能一键装上。旧的 git 版 ComfyUI-Manager 不再支持,只认 ComfyUI 自带的 pip 版。",
      "**成片默认不再烧「AI 生成」。** 导出的视频画面上默认没有这行字,发到要求标明的平台时在导出框里勾上(片头左上角、整片右上角);文件里的 AIGC 标记照旧总写。另外失败没扣钱的生成说「未扣费」,不再显示「US$0.00」;「导入」「导出」的图标方向和字对上了;工作台模型库的小眼睛点得开了,「返回 Mosael」后模糊不再盖住工作流库。",
      "**带货口播第 7 版,账记得更准。** 拍数由代码按目标时长卡住,动起来的那一拍不再为用不上的声音付钱,出镜主播的开场和收尾也上字幕;取消生成时远端任务能撤的先撤、撤不掉的按实际用量记账;百炼数字人前的人像检测进账了;免费的 Edge 配音偶尔连不上会自动重连。",
    ],
    en: [
      "**ComfyUI can live inside Mosael.** If you already have one, pick its folder and a Python and Mosael starts and stops it, shows its logs, starts it when needed and stops it after a while idle to free the GPU; if you don't, choose Let Mosael install it, review the plan (which PyTorch for this machine, how much space, where it downloads from and through which proxy), then install step by step with cancel and resume. Apple silicon Macs, Windows and Linux with NVIDIA are supported, installs can be updated or rolled back and uninstalled while keeping models, and model folders you already have can be shared without a second copy. After upgrading, ComfyUI connections resume once you grant three new network permissions on the plugins page.",
      "**Gemini can be the agent's chat model.** Add an API key to the Google AI Studio connection and the agent, boards and workflow LLM nodes can use Gemini; Gemini 3's thought signatures are sent back on every tool call, thinking levels follow each model, and spending uses Google's published prices. Google forbids third-party apps from reusing Gemini subscription logins, so only API keys are accepted.",
      "**ComfyUI works more smoothly.** Running from the workbench changes the seed the way ComfyUI does; a Civitai lookup shows the source link and example image right away; when ComfyUI is on this computer, downloads go straight into its models folder with progress and cancel; on-device NSFW detection looks at the original image; models inside subgraphs are counted by what is actually selected, and node packs such as rgthree can be installed in one go. The old git-cloned ComfyUI-Manager is no longer supported; only the pip version bundled with ComfyUI is.",
      "**Exports no longer burn in \"AI-generated\" by default.** The on-screen label is off unless you tick it in the export dialog for platforms that require it (top-left at the start, top-right throughout); the AIGC tag is still always written into the file. Failed generations that were never charged now say Not charged instead of US$0.00, import and export icons point the right way, the workbench model library's eye button opens again, and returning from the workbench no longer leaves the blur over the workflow library.",
      "**Product pitch template v7 and more accurate spending.** The number of beats is capped in code by the target length, moving beats no longer pay for sound that is muted anyway, and the presenter's opening and closing lines get subtitles; cancelling a generation cancels the remote task where possible and otherwise records what the provider actually charged; Bailian's portrait check before a digital human is now recorded; and the free Edge voice reconnects when a connection drops.",
    ],
  },
  "v1.9.2": {
    zh: [
      "**ComfyUI 工作台。** 桌面版里直接打开 ComfyUI 自己的画布,右边停着 Mosael 的模型库、缺失项、应用和运行结果:选中加载节点就列出那个目录的模型,点一下填进去;缺的节点按包一键装,缺的模型按文件名去 Civitai、HuggingFace、ModelScope 找;跑出来的图标明来自哪个节点。面板能拉宽,画布有「触控板 / 鼠标」两种操控,只在你这边生效。",
      "**应用表单:把工作流做成一张简单的表。** 从工作流里挑出要别人填的几项,起名、排序、收窄可选值,也能「按推荐先挑一版」;AI 工作台、画板、工作流节点用它时只剩这几项,其余照工作流原样跑。能填的项改用人话名字,不再露节点类名。",
      "**模型库更懂你的模型。** 底模从元数据、权重结构和文件名三处认,Krea 2、Anima、MiniMax H3 这类新底模也认得出;预览图分四档,NSFW 单独管(手动标记、元数据、Civitai、本机识别四种依据);没有预览图的按哈希去 Civitai 找,能存回 ComfyUI;只有示例视频的模型悬停就播;详情写原链接,卡片有右键菜单,打开和滚动不再卡。",
      "**智能体技能。** 一类事的做法写成一份 SKILL.md(开放格式),智能体用到时才读;内置创意画板、搭工作流、3D 场景三个技能,系统提示每轮短了约五分之一。设置里能新建、导入(先看全文再启用)、导出,也能把一次顺手的对话「存成技能」;插件也能带技能。",
      "**工作流库有了文件夹,带货口播每一拍能动起来。** 工作流按 ComfyUI 的文件夹分组,拖进文件夹就是移动,能直接新建,卡片有右键菜单;带货口播配了视频模型时,每一拍的画面当首帧出一段视频。另外插件详情页重做,素材、笔记、文档和运行结果里的图都能点开看大图、成组翻看。",
    ],
    en: [
      "**ComfyUI workbench.** The desktop app opens ComfyUI's own canvas with Mosael's model library, missing items, app form and run results docked beside it: select a loader node to list that folder's models and fill one in with a click; install missing node packs in one go and find missing models by file name on Civitai, HuggingFace and ModelScope; every result says which node it came from. The panel is resizable, and the canvas offers trackpad or mouse controls that apply only on your side.",
      "**App forms turn a workflow into a simple form.** Pick the few inputs others should fill in, name and order them, narrow their choices, or start from a recommended set; AI Studio, boards and workflow nodes then show only those, and everything else runs as the workflow has it. Inputs now carry readable names instead of node class names.",
      "**The model library understands your models.** Base models are recognized from metadata, weight structure and file names, including newer ones such as Krea 2, Anima and MiniMax H3; previews have four display levels with NSFW handled separately (manual marks, metadata, Civitai and on-device detection); models without previews can be matched on Civitai by hash and saved back to ComfyUI; video-only examples play on hover; details link to the original page, cards have a context menu, and opening and scrolling no longer stutter.",
      "**Agent skills.** Write how a kind of task is done as a SKILL.md (an open format) and the agent reads it only when needed; three built-in skills (creative boards, building workflows, 3D scenes) shrink the system prompt by about a fifth. Settings can create, import (review the full text before enabling) and export skills, or save a conversation that went well as a skill; plugins can ship skills too.",
      "**Workflow folders and moving product beats.** Workflows are grouped by ComfyUI's folders, dragging a card onto a folder moves it, you can create new ones, and cards have a context menu; with a video model, each product-pitch beat turns its frame into a short clip. The plugin detail pages were redesigned, and images in assets, notes, documents and run results open in a full-size viewer you can page through.",
    ],
  },
  "v1.9.1": {
    zh: [
      "**克隆音色能交给百炼 CosyVoice 念。** 配音库里的嗓子复刻到你自己的百炼账号,选 CosyVoice 时音色下拉多一组「我的克隆音色」,配音、字幕逐句配音、AI 工作台、画板、工作流和语音对话都能挑,不装本机引擎也能用自己的嗓子配音。第一次用会问你一次要不要上传参考音频,没声明是谁的嗓子不复刻;配音库写明每把嗓子在哪儿能念,删掉嗓子时百炼上的副本一起删。",
      "**CosyVoice 配音对得上价目了。** 语音合成的账记在连接的厂商名下,对百炼那条连接点一次「预填价格」就能按挂牌价记 CosyVoice;老账升级时一并改过来,早先还算「未定价」的 Edge 配音记 0、标「免费」。百炼语音合成失败时,报错带上百炼回包里的原话。",
      "**ComfyUI 的「张数」改成跑几遍,长下拉也不卡了。** 每遍按工作流原样出图(存着一次 4 张就是 4 张),跑几遍、一共几张写在这一格下面;只接了预览节点的工作流缺省只交回最终那个结果,两遍出图的第一遍、修脸放大之前那张、ControlNet 的控制图不再算成结果。几百项的模型、LoRA 下拉先画看得见的那一段;短下拉里的长名字截断、悬停看全文;画板上连过来的图模型用不上时当场说。",
    ],
    en: [
      "**Cloned voices can speak through Bailian CosyVoice.** A voice from your library is cloned into your own Bailian account; with CosyVoice the voice dropdown gains a My cloned voices group for dubbing, subtitle dubbing, AI Studio, boards, workflows and spoken replies — your own voice without installing a local engine. You're asked once before its reference clip is uploaded, voices nobody has declared ownership of are never cloned, the voice library shows where each voice can speak, and deleting a voice deletes its copies on Bailian too.",
      "**CosyVoice voice-overs match their prices.** Speech is recorded under the connection's vendor, so running Prefill prices once on the Bailian connection records CosyVoice at its list price; past records are fixed on upgrade, and older Edge voice-overs still marked unpriced become 0, marked free. When Bailian speech synthesis fails, the error carries Bailian's own words.",
      "**ComfyUI's image count becomes Runs, and long dropdowns stay quick.** Each run makes what the workflow is saved to make (a saved batch of 4 gives 4), and the field says how many per run and in total; for workflows that only preview, only the final result comes back by default, so the first pass of a two-pass workflow, the image before face-fixing or upscaling and ControlNet control maps no longer count as results. Dropdowns with hundreds of models or LoRAs draw only what is in view; long names in short dropdowns are truncated with the full name on hover; and on boards you are told when a connected image cannot be used by the chosen model.",
    ],
  },
  "v1.9.0": {
    zh: [
      "**笔记有了 AI 助手和选区工具条。** 选中一段就能润色、改写、扩写、翻译、续写,改正文先给出「原文 → 新文」的确认卡,批了才改;还能朗读、高亮、引用到对话、加到画板。顶栏重新排过,版本记录换成按天分组的大弹窗,能和当前版本或上一版逐字对比,连续的编辑合成一版。",
      "**浏览器会话成了收集素材的地方。** 顶栏一排图标:截屏、下载视频、采集图片、存成笔记、用当前页开工,网页里点的下载也直接进素材库;左侧像 Arc 一样的页面列表,新窗口打开的链接进列表不再弹小窗。工作流多了「浏览器·截图」「浏览器·切换页面」节点,遇到错误页默认算失败,能操作同源框架里的元素。",
      "**ComfyUI 插件多了模型库和工作流库。** 看这台服务器上的模型(预览、底模、触发词、谁在用)和工作流(节点图、能填什么、缺什么),从 HuggingFace、Civitai、ModelScope 下载缺的模型,导入别处的工作流并经 ComfyUI-Manager 装上缺的节点;生成表单里选 LoRA 带缩略图和触发词,没有画布的工作流也能一次出几张。",
      "**花了多少钱记得更准,素材页也快了。** 价目按分辨率分档,GPT Image 按服务商回报的 token 计价,Evolink 按回包里的实扣记,失败的调用没扣钱就不记,工作流的花费算在那次运行上,老账按现在的规则补算。素材页分页、只画看得见的那几行,逐句配音的片段默认不列。全应用的菜单和悬停说明统一了,报错第一行改成人话,原文收进「详情」。",
    ],
    en: [
      "**Notes get the AI assistant and a selection toolbar.** Select a passage to polish, rewrite, expand, translate or continue it; changes to the text arrive as an original → new confirmation card and apply only once approved. You can also read aloud, highlight, quote it in chat or add it to a board. The toolbar is reorganised, and version history is a large dialog grouped by day that compares with the current or previous version word by word, with consecutive edits folded into one version.",
      "**The browser session becomes a place to collect material.** A row of icons in the top bar takes screenshots, downloads videos, collects images, saves the page as a note or starts work from it, and downloads you click on a page go straight to the library; an Arc-style page list on the left keeps links that open new windows instead of popping up small ones. Workflows gain Browser · screenshot and Browser · switch page nodes, treat error pages as failures by default and can reach elements inside same-origin frames.",
      "**The ComfyUI plugin adds a model library and a workflow library.** Browse the server's models (previews, base model, trigger words, who uses them) and workflows (node graph, inputs, what is missing), download missing models from HuggingFace, Civitai or ModelScope, and import workflows from elsewhere, installing missing nodes through ComfyUI-Manager; generation forms show thumbnails and trigger words when picking a LoRA, and workflows without a canvas can make several results at once.",
      "**Spending is recorded more accurately, and the media page is faster.** Prices can be tiered by resolution, GPT Image is billed on the tokens the provider reports, Evolink on the charge in its response, failed calls that were never charged cost nothing, a workflow's spending is totalled on its run, and past usage is recalculated with today's rules. The media page loads a page at a time and draws only the rows in view, with per-line dub clips left out by default. Menus and hover hints are consistent across the app, and errors lead with a plain sentence, with the raw message under Details.",
    ],
  },
  "v1.8.3": {
    zh: [
      "**剪辑模块从里到外修了一遍。** 放下即覆盖、视频和它的声音链接在一起、波纹删除和变速带着后面的内容走;多人或智能体同时改一条时间线不再互相覆盖,⌘Z 默认只撤你自己的;J / K / L、入出点、全轨切、波纹修剪等快捷键补齐,长时间线也流畅了。",
      "**字幕、配音和导出更靠谱也更快。** 双语两行叠在底部,字幕能导入导出 .srt / .vtt,花字描边不再吃掉字芯,素材记得自己是从哪来的;导出不再削波、可选响度标准化,含 AI 的成片都加标识,字幕多、片段多的时间线导出快了好几倍。",
      "**智能体和画板顺手多了。** 审批卡片跟着对话走、批完收成一行,任务回执不再挤进消息队列,不再说到冒号就停;画板上 ComfyUI 工作流只剩生成这一个入口、事先说清会出几张,选参考图的弹窗能直接上传。",
      "**工作流和分析模板更可靠。** 引用显示成节点和输出的名字、不再露出双括号,开始节点和每个属性都有自己的端口,会跑的节点引用了不会跑的节点运行前就拦;评论区洞察在 B 站翻完评论接口、楼中楼一并读取,长清单分批分析再综合;分析模板的数据来源可选内嵌浏览器或 TikHub。",
    ],
    en: [
      "**The editor, rebuilt from the inside out.** Dropping a clip overwrites what is under it, video stays linked to its audio, and ripple delete and speed changes carry what follows; several people or the agent can edit one timeline without overwriting each other, and ⌘Z undoes your own step by default; J / K / L, in/out points, cut-all-tracks and ripple trim join the shortcuts, and long timelines stay smooth.",
      "**Subtitles, voice-over and export are sturdier and faster.** Bilingual lines stack at the bottom, subtitle tracks import and export .srt / .vtt, text strokes no longer eat into white letters, and assets remember where they came from; exports stop clipping with optional loudness normalisation, anything with AI-generated content is labelled, and timelines with many subtitles or clips export several times faster.",
      "**The agent and boards feel smoother.** Approval cards stay with the step that asked and fold into a line once decided, job receipts no longer crowd the message queue, and the agent no longer stops mid-sentence at a colon; on boards a ComfyUI workflow has a single Generate entry that says how many results it will make, and the reference picker uploads files directly.",
      "**Workflows and analysis templates are more dependable.** References show node and output names instead of raw braces, the start node and every property get their own ports, and a running node that references one that can never run is stopped before the run; Comment Insights pages through Bilibili's comment API with nested replies and analyses long lists in batches; analysis templates let you choose the built-in browser or TikHub.",
    ],
  },
  "v1.8.2": {
    zh: ["**三张分析类官方工作流:账号运营诊断、视频爆款拆解、评论区洞察。** 给一个链接,取账号和作品数据、热门评论,算发布频率、互动率、头部作品和涨跌信号,写成笔记;爆款拆解还能下载视频、转写口播,给一份照着做的脚本提纲。数据来源可选 TikHub 插件或内嵌浏览器。", "**画板多选之后从选区框右侧的 ＋ 一次连线或拉出新建,** 格子自己的 ＋ 只连自己;插件里一步一步的结构化参数(比如 Manim 讲解步骤)在表单上一项一张卡,不用再手写 JSON。", "**又一轮大修:** 「本会话始终允许」按风险档位放行,开跑前的检查只有一套、在任何节点花钱之前说;画板合并不再冲掉刚敲的字,撤销不再撤没在跑的格子;改口型重跑真的不重买已改好的块。"],
    en: ["**Three analysis workflows: account health check, viral video breakdown and comment insights.** Give a link and it gathers account and post data plus top comments, works out posting cadence, engagement, top posts and momentum, and writes a note; the breakdown can also download the video, transcribe it and outline a script that follows the same formula. Data comes from the TikHub plugin or the built-in browser.", "**Select several board cells and wire them from the + on the selection box,** while each cell's own + connects only itself; structured plugin parameters such as Manim's explainer steps become one card per item instead of hand-written JSON.", "**Another thorough pass:** \"Always allow in this session\" now respects the risk tier, one pre-run check catches problems before any node spends money, board merges no longer drop what you just typed, undo no longer removes a running cell, and lip-sync reruns really reuse finished chunks."],
  },
  "v1.8.1": {
    zh: ["**工作流、画板和官方模板的一轮大修。** 逐个过了全部节点、画板格子和官方工作流:上游文字被再插一遍、循环输出被改写、嵌套循环卡死、失败后循环不停这类静默出错的修掉了;混剪、带货口播、上身图、译配改口型这几个跑不通或成片不对的官方模板现在真能跑通。", "**画板上多选之后一起连线、一起拉出新建,** 几张图一起当参考一步接好;⌘C / ⌘V 复制粘贴格子;生成结果落回来时不再冲掉你正在做的编辑。", "**确认卡重新排版:** 要做什么、有什么后果、带了哪些参数一目了然,代码参数按原样换行高亮;批准后留在原处写着结果。智能体用 Edge 配音、删除素材都不再出岔子。"],
    en: ["**A thorough pass over workflows, boards and the official templates.** Every node, board cell and official workflow was reviewed: silent failures such as upstream text being re-interpolated, loop outputs rewritten on save, nested loops deadlocking and loops running on after a failure are fixed; the montage, product pitch, on-model and lip-synced dubbing templates now actually run end to end.", "**Select several board cells and wire them all at once, or drag out a new cell that takes them all as inputs** — a set of reference images in one move; copy and paste cells with ⌘C / ⌘V; generation results no longer overwrite edits you are making.", "**Confirmation cards are redesigned:** what will happen, its consequences and the parameters are easy to read, code keeps its line breaks and highlighting, and the card stays with its result after approval. The agent's Edge voice-over and asset deletion work reliably."],
  },
  "v1.8.0": {
    zh: ["**文档进了素材库,智能体会读。** PDF、Word、PPT、Excel 直接导入,本机解析成按页 / 按幻灯片的全文和页面图;对话里挂上一份,长的它按需一段段读、要看版式就看页面图。扫描件和复杂排版可以交给 MinerU 插件,智能体和工作流也能直接叫它解析。", "**资产库:人物、场景、道具。** 一个有名字的东西配一墙参考图(按角度),AI 补全多角度、生成表情;生成时 @ 它,描述和参考图自动带上;画板、工作流、智能体都认得它。", "**数字人:让一张脸说话、给片子对口型。** 百炼、可灵、即梦 OmniHuman、HeyGen、Hedra 并列可选;稿子 → 口播、视频翻译 · 改口型、带货出镜都有模板;真人要先声明授权,成片带「AI 生成」标识。", "**插件能在每一处注册能力。** 降噪、分离人声、转写、翻译、配音、文档解析都是一张表里的一项,本机引擎和插件并列可选;插件市场按能力筛;画板上多了时间线格。"],
    en: ["**Documents live in the library, and the agent reads them.** Import PDF, Word, PowerPoint and Excel; they are parsed locally into page-by-page text with page images. Attach one in chat and the agent reads long ones section by section and looks at page images for layout. Scans and complex layouts can go to the MinerU plugin, which the agent and workflows can now call directly.", "**An asset library of characters, scenes and props.** Each named thing gets a wall of reference images by angle, with AI-filled angles and expressions; @ it when generating and its description and references come along; boards, workflows and the agent all know it.", "**Digital humans: make a face talk, or re-sync a video's lips.** Bailian, Kling, OmniHuman, HeyGen and Hedra side by side; templates for script-to-presenter, video translation with lip sync, and on-camera product pitches; real people need a consent declaration and exports carry an \"AI-generated\" label.", "**Plugins can register a capability anywhere.** Denoise, vocal separation, transcription, translation, speech and document parsing are rows in one table where local engines and plugins sit side by side; the plugin market filters by capability; boards gain a timeline cell."],
  },
  "v1.7.0": {
    zh: ["**画板上的格子自己会做事。** 选中一段音频,上方就是转写、分离人声、降噪;视频能转 GIF,便签和文档能翻译,吃图的 ComfyUI 工作流挂在图片格上。点一下,面板换成那一项,这一格就是输入,结果落在右边。单独的工具格撤下了,旧的自动搬到它接着的那一格上。", "**3D 场景格自己渲白模参考:** 挑镜头和渲染内容,首尾帧和运镜视频落在右边。「接着做」收成一个「＋ 生成」菜单,每一行把这一下说全。", "**挑笔记、场景、素材是同一个一行一项的弹窗,** 打开就能搜、↑↓ 回车挑;生成下拉里只剩真能出图 / 出视频的模型,默认选你设的那个。", "用登录授权接入的模型「让 AI 写」不再失败;ComfyUI 挑错模型时说清是哪个文件;格子的圆角、运行态和生成中的占位都安静了下来。"],
    en: ["**Board cells do things themselves.** Select an audio clip and transcribe, separate vocals and denoise sit right above it; videos turn into GIFs, notes and documents translate, and image-taking ComfyUI workflows live on image cells. Click one and the panel switches to it — the cell is the input and results land to the right. Standalone tool cells are gone; existing ones move onto the cell they were wired to.", "**3D scene cells render their own blockout references:** pick a shot and what to render, and the first/last frames and camera move land to the right. \"Continue\" is now a single \"+ Generate\" menu whose rows say exactly what happens.", "**Picking a note, scene or asset uses one row-per-item dialog** you can search and navigate with ↑↓ and Enter; generation pickers list only models that really make images or video, preselecting your default.", "\"Ask AI to write\" works again with models connected through account sign-in; ComfyUI names the model file when it lacks a text encoder; cell corners, run states and the generating placeholder are calmer."],
  },
  "v1.6.0": {
    zh: ["**AI 工作台能出音乐和音效了。** 写描述、单独一栏写歌词或一键切纯音乐,结果直接在播放器里听;接了 Google Lyria、Suno、可灵、百炼和火山引擎。工作流、定时任务和智能体同样能出音频。", "**ComfyUI 成了随应用发的插件。** 填上服务器地址,保存的每张工作流既是模型也是工具:参数用人话起名,认得参考图和蒙版,全部产出进素材库;旧连接升级时自动搬过去。插件也能替 Mosael 做生成了。", "**画板能跑工具了:把手里的内容变成新内容。** 视频转 GIF、转写、翻译、分离人声、降噪、ComfyUI 工作流这类工具摆成工具格,按处理什么内容分组,上游的便签、文档、素材连上线就是输入,产出摆在右边;流程和数据步骤留在工作流里。画板助手也会用,花钱或对外的先等你批准。每一格都能起名,⌘F 查找节点。", "新的 Manim 插件把公式、函数图像和代码做成讲解视频;对象存储合成一个内置插件、多了 S3 兼容;插件市场和工作流社区改成卡片 + 详情页;管理页分成概览 / 成员 / 部署设置;用拼音打中文不再被打断。"],
    en: ["**Music and sound effects in AI Studio.** Write a description, put lyrics in their own field or switch to instrumental, and listen right in the player; Google Lyria, Suno, Kling, Bailian and Volcengine are wired in. Workflows, schedules and the agent can generate audio too.", "**ComfyUI is now a bundled plugin.** Enter a server address and every saved workflow becomes both a model and a tool — parameters get readable names, reference images and masks are recognised, and every output lands in your library; existing connections move over on upgrade. Plugins can now power generation for Mosael too.", "**Boards can run tools that turn what you have into something new.** Video to GIF, transcribe, translate, separate vocals, reduce noise, ComfyUI workflows and more sit on the board as tool cells, grouped by the content they work on; wire in notes, documents and media from upstream, and outputs appear to the right, while flow and data steps stay in workflows. The board assistant can use them as well, waiting for your approval before anything that costs money or reaches outside. Every cell can be named, and ⌘F finds nodes.", "A new Manim plugin turns formulas, graphs and code into explainer videos; object storage is one built-in plugin with S3-compatible support; the plugin market and workflow community become card grids with detail pages; the admin page splits into Overview / Members / Deployment; and typing Chinese with an IME is no longer interrupted."],
  },
  "v1.5.2": {
    zh: ["**外部触发跟得住。** Webhook 触发返回的 run_id 可以用同一把密钥查进度、取消;地址泄漏了一键重置密钥,旧地址立刻失效。外部触发的运行不刷新页面也看得到。", "**浏览器池说实话。** 通用档案就是一个会一直保留的浏览器,「打开」回到上次那一页;发布账号能真正退出登录,「重新登录」先退出再去登录页。TikTok、视频号的登录判断也修准了。", "**3D 场景能隐藏物体、能删镜头,** 从 Blender 取回时带回原生相机和灯光;带着导入模型的场景也发得进 Blender 了。", "**价格一键预填:** 内置 364 条逐条核对过的官方价目(对话、图像、视频、语音),服务商目录不报价时自动补上,备注写着出处。「智能体记忆」重做成清晰的清单。英文界面下报错、桌面菜单与对话框也都说英文。"],
    en: ["**Follow what you trigger.** A webhook trigger returns a run_id you can use with the same secret to check progress or cancel; reset the secret in one click if the URL leaks. Runs started from outside show up without reloading the page.", "**An honest browser pool.** A generic profile is a browser that keeps its state — Open returns to the page you left; publish accounts can really sign out, and Log in again signs out first. TikTok and WeChat Channels login detection is fixed.", "**Hide objects and delete shots in 3D scenes;** pulling from Blender brings its native cameras and lights, and scenes with imported models send to Blender again.", "**One-click prices:** 364 official list prices (chat, image, video, speech), each checked and cited, fill in whenever a provider's catalog has none. Agent memory is redesigned as a clear list, and the English interface now speaks English in errors, desktop menus and dialogs too."],
  },
  "v1.5.1": {
    zh: ["**大录屏在应用里拖得动了。** Mac 录屏的 `.mov` 导入时原样换成 `.mp4` 容器(不重新编码、画质不变),库里已有的自动换;一条 370MB 的录屏单次跳转从最多 14.5 秒降到约 0.1 秒,进度条拖动也跟手了。", "**摄像头录得清。** 录制器授权后就显示实时画面,开录沿用这路已经调好曝光的画面 —— 开头不再发黑,镜像录制也不再定格。", "**一次导入一批。** 素材页和剪辑页都能多选文件导入;标签筛选可同时勾几个;视频也能对比,几条一起播、逐帧对照。", "首页项目可以批量删除,「新建项目」先起名、建好留在首页;从链接导入的分 P 各带标题,取不到时说清是不支持、没有还是要登录。"],
    en: ["**Large screen recordings scrub smoothly.** QuickTime `.mov` files are repackaged into `.mp4` as they are imported (no re-encode, same quality), and existing ones are converted automatically; a single seek in a 370 MB recording went from up to 14.5 s to about 0.1 s, and the progress bar now follows your drag.", "**Clean camera recordings.** Once access is granted the recorder shows a live camera preview and recording takes over that already-exposed stream — no dark opening, and mirrored recordings no longer freeze.", "**Import in batches.** Pick several files at once on the Media page and in the editor; filter by several tags; compare videos side by side, playing together and stepping frame by frame.", "Delete projects in bulk on Home, name a new project before it is created, see per-part titles when importing from a link, and get a clear reason (unsupported, nothing there, sign-in needed) when a link yields nothing."],
  },
  "v1.5.0": {
    zh: ["**发布完成后记下那条作品在平台上叫什么。** 执行器从平台自己的发布接口的返回里读出作品 ID(抖音 / TikTok、B 站、小红书、YouTube),连同链接和发布时间存进任务:发布详情里点得开,工作流的发布节点多了「作品 ID」「作品链接」两个输出,智能体也读得到 —— 之后按作品查数据(TikHub 之类)就靠它。没读到就明说,不编。", "**腾讯云 COS 官方插件**:上传、取限时直链、拉回素材库、列目录,本地素材自动变成公网链接。签名用 COS 原生的 `q-sign`,和官方 SDK 逐字对过。", "**Remotion 官方插件:用代码做动画。** 知识点讲解、公式推导、代码演示 —— 给内容就出一段讲解视频,更自由的画面写一段组件,零生成费用。", "**插件写得出作者和使用文档**:插件页和市场里看得到是谁写的;「文档」跳到这个插件自己的那一页。", "**画板上失败过的节点,重新生成不再「点了没反应」**:后端照常提交(照常计费),画布却挂着上一轮的失败,很容易再点一次。3D 场景一键生成的视频也不再照着白模画 —— 提示词说清了白模只是占位、画面里有什么。", "**本地素材换公网链接只用你自己的存储**:此前多人部署时会用到别人的桶和密钥;配了几家时在「设置 → 素材外链」里选一家,同一份素材链接没过期就复用。", "**选中文字能复制了**:工作流画布和剪辑台此前把 ⌘C 拿去复制节点 / 片段。首页封面改取时间线上最早出现的画面;阿里云 OSS 的签名和端点问题修好了;下拉框在窗口顶部点得中了。", "全部依赖升到最新:Electron 44、Python 3.14、Node 24 LTS。官网的插件与工作流改成社区式的浏览与详情页,下载分国内(百度网盘)/ 海外(GitHub)两条路。"],
    en: ["**Mosael now records the post each publish created.** The executor reads the post ID from the platform's own publish response (Douyin / TikTok, Bilibili, Xiaohongshu, YouTube) and stores it with the link and time: open it from the publish detail, wire the publish node's new Post ID / Post link outputs into the next step, or let the agent read it — the basis for looking the post up later (TikHub and the like). When it could not be read, it says so instead of inventing one.", "**Tencent Cloud COS official plugin**: upload, time-limited links, pull back into the library, list — local assets become public links automatically. Signing uses COS's native `q-sign`, checked byte for byte against the official SDK.", "**Remotion official plugin: animation from code.** Lesson explainers, formula walk-throughs, code demos — give it the content and get a video, or write a component for anything freer, at no generation cost.", "**Plugins can name their author and their guide**: the plugin page and market show who wrote it, and Docs opens that plugin's own page.", "**Regenerating a failed board node no longer looks like nothing happened**: the job was submitted (and billed) while the canvas kept showing the previous failure, inviting a second click. One-click video from a 3D scene no longer copies the grey blockout — the prompt now says the blockout is a placeholder and lists what is in the scene.", "**Local assets are linked through your own storage only**: on shared deployments someone else's bucket and keys could be used before. With several set up, pick one under Settings → Asset links; the same asset reuses its link until it expires.", "**Selected text copies again** — the workflow canvas and the editor had taken ⌘C for nodes and clips. Home covers use the first frame on the timeline; Aliyun OSS signing and endpoints are fixed; dropdowns near the top of the window are clickable.", "Every dependency is on its latest release: Electron 44, Python 3.14, Node 24 LTS. The website's plugins and workflows are now community-style browse and detail pages, and downloads split into China (Baidu Netdisk) and global (GitHub)."],
  },
  "v1.4.3": {
    zh: ["这一版没有新的大功能:它把五路只读审计找出的 **55 条**问题逐条修完了。那 55 条有一个共同点 —— **它们都不报错**:代码在跑、测试是绿的、界面看着正常,而某件事已经悄悄不对了。", "**对话永久停在「思考中」**修好了:收尾时先撤看门狗再无限期等子进程,于是子进程一旦不退,那一轮再也回不来。按「停止」时子智能体也会真的停;插话和停止要等对面回一句「接住了」,不再把「字节写出去了」当成「对面接住了」。", "**AI 视频的参考素材:本地文件现在会自动传成公网直链。** 部分供应商(如方舟 Seedance)的参考视频只收 http(s) 链接,此前给本地素材会收到一个英文 400。同时新增**阿里云 OSS、亚马逊 S3、火山引擎 TOS** 三个官方插件,用来上传、下载和取直链。", "**工作流不再先花掉钱、再告诉你少配了什么。** 缺必填项如果在循环体里,启动前的检查看不见它 —— 「从主题到完整视频」会把创意主旨、脚本、视觉圣经、分镜、搭白模全跑一遍(好几次付费调用),才死在循环上。现在启动前就拦住,并指出是哪个循环里的哪个节点。", "**降级不再一声不吭**:模型不支持结构化输出或思考档位时会自动降一档,此前三处触发、零处记录。「最大输出 Token」和思考档位在直连模型上也终于发得出去了 —— 此前八个调用点都没带上,而「发不出思考档位」被当成了「这个模型不会思考」。", "**自动放行有了痕迹**:会话设置里列出这次对话被自动放行过哪些操作、各是被哪一档放的;权限档是别人开的时候会明说「对你不生效」。", "**首页「AI 用量」磁贴显示的是钱,不是调用次数**,费用图下面多一行按供应商的分摊。发布页会说「桌面执行器没在运行」—— 此前排队中的发布不会开始,而界面一个字都不说。", "**3D 场景**:物体列表改成真正的树(组能套组、能收起)、视口右上角加了坐标轴控件、地面网格改成着色器绘制、一键收拢/展开分组。Blender 大场景不再误报「未响应」——互通此前借用了插件那条 60 秒的通用预算。", "**浏览器扩展改说你的语言**(此前固定按中文向后端要文案);删除一个还被引用的东西统一成「拒绝 + 点名谁在用」;时间线算子从 10 个补到 19 个 —— 此前智能体能用的编辑动作只有清单上的一半。", "**升级这条路第一次真的被跑过**,当场抓到一条启动就炸的迁移顺序问题。后端重启后,插件调用记录和 Blender 互通记录不再永远停在「进行中」;sidecar 在后端消失后会跟着退出,不再留下没人管的进程。"],
    en: ["No new headline feature this time: it closes all **55 findings** from five read-only audits. Those 55 share one trait — **none of them raised an error**: the code ran, the tests were green, the UI looked fine, and something was already quietly wrong.", "**Conversations stuck on “thinking” forever** are fixed: teardown cancelled the watchdog before waiting indefinitely on the child process, so a child that would not exit took the turn with it. Stop now really stops sub-agents, and steering/abort wait for the sidecar to acknowledge instead of treating “bytes written” as “received”.", "**Local files are now uploaded to a public link automatically** when used as a video reference. Some providers (e.g. Volcengine Seedance) only accept http(s) URLs for reference video; a local asset used to come back as an English 400. Three official storage plugins ship with it — **Aliyun OSS, Amazon S3 and Volcengine TOS** — for upload, download and public links.", "**Workflows no longer spend your money before telling you what is missing.** A required field inside a loop body was invisible to the pre-run check, so “Topic to finished video” would run the brief, script, visual bible, storyboard and blockout (several paid calls) before dying at the loop. It is now refused up front, naming the loop and the node.", "**Fallbacks are no longer silent**: dropping a tier because a model cannot do structured output or a thinking level used to fire in three places and be recorded in none. Max output tokens and thinking level are finally sent on directly connected models too — eight call sites omitted them, and “cannot send a thinking level” was being read as “this model cannot think”.", "**Auto-approval leaves a visible trace**: session settings list which actions this conversation auto-approved and which tier let each one through, and a mode set by someone else now says so instead of looking enabled.", "**The home “AI usage” tile shows money, not call count**, with a per-provider breakdown under the cost chart. The publish page now says when the desktop executor is not running — queued publishes simply never started, and nothing on screen said why.", "**3D scenes**: the object list is a real tree (groups nest and collapse), a view-axis gizmo sits in the corner, the ground grid is shader-drawn, and groups fold with one click. Large Blender scenes no longer report a false “not responding” — the bridge had been borrowing the plugin runtime's generic 60-second budget.", "**The browser extension speaks your language** (it used to always ask the backend for Chinese). Deleting something still referenced is now consistently refused with the referrers named. Timeline operations went from 10 to 19 — the agent could previously use only half the list.", "**The upgrade path was exercised for the first time**, catching a migration ordering bug that crashed startup. After a restart, plugin invocation records and Blender transfers no longer sit at “in progress” forever, and the sidecar exits with the backend instead of lingering."],
  },
  "v1.4.2": {
    zh: ["白模参考帧里**终于画得出你自己的模型**。在 Blender 里建好的产品、道具、设备,收进 Mosael 之后,此前只在 3D 工作台里看得见 —— 自动流程渲给图像和视频模型的每一张构图参考里,那件东西是空的,而两边都不报错。现在它会被画进去,颜色取它自己的材质;真渲不动的(Draco/meshopt 压缩网格、面数超预算、文件不在)会逐条告诉你是哪一件、为什么。", "导入的 3D 模型改成**属于工作区,不属于某个场景**:一件道具导一次,哪个场景都摆得上,「添加」菜单里多了一组「模型库」。此前它挂在场景下面,而工作流每跑一次都新建一个场景 —— 于是 Blender 建的模型永远进不了自动成片。删场景不再删模型;删模型本身时,还有场景在用会明确拒绝并说出是哪几个。", "工作流新增「**可用的 3D 道具**」节点:把工作区里的模型列成「名字 + 实测长宽高」交给布景师,自动搭出来的白模布景里就能摆真道具,而不是只用方块和圆柱拼。尺寸是读模型量出来的,不是让你填的。", "智能体在 Blender 里看模型不再只有六个固定角度:可以指定任意方位角和仰角、把镜头凑近、只框住刚做完的那个部件,还多了一档「看穿」用来检查两件东西是不是真的穿在一起 —— 整场景取景下一处接缝只有几个像素,那时它和没建出来长得一模一样。", "**一轮失败不再抹掉这一轮做过的事**。一次跑了三分钟、调了十来次工具的对话,最后一步断线,此前看到的只剩一句「智能体执行失败」 —— 而那几次工具调用真的发生过。落库时就没存,界面上还要再丢一次。现在过程在上、失败原因在下。此前这是最糟的一种不对称:模型的记忆回存了,给人看的记录没有。", "答完的选择卡在对话里**还是一次选择**:此前它被拼成一句「我选好了:…」当用户消息发回去,问题和选项的结构全丢了,看起来还像是你手打的。现在界面画回「问的是什么、你选的是哪一项」。", "**跑起来的工作流能停下了**。此前能取消的地方只有任务中心列表那一行的 ×:点开详情看着进度条,那里没有任何出口,工作流页的运行按钮在跑的时候也还是一颗 ▶。现在工具栏变成「停止」,详情弹窗里也有「取消任务」;中止是节点粒度的,当前这一步跑完后停下,已经产生的结果都保留。", "新增五个官方模板:四个面向生意的(高光短视频、产品上身、卖点短片、面料图册),以及企业最常见的「**自有素材混剪 · 配音与字幕**」—— 手上已经有素材,只要混剪、配音、字幕。分镜数加了成本闸门,一次生成不会悄悄变成几十镜。", "结构化输出不再撞运气:没给 Schema 的 `json_object` 节点此前必然 400;模型返回的 JSON 不合格时,现在先把错在哪说清楚,再给它一次改的机会。模型设置里新增「支持 json_schema」,并对查证过的供应商给出结论。", "修复无限画布整页点不动 —— React Flow 的样式表跟着按需加载的页面一起走丢了。以及按需加载留下的三处后遗症,和两处把「还不知道」当成「结论」显示的地方(智能体的会话列表、任务绑定的工作流)。", "子任务能在任务详情里**就地展开看过程**;打开子工作流的画布时,节点也会跟着亮起来了。"],
    en: ["Blockout reference frames **can finally draw your own models**. A product, prop or machine modelled in Blender and brought into Mosael used to be visible only in the 3D workbench — in every composition reference the automated pipeline handed to the image and video models, that object simply was not there, and neither side reported anything. Now it is drawn, using its own material colours; anything that genuinely cannot be drawn (Draco/meshopt-compressed mesh, over the triangle budget, missing file) is reported one by one with the reason.", "Imported 3D models now belong to the **workspace, not to one scene**: import a prop once and place it in any scene, from the new 模型库 group in the add menu. They used to hang off a scene — and a workflow creates a new scene on every run, so a Blender-built model could never reach automated production. Deleting a scene no longer deletes its models; deleting a model is refused while a scene still uses it, and the refusal names those scenes.", "New workflow node **Available 3D props**: it lists the workspace's models with their names and measured width/height/depth for the set designer, so an automatically built blockout can hold real props instead of boxes and cylinders. The dimensions are measured from the model, not typed in by you.", "When the agent looks at a model in Blender it is no longer limited to six fixed angles: it can ask for any azimuth and elevation, move in, frame only the part it just built, and switch to see-through shading to check whether two parts actually intersect — at whole-scene framing a seam is a few pixels wide, and that looks exactly like a part that was never built.", "**A failed turn no longer erases what that turn did.** A conversation that ran for three minutes across a dozen tool calls, cut off at the last step, used to leave nothing but \u201cthe agent failed\u201d \u2014 while those tool calls really happened. The record was never stored, and the UI dropped it a second time. Now the work is shown above the failure and the reason below it. This was the worst kind of asymmetry: the model's memory was restored, the record you can see was not.", "An answered choice card stays **a choice** in the transcript: it used to be flattened into a sentence and posted as if you had typed it, losing the question and the options. The UI now shows what was asked and which option you picked.", "**A running workflow can be stopped.** The only place to cancel used to be the × on a row in the task centre: open the detail dialog to watch the progress bar and there was no way out, and the workflow page's run button stayed a ▶ while the run was in flight. The toolbar now turns into **Stop** and the dialog carries **Cancel task**; cancelling is node-grained, so it stops after the current step finishes and everything already produced is kept.", "Five new official templates: four business-facing ones (highlight shorts, product on model, product pitch, fabric lookbook) and the most common enterprise shape of all — **montage from your own footage, with voice-over and subtitles**, for when you already have the material and only need it cut, voiced and captioned. Shot counts gained a cost gate so one run cannot quietly become dozens of shots.", "Structured output is no longer a gamble: a `json_object` node without a schema used to 400 every time, and when a model returns malformed JSON the error is now explained before it gets one chance to fix it. Model settings gained a **supports json_schema** switch, pre-answered for the providers we verified.", "Fixed the infinite canvas going completely unclickable — React Flow's stylesheet went missing along with the lazily loaded page. Plus three other regressions from lazy loading, and two places that displayed “we don't know yet” as if it were a conclusion (the agent's session list, a task's bound workflow).", "Sub-tasks now **expand in place** in the task detail dialog to show their progress, and opening a sub-workflow's canvas finally lights its nodes up as it runs."],
  },
  "v1.4.1": {
    zh: ["智能体能在你自己的 Blender 里建模:看场景结构、看视口画面、跑建模代码,再把结果收回 Mosael 的 3D 场景。它看得见自己改出来的东西 —— `view_scene` 和工具结果里的图片让它改完就能自己核对,而不是闭着眼睛一路改下去。", "代码执行分成两条路:沙箱里跑(算个数、处理一段文本)和**不隔离地在你电脑上跑**(`run_host_code`,装东西、动文件)。两条是**两档权限**,对前者放开不会连带放开后者 —— 自动放行的档位现在由每张确认卡自己声明,权限那一侧不再需要认识 Blender 是什么。", "工作流多了「搭建 3D 白模场景」「渲染白模参考」两个节点,智能体同样能用;白模渲染在后端跑,所以工作流可以拿一个 3D 场景当生成参考。官方模板「从主题到完整视频」升到 v6:三视图、场景设定图、3D 白模、首尾帧与运镜参考。", "生成节点能指定用哪一组素材,参考清单也能**整组**接进来,而不是一个个连线。节点之间「引用即依赖」:一个节点 `{{…}}` 引到谁,就等谁落定再开始。", "**付过钱的远端生成不再被本地超时掐掉**(ADR-0019):只有远端真的完成、或你自己取消,它才结束。循环里一项失败之后也不再开始新的付费迭代,而是把失败全部报出来。", "被时间线引用的素材现在可以直接删。引用它的片段**留在原位**变成「素材已删除」占位:位置、时长、变换、关键帧一样不动,时间线上是斜纹警示、监视器上是一块红屏,导出会明确拒绝而不是静默少一段。此前你得先在每条序列里把它们一个个找出来删掉。", "智能体也能删素材和项目了,走新的「永久删除」权限档:一次一批、卡上写清一共几个、都叫什么、连带影响多少个片段 —— 而这一档永远不会被自动放行。", "模型的上下文长度和最大输出不再靠猜:内置一张查证过的上限表(60+ 条,覆盖 OpenAI / Anthropic / DeepSeek / Gemini / Grok / Kimi / GLM / 通义 / MiniMax / 豆包 与常见开源权重),供应商目录不报上限时用它。模型设置里新增「最大输出 Token」,并分别显示「模型上限」和「不填时实际发多少」。", "修复「模型已用完本轮输出额度」:思考 token 和正文共用这份额度,而此前对 1M 窗口的模型只给 16,384 —— 一轮思考还没说完就被截断。", "打开一页快了很多:页面改成按需加载,主包从 4.20 MB 降到 0.28 MB;跑过的数据库迁移开始记账,启动不再每次从头跑一遍。", "修复计价规则的**读**没有过工作区的门 —— 别的工作区的计价规则能被读到。"],
    en: ["The agent can model inside your own Blender: read the scene graph, look at the viewport, run modelling code, and bring the result back into a Mosael 3D scene. It can see what it made — `view_scene` and images in tool results let it check its own work instead of editing blind.", "Code execution splits into two paths: sandboxed (compute something, process some text) and **unisolated, on your machine** (`run_host_code` — install things, touch files). They are **two separate permission tiers**, so opening up the first does not open up the second. Each confirmation card now declares which tier it belongs to, so the permission layer no longer needs to know what Blender is.", "Two new workflow nodes, “Build a 3D blockout” and “Render a blockout reference”, available to the agent as well; blockout rendering runs on the backend, so a workflow can use a 3D scene as a generation reference. The official “Topic to finished video” template moves to v6: orthographic views, a scene design sheet, a 3D blockout, first/last frames and camera-move references.", "Generation nodes can pick which asset group to use, and a reference list can be connected **as a whole** instead of one wire at a time. Between nodes, a reference is a dependency: whatever a node reads through `{{…}}` is waited for before it starts.", "**Paid remote generations are no longer cut short by a local timeout** (ADR-0019): they end when the remote side actually finishes, or when you cancel. A failed item in a loop no longer starts a new paid iteration either — every failure is reported instead.", "Assets used by a timeline can now be deleted directly. The clips that use them stay where they are and become “media offline” placeholders: position, duration, transform and keyframes untouched, hatched red on the timeline, a red frame in the monitor, and export refuses outright rather than silently dropping a shot. Previously you had to hunt them down in every sequence first.", "The agent can delete assets and projects too, on a new “permanent delete” permission tier: one batch at a time, with the card stating how many, which ones, and how many clips go offline — and this tier is never auto-approved.", "Model context and max-output limits are no longer guesses: a built-in table of verified limits (60+ entries across OpenAI, Anthropic, DeepSeek, Gemini, Grok, Kimi, GLM, Qwen, MiniMax, Doubao and common open weights) fills in whatever the provider catalog does not report. Model settings gain a “Max output tokens” field and show the model's ceiling and what is actually sent separately.", "Fixed “the model used up this turn's output budget”: reasoning tokens share that budget, and a 1M-context model was being given only 16,384 — enough to be cut off mid-thought.", "Pages open much faster: routes are loaded on demand, taking the main bundle from 4.20 MB to 0.28 MB, and database migrations that have already run are recorded so startup no longer replays them.", "Fixed pricing rules being **readable** across workspaces — the read path did not go through the workspace check."],
  },
  "v1.4.0": {
    zh: ["新增官方工作流「视频译配 · 字幕与配音」：逐句转写、逐句翻译、按**原时间码**铺译文字幕，再逐条配音并变速压回原段落长度；原声保留在自己的轨上，只是被压低。", "字幕配音也能在对话里让智能体做，确认卡会写清这一步影响几条字幕、会不会压回原长度、原声会怎样 —— 它是花钱的动作。", "配音之后原声怎么办现在是可选的四档：配音说话时压低、静音（译配用它）、保持原样、只去掉人声留背景音；剪辑台、智能体和工作流三处都能选，都撤得回来。", "一次任务只响一次：一次译配此前会弹十几条「完成」（每句配音、顺手排的预览代理各一条），现在它们归到这次任务名下，任务中心只报一次；预览代理只在失败时说话。", "新增降噪：内置引擎先量噪声再下手，去掉底噪不动音乐；以说话为主的录音可选开源的 DeepFilterNet（效果最好，设置里下载一次）或 RNNoise（随应用带着）。素材库、剪辑台、工作流节点和智能体都能用，产出新素材、原片不动。", "新增人声与背景音分离：素材库、剪辑台、工作流节点和智能体共用一个能力，产出两份新素材，原片不动；译配模板靠它只静音人声、保住背景音乐。", "设置页按用途重新分组；AI Studio 新增「音频」页做语音和播客；给字幕配音搬进剪辑台的「配音」页，范围跟着时间线选中走。", "3D 场景卡片有了缩略图：从场景数据直出的俯视平面，场景一改缩略图跟着变，不是一张会和数据脱节的截图。", "目录认不出的模型，参数可以自己写下来：手填的别名、经中转配的同一个模型，此前在生成界面上一个参数都没有；现在按能力分别指一份参数组，而且认不出时界面会说出这条通道发得出哪几项，不再沉默。", "修复配音压不住原声 —— 成片里两个人同时说话。原片在视频轨上时，闪避从来没生效过（实测 −0.03 dB，修后 −10.35 dB）。"],
    en: ["New official workflow \u201cTranslated dubbing with subtitles\u201d: transcribe and translate line by line, lay subtitles on the **original** timecodes, then dub each line and time-compress it back into its own slot. The original audio stays on its track, only ducked.", "The agent can dub subtitles from a conversation too. The confirmation card states how many subtitles are affected, whether the dub is compressed back to length, and what happens to the original audio \u2014 it is a paid action.", "What happens to the original audio after dubbing is now a choice of four: lower it while the dub speaks, mute it (for translated dubbing), leave it as is, or remove only the voice and keep the music. The editor, the agent and the workflow node all offer it, and all of it can be undone.", "One run, one notification: a translated dub used to raise a dozen \u201cdone\u201d toasts (one per spoken line, one for the proxy queued afterwards). Those now belong to the run that started them, the task centre announces it once, and proxy transcoding only speaks up when it fails.", "New noise reduction: the built-in engine measures the noise before it acts and removes background hiss without touching music; for speech-led recordings, pick the open-source DeepFilterNet (best results, one download in Settings) or RNNoise (ships with the app). Available from the media library, the editor, a workflow node and the agent, always as a new asset.", "New voice / background separation: the media library, editor, workflow node and agent share one capability that produces two new assets and leaves the source untouched; the dubbing template uses it to mute only the voice and keep the music.", "Settings are regrouped by purpose; AI Studio gains an Audio tab for speech and podcasts; subtitle dubbing moves to the editor\u2019s Voice tab and follows the timeline selection.", "3D scene cards have thumbnails: a top-down plan drawn from the scene data itself, so it follows edits instead of drifting from a stale screenshot.", "Models the built-in catalog does not recognise can now carry parameters you write yourself: hand-typed aliases and the same model behind a relay used to show no parameters at all. Point each capability at a parameter set \u2014 and when a model is unrecognised the screen now says which fields that channel can send instead of staying silent.", "Fixed dubbing failing to duck the original \u2014 two people talking at once in the export. When the source sits on a video track, ducking never applied (measured \u22120.03 dB; \u221210.35 dB after the fix)."],
  },
  "v1.3.1": {
    zh: ["智能体对话框支持 `@` 引用素材、笔记、画板与工作流：正文写名字，id 走结构化字段；发出去仍是可点开的胶囊。", "思考档位按供应商查表：关不掉的模型不再给「关闭」，发不出档位的连接说得出原因。", "修复深色下菜单分组线与页面同色而看不见 —— 菜单、命令面板、通知与任务面板一并恢复。", "生成页「引擎参数」重排为引擎／出片规格／输入素材／调参四块，标题行不再随滚动移出视野。"],
    en: ["The agent composer supports `@` references to assets, notes, boards and workflows: names in the text, ids in structured fields, and clickable chips after sending.", "Thinking levels now come from a per-vendor table: models that cannot stop thinking no longer offer \"Off\", and connections that cannot carry a level say why.", "Fixed menu separators being the same colour as the surface in dark mode — menus, the command palette and the notification and task panels all get their dividers back.", "The generation engine-settings panel is grouped into engine, output, inputs and tuning, with a header that no longer scrolls away."],
  },
  "v1.3.0": {
    zh: ["选项一多的下拉自动带搜索：模型、音色、字体、LUT、发布平台与工作流的上游输出。", "团队讨论改成右侧侧栏，画板与工作流共用；工作流页新增讨论中心。", "「在画布中查看」与加标记会避开右栏面板，不再跳到停靠的智能体底下。", "智能体输入框里的附件与笔记引用收成一排，带缩略图，点开即可预览。"],
    en: ["Long dropdowns now search: models, voices, fonts, LUTs, publishing platforms and upstream workflow outputs.", "Team discussions moved to a right-side sheet, shared by boards and workflows; workflows gained the discussion centre.", "Jumping to a comment or dropping a marker now avoids docked and floating side panels.", "Composer attachments and note references share one row, with thumbnails and click-to-preview."],
  },
  "v1.0.0": {
    zh: ["1.0 正式发布，提供 macOS Apple Silicon 与 Windows x64 安装包。", "统一磨砂界面、剪辑与媒体预览，内置中英文及手写字体。", "整合智能体语音、工作流与定时任务、插件连接和多执行器发布。", "更新 40 篇中英文指南与全部当前界面配图、GIF、录屏，README 加入错层截图展示。"],
    en: ["The stable 1.0 release is available for macOS Apple Silicon and Windows x64.", "Unified frosted interface, rebuilt editing and media previews, and bundled multilingual and handwritten fonts.", "Includes agent voice, workflows and scheduling, plugin connections and multi-worker publishing.", "Refreshed 40 bilingual guides and all current captures, GIFs and recordings, with a layered README showcase."],
  },
  "v1.0.0-beta5": {
    zh: ["统一半透明模糊弹窗与菜单，柔化边界，适配自定义背景。", "重构剪辑工作区与音视频预览，修复长标题、画布菜单定位和可视区域居中。", "新增全局中英文字体，包含 Caveat 与 Kalam 手写风格。", "全面更新中英文文档与明暗主题实拍，新增外观、定时任务指南和可暂停录屏。"],
    en: ["Unified frosted dialogs and menus, softened boundaries and preserved custom backgrounds.", "Rebuilt the editor and media previews; fixed long titles, canvas menus and visible-area centering.", "Added global Chinese/English font combinations, including Caveat and Kalam handwriting.", "Refreshed bilingual guides and light/dark captures, with Appearance and Scheduled Tasks guides and controllable recordings."],
  },
  "v1.0.0-beta4": {
    zh: ["修复百度网盘导入、上传时缺少工作区的问题，完善插件授权与参数说明。", "新增听写、语音回复和可打断的免提对话。", "修复任务取消、嵌套工作流、执行器失联，以及剪辑预览与导出不一致的问题。", "代码节点改用 Docker 隔离；自定义外部执行器需要升级租约协议。"],
    en: ["Fixed missing workspace context in Baidu Netdisk imports and uploads, plus plugin authorization and parameter descriptions.", "Added dictation, spoken replies and interruptible hands-free conversations.", "Fixed task cancellation, nested workflows, lost workers and differences between editor preview and export.", "Code nodes now require Docker isolation. Custom external workers must adopt the lease protocol."],
  },
  "v1.0.0-beta2": {
    zh: ["新增屏幕与摄像头同步录制、系统音频采集和悬浮录制控制。", "新增片段遮罩、投影、数据备份与诊断。", "加入工作流社区、完整视频生成与口播整理模板，以及逐节点运行历史。"],
    en: ["Added synchronized screen and camera recording, system audio and a floating recording controller.", "Added clip masks, shadows, data backup and diagnostics.", "Introduced workflow templates for video generation and transcript cleanup, plus per-node execution history."],
  },
  "v1.0.0-beta1": {
    zh: ["统一旧数据升级策略，改进画板自动保存与冲突处理。", "扩展发布检查，覆盖浏览器扩展和中英文官网。", "预发版独立标记，不替换最新正式版。"],
    en: ["Unified data upgrade handling and improved canvas autosave and conflict recovery.", "Extended release checks to cover the browser extension and bilingual website.", "Marked beta releases separately without replacing the latest stable release."],
  },
};
