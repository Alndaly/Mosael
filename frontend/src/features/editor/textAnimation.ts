import type { TextAnimation } from "@/api/client";
import type { Keyframe, KfProp } from "@/features/editor/keyframes";
import type { Transform } from "@/features/editor/TransformOverlay";

/**
 * 文字动效(ADR 0117 §2):入场 / 出场 / 循环,以及一个字一个字来的入场。目录住在后端(`backend/app/media/catalog/text_animations.json`),
 * 经 `GET /api/editing/catalog` 下发。
 *
 * 预览和导出都把动效**烘焙**进片段已有的关键帧轨:在动效窗口里按固定步长采样「用户关键帧 ∘ 动效」得到一条新轨,
 * 再交给现有的插值(这里)/ ffmpeg 表达式编译(导出)。和后端 `app/media/text_looks.bake` 同一套,
 * 由 `contracts/text-animation-cases.json` 钉住。动效关键帧的值是偏移:scale、opacity 相乘,x、y、rotation 相加。
 */

/** 目录里的一条动效(接口原样);关键帧里没写的属性是 null。 */
export type TextAnimationSpec = Pick<TextAnimation, "id" | "kind" | "duration" | "unit" | "unit_duration"> & {
  keys: ReadonlyArray<{ t: number } & Partial<Record<KfProp, number | null>>>;
};

export type AnimationPlan = {
  entry: TextAnimationSpec | null;
  entryDuration: number;
  exit: TextAnimationSpec | null;
  exitDuration: number;
  loop: TextAnimationSpec | null;
};

export type TransformBase = Record<KfProp, number>;

const PROPS: KfProp[] = ["scale", "x", "y", "rotation", "opacity"];
const IDENTITY: Record<KfProp, number> = { scale: 1, opacity: 1, x: 0, y: 0, rotation: 0 };
const MULTIPLIED = new Set<KfProp>(["scale", "opacity"]);
const WINDOW_STEPS = 12;
const LOOP_STEPS = 8;
const MAX_KEYFRAMES = 400;
const MAX_REVEAL_STEPS = 60;
/** 字还在动的时候多久换一次姿势(秒);和导出那一张张 PNG 同一个格子。 */
const GLYPH_TICK = 1 / 30;
const BOUNDS: Record<KfProp, [number, number]> = {
  scale: [0.01, 4],
  x: [-10, 10],
  y: [-10, 10],
  rotation: [-180, 180],
  opacity: [0, 1],
};

const round6 = (value: number) => Math.round(value * 1e6) / 1e6;

export const NO_ANIMATION: AnimationPlan = { entry: null, entryDuration: 0, exit: null, exitDuration: 0, loop: null };

/** `effects.text_animation` → 计划;时长按片段长短收(入场 + 出场比片段长就按比例一起缩)。认不出的 id 当没有。 */
export function readAnimation(raw: unknown, clipDuration: number, catalog: TextAnimationSpec[] | undefined): AnimationPlan {
  if (!raw || typeof raw !== "object" || clipDuration <= 0 || !catalog) return NO_ANIMATION;
  const slots = raw as Record<string, unknown>;
  const pick = (slot: string, kind: TextAnimationSpec["kind"]): [TextAnimationSpec | null, number] => {
    const value = slots[slot];
    if (!value || typeof value !== "object") return [null, 0];
    const { id, duration } = value as { id?: unknown; duration?: unknown };
    const found = catalog.find((one) => one.id === id);
    if (!found || found.kind !== kind) return [null, 0];
    const d = Number(duration ?? found.duration);
    return [found, Math.max(0.05, Math.min(10, Number.isFinite(d) ? d : found.duration))];
  };
  let [entry, entryDuration] = pick("in", "in");
  let [exit, exitDuration] = pick("out", "out");
  const [loop] = pick("loop", "loop");
  const total = entryDuration + exitDuration;
  if (total > clipDuration) {
    const scale = clipDuration / total;
    entryDuration *= scale;
    exitDuration *= scale;
  }
  return { entry, entryDuration: round6(entryDuration), exit, exitDuration: round6(exitDuration), loop };
}

