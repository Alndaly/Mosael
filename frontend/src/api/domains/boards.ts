import { api } from "@/api/transport";
import type { components } from "@/api/generated/schema";
import type { PoseUse } from "@/api/domains/entities";

/** 一格上一项**能力**上次用的设置(和后端 producers.NodeForm 同形):节点配置 + 哪些字段接连进这一格的上游。
 *  就是一次运行发的那一份(`BoardRunForms["node"]`),两样都可以还没有。 */
export type BoardAbilitySetting = Partial<BoardRunForms["node"]>;

/** 创意画板上的一项；表单与运行态归节点自己所有。 */
export interface BoardItem {
  id: string;
  /** 画板上没有单独的工具格:把内容变成新内容的工具是内容格自己的能力(`form.abilities`,ADR 0025 修订)。 */
  kind: "note" | "image" | "video" | "audio" | "frame" | "scene" | "document" | "entity" | "sequence";
  /** 用户给这一格起的名字。**每种都有、只此一处**(分组框的名字也在这,不在 text)。
   *  没有 = 没起名,显示种类名(见 boardNodes.itemName)。和后端 canvas._normalize_title 同形。 */
  title?: string;
  x: number;
  y: number;
  width?: number;
  height?: number;
  text?: string;
  /** 正文格式。只有便签有;`json` 是能力交回的结构化数据(按代码排版)。和后端 canvas.TEXT_FORMATS 同形。 */
  text_format?: "json";
  color?: string;
  asset_id?: string;
  scene_id?: string;
  /** 时间线格(ADR 0030)背后的那条时间线:放在画板自己的同名项目里,在剪辑页里也能接着改。 */
  sequence_id?: string;
  /** 资产格(ADR 0027)引用的资产:资产库里的一个人物 / 场景 / 道具。连进生成格就等于在提示词里 @ 了它。 */
  entity_id?: string;
  note_id?: string;
  note_revision?: number;
  /** 便签上的字从哪篇笔记的哪一版摘来(笔记「加到画板」)。卡上据此给一条回到那篇笔记的路;和后端 shape._normalize_source_note 同形。 */
  source_note?: { note_id: string; revision: number; title: string };
  form?: {
    prompt?: string;
    /** 上一次自动填进提示词的那段上游文字(便签连进生成、念的格子)。提示词还是它,上游改了就跟着换;
     *  人改过就不再动。存在表单上:重新选中时面板是新挂的,记在面板里一挂就忘了。 */
    prefilled?: string;
    provider?: string;
    provider_profile_id?: string;
    model?: string;
    mode?: string;
    voice_id?: string;
    /** 引擎音色那条路。和 voice_id **二选一** —— 与后端 producers.SpeakForm 同形。 */
    engine?: string;
    engine_voice?: string;
    parameters?: Record<string, unknown>;
    /** `from`:这一份是顺着哪一格连过来的线挂上的(手动挂的没有)。线断了、上游换了素材,
     *  服务端存的时候就把它摘掉(后端 canvas._drop_detached_bindings)。 */
    source_assets?: { asset_id: string; role: string; from?: string }[];
    mentioned_asset_ids?: string[];
    /** 提示词里 `@` 到的资产(ADR 0027)。生成时服务端把它们的提示词描述和参考图挂上。 */
    mentioned_entity_ids?: string[];
    /** `@` 到的姿势怎么发(机位、是否当参考图;后端 entities.mentions.PoseUse)。重新打开这一格时照它还原。 */
    pose?: PoseUse;
    /** 连进来的 3D 场景怎么用(ADR 0029 §2):镜头(空 = 场景只有一个时用它)、用法。和后端 canvas 同形。 */
    scene_reference?: SceneReferenceForm;
    /** 这一格是**从哪份素材截的哪一段**(剪一段的产出)。和后端 canvas._normalize_trim 同形。 */
    trim?: { asset_id: string; start: number; end: number; mute: boolean };
    prompt_document?: { type?: string; content?: unknown[]; [key: string]: unknown };
    /** 这一格自己的节点产出者(空格子上的生成器、3D 场景格渲白模)的配置(键就是节点声明的字段)。 */
    config?: Record<string, unknown>;
    /** 这一格自己的节点产出者上哪些字段接上游、接哪几格。值由服务端运行时从画布上取;线断了服务端就摘掉
     *  (后端 canvas._drop_detached_bindings)。 */
    bindings?: Record<string, { from: string }[]>;
    /** 这一格的**能力**上次用的设置,按产出者分开放(音频格上的转写、便签上的翻译……)。和它自己的草稿不混:
     *  再打开那一项还是上次的样子。见后端 canvas._normalize_abilities。 */
    abilities?: Record<string, BoardAbilitySetting>;
    /** 这一格的产出者。排在表单最后(和后端摆占位时写的位置一致)。 */
    producer?: BoardProducer;
  };
  run?: {
    status: "idle" | "queued" | "running" | "succeeded" | "failed" | "cancelled";
    job_id?: string;
    /** 失败的原样:原文、文案 key、参数(和任务同形)。给人看的那一句、原文、原因和怎么修在 `Board.failures` 里,按读的人的
     *  语言出(见后端 domain/boards/failures)—— 格子上读那一份,这几格原样存回去。 */
    error?: string;
    error_key?: string;
    error_params?: Record<string, unknown>;
    /** 这一轮跑的是这一格的哪一项能力(没有就是它自己的产出者)。产出新建在右边,这一格自己的内容不动。 */
    ability?: NodeProducer;
  };
  move_children?: boolean;
}

