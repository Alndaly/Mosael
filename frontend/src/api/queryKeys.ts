import type { AssetQuery } from "@/api/domains/assets";
import type { SpeechTargetRef } from "@/api/domains/speech";

/**
 * 缓存的键**在一处定义**,取数和失效各有各的写法。
 *
 * 为什么要有这一份:React Query 按**前缀**匹配失效,所以同一份数据用几种形状的键并存时,
 * 对不对全看谁比谁长 —— 而那是每个调用点各自记着的事。素材这一族就这么错了:
 *
 *     剪辑页取数   ["assets", 工作区, 项目]      ← 三段
 *     首页/音频取数 ["assets", 工作区]           ← 两段
 *     剪辑页失效   ["assets", 工作区, 项目]      ← 三段:**匹配不到两段那些**
 *
 * 于是在剪辑页里导入一段素材,首页的素材列表和 AI 工作台的音频列表不会刷新,停在旧数据上,
 * 直到下次重新挂载。有一处已经被手动补成「两个键都失效一遍」(EditorView 里那对相邻的
 * invalidateQueries),那正是踩过一次、只补了一处的痕迹。
 *
 * 所以这里把两件事分开说:
 *
 *   `assetKeys.pages(...)` / `facets` / `sequence` 取数用 —— 想要多细就多细,但都挂在 `["assets", 工作区]` 下;
 *   `assetKeys.all(ws)`    失效用 —— 永远是最短的那个前缀,匹配到这个工作区下的每一份素材缓存。
 *
 * 失效**一律用 `.all()`**:多刷一次的代价是一个本地请求,少刷一次的代价是用户看着旧数据
 * 以为自己没导入成功。
 */

/** 素材:按工作区,可选按项目细分。 */
/** 剪辑的样式目录(ADR 0117):随后端版本走,一次会话里不变。 */
export const editingKeys = {
  catalog: () => ["editing-catalog"] as const,
};

export const assetKeys = {
  /** 失效用:这个工作区下的所有素材缓存(含按项目细分的那些)。 */
  all: (workspaceId: string) => ["assets", workspaceId] as const,
  /**
   * 取数用:素材库按条件一页页取(`useAssetPages`)。条件整个进键 —— 搜索词、种类、排序换了就是另一份列表,
   * 不是同一份列表的另一个样子。
   */
  pages: ({ workspace_id, ...rest }: AssetQuery) => ["assets", workspace_id, "pages", rest] as const,
  /** 取数用:页签上的数字和标签候选(整个范围,不看搜索;素材库或某一种中间产物)。 */
  facets: (workspaceId: string, projectId?: string | null, intermediate = "") =>
    ["assets", workspaceId, "facets", projectId ?? null, intermediate] as const,
  /**
   * 取数用:一条时间线用到的素材(完整字段)。`ids` 是时间线上那几份素材的指纹 —— 放进一段新素材、删掉
   * 最后一段时它变,键跟着换、重取一次;只是挪动片段时不变,不重取。
   */
  sequence: (workspaceId: string, sequenceId: string, ids: string) =>
    ["assets", workspaceId, "sequence", sequenceId, ids] as const,
  /** 失效用:所有工作区 —— 只在不知道自己动了哪个工作区时用(智能体的确认卡就是这种)。 */
  everywhere: () => ["assets"] as const,
  /**
   * 取数用:按 id 取的单份素材。只有 id 的地方(工具结果、工作流节点、笔记来源)拿不到工作区,
   * 所以它挂在 `everywhere()` 下面 —— 改名、改标签、删除都按 `everywhere()` 失效,匹配得到它。
   * 此前这份数据散在 `asset` / `agent-asset` / `note-source` 三个键族里,哪个都不会被失效。
   */
  detail: (assetId: string) => ["assets", "detail", assetId] as const,
  /** 取数用:一份素材的来源链。和 detail 一样挂在 `everywhere()` 下 —— 删了出处,链上那一级要跟着变。 */
  lineage: (assetId: string) => ["assets", "lineage", assetId] as const,
  /** 取数用:一份素材用在哪里(画板格、工作流节点、时间线片段)。删除确认和详情共用。 */
  usage: (assetId: string) => ["asset-usage", assetId] as const,
  /** 取数用:素材库的轻量修订号。桌面端轮询它,别的设备(手机)刚上传时让列表失效。 */
  revision: (workspaceId: string) => ["asset-revision", workspaceId] as const,
};

