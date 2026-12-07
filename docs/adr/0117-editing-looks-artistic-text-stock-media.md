# 0117 — 剪辑补强:滤镜库、艺术字(任意位置 + 动效)、网络素材;三样都给智能体用

- 状态:已采纳 —— 2026-12-03(维护者:「当前剪辑相关能力还是比较简单……请你补充,注意要让智能体也能接入」)
- 日期:2026-12-03
- 相关:ADR 0015(参数由 Adapter 说)、ADR 0026(效果词表)、`backend/app/media/render_plan.py` / `render_executor.py` /
  `text_render.py`、`frontend/src/features/editor/{monitorFilters,textStyle,subtitleStyle,keyframes}.ts`、
  `backend/app/domain/sequences/{operations,clip_properties}.py`、`backend/app/agent_tools/media.py`

## 背景

维护者:剪辑能力偏简单 —— 滤镜不够(参考剪映、Fotogear);字幕只能是底部那种固定的,剪映支持艺术字体、放在任意位置、
甚至给字加动效;还要能自己上网找合适的素材。三样都要让智能体也能用。

现状(2026-12-03 读代码):

| 能力 | 有的 | 缺的 |
| --- | --- | --- |
| 滤镜 | 5 个预设(`bw/warm/cool/vivid/fade`,一串 ffmpeg `eq`)+ 16 个调色滑杆 + 曲线 + LUT;预览是 CSS 近似 | 风格化的「滤镜库」(分类、几十个、带强度);胶片颗粒这类画面特效;预设和预览是**两份手写**(`FILTER_PRESETS` ⇄ `FILTER_CSS`) |
| 花字 | 视频轨上的文字元素:字体 / 颜色 / 描边 / 阴影 / 粗斜体 / 对齐,`transform` 任意定位 + 线性关键帧;导出走无头 Chromium 按预览 CSS 渲 PNG(`text_render`) | 渐变字、底框、字间距、彩色阴影;花字模板库只有 5 个;**入场 / 出场 / 循环动效**;PNG 的 CSS 在 Python 里又抄了一份(`_huazi_style_css` ⇄ `textStyleCss`,靠契约语料对齐) |
| 字幕 | 序列级一套样式,位置只有 上 / 中 / 下 + 偏移 | 任意位置;和花字同一套艺术外观;逐条动效 |
| 网络素材 | 网页搜索(DuckDuckGo)、从链接下载视频(yt-dlp) | 按关键词搜**可商用**的图片 / 视频 / 音乐,预览、带署名导入 |
| 智能体 | `edit_timeline` 的 `set_clip_effects(clip_id, effects)`(不透明的 JSON,模型不知道能填什么)、`insert_text_clip`(只会插字幕) | 知道有哪些滤镜 / 花字模板 / 动效;插花字;套滤镜;搜素材、导素材 |

## 决策

### 0. 原则:一份目录,三处读

滤镜、花字模板、文字动效都是**数据**,目录住在后端包里(`backend/app/media/catalog/looks.json` 等,随应用一起打包),经
`GET /api/editing/catalog` 下发;后端渲染、前端预览与检查器、智能体工具说明读的是同一份,不再各写一份再靠测试对齐。
界面和智能体都只用 id 引用目录里的条目,改一条外观 = 改目录一处。`contracts/` 下只放两端都要实现的**换算**的测试语料
(强度换算、动效烘焙),不放目录本身 —— `contracts/` 不随应用打包,运行时读不到。

### 1. 滤镜库(`backend/app/media/catalog/looks.json`)

- 一条滤镜 =「一组调色参数」:`grade`(就是现有 `GRADE_FIELDS` 那 16 个,[-1, 1])+ 可选 `curves`(Luma/R/G/B)+ 可选画面特效
  `grain`(胶片颗粒,0..1)。**不引入新的调色原语**:渲染端已经会把这些编成 ffmpeg(`eq/curves/colortemperature/…/vignette`),
  预览端已经会把它们近似成 CSS / SVG。新滤镜只是这些旋钮的一组取值,所以预览和成片天然同源。
- 分类和剪映对齐:常用、人像、风景、美食、胶片、复古、电影、日系、暗调、黑白;首批 32 条。原来的 5 个字符串预设和前端的
  6 个「风格预设」(`colorPresets.ts`,套用时直接覆盖片段的手动调色)并成目录里的同名条目,不再有 `FILTER_PRESETS` /
  `FILTER_CSS` / `COLOR_PRESETS` 三份手写表。强度换算由 `contracts/look-intensity-cases.json` 钉住两端。