function sample(points: Array<[number, number]>, at: number, fallback: number): number {
  if (points.length === 0) return fallback;
  if (at <= points[0][0]) return points[0][1];
  if (at >= points[points.length - 1][0]) return points[points.length - 1][1];
  for (let i = 0; i < points.length - 1; i++) {
    const [t0, v0] = points[i];
    const [t1, v1] = points[i + 1];
    if (t0 <= at && at <= t1) {
      const span = t1 - t0;
      return v0 + (v1 - v0) * (span > 1e-9 ? (at - t0) / span : 0);
    }
  }
  return fallback;
}

function tracks(keyframes: ReadonlyArray<{ t: number } & Partial<Record<KfProp, number | null>>>): Record<KfProp, Array<[number, number]>> {
  const out = { scale: [], x: [], y: [], rotation: [], opacity: [] } as Record<KfProp, Array<[number, number]>>;
  for (const key of keyframes) {
    for (const prop of PROPS) {
      const value = key[prop];
      if (typeof value === "number") out[prop].push([key.t, value]);
    }
  }
  for (const prop of PROPS) out[prop].sort((a, b) => a[0] - b[0]);
  return out;
}

function offset(spec: TextAnimationSpec, progress: number): Record<KfProp, number> {
  const tr = tracks(spec.keys);
  return Object.fromEntries(PROPS.map((prop) => [prop, sample(tr[prop], progress, IDENTITY[prop])])) as Record<KfProp, number>;
}

/** 整条一起动的那种(一个字一个字来的,关键帧是每个字自己的,不进片段的关键帧轨)。 */
const movesWholeText = (spec: TextAnimationSpec | null): spec is TextAnimationSpec =>
  spec !== null && spec.unit === "text" && spec.keys.length > 0;

/** 静态变换 + 用户关键帧 + 动效 → 一条新关键帧轨(t 归一化到片段)。没有变换类动效时原样交回用户关键帧。 */
export function bakeAnimation(base: TransformBase, keyframes: Keyframe[], plan: AnimationPlan, duration: number): Keyframe[] {
  const moving = [plan.entry, plan.exit, plan.loop].filter(movesWholeText);
  if (moving.length === 0 || duration <= 0) return [...keyframes];
  const entryD = movesWholeText(plan.entry) ? plan.entryDuration : 0;
  const exitD = movesWholeText(plan.exit) ? plan.exitDuration : 0;
  const exitStart = duration - exitD;

  const seconds = new Set<number>([0, duration]);
  if (entryD > 0) for (let step = 0; step <= WINDOW_STEPS; step++) seconds.add((entryD * step) / WINDOW_STEPS);
  if (exitD > 0) for (let step = 0; step <= WINDOW_STEPS; step++) seconds.add(exitStart + (exitD * step) / WINDOW_STEPS);
  if (plan.loop && plan.loop.keys.length && exitStart > entryD) {
    const span = exitStart - entryD;
    const step = Math.max(plan.loop.duration / LOOP_STEPS, span / MAX_KEYFRAMES);
    const count = Math.floor(span / step);
    for (let index = 0; index <= count; index++) seconds.add(entryD + step * index);
    seconds.add(exitStart);
  }
  for (const key of keyframes) if (typeof key.t === "number") seconds.add(key.t * duration);

  const user = tracks(keyframes);
  const ordered = [...new Set([...seconds].map(round6))].filter((value) => value >= 0 && value <= duration).sort((a, b) => a - b);
  return ordered.map((second) => {
    const progress = second / duration;
    const values = Object.fromEntries(PROPS.map((prop) => [prop, sample(user[prop], progress, base[prop] ?? IDENTITY[prop])])) as Record<KfProp, number>;
    const offsets: Array<Record<KfProp, number>> = [];
    if (entryD > 0 && second <= entryD) offsets.push(offset(plan.entry!, second / entryD));
    if (exitD > 0 && second >= exitStart) offsets.push(offset(plan.exit!, (second - exitStart) / exitD));
    if (plan.loop && plan.loop.keys.length && entryD <= second && second <= exitStart) {
      offsets.push(offset(plan.loop, ((second - entryD) % plan.loop.duration) / plan.loop.duration));
    }
    for (const one of offsets) {
      for (const prop of PROPS) values[prop] = MULTIPLIED.has(prop) ? values[prop] * one[prop] : values[prop] + one[prop];
    }
    const point: Keyframe = { t: round6(progress) };
    for (const prop of PROPS) {
      const [lo, hi] = BOUNDS[prop];
      point[prop] = round6(Math.max(lo, Math.min(hi, values[prop])));
    }
    return point;
  });
}