/**
 * 工作区列表:用户级,不分工作区,只有这一种形状 —— 取数、写缓存、失效都用它。
 * 读写它的几处(WorkspaceGate、切换器、设置页、通知中心接受邀请)都经 `lib/workspaces`。
 */
export const workspaceKeys = {
  all: () => ["workspaces"] as const,
};

/**
 * 智能体技能(ADR 0040):按工作区。列表和单个技能的全文挂在同一个前缀下 —— 改了一个技能,
 * 设置页的列表、「/」菜单、打开着的编辑表单一起刷新。失效一律用 `.all()`。
 */
export const skillKeys = {
  all: (workspaceId: string) => ["agent-skills", workspaceId] as const,
  detail: (workspaceId: string, ref: string) => ["agent-skills", workspaceId, ref] as const,
  staged: (workspaceId: string, importId: string) => ["agent-skills", workspaceId, "import", importId] as const,
};

/** 本机引擎配置、安装进度和可选配音服务。变更安装或默认项后刷新所有相关面板。 */
export const ttsKeys = {
  config: () => ["tts-config"] as const,
  models: () => ["tts-models"] as const,
  engines: () => ["tts-engines"] as const,
};

/**
 * 音色库(克隆出来的那些声音):按工作区。
 *
 * **某个引擎能念的嗓子也挂在这下面。** 带上工作区时,能复刻的引擎(CosyVoice)除了系统音色还列这个工作区配音库里的克隆音色
 * (后端 routes/voices 的 list_tts_voices)—— 此前它住在单独的 `tts-voices` 键族里,配音库新建 / 改名 / 删除只失效 `voices`,
 * 配音面板的下拉一分钟内还是旧的(删掉的嗓子还能选,选了合成失败)。挂在同一个前缀下,失效 `.all()` 一次全覆盖。
 * 不带工作区的(播客引擎的发音人目录)不含配音库的东西,挂在 `everywhere()` 下。
 */
export const voiceKeys = {
  all: (workspaceId: string) => ["voices", workspaceId] as const,
  /** 失效用:所有工作区(复刻任务做完时不知道是哪个工作区,见 components/jobs/jobKinds)。 */
  everywhere: () => ["voices"] as const,
  engineVoices: (engine: string, workspaceId?: string, target?: SpeechTargetRef) => {
    const base = workspaceId ? (["voices", workspaceId, "engine", engine] as const) : (["voices", "engine", engine] as const);
    return target ? ([...base, target.connection, target.model] as const) : base;
  },
};

/**
 * 项目:按工作区一份列表。外壳(顶栏切换器、剪辑页拿当前项目)、首页、智能体「删除项目」的卡批完之后都认这一份
 * —— 此前卡批完失效的清单里没有它,在剪辑页里批掉「删除项目 X」,切换器还列着 X、剪辑页还开着 X。
 */
export const projectKeys = {
  list: (workspaceId: string) => ["projects", workspaceId] as const,
};

/**
 * 3D 场景:按工作区一份列表。场景页、画板「添加 3D 场景」的选择器、资产详情读的是同一份 —— 此前选择器住在单独的
 * `scene-picker` 键族里,场景页新建 / 改名 / 删除只失效 `scenes`,选择器一分钟内还是旧的。
 */
export const sceneKeys = {
  list: (workspaceId: string) => ["scenes", workspaceId] as const,
};

/**
 * 模型服务商这一族(见 `api/domains/providers`)。连接、模型行、能力默认、能力候选这几份
 * 互相牵连 —— 改了连接或模型,默认模型那几格和生成选择器都要跟着变 —— 所以失效它们的那份清单
 * (`features/settings/providerCaches`、`features/plugins/pluginCaches`)也从这里取前缀。
 */