- 片段上:`effects.look = {id, intensity}`(强度 0..1,缺省 1)。强度按线性缩放:`grade × k`,曲线点向对角线插值
  `y' = x + (y − x)·k`,颗粒 `× k`。滤镜在片段**自己的手动调色之前**施加(先套风格,再微调),和剪映一致。
- `effects.filter`(旧的字符串预设)**迁移掉**:`{filter: "warm"}` → `{look: {id: "warm", intensity: 1}}`,不留读旧键的分支。

### 2. 艺术字:外观、模板、动效(花字与字幕共用)

**外观(`TextLook`)**:花字的 `text_style` 扩成一份「文字外观」,字幕的序列样式也用它(见 §3):
现有字段 + 渐变 `gradient {from, to, angle}`(有它时填充用渐变,`color` 只是兜底)、底框 `box {color, opacity, radius, padding}`
(圆角、内边距按字号 em 算)、字间距 `letter_spacing`(em)、阴影颜色 `shadow_color`。两端的读取由 `contracts/text-style-cases.json` 钉住。

**一个组件,两处用**:外观只在前端写一次 —— `textLookCss` 生成样式,`TextLook` 组件画出来。监视器用它;导出用的 PNG 渲染也用它:
前端多一个构建入口 `text-raster.html`(`src/textRaster/main.tsx`),挂出 `window.mosaelText.render({text, style, shown, frameWidth})`,
`TextRasterizer` 打开这个页、把计划里的样式(`TextStyleSpec.view()`)交过去、截图。Python 里那份 `_huazi_style_css` 删掉;
字幕和 AI 标识暂时还由后端给一段 CSS(`renderCss`),字幕到第 3 步换成 `TextLook`。

`TextLook` 的结构是**两层字**:「描边 + 投影」那层垫在下面(`-webkit-text-stroke` 的线宽是外圈的两倍),填充层(纯色或
`background-clip: text` 的渐变)盖在上面。描边若和渐变画在同一层,向内那半圈会盖住渐变、把字压细;分两层后纯色、渐变、描边、
投影的组合只有一种画法。有底框时投影投在框上(`box-shadow`),字上不再叠一层。

libass 回落(机器上没有 Chromium 时)只保留基础字段(颜色、描边、阴影、粗斜体、字号),渐变退化为起点色、底框不画 ——
回落本来就是「能出片」的兜底,不是第二条一等路径。

**模板(目录下的 `text_presets.json`)**:一条模板 = 一份外观(不含字体、字号,方便套在任何字体上),首批约 16 个
(描边、综艺黄、糖果、霓虹、渐变、标签底框、电影字幕……)。

**动效(目录下的 `text_animations.json`)**:入场 / 出场 / 循环三类,每条是**归一化时间上的关键帧**(scale / x / y / opacity /
rotation 的偏移或倍数)+ 默认时长。片段上 `effects.text_animation = {in?: {id, duration}, out?: {id, duration}, loop?: {id}}`。
- 预览和导出都把动效**烘焙**进片段已有的关键帧轨:在动效窗口里按固定步长采样「用户关键帧 ∘ 动效」得到一条新轨,再交给
  现有的插值 / ffmpeg 表达式编译。不改执行器,不新增第二套动画管线;烘焙函数两端各一份,由
  `contracts/text-animation-cases.json` 钉住同一组采样值。
- **打字机**(逐字出现)不是变换能表达的:按字数切成 N 个时间窗(字多于 60 个时几个字一组),第 k 个窗口画前 k 个字、
  **其余的字照样占位但不画**(`visibility: hidden`)—— 已经出来的字不会随后面的字出现而挪动,底框一开始就是整句那么宽。
  导出时这一条展开成 N 条相邻的渲染条目(`TextOverlayItem.shown`),关键帧按各自的时间窗切开;预览按播放进度算出画几个字。
  同一套切法写在契约里。

### 3. 字幕:任意位置 + 艺术外观 + 逐条动效

- 序列字幕样式 `subtitle_style` 的外观部分就是 `TextLook`(和花字同一个组件画,导出也是);字幕只多两项排版:最宽占画面宽的 86%、
  行高 1.45(会折行;`TextLook` 的 `layout`)。外观的默认值不同(32 号系统黑体、半透明黑底框),读取时缺的、读不了的字段回落到
  字幕自己的默认(`_read_text_style` / `readTextStyle` 收一个 `defaults`)。
