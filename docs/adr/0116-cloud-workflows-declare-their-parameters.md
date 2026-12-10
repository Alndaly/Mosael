# 0116 — MosaelCloud 的模型说出自己能调什么:参数面由通道背后的适配器说,随目录下发,网关按它拒

- 状态:已采纳 —— 2026-12-03(维护者:「做,先写 ADR」「注意要保证架构合理且最优,避免耦合」);同日修订:去掉清单,后台是工作流的唯一来源(见文末「修订」)
- 日期:2026-12-03
- 相关:ADR 0015(生成参数由 Adapter 说,不猜取值)、ADR 0020(连接自己声明描述符)、ADR 0088(MosaelCloud 中转与目录)、
  ADR 0100(预占与定价契约)、`cloud/src/cloud/generation/`、`cloud/src/cloud/domain/admin_console.py`、
  `backend/app/domain/cloud_connection.py`

## 背景

维护者截图(桌面版画板,模型选 MosaelCloud 的「Krea2 文生图」):「画面比例」「图像尺寸」两格都写着「取值未知 · 可自行填写」,问
「当前官网 MosaelCloud 提供的 ComfyUI 工作流的参数不支持用户一侧自行配置吗」。

查下来是**两层都在说假话**:

1. **桌面端不知道。** Cloud 的 `/gateway/v1/models` 每个模型只带 `capability = {kind, reservation}`,同步进来是一行
   `DeclaredModel(capability_ids=[kind])`、**没有描述符**。于是 `generation_catalog.capabilities_for` 落到
   `fallback_capabilities`:键取 `MosaelCloudJobAdapter.parameter_surface`(图像 = 张数 / 尺寸 / 画面比例),取值一个不声称
   —— 这正是 ADR 0015 设计的「知道能发、不知道收什么」,界面渲染成自由输入。
2. **Cloud 不收。** 官方工作流在清单里只**绑定**了提示词、张数、参考图(个别有种子、时长、反向提示词)。
   `ComfyUIAdapter.submit` 遇到没绑定的键 `continue` —— **静默丢掉**。用户在「画面比例」里填 16:9,任务成功,出来的仍是
   工作流里写死的 9:16。

第 2 条比第 1 条糟:ADR 0015 的自由输入成立的前提是「填了就会发、上游认不认由上游说」;这里填了会发,但中间一层把它吞了,
谁都不报错。万相 t2v「给什么素材都收、照样成功」(`descriptors/video.py` 的注释)是同一类坑。

连带的:

- 参考图编辑(`qwen-image-edit`)、首尾帧生视频(`video-minimax-h3-i2v`)在 Cloud 那边接了图,桌面端的兜底描述符只有
  `text-to-image` / `text-to-video`,**槽位根本不出现** —— 这两个模型在桌面上其实用不起来。
- 时长绑定了的(H3 视频、MiniMax Music 3)同样显示「取值未知」,而节点自己是有范围的。
- 截图里那个「Krea2 文生图」**不是清单里的模型**:`cloud/README.md` 记着 `krea2-text-2-image` 是已有 `krea2 image` 模型的
  替换图,种子只改供应商映射。任何「只给清单里的模型写描述符」的做法都恰好漏掉它。

## 决策

一句话:**参数面是通道的事实,不是模型的配置。** 一个 Cloud 模型能收什么,由它背后的通道(供应商 + 上游模型)决定;
网关每次要用时去问那条通道的适配器,不在模型行上存一份会和绑定走散的副本。

```
 后台保存供应商 ──JobAdapter.check_config──▶ 供应商 config.workflows[*](数据库,唯一来源)
                                              ▲
 ComfyUIAdapter.submit ── 写图 ───────────────┤
 ComfyUIAdapter.parameters ── 推描述符 ───────┘
        ▲ JobAdapter 契约
 generation.parameters.of_model(各通道一致的答案)
        ├── gateway /v1/models   每行 `parameters`(null = 说不上来)
        └── service.create_job   预占积分之前 check_input
                                              │
 桌面 cloud_connection.sync ──▶ DeclaredModel.capabilities[kind] ──▶ 画板 / AI 工作台的参数面板
```

### 1. `JobAdapter` 契约多一问:`parameters(kind, upstream_model, config)`

和 `submit` / `poll` / `cancel` 同级:**这条通道收什么**,回 ADR 0015 同形的描述符;说不上来回 `None`。