export const providerKeys = {
  profiles: () => ["provider-profiles"] as const,
  vendors: () => ["provider-vendors"] as const,
  /** 不带参数是失效用的前缀;带连接 id 是那一条连接的模型行。 */
  models: (profileId?: string) => (profileId ? (["provider-models", profileId] as const) : (["provider-models"] as const)),
  /** 挂在 provider-models 下面:模型行一失效(换了密钥、改了地址),目录取没取到也跟着重问。 */
  catalogStatus: (profileId: string) => ["provider-models", profileId, "catalog-status"] as const,
  defaults: () => ["provider-defaults"] as const,
  /** 不带参数是失效用的前缀;带能力是那一项能力的候选,再带执行通道(`surface`)是那条通道上的。 */
  capabilityModels: (capability?: string, surface?: string) =>
    (capability
      ? surface
        ? (["capability-models", capability, surface] as const)
        : (["capability-models", capability] as const)
      : (["capability-models"] as const)),
  health: (profileId: string) => ["provider-health", profileId] as const,
  quota: (profileId: string) => ["provider-quota", profileId] as const,
  /** 登录还没发起时 loginId 是 null(那时查询本就不开)。 */
  oauthLogin: (profileId: string, loginId: string | null) => ["provider-oauth-login", profileId, loginId] as const,
  generationProfiles: (profileId: string, kind: string) => ["generation-profiles", profileId, kind] as const,
  pricingRules: (workspaceId: string) => ["provider-pricing-rules", workspaceId] as const,
};

/**
 * 桌面端的 MosaelCloud 登录(见 `api/domains/cloud`)。「设置 → 账户」登录 / 退出之后失效它,
 * 供应商列表顶上那一行「Mosael Cloud」跟着变。
 */
export const cloudKeys = {
  session: () => ["cloud-session"] as const,
  /** 官方中转上的积分。调用一次就少一点,不缓存太久(见 MosaelCloudConnection)。 */
  account: () => ["cloud-account"] as const,
  plans: () => ["cloud-plans"] as const,
  order: (orderId: string) => ["cloud-order", orderId] as const,
};

/**
 * 宿主能力由谁提供(见 `api/domains/capabilities`):「设置 → 能力提供方」、文档的「重新解析」、字幕的「翻译」
 * 读的是同一份候选,设置里改了默认,那几处的菜单跟着变。
 */
export const capabilityKeys = {
  choices: () => ["capability-providers"] as const,
  /** `provides` 能写的那几项叫什么、用在哪 —— 插件市场和插件页共用。 */
  terms: () => ["capability-terms"] as const,
};

/**
 * 确认卡(见 `api/domains/confirmations`)。取数按状态、按会话细分;批准 / 拒绝之后失效用
 * `.all(ws)` —— 待批的那几份和「自动放行留痕」那一栏都在它下面。
 */
/**
 * 画板。**第一段都是 "boards"**:任务做完(`affects: boards`)、确认卡批准之后按这一段整片作废,打开着的那张板
 * 的详情跟着重取、合进本地(BoardsView 的 adoptServer)。
 */
export const boardKeys = {
  everywhere: () => ["boards"] as const,
  list: (workspaceId: string) => ["boards", workspaceId] as const,
  detail: (workspaceId: string, boardId: string) => ["boards", workspaceId, "detail", boardId] as const,
};

export const confirmationKeys = {
  all: (workspaceId: string) => ["confirmations", workspaceId] as const,
  /** 那次对话里等人拍板的卡(聊天里就地的那一叠)。 */
  pending: (workspaceId: string, sessionId: string) => ["confirmations", workspaceId, "pending", sessionId] as const,
  /** 那次对话里最近的卡,不论状态 —— 有了结论的收成它那次工具调用里的一行状态。 */
  session: (workspaceId: string, sessionId: string) => ["confirmations", workspaceId, "session", sessionId] as const,
  /** 这个工作区里**我能拍板**、还在等的卡(全局确认中心)。 */
  toDecide: (workspaceId: string) => ["confirmations", workspaceId, "to-decide"] as const,
  /** 这个工作区里最近执行完的卡 —— 不管是谁批的,落地了就刷缓存(见 features/agent/confirmationCaches)。 */
  executed: (workspaceId: string) => ["confirmations", workspaceId, "executed"] as const,
};

/**
 * 素材的转写。逐字稿面板、字幕生成、按说话人建音色读的是同一份,所以取法也只有一种
 * (`api/domains/assets.getAssetTranscript`:没转写过是 null,不是错误)。此前同一个键下挂着
 * 两种取法 —— 一处 404 存 null、一处 404 抛错 —— 两个组件同时挂着时缓存里是哪一种看谁先发请求。
 */