- 位置从「上 / 中 / 下 + 偏移」换成**锚点**:`x / y`(和 `transform` 同一套半帧单位)加 `anchor`(这个点是框的哪条边)——
  底部字幕折成两行时要往上长、顶部的往下长,只给一个中心点做不到。检查器给三个常用位置,其余在监视器上**直接拖**(只改 x / y)。
  一个多大的框落在哪个像素上,由 `contracts/subtitle-cases.json` 钉住(后端 `subtitle_box_origin`、前端 `subtitleBoxOrigin`
  与监视器实际用的 CSS 三处同一个结果)。
- `subtitle_style.animation = {in?, out?}`:每一框字幕(各字幕轨在场的字合成的那一框,切法同 `subtitle_frames`,前端
  `textLayers.subtitleFrames` 由同一份契约钉住)出现 / 消失时的动效。打字机切成几条相邻的静止条目,照样并进字幕轨;
  变换类的动效那一框不能并进静止的字幕轨,导出时单独一路、走和花字同一套元素变换(叠在字幕轨下面)—— **带动效的字幕框越多,
  导出越慢**(每一路叠加每一帧都要走一遍),长片慎用。libass 回落只画纯色字、按锚点 `\an + \pos` 摆,动效不画。
- 旧数据由迁移换算(`_migrate_subtitle_style_becomes_text_look`,连同 `set_subtitle_style` 撤销记录里的前后两份):底部 / 顶部
  换成锚点与 y;居中的旧 offset 是框自身高度的百分比,按一行框高(1.77 个字号)换成画面坐标;底框换成 TextLook 的底框
  (圆角 0.33、内边距 0.55 / 0.16 em,和当时一样),透明底换成没有框 + 当时那层淡阴影;空字体写成系统黑体那一串;
  `show_speaker`(没人读)去掉。没改过样式的序列迁移前后是同一个画面。
- 写入:`clean_subtitle_style` 就是渲染端读出来的那一份(`read_subtitle_style(...).view()`);`set_subtitle_style` 把给的那几项
  **合并**进原样式(`animation` 再往里合并一层),智能体可以只改一项。
- 单条字幕要单独的样子 → 一键「转成花字」(`subtitles_to_titles`,2026-12-07 做完):外观是转换那一刻的字幕样式(同一份
  `TextLook`,字幕的系统黑体、底框照搬),入场 / 出场照搬,位置是字幕框在画面上的**中心**(锚点、安全区都算进去,和导出同一个
  `render_plan.subtitle_box_origin`);原字幕拿掉,整批一步撤销。字幕会折行、花字不会:估出的单行宽度超过字幕框最宽(画面宽 86%)
  时花字整体缩到那么宽。框的大小是按字形估的(全角 1 个字号、其余 0.56),只用来定中心与缩放,用户之后照样能拖。

### 4. 网络素材(`backend/app/domain/stock/`)

- `StockProvider` 适配器:`search(query, kind, page, orientation) → [StockItem]`、`resolve(item_id) → 下载地址 + 署名`。
  `StockItem` 统一字段:id、provider、kind(image / video / audio)、标题、缩略图、预览地址、宽高 / 时长、作者、来源页、许可。
- 首批三家:**Openverse**(CC 图片与音频,无需钥匙,开箱即用)、**Pexels**(图片 + 视频,免费钥匙)、**Pixabay**(图片 + 视频,
  免费钥匙)。Pixabay 的公开 API 只有图片与视频端点,没有音乐;音频/音乐由 Openverse 覆盖。钥匙存在「设置 → 网络素材」,
  和其他供应商钥匙同一套加密存储;没配钥匙的那家在界面上说明怎么申请,不报错。
- 导入 = 现有的「从链接导入」下载链路 + 一条素材来源记录(`source = "stock"`,署名、许可、来源页写进 `media_info.stock`),
  导出时可据此生成署名清单。
- **进度**:已合进 main。图片直链走素材域已有的图片导入,视频/音频走 yt-dlp;导入时按 `provider + item_id`
  在服务端重新解析下载地址,客户端拿不到一个可以任意下载的 URL 入口。
- 界面:素材面板多一个「网络素材」页:搜索框 + 种类 + 横竖 → 网格(悬停预览视频)→ 导入 / 直接拖到时间线。

### 5. 智能体