- **ComfyUI**:从这张工作流的绑定推出来(§2)。
- **其余适配器**(OpenAI 图像、万相、可灵、Seedance):本 ADR 一律 `None` —— 它们的参数面依赖上游型号,硬写会重蹈「伪造第一款
  型号参数」的覆辙(ADR 0015)。要声明时各自实现这一问,网关和桌面端一行不改。

适配器只看**传给它的** `config`,不认识模型行:它和 `submit` 看的是同一份东西,所以「说能收」和「真的写进图」
不可能对不上。

### 2. 绑定的格式、校验、推导、写入收在一个模块:`generation/comfyui_bindings.py`

一张工作流能调什么,**只有一个答案:它绑定了哪几格**。绑定从「路径」扩成「路径 + 这一格收什么」:

```jsonc
"bindings": {
  "prompt": "30.inputs.text",
  "n": { "path": "12.inputs.batch_size", "max": 4 },
  "aspect_ratio": { "path": "10.inputs.aspect_ratio", "choices": { "1:1": "1:1 (Square)", "16:9": "16:9 (Widescreen)" }, "default": "9:16" },
  "duration_seconds": { "path": "105:111.inputs.value", "min": 5, "max": 15, "default": 5 },
  "reference_images": { "paths": ["32.inputs.image"], "required": false },
  "first_frame": "127.inputs.image"
}
```

- 字符串仍是「一条路径、值原样写进去」(提示词、反向提示词、种子、首尾帧)。
- 对象形式:`path` / `paths` 必填;取值约束按键各一种 —— 张数 `max`,时长 `min` / `max`,枚举 `choices`(+ `default`)。
- **枚举的对外值和节点值分开。** `choices` 是「对外值 → 节点值」:桌面端看到、发来的是 `16:9`,写进图的是 ComfyUI
  `ResolutionSelector` 的 `16:9 (Widescreen)`。节点的怪名字只活在绑定里。

模块交出一个解析好的 `Bindings`:

| 方法 | 谁用 |
| --- | --- |
| `parse(raw)` → `Bindings`,格式不对抛 `BindingError` | 后台保存时的核对、适配器 |
| `Bindings.check_graph(graph)`:每条路径在图里解析得到 | 后台保存时的核对 |
| `Bindings.descriptor(kind)` → 描述符 | 适配器的 `parameters` |
| `Bindings.write(graph, key, value)`:翻译枚举值并写入 | 适配器的 `submit` |

推导规则(`descriptor`):

| 绑定 | 描述符 |
| --- | --- |
| `n` | `num_images` 进 `parameter_keys`,`max_num_images = max` |
| `negative_prompt` | `negative_prompt` 进 `parameter_keys` |
| `aspect_ratio` | 进 `parameter_keys`,`aspect_ratios = choices 的对外值`,`default_aspect_ratio` |
| `megapixels` | 进 `parameter_keys`,`parameter_schema.megapixels` 带 `enum` / `default`(ResolutionSelector 的像素量) |
| `duration_seconds` | 进 `parameter_keys`,`min_duration_seconds` / `max_duration_seconds` / `default_duration_seconds` |
| `reference_images` | 角色 `reference_image` 进 `parameter_keys`,`source_limits.reference_image = len(paths)`;`required` 时进 `requires_source` |
| `reference_videos` | 角色 `reference_video` 进 `parameter_keys`,`source_limits.reference_video = len(paths)`;`required` 时进 `requires_source` |
| `reference_audios` | 角色 `reference_audio` 进 `parameter_keys`,`source_limits.reference_audio = len(paths)`;`required` 时进 `requires_source` |
| `first_frame` / `last_frame` | 同名角色,`source_limits = 1` |
| `prompt` | 不进 `parameter_keys`;描述符单独给 `prompt: required / optional / none` |
| `seed` | 不进描述符;只留在绑定层做内部随机 |

`modes` 由素材角色推:有参考图 → 加 `image-to-image`(必须给图时**只有**它);有首帧 → 加 `image-to-video`;视频有参考图、参考视频或参考音频 → 加 `reference-to-video`。
**没绑定的就不声明**:官方 ComfyUI 工作流用「画幅比例 + 百万像素」定尺寸;两格都绑定后才在桌面上出现对应的两个选择。

存进供应商配置的绑定是自包含的:每张图的 `choices` 写完整的表(比例那八档在几张图里各写一份),不引用别处。