export const transcriptKeys = {
  all: () => ["transcript"] as const,
  of: (assetId: string) => ["transcript", assetId] as const,
};

/**
 * 镜头表(ADR 0061 §5)。**一份视频一份**,重拆覆盖同一份,所以取数只有一种键。
 *
 * `detail` 挂在 `assets` 前缀下:拆镜头任务做完时任务中心按目录里的 `affects: assets` 整片作废
 * (`components/jobs/TaskCenter`),这一份跟着刷 —— 详情页开着的时候镜头表自己就长出来了。
 *
 * `pending` 是**这条工作区里还在跑的拆镜头任务**(界面据此显示「进行中」,弹窗关掉再打开也算数)。
 * 它第一段**不叫 jobs**:任务那一族在 queryKeys.ts 里还没有工厂(任务中心、工作流、工作台
 * 各处自己拼那个前缀的键),这里认下那个族名就等于当场把那些内联写法判成违规 —— 那是另一笔
 * 要一起改的账,不该混在这一笔里。这一份的刷新也不靠那一族:在跑的时候自己按 1.5 秒问,
 * 刚排上那一下由发起方显式作废。
 */
export const shotKeys = {
  detail: (assetId: string) => ["assets", "shots", assetId] as const,
  /** 整条动静曲线(节奏条):**同一个前缀下**,拆镜头任务做完时跟着 `assets` 一起作废。 */
  track: (assetId: string) => ["assets", "shots", assetId, "track"] as const,
  pending: (workspaceId: string) => ["shot-jobs", workspaceId] as const,
};

/**
 * 清除元数据(ADR 0062)。**一份素材一份对账**:取数只有一种键。
 *
 * `report` 挂在 `assets` 前缀下 —— 清除任务做完时任务中心按目录里的 `affects: assets` 整片作废,
 * 这一份跟着刷,详情页开着的时候「查看对账」自己就有内容了。
 *
 * `pending` 是**这条工作区里还在跑的清除任务**(素材详情据此显示「进行中」,弹窗关掉再打开也算数),
 * 和镜头表那份(`shotKeys.pending`)同一个态度:它第一段不叫 `jobs`,而是自己按 1.5 秒问一遍,
 * 刚排上那一下由发起方显式作废。
 */
export const scrubKeys = {
  report: (assetId: string) => ["assets", "scrub-report", assetId] as const,
  pending: (workspaceId: string) => ["scrub-jobs", workspaceId] as const,
};

/**
 * 笔记。列表、主题、搜索选择器、附件选择器、引用卡都挂在 `lists(ws)` 下 —— 保存、删除、恢复之后
 * 失效它一次就全部覆盖。此前同一份「按关键词列笔记」在 `note-picker` 与 `note-attach` 两个键族里,
 * 只有一处会被失效,另一处在挂着的时候看的是旧的。
 *
 * **正在编辑的那一篇(`detail`)故意不在这个前缀下**:编辑器手里有草稿,列表一刷新不该把开着的
 * 那篇也重取一遍;它由编辑器保存时自己 `setQueryData`。
 */
export const noteKeys = {
  /** 失效用:所有工作区的笔记列表 —— 只在不知道动了哪个工作区时用(画板、素材页把东西存成笔记)。 */
  everywhere: () => ["notes"] as const,
  lists: (workspaceId: string) => ["notes", workspaceId] as const,
  page: (workspaceId: string, search: string, filter: unknown) => ["notes", workspaceId, "page", search, filter] as const,
  topics: (workspaceId: string, trashed: boolean) => ["notes", workspaceId, "topics", trashed] as const,
  search: (workspaceId: string, q: string) => ["notes", workspaceId, "search", q] as const,
  reference: (workspaceId: string, noteId: string, revision?: number) =>
    ["notes", workspaceId, "reference", noteId, revision] as const,
  detail: (workspaceId: string, noteId: string) => ["note", workspaceId, noteId] as const,
  /** 失效用:所有工作区的笔记详情 —— 确认卡批完不知道改的是哪一篇(智能体的 edit_note)。 */
  allDetails: () => ["note"] as const,
  /** 版本记录;带上保存序号,每存一次就是新的一份。不带是失效用的前缀。 */
  history: (noteId: string, saveSeq?: number) =>
    (saveSeq === undefined ? (["note-history", noteId] as const) : (["note-history", noteId, saveSeq] as const)),
  /** 某一版的内容。版本不可变,读过就一直有效;挂在 history 前缀下,随整篇的历史一起失效。 */
  revisionContent: (noteId: string, revision: number) => ["note-history", noteId, "content", revision] as const,
  sourceMessage: (workspaceId: string, messageId: string) => ["note-source", workspaceId, "message", messageId] as const,
};

