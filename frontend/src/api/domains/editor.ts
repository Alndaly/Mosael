import type { components } from "@/api/generated/schema";
import type { Job } from "@/api/domains/jobs";
import { API_BASE, ApiError, api, apiBlob, getAuthToken } from "@/api/transport";

export type Sequence = components["schemas"]["SequenceOut"];

/**
 * 链接片段(`Clip.link_group`:视频与分离出的音频)默认整组移动 / 修剪 / 切分 / 删除 / 变速。
 * `linked: false` 是「临时解链」:这一下只动点中的那段(后端 sequences/links.py)。
 */
export type LinkOption = { linked?: boolean };
export type Track = components["schemas"]["TrackOut"];
export type Clip = components["schemas"]["ClipOut"];

/**
 * 一次编辑照着的那一版:时间线的 id 和调用方看到的版本号。每个编辑请求都带上它(`base_revision`)——
 * 时间线在这期间被别人改过、而这一步和那些改动对不上时,服务端回 409 并附上最新的一版,不在一份过时的时间线上
 * 替人做决定(见后端 domain/sequences/concurrency)。**类型上必填**:漏传版本号的编辑写不出来。
 */
export type SequenceRef = Pick<Sequence, "id" | "revision">;

/**
 * 这个客户端从自己的编辑回包(和 409 附带的最新序列)里见过的最新版本号。
 *
 * 调用方手里的那份可能还没来得及换成上一步的回包(onSuccess 里用的是重新拉取、或闭包里还是上一次渲染的序列),
 * 只按它报版本号的话,连着做的第二步会把**自己刚做的第一步**当成别人的改动、被 409 挡下。取两者里新的那个:
 * 回包是自己这一步换来的,算「看到过」。
 */
const knownRevisions = new Map<string, number>();

function remember(sequence: Sequence): void {
  knownRevisions.set(sequence.id, Math.max(sequence.revision, knownRevisions.get(sequence.id) ?? sequence.revision));
}

/** 这一步该报的版本号:调用方手里那份和自己见过的回包里新的那个。 */
export function baseRevisionOf(sequence: SequenceRef): number {
  return Math.max(sequence.revision, knownRevisions.get(sequence.id) ?? sequence.revision);
}

type ConflictListener = (latest: Sequence) => void;
const conflictListeners = new Set<ConflictListener>();

/**
 * 编辑(或撤销 / 重做)撞上 409 时,服务端附上的最新序列送到这里 —— 剪辑页、画板上的时间线格各自把手里的缓存换成它。
 * 提示那一句不在这里弹:409 照常抛给发起的那个 mutation,它(或全局的兜底)弹服务端那句话(说清是谁改的)。
 */
export function onSequenceConflict(listener: ConflictListener): () => void {
  conflictListeners.add(listener);
  return () => conflictListeners.delete(listener);
}

/** 409 里附带的最新序列;不是时间线的版本冲突就是 null。 */
export function conflictLatest(error: unknown): Sequence | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null;
  try {
    const detail = (JSON.parse(error.body) as { detail?: { code?: unknown; sequence?: Sequence } }).detail;
    return detail?.code === "sequence_revision_conflict" && detail.sequence ? detail.sequence : null;
  } catch {
    return null;
  }
}

async function send(sequenceId: string, path: string, init: RequestInit): Promise<Sequence> {
  try {
    const next = await api<Sequence>(`/api/sequences/${sequenceId}${path}`, init);
    remember(next);
    return next;
  } catch (error) {
    noticeConflict(error);
    throw error;
  }
}

/** 撞上 409 时把附带的最新序列记下、交给订阅的人(剪辑页、画板时间线格)。不是版本冲突就什么都不做。
 *  排任务的编辑(配音)不回序列,也走它:冲突时剪辑页照样换成最新的一版。 */
export function noticeConflict(error: unknown): void {
  const latest = conflictLatest(error);
  if (latest) {
    remember(latest);
    for (const listener of conflictListeners) listener(latest);
  }
}

/** 一次编辑:照着 `sequence` 那一版做(带上 base_revision)。 */
function edit(sequence: SequenceRef, path: string, init: RequestInit): Promise<Sequence> {
  const separator = path.includes("?") ? "&" : "?";
  return send(sequence.id, `${path}${separator}base_revision=${baseRevisionOf(sequence)}`, init);
}