### 3. 网关:模型的参数面 = 各通道一致的答案(`generation/parameters.py`)

- `of_model(kind, routes)`:逐条启用通道问它的适配器。**全部给出、且完全一致**才是这个模型的参数面;有一条说不上来、或两条
  说法不同 → `None`。故障转移会把任务交给任何一条通道,只有大家都认的参数才能许诺。
- `/gateway/v1/models` 每行多一个顶层 `parameters`(`null` = 说不上来)。不塞进 `capability`:那是计费与种类的配置,
  这是通道推出来的事实,来源不同。
- `create_job` 在**预占积分之前** `check_input(descriptor, input)`:没声明的键 → `400 parameter_not_supported`;枚举值不在
  `aspect_ratios` 里、时长出了区间、张数超了 `max_num_images`、素材超了 `source_limits` / 缺了 `requires_source` →
  `400 parameter_value_invalid`,都带 `field`。`n = 1` 永远放行(桌面端图像任务总带张数)。参数面是 `None` 的模型不查
  (仍由 `validation.normalize_job_input` 的通用边界兜)。

### 4. ComfyUI 适配器不再静默吞

没绑定的键从 `continue` 改成任务失败 `comfyui_parameter_unbound`(带键名);枚举值不在 `choices` 里 → `comfyui_parameter_value`。
对有参数面的模型,网关已先拦下,这两道不会被触发;它们防的是「参数面是 `None`(几条通道说法不一)」时漏过来的键 ——
宁可失败说清,不出一张「看起来成功」的错图。

### 5. 桌面端:原样存

`model_catalog.CatalogModel` 多一个 `parameters`;`cloud_connection.sync` 有它就放进 `DeclaredModel.capabilities[kind]`,
解析顺序和插件连接一样排在内置目录前面(ADR 0020)。没有的照旧走兜底 —— 那不是兼容分支,是「不认识的模型」本来的路。

## 各工作流取什么值

只声明**节点本身**说得出的范围:

- **`ResolutionSelector` 的比例**(Krea2、Qwen Image、Z-Image、FLUX.3 Klein、MOSS、MiniMax H3 文生 / 图生视频):ComfyUI `comfy_extras/nodes_resolution.py` 的
  八档 `1:1 / 2:3 / 3:2 / 3:4 / 4:3 / 9:16 / 16:9 / 21:9`;默认取各图现在写死的那一档,不选时出图和今天一样。
- **张数**:`max = 4`(内置图像描述符的常见上限;网关上限是 8)。
- **H3 视频时长**:节点注释「trained range is ~124–362 frames」@24fps ≈ 5–15 秒,取 `5–15`,默认 5(今天写死的值)。
- **MiniMax Music 3 时长**:节点收 0.04 秒起,网关上限 60 秒;取 `10–60`,默认 60。下限 10 是「短于它不成曲」的保守值。
- **Qwen Image Edit**:参考图必填(编辑模型,没图无从编辑),比例跟着输入图走,不声明比例。

后台保存时额外核对(`comfyui.check_workflow`):恰好一个成品输出节点;`default` 在 `choices` / 区间里;时长上限不超过网关 `MAX_DURATION_SECONDS`、张数上限不超过 `MAX_IMAGES`
(否则参数面许诺了网关会拒的值)。

## 实施顺序

1. Cloud:`comfyui_bindings`、`JobAdapter.parameters`、`generation/parameters`、目录与 `create_job`;适配器不再静默跳过。
2. 桌面后端:目录解析与同步存参数面。
3. 线上工作流的绑定换成新格式(当时由一次 `seed-comfyui` 写进供应商配置,2026-12-03 已部署)。
4. 去掉清单(见「修订」):`JobAdapter.check_config` 接管后台保存时的核对,迁移 0034 清掉存不回去的旧副本。

## 后果

- 桌面上 Cloud 工作流模型的参数和 Cloud 实际收的一致:比例是下拉、尺寸那格不出现、编辑模型有参考图槽位、视频有首尾帧、
  时长是区间。填了就生效,不生效的根本不摆。
- 改一张工作流能调什么 = 改它的绑定一处;目录、桌面、网关校验都跟着变,管理员改通道也立刻反映,没有要同步的副本。
- 给别的上游声明参数面 = 在它的适配器里实现 `parameters`;网关与桌面零改动。
- 不在本 ADR:音乐预占 120 秒而网关时长上限 60 秒的定价口径(ADR 0100 的事);尺寸档位 / 百万像素作为参数开放。