/**
 * 与 Blender 往返(见 `api/domains/scenes`)。连接清单是用户级的,发送面板和「从 Blender 取回」
 * 共用一份;传输记录按场景。
 */
export const blenderKeys = {
  connections: () => ["blender-connections"] as const,
  transfers: (sceneId: string) => ["blender-transfers", sceneId] as const,
};

/**
 * 生成选项(能用来生成的 连接 × 模型),按种类一份。AI 工作台、画板、工作流读的是同一份
 * (见 lib/generationOptions);连接、模型、插件一变,失效 `options()` 这个前缀就全覆盖。
 */
export const generationKeys = {
  options: (kind?: string) => (kind ? (["generation-options", kind] as const) : (["generation-options"] as const)),
  //: 记着的模型为什么不在选项里。挂在 generation-options 下面:目录重拉(升级了、改回来了)时和生成选项一起失效
  missing: (providerProfileId: string, model: string, kind: string) =>
    ["generation-options", "__missing", providerProfileId, model, kind] as const,
};

/** 参考库(ADR 0091 §3):连接、图集清单、搜索结果和单条详情。 */
export const referenceKeys = {
  connections: () => ["reference-library", "connections"] as const,
  collections: (instanceId: string) => ["reference-library", "collections", instanceId] as const,
  search: (instanceId: string, collection: string, q: string, filters: Record<string, string>) =>
    ["reference-library", "search", instanceId, collection, q, filters] as const,
  item: (instanceId: string, itemId: string) => ["reference-library", "item", instanceId, itemId] as const,
};

/**
 * 智能体会话缓存:会话、消息、队列、会话列表、待答问题。
 *
 * 这些族此前散在 agent 与 ai-studio 十几个文件里手拼;同一个失效命令要在每处重复。
 * 受 `queryKeys.test.ts` 的「工厂里的族不许再内联手写」棘轮约束。
 */
export const agentKeys = {
  /** 会话列表:按工作区;带地方的是「这里接着哪一段」的那份。 */
  sessions: (workspaceId: string, place?: string) =>
    place === undefined
      ? (["agent-sessions", workspaceId] as const)
      : (["agent-sessions", workspaceId, place] as const),
  session: (sessionId: string | undefined) => ["agent-session", sessionId] as const,
  messages: (sessionId: string | undefined) => ["agent-messages", sessionId] as const,
  queue: (sessionId: string | undefined) => ["agent-queue", sessionId] as const,
  questions: (sessionId: string) => ["agent-questions", sessionId] as const,
  usage: (sessionId: string | undefined) => ["agent-usage-events", sessionId] as const,
  manifest: () => ["agent-manifest"] as const,
  tools: () => ["agent-tools"] as const,
  voice: () => ["agent-voice"] as const,
};

/** 创作会话 / 智能体会话列表共用的缓存键。 */
export const sessionListKeys = {
  agent: (workspaceId: string) => ["agent-sessions", workspaceId] as const,
  generation: (workspaceId: string, filter?: string) =>
    filter === undefined
      ? (["generation-sessions", workspaceId] as const)
      : (["generation-sessions", workspaceId, filter] as const),
  groups: (kind: string, workspaceId: string) => ["session-groups", kind, workspaceId] as const,
};

/**
 * 任务中心 / 任务列表:根是 `jobs`。
 *
 * `of(...)` 保留调用方已有的分段(顶层、创作、模型下载、工作台……),但根只有一个出处。
 * 失效一律用 `all()` 或 `of(workspaceId)` 这样的短前缀。
 */
export const jobKeys = {
  all: () => ["jobs"] as const,
  of: (...parts: Array<string | number | boolean | null | undefined>) => ["jobs", ...parts],
  /** 单个任务的详情(带 `result`;列表里那一行不带)。盯一个任务都用它,见 lib/useJob。 */
  detail: (jobId: string | null | undefined) => ["job", jobId] as const,
};