export function insertClip(
  sequence: SequenceRef,
  body: {
    track_id: string;
    asset_id: string;
    timeline_start: number;
    src_in: number;
    src_out: number;
    ripple?: boolean;
  },
): Promise<Sequence> {
  return edit(sequence, "/clips", { method: "POST", body: JSON.stringify(body) });
}

export function moveClip(
  sequence: SequenceRef,
  clipId: string,
  body: { timeline_start: number; track_id?: string | null; ripple?: boolean } & LinkOption,
): Promise<Sequence> {
  return edit(sequence, `/clips/${clipId}/move`, { method: "PATCH", body: JSON.stringify(body) });
}

/** One batch is one operation and therefore one undo step. */
export function deleteClipsBatch(sequence: SequenceRef, clipIds: string[], options: LinkOption = {}): Promise<Sequence> {
  return edit(sequence, "/clips/delete-batch", { method: "POST", body: JSON.stringify({ clip_ids: clipIds, ...options }) });
}

/**
 * 复制几段片段(后端 duplicate_clips):位置之外的一切照原样 —— 速度、音量、调色与特效、变换与关键帧、文字 ——
 * 放下是覆盖,整批一步撤销;一起复制的链接组员自成新组。副本彼此保持相对位置,最早的一段落在 `timeline_start`
 * (不给就紧接在原片段组之后);给 `track_id` 就整组放到那条轨上,不给各回各的原轨。
 * 新片段的 id 由调用方对比前后两版得出。
 */
export function duplicateClips(
  sequence: SequenceRef,
  body: { clip_ids: string[]; timeline_start?: number; track_id?: string | null },
): Promise<Sequence> {
  return edit(sequence, "/clips/duplicate", { method: "POST", body: JSON.stringify(body) });
}

/** 一个项目里的几条时间线(剪辑页左侧列表)。 */
export function listProjectSequences(projectId: string): Promise<Sequence[]> {
  return api<Sequence[]>(`/api/projects/${projectId}/sequences`);
}

export function createSequence(workspaceId: string, projectId: string, name: string): Promise<Sequence> {
  return api<Sequence>("/api/sequences", {
    method: "POST",
    body: JSON.stringify({ workspace_id: workspaceId, project_id: projectId, name }),
  });
}

export function getSequence(sequenceId: string): Promise<Sequence> {
  return api<Sequence>(`/api/sequences/${sequenceId}`);
}

/**
 * 把整段素材接到它那种轨道的末尾;时间线还空着时画幅跟着它走(后端 sequences.append)。
 * 不带版本号:「末尾」本来就由服务端按现状算,画板上连线接素材时那条时间线常常还没在这个客户端里打开过。
 */
export function appendAssetToSequence(sequenceId: string, assetId: string): Promise<Sequence> {
  return send(sequenceId, "/append", { method: "POST", body: JSON.stringify({ asset_id: assetId }) });
}

/**
 * 波纹删除。默认:被删片段和它的链接组员在各自的轨上删掉、后面的左移。
 * `all_tracks: true`:这段时间从所有**未锁定**的轨上拿掉(区间里的都挖掉、后面的一起左移),锁定轨不动。
 */
export type RippleDeleteOptions = LinkOption & { all_tracks?: boolean };

export function rippleDeleteClipsBatch(
  sequence: SequenceRef,
  clipIds: string[],
  options: RippleDeleteOptions = {},
): Promise<Sequence> {
  return edit(sequence, "/clips/ripple-delete-batch", {
    method: "POST",
    body: JSON.stringify({ clip_ids: clipIds, ...options }),
  });
}

export function moveClipsBatch(
  sequence: SequenceRef,
  moves: { clip_id: string; timeline_start: number; track_id?: string | null }[],
  options: LinkOption = {},
): Promise<Sequence> {
  return edit(sequence, "/clips/move-batch", { method: "PATCH", body: JSON.stringify({ moves, ...options }) });
}

export function trimClip(
  sequence: SequenceRef,
  clipId: string,
  body: { timeline_start: number; src_in: number; src_out: number } & LinkOption,
): Promise<Sequence> {
  return edit(sequence, `/clips/${clipId}/trim`, { method: "PATCH", body: JSON.stringify(body) });
}