const CJK = /[\u3400-\u4dbf\u4e00-\u9fff]/;

function wordPrefixes(text: string): number[] {
  const chars = [...text];
  const out: number[] = [];
  let index = 0;
  while (index < chars.length) {
    const ch = chars[index];
    if (/\s/.test(ch)) {
      index += 1;
      continue;
    }
    let next = index + 1;
    if (!CJK.test(ch)) {
      while (next < chars.length && !/\s/.test(chars[next]) && !CJK.test(chars[next])) next += 1;
    }
    out.push(next);
    index = next;
  }
  if (out.length > 0) out[out.length - 1] = chars.length;
  return out;
}

/** 入场是一个字一个字(或一个词一个词)来的 —— 播放时文字层要逐帧重画。 */
export const animatesByGlyph = (plan: AnimationPlan): boolean => plan.entry !== null && plan.entry.unit !== "text";

/** 还在路上的一个字(或一个词):占几个字符、此刻的姿势。 */
export type GlyphPose = { chars: number } & Record<KfProp, number>;

/** 逐字入场的某一刻:前 `shown` 个字符已经开始出来(null = 全部),其中**最后**几个还在路上(`settling`,按先后)。 */
export type GlyphPhase = { shown: number | null; settling: readonly GlyphPose[] };

export const WHOLE_TEXT: GlyphPhase = { shown: null, settling: [] };

/** 一步一步地出现,每一步之后一共有几个字符在场。超过 60 步时合并。 */
function glyphGroups(text: string, unit: TextAnimationSpec["unit"]): number[] {
  if (unit === "word") {
    const prefixes = wordPrefixes(text);
    if (prefixes.length <= MAX_REVEAL_STEPS) return prefixes;
    const size = Math.ceil(prefixes.length / MAX_REVEAL_STEPS);
    return prefixes.filter((_, index) => (index + 1) % size === 0 || index === prefixes.length - 1);
  }
  const chars = [...text].length;
  const steps = Math.min(chars, MAX_REVEAL_STEPS);
  return Array.from({ length: steps }, (_, index) => Math.round((chars * (index + 1)) / steps));
}

/**
 * 片段播到第 `elapsed` 秒时,这串字里哪几个在场、各是什么姿势(`text` 是去掉重点标记之后看得见的字)。
 * 和后端 `text_looks.glyph_phase` 同一套,由 contracts/text-animation-cases.json 钉住。
 */
export function glyphPhase(text: string, plan: AnimationPlan, elapsed: number, duration: number): GlyphPhase {
  const { entry } = plan;
  if (!entry || !animatesByGlyph(plan) || !text || duration <= 0) return WHOLE_TEXT;
  const groups = glyphGroups(text, entry.unit);
  const window = Math.min(plan.entryDuration, duration);
  if (groups.length === 0 || elapsed >= window - 1e-9) return WHOLE_TEXT;
  const own = Math.min(entry.unit_duration, window);
  const at = own > 0 ? Math.floor(elapsed / GLYPH_TICK + 1e-6) * GLYPH_TICK : elapsed;
  let shown = 0;
  const settling: GlyphPose[] = [];
  for (const [index, end] of groups.entries()) {
    const begin = ((window - own) * index) / groups.length;
    if (at < begin - 1e-9) break;
    if (own > 0 && at < begin + own - 1e-9) {
      const pose = offset(entry, (at - begin) / own);
      for (const prop of PROPS) pose[prop] = Math.round(pose[prop] * 1e4) / 1e4;
      settling.push({ chars: end - shown, ...pose });
    }
    shown = end;
  }
  const whole = shown >= [...text].length;
  return whole && settling.length === 0 ? WHOLE_TEXT : { shown: whole ? null : shown, settling };
}

/** 片段的变换 + 动效 → 预览用的变换(关键帧换成烘焙后的那条轨)。没有变换类动效时原样返回。 */
export function animateTransform(tf: Transform, plan: AnimationPlan, duration: number): Transform {
  const moving = [plan.entry, plan.exit, plan.loop].some(movesWholeText);
  if (!moving) return tf;
  const base: TransformBase = { scale: tf.scale, x: tf.x, y: tf.y, rotation: tf.rotation, opacity: tf.opacity };
  return { ...tf, keyframes: bakeAnimation(base, (tf.keyframes ?? []) as Keyframe[], plan, duration) };
}