export interface BoardEdge {
  id: string;
  source: string;
  target: string;
  label?: string;
}

/** 位置书签。**和 items 平级,不是一种 item** —— 它不生成、不连线、没有素材;
 *  共用的形状与冲突规则在 features/markers 与 backend/app/domain/markers.py。 */
export interface BoardMarker {
  id: string;
  name: string;
  x: number;
  y: number;
  shortcut?: string;
}

export interface BoardCanvas {
  items: BoardItem[];
  edges: BoardEdge[];
  markers?: BoardMarker[];
}

/** 一格跑挂了给人看的样子(后端 FailureViewOut):那一句、原文、原因和怎么修,按读的人的语言。 */
export type BoardFailureView = components["schemas"]["FailureViewOut"];

export interface Board {
  id: string;
  workspace_id: string;
  name: string;
  canvas: BoardCanvas;
  revision: number;
  created_at: string;
  updated_at: string;
  /** 跑挂了的格子:格子 id → 给人看的样子(见 features/boards/boardFailures)。画布本身原样存,不带这些。 */
  failures?: Record<string, BoardFailureView>;
}

/** 清单上的一张:不带整份画布,只带缩略图要的那一份(`preview`)—— 整份画布打开时由 getBoard 给。 */
export type BoardSummary = components["schemas"]["BoardSummaryOut"];

export function listBoards(workspaceId: string): Promise<BoardSummary[]> {
  return api<BoardSummary[]>(`/api/boards?workspace_id=${encodeURIComponent(workspaceId)}`);
}

export function getBoard(boardId: string, workspaceId: string): Promise<Board> {
  return api<Board>(`/api/boards/${boardId}?workspace_id=${encodeURIComponent(workspaceId)}`);
}

/** 引用胶囊点下去时问一句「它还在不在」—— 只要 id,不带工作区。 */
export function probeBoard(boardId: string): Promise<unknown> {
  return api<unknown>(`/api/boards/${boardId}`);
}

/** 放一格时间线格之前,先给这张画板建好它那条时间线(ADR 0030)。`copyOf`:复制一格时照原件复制一条(副本不和原件共用)。 */
export function createBoardSequence(
  boardId: string,
  workspaceId: string,
  copyOf?: string,
): Promise<{ sequence_id: string; name: string }> {
  return api(`/api/boards/${boardId}/sequences`, {
    method: "POST",
    body: JSON.stringify({ workspace_id: workspaceId, ...(copyOf ? { copy_of: copyOf } : {}) }),
  });
}

/** 往画板上追加一张便签:服务端落在当前画布上、摆在空位(不压住已有的格子)。不要 base_revision。 */
export function appendBoardNote(
  boardId: string,
  body: { workspace_id: string; text: string; source_note?: { note_id: string; revision: number; title: string } },
): Promise<{ board_id: string; item_id: string; revision: number }> {
  return api(`/api/boards/${boardId}/notes`, { method: "POST", body: JSON.stringify(body) });
}

/** 建一张画板。`canvas` 可带(画板导入:一次 POST 就把画布落进去,不必建完再 PATCH);后端会照常规范化。 */
export function createBoard(body: { workspace_id: string; name?: string; canvas?: BoardCanvas }): Promise<Board> {
  return api<Board>("/api/boards", { method: "POST", body: JSON.stringify(body) });
}

/** 创建副本。在跑的那几格在副本里退回空槽(回执认的是原板),见后端 duplicate_board。 */
export function duplicateBoard(boardId: string, body: { workspace_id: string; name?: string }): Promise<Board> {
  return api<Board>(`/api/boards/${boardId}/duplicate`, { method: "POST", body: JSON.stringify(body) });
}

export function updateBoard(
  boardId: string,
  body: { workspace_id: string; base_revision: number; name?: string; canvas?: BoardCanvas },
): Promise<Board> {
  return api<Board>(`/api/boards/${boardId}`, { method: "PATCH", body: JSON.stringify(body) });
}