/**
 * 按文字剪是波纹删除:同轨后面的左移,链接的音频同步剪(`linked: false` 时不剪),
 * 未锁定字幕轨上落在区间里的字幕删掉、后面的左移;整批一步撤销。
 */
export function cutClipRange(
  sequence: SequenceRef,
  clipId: string,
  body: { src_start: number; src_end: number },
  options: LinkOption = {},
): Promise<Sequence> {
  const query = options.linked === false ? "?linked=false" : "";
  return edit(sequence, `/clips/${clipId}/cut-range${query}`, { method: "POST", body: JSON.stringify(body) });
}

export function deleteClip(sequence: SequenceRef, clipId: string, options: LinkOption = {}): Promise<Sequence> {
  const query = options.linked === false ? "?linked=false" : "";
  return edit(sequence, `/clips/${clipId}${query}`, { method: "DELETE" });
}

export function cutClipRangesBatch(
  sequence: SequenceRef,
  cuts: Array<{ clip_id: string; ranges: Array<{ src_start: number; src_end: number }> }>,
  options: LinkOption = {},
): Promise<Sequence> {
  return edit(sequence, "/clips/cut-ranges", { method: "POST", body: JSON.stringify({ cuts, ...options }) });
}

/**
 * `ripple`(默认 true,剪映的习惯):变速后同轨后续片段跟着推开 / 拉回。
 * false:后面的不动;慢放会盖住下一段时后端拒绝(422),不替用户裁掉下一段。
 */
export function setClipSpeed(
  sequence: SequenceRef,
  clipId: string,
  speed: number,
  options: { ripple?: boolean } & LinkOption = {},
): Promise<Sequence> {
  return edit(sequence, `/clips/${clipId}/speed`, { method: "PATCH", body: JSON.stringify({ speed, ...options }) });
}

export function setClipGain(sequence: SequenceRef, clipId: string, gain: number, muted: boolean): Promise<Sequence> {
  return edit(sequence, `/clips/${clipId}/gain`, { method: "PATCH", body: JSON.stringify({ gain, muted }) });
}

export function detachClipAudio(sequence: SequenceRef, clipId: string): Promise<Sequence> {
  return edit(sequence, `/clips/${clipId}/detach-audio`, { method: "POST" });
}

export function setClipTransform(
  sequence: SequenceRef,
  clipId: string,
  transform: Record<string, unknown>,
): Promise<Sequence> {
  return edit(sequence, `/clips/${clipId}/transform`, { method: "PATCH", body: JSON.stringify({ transform }) });
}

export function setSequenceReframe(
  sequence: SequenceRef,
  reframe: { width: number; height: number; fill_mode: string; background: string },
): Promise<Sequence> {
  return edit(sequence, "/reframe", { method: "PATCH", body: JSON.stringify(reframe) });
}

export function splitClip(
  sequence: SequenceRef,
  clipId: string,
  srcTime: number,
  options: LinkOption = {},
): Promise<Sequence> {
  return edit(sequence, `/clips/${clipId}/split`, {
    method: "POST",
    body: JSON.stringify({ src_time: srcTime, ...options }),
  });
}

export function splitClipAtPointsBatch(
  sequence: SequenceRef,
  splits: Array<{ clip_id: string; src_times: number[] }>,
  options: LinkOption = {},
): Promise<Sequence> {
  return edit(sequence, "/clips/split-points", { method: "POST", body: JSON.stringify({ splits, ...options }) });
}

/** 轨道头上的几个开关。静音只管声音,隐藏只管字幕显示(只有字幕轨收 hidden、字幕轨不收 muted)。 */
export type TrackStatePatch = { muted?: boolean; hidden?: boolean; locked?: boolean; solo?: boolean; duck?: boolean };

export function setTrackState(sequence: SequenceRef, trackId: string, body: TrackStatePatch): Promise<Sequence> {
  return edit(sequence, `/tracks/${trackId}`, { method: "PATCH", body: JSON.stringify(body) });
}

export function addTrack(sequence: SequenceRef, kind: "video" | "audio" | "subtitle"): Promise<Sequence> {
  return edit(sequence, "/tracks", { method: "POST", body: JSON.stringify({ kind }) });
}

export function moveTrack(sequence: SequenceRef, trackId: string, direction: "up" | "down"): Promise<Sequence> {
  return edit(sequence, `/tracks/${trackId}/move`, { method: "PATCH", body: JSON.stringify({ direction }) });
}