- `edit_timeline` 新增算子:
  - `apply_look(clip_ids, look, intensity?)`、`clear_look(clip_ids)`;
  - `insert_title(track_id, text, timeline_start, duration, preset?, style?, x?, y?, scale?, rotation?, enter?, exit?, loop?)`
    —— 一步插一条带外观、位置、动效的花字(视频轨文字元素),撤销也是一步;
  - `set_text_style(clip_ids, preset?, style?)`:套模板 = 外观那几项整组换掉(字体、字号、对齐、斜体留着),单项覆盖在模板上;
  - `set_text_animation(clip_ids, enter?, exit?, loop?, enter_duration?, exit_duration?)`:`"none"` 去掉那一类,不填的不变
    (入参不叫 `in / out`:`in` 是 Python 关键字,存储里仍是 `{in, out, loop}`);
  - `set_subtitle_style(preset?, style?, place?, x?, y?, anchor?, enter?, exit?, …_duration?)`:模板 / 单项外观、常用位置或任意坐标、
    每一框的入场 / 出场(没有循环);只改给了的那几项。
  算子说明从入参模型生成(现状),**可选的 id 列表从目录生成**,模型看到的就是界面里那些名字。
- 新工具:`search_stock_media(query, kind?, orientation?, provider?)`(只读,直接跑)、
  `import_stock_media(provider, item_id, project_id?)`(写素材库,和 `import_media_from_url` 同一档:直接跑,返回任务)。
  提示词里写明:要配图 / 空镜 / 配乐又没有现成素材时,先搜、挑合适的再导,导入后用 `insert_clip` 放进时间线。

### 6. 对照一份外部口播剪辑流程的补充(维护者 2026-12-03 提供)

维护者贴了一份用别的智能体剪工厂口播的过程(美颜 → 滤镜 → 素材 → 字幕 → 声音 → 导出自检)。对照 Mosael 已有的:
口误识别(`transcripts/fillers`)、收紧停顿(工作流 `tighten_pauses`)、响度测量(`media/loudness`)、降噪、配乐生成都有;
上面 §1–§5 覆盖了滤镜、字卡、动效、素材。还缺、值得补的:

- **人像美颜(局部)**:只在人脸肤色区域磨皮 / 提亮,不动五官。做成和降噪同一种「派生素材」任务(`beautify_video`):
  人脸关键点检测(MediaPipe Face Landmarker,比 Haar 稳)→ 脸部多边形 ∩ 肤色范围 → 羽化蒙版 → 边缘保留平滑按强度混合 → 新素材,
  `replace_clip_media` 换上,原素材不动。智能体工具同名。不做瘦脸 / 大眼 / 换脸。
- **剪口去爆音**:相邻片段之间是硬切的,声音在切点上跳变会「啪」一声。渲染计划给每个**没有用户淡变**的音频边缘自动加
  ~10 ms 的微淡入 / 淡出(不改片段数据,只在计划里加),预览混音器同一规则。
- **字幕重点词**:`TextLook` 支持在字幕文字里用 `**词**` 标重点,重点词换高亮色(花字同样可用);字幕样式加「平台安全区」
  开关(右侧按钮、底部说明栏的避让区域按画幅预设),拖动字幕时吸附到安全区内。
- **示意素材的标注与署名**:网络素材导入时可选在画面角上加「场景示意」小字(花字模板之一);导出时可同时生成署名清单
  (作者、来源页、许可),来自 `media_info.stock`。
- **导出自检**:导出完成后跑一遍:完整解码、黑帧扫描(`blackdetect`)、成片响度与真峰值(`ebur128`)、时长与流信息;
  结果写进导出任务的结论里(「检查通过 / 有 3 处黑场」),智能体导出后可直接读到,不用再自己探。

## 实施顺序

1. 滤镜库:目录、渲染(滤镜先于手动调色)、预览、检查器里的滤镜页(分类 + 缩略图 + 强度)、迁移 `filter` → `look`、`apply_look`。
2. 艺术字:`TextLook` 扩字段、`text-raster.html` 入口与 `TextRasterizer` 改造、模板库、动效烘焙与打字机、检查器、算子。
3. 字幕:外观换成 `TextLook`、坐标定位(监视器拖动)、逐条动效、迁移。
4. 网络素材:三家适配器、设置钥匙、素材面板、两个智能体工具。
5. 剪口去爆音、导出自检(小而独立)。
6. 字幕重点词与安全区、示意标注与署名清单。
7. 人像美颜派生任务(依赖人脸关键点模型的打包,单独评估体积)。

每一步各自可发、各自有契约语料与真实界面自查。