/** 生成记录(AI 工作台的「创作」历史,ADR 0055):按工作区、会话分;失效按前缀。 */
export const generationJobKeys = {
  all: () => ["generation-jobs"] as const,
  workspace: (workspaceId: string) => ["generation-jobs", workspaceId] as const,
  session: (workspaceId: string, sessionId: string | undefined) => ["generation-jobs", workspaceId, sessionId] as const,
  list: (workspaceId: string, sessionId: string | undefined, limit: number) =>
    ["generation-jobs", workspaceId, sessionId, limit] as const,
};

/** 插件连接上那台 ComfyUI 的工作流库(`[族, 连接, 工作区]`)与按工作流看的产出。 */
export const workflowLibraryKeys = {
  all: () => ["workflow-library"] as const,
  connection: (instanceId: string) => ["workflow-library", instanceId] as const,
  list: (instanceId: string, workspaceId: string) => ["workflow-library", instanceId, workspaceId] as const,
  outputs: (instanceId: string, workspaceId: string, path: string) =>
    ["workflow-outputs", instanceId, workspaceId, path] as const,
  outputsAll: () => ["workflow-outputs"] as const,
};

/** ComfyUI 节点上可选模型目录:按连接与节点输入指纹;同一节点、同样输入只取一次。 */
export const comfyNodeFolderKeys = {
  list: (instanceId: string, inputs: string) => ["comfy-node-folders", instanceId, inputs] as const,
};

/** 插件连接上的模型文件:模型库(按「示例图挑哪一张」分)与单个模型的详情。前两段不变,下完 / 标完按前缀作废。 */
export const modelLibraryKeys = {
  all: () => ["model-library"] as const,
  connection: (instanceId: string) => ["model-library", instanceId] as const,
  list: (instanceId: string, pick: "safest" | "cover") => ["model-library", instanceId, pick] as const,
  detail: (instanceId: string, folder: string, name: string) => ["model-library-detail", instanceId, folder, name] as const,
};

/**
 * **全部缓存键族**(键的第一段)。键不管是工厂造的还是内联写的,第一段都得在这里 —— 改一个族的名字时
 * 编译器和 queryKeyFamilies.test 会指出所有还写着旧名字的地方;此前 `resourceKeys` 引用的
 * `workflow-library / generation-jobs / model-library / workflow-outputs` 四个前缀没有任何地方「拥有」,
 * 改了内联键名,写入之后的失效就悄悄断了。
 *
 * 新代码请用上面的工厂;内联写法由 queryKeyFamilies.test 只减不增地收着(见那里的清单)。
 */

/** 网络素材:平台可用性 + 某一组筛选下的一页结果(搜索全在服务端做)。 */
export const stockKeys = {
  providers: () => ["stock-providers"] as const,
  search: (params: {
    workspaceId: string;
    query: string;
    kind: string;
    orientation: string;
    provider: string;
    page: number;
  }) => ["stock-search", params] as const,
};

/** 编码沙箱的部署设置(镜像、有没有 Docker)。 */
export const codingSandboxKeys = {
  settings: () => ["coding-sandbox"] as const,
};

/** 发布:账号/平台/任务。取数按工作区细分，失效用前缀 all。 */
export const publishKeys = {
  accounts: (workspaceId: string) => ["publish-accounts", workspaceId] as const,
  platforms: () => ["publish-platforms"] as const,
  tasks: (workspaceId: string) => ["publish-tasks", workspaceId] as const,
};

export const pluginKeys = {
  packages: () => ["plugins"] as const,
};

export const engineKeys = {
  transcription: () => ["asr-models"] as const,
  denoise: () => ["denoise-engines"] as const,
  separation: () => ["separation-engines"] as const,
};

export const studioKeys = {
  creative: (plugin: string) => ["studio-models", "creative", plugin] as const,
  overview: () => ["studio-models", "overview"] as const,
  services: () => ["studio-models", "services"] as const,
  search: (source: string, query: string) => ["studio-models", "search", source, query] as const,
  details: (source: string, repo: string) => ["studio-models", "details", source, repo] as const,
};