export function deleteBoard(boardId: string, workspaceId: string): Promise<void> {
  return api<void>(`/api/boards/${boardId}?workspace_id=${encodeURIComponent(workspaceId)}`, { method: "DELETE" });
}

/**
 * 画板上的产出者 —— 一格里「能产出东西」的那件事由谁来做(后端 boards/producers.py,ADR 0021)。
 * 一格**自己的**产出者写在 `form.producer` 上,面板照它挂(见 boardItemState.producerOf),不按种类猜;
 * 它的**能力**(`role: "ability"`)从操作条上点开,设置存在 `form.abilities` 上。
 *
 * 内置的各有专门的面板;`node:<节点类型>` 跑一个节点(内容格的能力、空格子上的生成器),表单由节点声明生成。
 * `scene_render` 挂在 3D 场景格上:从场景的一个镜头渲白模参考(跑的是工作流那个节点,产出新建在场景格右边)。
 * `sequence_export` 挂在时间线格上:把那条时间线导出成一段成片,落成右边一格视频(ADR 0030 §4)。
 */
export type BuiltinProducer = "generate" | "scene_render" | "sequence_export" | "speak" | "trim" | "write";
export type NodeProducer = `node:${string}`;
export type BoardProducer = BuiltinProducer | NodeProducer;

export const NODE_PRODUCER_PREFIX = "node:";

export function isNodeProducer(producer: string | undefined | null): producer is NodeProducer {
  return Boolean(producer?.startsWith(NODE_PRODUCER_PREFIX));
}

/**
 * 产出**不落进宿主**、新建成宿主右边几格的内置产出者。和后端 boards/producer_ids.DERIVED_BUILTINS 同一张表 ——
 * 宿主自己的 asset_id(3D 场景格的缩略图)不是它的产出:有它照样挂面板、照样还能再跑。
 */
const DERIVED_BUILTINS: ReadonlySet<BoardProducer> = new Set<BoardProducer>(["scene_render", "sequence_export"]);

/** 这一格**自己的**产出者把产出新建在它右边(场景格渲白模),而不是填进它。能力一律新建在右边,不看这个。 */
export function derivesOutputs(producer: BoardProducer | undefined | null): boolean {
  return Boolean(producer && DERIVED_BUILTINS.has(producer));
}

/**
 * 一种格子还没有产出时挂哪个产出者(新放下的一格的缺省)。和后端 boards/producer_ids.SLOT_PRODUCERS 同一张表 ——
 * 放在这一层而不是画板功能里,因为画板之外也在新建格子(3D 场景页「拿去生成」建的画板)。
 */
const SLOT_PRODUCER: Partial<Record<BoardItem["kind"], BuiltinProducer>> = {
  note: "write",
  image: "generate",
  video: "generate",
  audio: "speak",
  scene: "scene_render",
  //: 文档格也会「让 AI 写」:写出一篇笔记(和后端 SLOT_PRODUCERS 同一张表)。
  document: "write",
  //: 时间线格挂导出:成片落在右边,格子自己永远「还能再导」。
  sequence: "sequence_export",
};

/**
 * 能产出、还没产出的一格补上它的产出者 —— **前端新建一格都过这一处**(画布的「添加」、拖进来 / 粘贴进来的
 * 素材、3D 场景页建的画板)。规则和后端 canvas.normalize_canvas 那一条相同(缺了按上面的表补,已经写明的
 * 不动,有了产出的媒体格不补;便签的产出是自己的正文,有字照样补;3D 场景格的 asset_id 是缩略图,照样补):服务端存的时候也会补,但本地这一格
 * 要**当场**就挂得上面板,不能等下一次从服务端拉。自带的草稿(提示词、参考)原样留着,产出者排在最后
 * (和后端摆占位时写的位置一致,前端按 JSON 比对表单)。
 */
export function withSlotProducer<T extends Pick<BoardItem, "kind" | "asset_id" | "form">>(item: T): T {
  const producer = SLOT_PRODUCER[item.kind];
  if (!producer || item.form?.producer || (item.kind !== "note" && item.asset_id && !derivesOutputs(producer))) return item;
  const { producer: _none, ...draft } = item.form ?? {};
  return { ...item, form: { ...draft, producer } };
}

/** 这个人在画板上能用的一个产出者(后端 producers.describe):节点描述 + 挂在哪、能不能填空槽。 */
export type BoardProducerInfo = components["schemas"]["BoardProducerOut"];

/** 这个人在画板上能用的产出者:内置的,加上画板上能跑的节点 —— 内容格的能力、空格子上的生成器
 *  (插件工具只列他自己接的)。 */
