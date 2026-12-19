import type { Clip, Track } from "@/api/client";
import { clipEnd } from "@/domain/timeline/geometry";

/**
 * 画面上的文字层:字幕和花字。它们不进 sceneLayersAt(那里只有素材画面),由监视器单独画在最上面。
 *
 * 轨道上两个开关各管一件事:`hidden` 只管字幕显示,`muted` 只管声音 —— 所以静音视频轨上的花字
 * 照旧显示。导出侧的等价实现是 `backend/app/media/scene.py` 的 `text_layers`,两侧由
 * `contracts/text-layer-cases.json` 钉死(见 textLayers.parity.test.ts)。
 */
export interface TextLayers {
  /** 没隐藏的字幕轨上的全部片段。 */
  subtitles: Clip[];
  /** video 轨上的花字:没有素材、有文字的片段,**从下到上**(绘制序)—— 靠上的轨盖在上面,和画面层同一条规则。 */
  titles: Clip[];
  /** 每条字幕在字幕框里排第几道(clip id → 道)。见 subtitleLanes。 */
  subtitleLanes: Record<string, number>;
}

/** 文本片段:没有素材、有文字。放在 video 轨上就是花字。 */
export function isTextClip(clip: Clip): boolean {
  return !clip.asset_id && Boolean(clip.text_override);
}

export function textLayers(tracks: Track[]): TextLayers {
  const shown = tracks.filter((track) => track.kind === "subtitle" && !track.hidden);
  const subtitles = shown.flatMap((track) => track.clips ?? []);
  const titles = tracks
    .filter((track) => track.kind === "video")
    .sort((a, b) => b.position - a.position)
    .flatMap((track) => (track.clips ?? []).filter(isTextClip));
  return { subtitles, titles, subtitleLanes: subtitleLanes(shown) };
}

/**
 * 每条字幕在字幕框里排第几「道」:显示着、有字幕的字幕轨按 position 升序(= 时间线上从上到下)排,
 * 第几条就是第几道,道 0 在框的最上面。
 *
 * 按时间线顺序而不是认「原文 / 译文」:字幕轨上没有这种标记(role 只给配音轨用,翻译功能把译文写回
 * 同一条字幕)。新建的字幕轨缺省放在最下面,所以先有的原文轨默认在上;要换就在时间线上挪轨道。空轨不占道。
 * 导出侧是 scene.subtitle_lanes。
 */
function subtitleLanes(shown: Track[]): Record<string, number> {
  const lanes: Record<string, number> = {};
  shown
    .filter((track) => (track.clips ?? []).length > 0)
    .sort((a, b) => (a.position ?? 0) - (b.position ?? 0))
    .forEach((track, lane) => {
      for (const clip of track.clips ?? []) lanes[clip.id] = lane;
    });
  return lanes;
}

/** 一条字幕要画的字:去掉首尾空白。只剩空白就是不画。 */
function subtitleText(clip: Clip): string {
  return (clip.text_override ?? "").trim();
}

/**
 * 此刻在场的几条字幕合成**一框**:按道从上到下一道一行(一条字幕自己有几行就占几行),空白的不占行。
 *
 * 合成一框、框整体按字幕样式定位(底部时下沿不动往上长,顶部时上沿不动往下长):每道此刻几行高由排版
 * 自己决定,预览(一个 DOM 元素)和导出(同一套 CSS 渲染的一张 PNG、或一条 libass Dialogue)不用各算
 * 一遍高度;「分两条轨」和「同一条轨里写两行」也因此是同一个画面。同一道上真有两条同时在场时按开始
 * 时间、再按 id 排。导出侧是 scene.stacked_subtitle_text / subtitle_frames,contracts/text-layer-cases.json 钉住。
 */
export function stackedSubtitleText(present: Clip[], lanes: Record<string, number>): string {
  const byId = (a: Clip, b: Clip) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
  return present
    .filter((clip) => subtitleText(clip))
    .sort((a, b) => (lanes[a.id] ?? 0) - (lanes[b.id] ?? 0) || a.timeline_start - b.timeline_start || byId(a, b))
    .map(subtitleText)
    .join("\n");
}

/** 画面上那一框字不变的一段(导出按段烧,见后端 scene.subtitle_frames)。 */
export interface SubtitleFrame {
  start: number;
  end: number;
  text: string;
}

const micro = (value: number) => Math.round(value * 1e6) / 1e6;

/**
 * 把字幕切成「画面上那一框字不变」的几段,和导出侧 `scene.subtitle_frames` 同一套切法(contracts/text-layer-cases.json):
 * 在场左闭右开,切点是各条字幕的起止(按微秒取整),相邻两段字一样就并成一段。
 *
 * 预览画字不靠它(每一刻用 stackedSubtitleText 合成);**字幕的入场 / 出场动效**要知道「这一框从哪一刻开始、到哪一刻结束」,
 * 用它 —— 和导出按同一个时间窗动。
 */
export function subtitleFrames(subtitles: Clip[], lanes: Record<string, number>): SubtitleFrame[] {
  const spans = subtitles
    .filter((clip) => subtitleText(clip))
    .map((clip) => ({ clip, start: micro(clip.timeline_start), end: micro(clipEnd(clip)) }))
    .filter((span) => span.start < span.end);
  const entering = new Map<number, number[]>();
  const leaving = new Map<number, number[]>();
  spans.forEach((span, index) => {
    entering.set(span.start, [...(entering.get(span.start) ?? []), index]);
    leaving.set(span.end, [...(leaving.get(span.end) ?? []), index]);
  });
  const cuts = [...new Set([...entering.keys(), ...leaving.keys()])].sort((a, b) => a - b);
  const present = new Map<number, Clip>();
  const frames: SubtitleFrame[] = [];
  for (let i = 0; i < cuts.length - 1; i++) {
    const lo = cuts[i];
    const hi = cuts[i + 1];
    for (const index of leaving.get(lo) ?? []) present.delete(index);
    for (const index of entering.get(lo) ?? []) present.set(index, spans[index].clip);
    const text = stackedSubtitleText([...present.values()], lanes);
    if (!text) continue;
    const last = frames[frames.length - 1];
    if (last && last.end === lo && last.text === text) last.end = hi;
    else frames.push({ start: lo, end: hi, text });
  }
  return frames;
}