export function generateSubtitles(
  sequence: SequenceRef,
  trackId: string,
  cues: Array<{ text: string; timeline_start: number; duration: number }>,
  /** 先清掉这条轨上原有的字幕(「重新生成」),和铺新的一起是撤销栈上的一步。 */
  replace = false,
): Promise<Sequence> {
  return edit(sequence, "/subtitles/generate", { method: "POST", body: JSON.stringify({ track_id: trackId, cues, replace }) });
}

/** 片段换成另一份素材(位置、时长、属性都不动)。给 fromAssetId = 这条时间线上用着那份素材的全部片段。 */
export function replaceClipMedia(
  sequence: SequenceRef,
  body: { asset_id: string; clip_ids?: string[]; from_asset_id?: string },
): Promise<Sequence> {
  return edit(sequence, "/clips/replace-media", { method: "POST", body: JSON.stringify(body) });
}

export type ClipAudioAction = "denoise" | "isolate_voice" | "separate";

/** 对片段做声音处理(降噪 / 只留人声 / 拆成人声和背景音),做完直接换到时间线上。排成任务。 */
export async function processClipAudio(sequence: SequenceRef, clipId: string, action: ClipAudioAction): Promise<Job> {
  // 排的是任务,但处理哪一段是照着这一版选的:带上 base_revision,那一段被别人改过就 409(见后端 _ensure_seen)。
  try {
    return await api<Job>(`/api/sequences/${sequence.id}/clips/${clipId}/audio?base_revision=${baseRevisionOf(sequence)}`, {
      method: "POST",
      body: JSON.stringify({ action }),
    });
  } catch (error) {
    noticeConflict(error);
    throw error;
  }
}

export type SubtitleFileFormat = "srt" | "vtt";
export type SubtitleImportResult = components["schemas"]["SubtitleImportOut"];

/** 一条字幕轨导出成 .srt / .vtt。双语字幕(两行)用 `line` 选全写、只写原文或只写译文。 */
export function exportSubtitleFile(
  sequenceId: string,
  trackId: string,
  format: SubtitleFileFormat,
  line: "all" | "first" | "last" = "all",
): Promise<Blob> {
  const query = new URLSearchParams({ track_id: trackId, format, line });
  return apiBlob(`/api/sequences/${sequenceId}/subtitles/export?${query.toString()}`);
}

/**
 * 读一份 .srt / .vtt 落到字幕轨上(不给轨道就新建一条)。整次导入是撤销栈上的一步。
 * 和别的编辑一样照着 `sequence` 那一版做(base_revision);回包里带着改完的序列,冲突时同样把最新的一版交出去。
 */
export async function importSubtitleFile(
  sequence: SequenceRef,
  file: File,
  options: { trackId?: string; offset?: number; replace?: boolean } = {},
): Promise<SubtitleImportResult> {
  const form = new FormData();
  form.append("file", file);
  form.append("track_id", options.trackId ?? "");
  form.append("offset", String(options.offset ?? 0));
  form.append("replace", String(Boolean(options.replace)));
  try {
    const result = await api<SubtitleImportResult>(
      `/api/sequences/${sequence.id}/subtitles/import?base_revision=${baseRevisionOf(sequence)}`,
      { method: "POST", body: form },
    );
    remember(result.sequence);
    return result;
  } catch (error) {
    noticeConflict(error);
    throw error;
  }
}

/** 这个文件是不是字幕文件(按扩展名):素材库收到它时转去导入字幕,而不是当成一份素材上传。 */
export function isSubtitleFile(file: File): boolean {
  return /\.(srt|vtt)$/i.test(file.name);
}

export function setSubtitleStyle(sequence: SequenceRef, style: Record<string, unknown>): Promise<Sequence> {
  return edit(sequence, "/subtitle-style", { method: "PUT", body: JSON.stringify({ style }) });
}