export const QUERY_FAMILIES = [
  "activity",
  "admin",
  "admin-overview",
  "admin-users",
  "agent-manifest",
  "agent-memories",
  "agent-messages",
  "agent-questions",
  "agent-queue",
  "agent-session",
  "agent-sessions",
  "agent-skills",
  "agent-tools",
  "agent-usage-events",
  "agent-voice",
  "ai-runtime",
  "asr-models",
  "asset",
  "assets",
  "auth-bootstrap",
  "auth-me",
  "asset-usage",
  "autopilot-rules",
  "blender-connections",
  "blender-transfers",
  "board-producers",
  "boards",
  "browser-profiles",
  "browser-session",
  "capability-models",
  "capability-profile-schema",
  "capability-providers",
  "capability-terms",
  "cloud-account",
  "cloud-order",
  "cloud-plans",
  "cloud-session",
  "coding-sandbox",
  "comfy-node-folders",
  "comments",
  "confirmations",
  "denoise-engines",
  "editing-catalog",
  "entities",
  "entity-voice-engines",
  "f5-models",
  "feishu-bindings",
  "feishu-bots",
  "feishu-onboarding",
  "field-options",
  "fonts",
  "form-usages",
  "generation",
  "generation-capability-refs",
  "generation-jobs",
  "generation-options",
  "generation-profiles",
  "generation-sessions",
  "install-source",
  "invite-link-preview",
  "job",
  "job-children",
  "job-events",
  "job-kinds",
  "jobs",
  "local-service",
  "local-service-discovery",
  "local-service-footprint",
  "local-service-installs",
  "local-service-logs",
  "local-service-plan",
  "luts",
  "members",
  "model-downloads",
  "model-library",
  "model-library-detail",
  "model-lookups",
  "model-partial",
  "model-sources",
  "my-invitations",
  "network-config",
  "node-installs",
  "note",
  "note-history",
  "note-source",
  "notes",
  "notifications",
  "oauth-providers",
  "plugin-credentials",
  "plugin-invocations",
  "plugin-market",
  "plugin-permissions",
  "plugin-reachability",
  "plugins",
  "plugins-dir",
  "projects",
  "provider-defaults",
  "provider-health",
  "provider-models",
  "provider-oauth-login",
  "provider-pricing-rules",
  "provider-profiles",
  "provider-quota",
  "provider-vendors",
  "publish-accounts",
  "stock-providers",
  "stock-search",
  "publish-platforms",
  "publish-tasks",
  "publish-worker-status",
  "reference-library",
  "scene",
  "scene-models",
  "scene-revisions",
  "scenes",
  "scheduled-tasks",
  "scrub-jobs",
  "sent-invitations",
  "separation-engines",
  "sequences",
  "session-groups",
  "shot-jobs",
  "studio-models",
  "task-runs",
  "transcript",
  "tts-config",
  "tts-engines",
  "tts-models",
  "voices",
  "waveform",
  "workbench-canvas-results",
  "workflow-app",
  "workflow-awaiting-approvals",
  "workflow-field-options",
  "workflow-library",
  "workflow-node-types",
  "workflow-node-unusable",
  "workflow-outputs",
  "workflow-revisions",
  "workflow-runs",
  "workflow-template-checks",
  "workflow-templates",
  "workflow-trigger-events",
  "workflow-triggers",
  "workflows",
  "workflows-bundled",
  "workspace-summary",
  "workspaces",
] as const;
export type QueryFamily = (typeof QUERY_FAMILIES)[number];

/** 远程访问(ADR 0115):设置页那一块和应用级的「允许这台设备吗」共用一份。 */
export const remoteAccessKeys = {
  state: () => ["remote-access"] as const,
};

/** 外部应用(ADR 0125):设置里「外部应用」那一页,按工作区列。 */
export const agentAppKeys = {
  list: (workspaceId: string) => ["agent-apps", workspaceId] as const,
};

/** 一个工作区的工作流列表:工作流页、定时任务、⌘K、hooks 设置里选工作流都读这一份,存、删、改名后按它失效。 */
export const workflowKeys = {
  list: (workspaceId: string) => ["workflows", workspaceId] as const,
};

export const agentHookKeys = {
  list: (workspaceId: string) => ["agent-hooks", workspaceId] as const,
};