export function listBoardProducers(workspaceId: string): Promise<BoardProducerInfo[]> {
  return api<BoardProducerInfo[]>(`/api/boards/producers?workspace_id=${encodeURIComponent(workspaceId)}`);
}

/** 每个产出者收的表单。和后端 producers.*Form 同形 —— 表单在后端领域里校验。 */
/** 「3D 参考」的三种用法:构图参考(reference_image)、首尾帧(first_frame / last_frame)、运镜参考(reference_video)。 */
export type SceneReferenceUse = "composition" | "frames" | "motion";
/** 连进来的 3D 场景怎么用(后端 producers.SceneReferenceForm)。形状就是生成表单里那一项。 */
export type SceneReferenceForm = NonNullable<BoardRunForms["generate"]["scene_reference"]>;

export interface BoardRunForms {
  generate: {
    /** 发给模型的那句(可带运行时追加的图例)。 */
    prompt: string;
    provider?: string;
    provider_profile_id?: string;
    model?: string;
    parameters?: Record<string, unknown>;
    /** 发出去的输入素材:槽位挂的 + 正文里 @ 到的。 */
    source_assets?: { asset_id: string; role: string }[];
    /** 正文里 `@` 到的资产(ADR 0027);连进来的资产格由服务端按连线并进去。 */
    entity_ids?: string[];
    /** 连进来的 3D 场景怎么用(ADR 0029):镜头(空 = 场景只有一个时用它)、用法;场景本身由服务端按连线取。 */
    scene_reference?: { shot_id: string; use: SceneReferenceUse };
    /** `@` 到的姿势怎么发(后端 producers.GenerateForm.pose,和 AI Studio、工作流节点、智能体同一个形状)。 */
    pose?: PoseUse;
    /** 挂了驱动音频(数字人)时本人勾上的授权(ADR 0028 §5);不勾时服务端的生成漏斗拒。 */
    digital_human_consent?: boolean;
    /** 落在这一格上、用户可再次编辑的表单(不含运行时追加的图例)。 */
    item_form?: BoardItem["form"];
  };
  write: {
    prompt: string;
    provider_profile_id?: string;
    model?: string;
    /** 让模型看着写的素材(上游连过来的 + 正文里 @ 到的)。连进来的便签、文档的字由服务端按连线取,不在这里。 */
    source_assets?: string[];
    /** 正文里 `@` 到的资产;连进来的资产格由服务端按连线并进去。 */
    entity_ids?: string[];
  };
  speak: {
    text: string;
    /** 克隆音色(配音库里那一行)。和下面的引擎音色**二选一**。 */
    voice_id?: string;
    engine?: string;
    engine_voice?: string;
  };
  trim: { asset_id: string; start: number; end: number; mute?: boolean };
  /** 3D 场景格渲白模:场景由那一格给;镜头留空 = 场景只有一个镜头时用它。和后端 producers.SceneRenderForm 同形 ——
   *  存在那一格上的表单就是这一份。 */
  scene_render: { config: { shot_id?: string; render?: "stills" | "video" | "both"; project_id?: string } };
  /** 时间线格导出:时间线由那一格给。和后端 producers.SequenceExportForm 同形,取值和剪辑页的导出同一组。 */
  sequence_export: {
    config: { resolution?: "original" | "1080p" | "720p" | "480p"; quality?: "high" | "standard" | "compact"; ai_label?: "yes" | "no" };
  };
  /** 节点产出者(一项能力、空格子上的生成器):节点配置 + 哪些字段接上游(值由服务端运行时从画布上取;
   *  能力吃的那一格的内容由服务端从宿主取,不在这里)。和后端 producers.NodeForm 同形。 */
  node: { config: Record<string, unknown>; bindings: Record<string, { from: string }[]> };
}

type RunTarget = {
  item_id: string;
  /** 宿主那一格的种类 —— 必须是这个产出者能挂的。 */
  kind: BoardItem["kind"];
  x: number;
  y: number;
};

/** 在画板上跑一次产出者:落在哪一格(`item_id`,新的一格就是新 id;一项能力就是它挂着的那一格)、谁来做、表单是什么。 */
export type BoardRunRequest =
  | { [P in BuiltinProducer]: RunTarget & { producer: P; form: BoardRunForms[P] } }[BuiltinProducer]
  | (RunTarget & { producer: NodeProducer; form: BoardRunForms["node"] });

/** 画板上的一切产出(生成、写字、念出来、截一段)都走这一条。返回摆好占位(写字是写完)的画板。 */
export function runOnBoard(
  boardId: string,
  body: BoardRunRequest & { workspace_id: string; base_revision: number },
): Promise<Board> {
  return api<Board>(`/api/boards/${boardId}/run`, { method: "POST", body: JSON.stringify(body) });
}