/**
 * 一次翻译请求最多带多少条字幕。
 *
 * 此前是 400(贴着后端单次 500 条的安全阀)。可这条链的进度是**按批**报的,而 Google 免费端点
 * 在后端是一句一句串行翻的(`_GOOGLE_MIN_INTERVAL_SECONDS = 0.35`,见
 * backend/app/domain/translate.py):400 条一批光句间节流就要 140 秒 —— 一千条字幕点下去,
 * 「翻译中 0/1039」能停两分多钟,看起来就是死了。
 *
 * 现在取 125:Google 约 44 秒一批(1039 条是 9 批),进度跟着动、取消最多等一批;对 AI 引擎
 * 仍是后端 8 路并发的 16 轮。**再小就不取了** —— `backend/tests/test_translate_batches_do_not_drift.py`
 * 钉着「批不能小于后端上限的四分之一」(500 / 4 = 125):切得太碎会把一次往返变成几十次,
 * 而每一批后端内部本来就会并发。
 */
export const TRANSLATE_BATCH = 125;

/**
 * 一批请求最多等这么久。
 *
 * 取 2 分钟:Google 免费端点 50 条(句间节流 0.35 秒)约 18 秒;对话模型一批 50 条按后端 8 路
 * 并发是 7 轮,慢模型单句几十秒也还能跑完。不能取 15 秒 —— 那会把**正常**的 Google 批(18 秒+)
 * 和正常的对话模型批一起砍掉。真正连不上时不靠它:后端对 Google 的连接超时是 10 秒,会先报
 * 「连不上」;这一道闸是防「服务端接住了、却一直不答」。
 */
export const TRANSLATE_BATCH_TIMEOUT_MS = 120_000;

/**
 * 整次翻译的总预算。
 *
 * 取 15 分钟而不是 2 分钟:Google 免费端点被这个仓库**主动**限速成每句至少 0.35 秒,1039 条
 * 光节流就要 6 分钟 —— 2 分钟的硬上限会让真机截图里那 1039 条**永远翻不完**。15 分钟既盖得住
 * 这个下限,也盖得住慢对话模型的 8 路并发,同时给「一批一批慢慢爬」画了终点。
 */
export const TRANSLATE_DEADLINE_MS = 15 * 60_000;

/** 调用方取消了这次翻译(不是失败:界面上说「已取消」,已经写入的批次保留)。 */
export class TranslationCancelled extends Error {
  constructor() {
    super("translation cancelled");
    this.name = "TranslationCancelled";
  }
}

/** 某一批在预算内没有回来。 */
export class TranslationTimeout extends Error {
  constructor(readonly timeoutMs: number) {
    super(`translation batch timed out after ${Math.round(timeoutMs / 1000)}s`);
    this.name = "TranslationTimeout";
  }
}

/** 整次翻译用完总预算。 */
export class TranslationDeadlineExceeded extends Error {
  constructor(readonly deadlineMs: number) {
    super(`translation deadline exceeded after ${Math.round(deadlineMs / 60_000)}min`);
    this.name = "TranslationDeadlineExceeded";
  }
}

export type TranslateOptions = {
  /** 调用方要停(取消按钮、组件卸载)。abort 之后不再发新批,在途的那一批当场断。 */
  signal?: AbortSignal;
  /** 一批的预算(测试会调小)。 */
  batchTimeoutMs?: number;
  /** 整次翻译的预算(测试会调小)。 */
  deadlineMs?: number;
};

type BatchGate = { signal: AbortSignal; readonly timedOut: boolean; dispose: () => void };

/** 把「一批的超时」和「调用方的取消」合成一个 signal,并记下这次掐断是不是超时。 */
function batchGate(timeoutMs: number, parent?: AbortSignal): BatchGate {
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  const forward = () => controller.abort();
  parent?.addEventListener("abort", forward, { once: true });
  return {
    signal: controller.signal,
    get timedOut() {
      return timedOut;
    },
    dispose() {
      clearTimeout(timer);
      parent?.removeEventListener("abort", forward);
    },
  };
}