**进度**:第 1 步(滤镜库)、第 2 步(艺术字)已合进 main。第 2 步顺带修了两处既有问题:导出执行器里缩放与透明度同时打关键帧时,
`geq`(透明度)排在 `scale=eval=frame` 之后、遇到逐帧变尺寸的帧一帧都出不来 —— 透明度改为先于缩放;Python 那份导出 CSS 的
默认字体栈还写着霞鹜文楷,而应用的 `--font-sans` 早已不含它,导出的中文和预览不是同一个字体 —— 换成同一个组件后自然一致。
第 3 步(字幕)已合进 main,「转成花字」留到下一步。顺带修了:取单帧导出时,落在两条叠层交界前半帧之内的时刻什么字都没有
(`still_plan` 按闭区间挑叠层,而显示窗按「离哪个边界近就归哪段」算)—— 挑的时候两边各放宽半帧。
第 4 步(网络素材)也已合进 main:三家适配、每人钥匙、素材面板与两个智能体工具。

**进度更新(2026-12-04)**:
- 第 5 步已做:相邻有声片段没有用户淡变时自动补 10 ms 微淡入 / 淡出(预览与导出同一规则);导出完成后跑完整解码、黑场扫描、EBU R128 响度测量,结论进任务结果的 `check`,界面显示「检查通过 / N 处黑场」。
- 第 6 步按点名范围已做:字幕 / 花字支持 `**重点词**`(标记不显示、换高亮色,PNG 与 libass 回落一致);字幕样式增加平台安全区开关,导出按画幅钳住框、预览拖动按实际框矩形吸附;导出结果带网络素材署名清单(作者、来源页、许可),任务详情可看。
- 第 7 步已做:人像局部美颜作为派生任务和智能体工具(`beautify_video`)。蒙版是脸框椭圆 ∩ 肤色,并挖掉眼睛带和嘴,只在蒙版内做双边滤波。没有检测到人脸时产出一份原样副本并在结果里报 `faces_detected=0`。
  - 人脸检测最初用 OpenCV 自带的 Haar 正脸级联;**2.13.0 起换成随应用分发的 YuNet**(OpenCV `FaceDetectorYN`,MIT,228 KB,`backend/app/media/models/`,打包随 `--add-data app/media/models`),侧脸与遮挡的漏检明显少于 Haar,仍不需要用户额外下载。§6 原计划的 MediaPipe 关键点方案因体积与打包成本未采用。
- ~~仍留着的~~(2026-12-07 都做完,见下)。

**进度更新(2026-12-07)**:§3 / §6 剩下的三样做完。
- 「转成花字」:检查器里选中一条字幕,「字幕整条共用一套样子;这一条要单独的样子:转成花字」;智能体算子同名
  `subtitles_to_titles(clip_ids, track_id)`。转完选中新花字,下一步就是在检查器里改它。
- 「场景示意」标注 —— **决定改成挂在时间线片段上,不在导入时选**:导入只是进素材库,那时还没有一个画面可以压字;同一份素材
  在一条片子里当示意、在另一条里当正片也很常见。检查器里选中一段**来自网络素材**(`media_info.stock`)的画面:「网络素材;
  拿来当示意画面时:标「场景示意」」;智能体算子 `mark_illustration(clip_ids, track_id, text?)`。标注就是一条普通花字:
  新模板 `scene-note`(白字、45% 黑底框),字号画面短边的 3.5%,贴左上角(离两边各短边的 4%),时长和那段画面一样。
- 两个算子都要给落在哪条视频轨;界面上由 `freeTitleLayer` 挑**那段时间空着**的花字图层(只看「没有画面素材」会把图层上已有的
  花字盖掉一截 —— 「加花字」此前就是这样,一并改了),没有就在最上面新建一条。
- 署名清单单独成文件:任务详情的「素材署名」旁边「下载署名清单」,存一份纯文本(每条一段:标题 · 作者 · 许可,下面来源页、
  许可原文链接)—— 发布平台的简介框大多不认 Markdown,纯文本贴进去链接还能点。

## 后果

- 加一个滤镜 / 花字模板 / 动效 = 在目录里加一条;界面、成片、智能体同时出现,不用三处改。
- 文字外观只有一个组件(`TextLook`),预览与成片的一致性从「靠测试对齐两份代码」变成「同一份代码」。
- 动效不新增执行管线,复杂度落在一个纯函数(烘焙)上,可测。
- libass 回落画不出新外观:没有 Chromium 的机器导出时艺术字退化为纯色字(导出前在对话框里说明)。
- 网络素材依赖第三方服务与钥匙;Openverse 免钥匙兜底,保证开箱能搜。