## 修订(2026-12-03):去掉清单,后台是工作流的唯一来源

第一版沿用了已有的做法:官方工作流的图和绑定放在仓库的清单(`official_comfyui/manifest*.json`)里,由 `seed-comfyui`
**复制**进数据库(供应商配置)。上线那次就出了事:为了把新绑定写进去重跑种子,它顺手按清单把 9 个模型的价格改回了
1 积分(维护者 12-01 在后台调过),约 10 分钟后才恢复。它每次还会把模型名改回清单写法、把下架的模型和通道重新启用。

维护者:「为何通过 manifest 来定义呢,不应该单纯用数据库吗」。对:运行时适配器读的本来就是数据库,后台本来就能编辑这份
配置;清单只是一份要靠命令同步的初始数据。**同一份东西两个来源**,同步命令就成了冲掉后台设置的那只手。清单当初的理由
(进 git 可审查、CI 能校验、新部署一键初始化)现在都不成立:校验挪到保存那一刻更早拦住坏配置;Cloud 只有一套线上,
搬家导库即可;测试用自己的小样例。

于是:

- **删掉** `official_comfyui.py`、两份清单与工作流 JSON、`seed-comfyui` 命令及其测试。线上配置里已经是新格式、`choices`
  已展开,数据不用改形状。
- **`JobAdapter` 多一问 `check_config(config)`**:后台创建 / 修改供应商时由适配器核对,不对就 `422 provider_config_invalid`,
  消息写明哪张工作流、哪一项。原来 `admin_console` 里按 `adapter == "comfyui"` 判断的那段删掉 —— 核心不认厂商名,
  规则归适配器。ComfyUI 的规则(图的形状、恰好一个成品输出、绑定写对且都在图里、承诺的上限网关收得下、`seconds`)
  收在 `comfyui.check_workflow`;其余适配器不读配置,什么都收。
- **迁移 0034**:供应商配置里不止一个成品输出、又没有通道指着的旧副本删掉(线上是早年种子留下的
  `zimage_text_2_image`、`minimax-text-image-2-video` 两张),否则这份配置在新规则下改一项都存不回去;有通道在用的
  若不合规,迁移失败,不悄悄删。规则在迁移里冻结一份,不 import 适配器。
- 价格、名字、上下架、通道优先级、工作流:**只有后台能改**,没有任何命令会再覆盖它们。
- **后台的工作流编辑器**(`website/src/components/admin/comfyui-workflows.tsx`)替换原来那一整块 JSON:一行一张工作流,
  上传 ComfyUI「导出 (API)」的文件、改绑定、填生成时长;每次改动交给 `POST /admin/providers/workflow-preview` 预览 ——
  和保存同一套核对,能存就显示交出什么(按成品输出节点推图像 / 视频 / 音频)、桌面端会看到哪几项参数,不能存就显示
  Cloud 的原因。规则只在 Cloud 一处,前端不重抄。


## 修订(2026-12-10):编辑控制链也进同一套描述符

P0 把 Cloud 从「只能文生图 / 单参考图编辑」扩到「多参考、蒙版局部重绘、无提示词放大」后，绑定和输入契约再补三件事：

- **提示词模式是一等字段。** 绑定可以省略 `prompt`，表示这个模型不收提示词；`prompt: {path, required}` 可声明 optional。
  描述符因此有 `prompt: required|optional|none`，Cloud 的 `normalize_job_input` 不再全局强制非空，`check_input` 按模型描述符判。
- **`mask` 是素材角色。** 和 `reference_images` / `first_frame` 一样参与 `source_limits`、`requires_source`、上传与描述符；
  有蒙版的工作流描述成 `image-to-image`。局部重绘模型同时要求原图与蒙版。
- **`seed` 只做内部随机，不进公开参数面。** 绑定仍可用 `{paths: [...]}` 把同一个内部种子写进多个采样器（两段式工作流
  不能只固定第一段），但描述符不声明 `seed`，桌面生成表单和 Cloud 用户参数都不出现它。

这三个字段都仍由工作流绑定推出，不存在模型行上的第二份配置；后台保存、目录下发、桌面表单和提交校验继续读同一份绑定。