export async function translateTexts(
  workspaceId: string,
  texts: string[],
  targetLang: string,
  /** 翻译提供方 id(`builtin:google`、`builtin:chat`、插件连接 id);空 = 按这个人的默认(ADR 0032)。 */
  engine = "",
  /** Awaited after every batch so callers can persist incremental progress atomically. */
  onBatch?: (translations: string[], offset: number) => void | Promise<void>,
  options: TranslateOptions = {},
): Promise<{ translations: string[] }> {
  const translations: string[] = [];
  const deadlineMs = options.deadlineMs ?? TRANSLATE_DEADLINE_MS;
  const deadlineAt = Date.now() + deadlineMs;
  for (let start = 0; start < texts.length; start += TRANSLATE_BATCH) {
    if (options.signal?.aborted) throw new TranslationCancelled();
    const remaining = deadlineAt - Date.now();
    if (remaining <= 0) throw new TranslationDeadlineExceeded(deadlineMs);
    const batch = texts.slice(start, start + TRANSLATE_BATCH);
    const batchBudget = options.batchTimeoutMs ?? TRANSLATE_BATCH_TIMEOUT_MS;
    //: 正好是"剩下的总预算"压过批次上限时,这一批等不到就**就是总预算用完了** —— 别拿 `Date.now()` 去二次判:
    //: 定时器可能在 39.9ms 就醒,那一刻 `Date.now() >= deadlineAt` 还差 1 毫秒,于是被误报成"批超时"
    //: (CI 上随机出现的那条 `expected TranslationTimeout to be TranslationDeadlineExceeded` 就是这个)。
    const clampedByDeadline = remaining <= batchBudget;
    const budget = clampedByDeadline ? remaining : batchBudget;
    const gate = batchGate(budget, options.signal);
    let result: { translations: string[] };
    try {
      // Sequential batches avoid multiplying pressure on an upstream provider; the backend
      // already parallelizes work inside each batch.
      result = await api<{ translations: string[] }>("/api/translate", {
        method: "POST",
        body: JSON.stringify({ workspace_id: workspaceId, texts: batch, target_lang: targetLang, engine }),
        signal: gate.signal,
      });
    } catch (error) {
      //: 先看是不是调用方喊停 —— 那一条要落到「已取消」,不是「失败」。
      if (options.signal?.aborted) throw new TranslationCancelled();
      if (gate.timedOut) {
        if (clampedByDeadline || Date.now() >= deadlineAt) throw new TranslationDeadlineExceeded(deadlineMs);
        throw new TranslationTimeout(budget);
      }
      throw error;
    } finally {
      gate.dispose();
    }
    translations.push(...result.translations);
    await onBatch?.(result.translations, start);
  }
  return { translations };
}

export function insertTextClip(
  sequence: SequenceRef,
  body: { track_id: string; text: string; timeline_start: number; duration: number },
): Promise<Sequence> {
  return edit(sequence, "/text-clips", { method: "POST", body: JSON.stringify(body) });
}

/**
 * 几条字幕各自转成花字(后端 subtitles_to_titles,ADR 0117 §3):外观、位置、入场 / 出场照搬当前的字幕样式,
 * 花字落在 `track_id` 这条视频轨上同一段时间,原字幕拿掉;整批一步撤销。新花字的 id 由调用方对比前后两版得出。
 */
export function subtitlesToTitles(sequence: SequenceRef, body: { clip_ids: string[]; track_id: string }): Promise<Sequence> {
  return edit(sequence, "/subtitles/to-titles", { method: "POST", body: JSON.stringify(body) });
}

/**
 * 几段画面各压一行「场景示意」小字(后端 mark_illustration,ADR 0117 §6):花字模板 scene-note、画面左上角,
 * 落在 `track_id` 这条视频轨上、和画面同一段时间;整批一步撤销。
 */
export function markIllustration(sequence: SequenceRef, body: { clip_ids: string[]; track_id: string; text: string }): Promise<Sequence> {
  return edit(sequence, "/clips/illustration-mark", { method: "POST", body: JSON.stringify(body) });
}

export function setClipText(sequence: SequenceRef, clipId: string, text: string): Promise<Sequence> {
  return edit(sequence, `/clips/${clipId}/text`, { method: "PATCH", body: JSON.stringify({ text }) });
}

/** Retext many clips in one revision and one undo step. */
export function setClipTexts(sequence: SequenceRef, texts: { clip_id: string; text: string }[]): Promise<Sequence> {
  return edit(sequence, "/clips/texts", { method: "PATCH", body: JSON.stringify({ texts }) });
}

/** Removing a populated track is destructive and therefore requires an explicit flag. */
export function removeTrack(sequence: SequenceRef, trackId: string, withClips = false): Promise<Sequence> {
  const suffix = withClips ? "?with_clips=true" : "";
  return edit(sequence, `/tracks/${trackId}${suffix}`, { method: "DELETE" });
}

export function setClipEffects(
  sequence: SequenceRef,
  clipId: string,
  effects: Record<string, unknown>,
): Promise<Sequence> {
  return edit(sequence, `/clips/${clipId}/effects`, { method: "PATCH", body: JSON.stringify({ effects }) });
}

/**
 * 撤销 / 重做的两个选项。
 *
 * - `expectedRevision`:调用方看到的是第几版。只给它时撤**整条时间线上最新的一步**,时间线已经被改过就 409、
 *   不撤别人的那一步(画板上的撤销)。
 * - `mine`:撤**自己**最近的一步(剪辑页的 ⌘Z)。其间别人的改动和它冲突才 409(说清是谁),不冲突的话版本落后也照撤。
 *
 * 409 附带的最新序列照编辑一样送给 onSequenceConflict。
 */
export type HistoryOptions = { expectedRevision?: number; mine?: boolean };

function historyQuery({ expectedRevision, mine }: HistoryOptions): string {
  const params = new URLSearchParams();
  if (expectedRevision !== undefined) params.set("expected_revision", String(expectedRevision));
  if (mine) params.set("mine", "true");
  const query = params.toString();
  return query ? `?${query}` : "";
}

export function undoSequence(sequenceId: string, options: HistoryOptions = {}): Promise<Sequence> {
  return send(sequenceId, `/undo${historyQuery(options)}`, { method: "POST" });
}

export function redoSequence(sequenceId: string, options: HistoryOptions = {}): Promise<Sequence> {
  return send(sequenceId, `/redo${historyQuery(options)}`, { method: "POST" });
}

export type ExportParams = components["schemas"]["ExportRequest"];

export function exportSequence(sequenceId: string, params?: ExportParams): Promise<Job> {
  return api<Job>(`/api/sequences/${sequenceId}/export`, {
    method: "POST",
    ...(params ? { body: JSON.stringify(params) } : {}),
  });
}

export type Lut = components["schemas"]["LutOut"];

/** 剪辑的样式目录(ADR 0117):滤镜库。目录住在后端,预览 / 检查器 / 导出 / 智能体读同一份。 */
export type EditingCatalog = components["schemas"]["EditingCatalogOut"];
export type LookCatalog = components["schemas"]["LookCatalogOut"];
export type Look = components["schemas"]["LookOut"];
export type TextCatalog = components["schemas"]["TextCatalogOut"];
export type TextPreset = components["schemas"]["TextPresetOut"];
export type TextAnimation = components["schemas"]["TextAnimationOut"];

export function getEditingCatalog(): Promise<EditingCatalog> {
  return api<EditingCatalog>("/api/editing/catalog");
}

export function listLuts(workspaceId: string): Promise<Lut[]> {
  return api<Lut[]>(`/api/luts?workspace_id=${workspaceId}`);
}

export async function uploadLut(params: { workspaceId: string; file: File; name?: string }): Promise<Lut> {
  const form = new FormData();
  form.set("workspace_id", params.workspaceId);
  if (params.name) form.set("name", params.name);
  form.set("file", params.file);
  return api<Lut>("/api/luts", { method: "POST", body: form });
}

export function deleteLut(lutId: string): Promise<void> {
  return api<void>(`/api/luts/${lutId}`, { method: "DELETE" });
}

export type Font = components["schemas"]["FontOut"];

export function listFonts(workspaceId: string): Promise<Font[]> {
  return api<Font[]>(`/api/fonts?workspace_id=${workspaceId}`);
}

export async function uploadFont(params: { workspaceId: string; file: File }): Promise<Font> {
  const form = new FormData();
  form.set("workspace_id", params.workspaceId);
  form.set("file", params.file);
  return api<Font>("/api/fonts", { method: "POST", body: form });
}

export function deleteFont(fontId: string): Promise<void> {
  return api<void>(`/api/fonts/${fontId}`, { method: "DELETE" });
}

export function fontFileUrl(fontId: string): string {
  const token = getAuthToken();
  const suffix = token ? `?token=${token}` : "";
  return `${API_BASE}/api/fonts/${fontId}/file${suffix}`;
}

/** LUT 文件(.cube)的地址:监视器读它来套色,和字体一样只能把令牌放进地址里。 */
export function lutFileUrl(lutId: string): string {
  const token = getAuthToken();
  const suffix = token ? `?token=${token}` : "";
  return `${API_BASE}/api/luts/${lutId}/file${suffix}`;
}
