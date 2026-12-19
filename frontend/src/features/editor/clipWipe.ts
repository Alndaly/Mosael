/**
 * 擦除入场 / 出场(ADR 0128):一条直边扫过画面,扫过的地方露出来(入场)或消失(出场)。存在
 * `effects.wipe_in` / `effects.wipe_out` = `{duration, angle}`;角度是扫的方向(度):0 向右、90 向下,别的就是斜边。
 *
 * 导出那一侧是后端 `app/media/clip_shape.py`(`wipe_threshold`)和 `render_plan.clip_wipes`,两边由
 * `contracts/clip-wipe-cases.json` 钉住。
 */
export type ClipWipe = { duration: number; angle: number };
export type ClipWipes = { entrance: ClipWipe | null; exit: ClipWipe | null };

/** 此刻元素上看得见的那半边:`x·cos + y·sin` 在线的哪一侧(元素左上角为原点,像素)。 */
export type HalfPlane = { cos: number; sin: number; threshold: number; keep: "below" | "above" };

/** 擦除最短、最长几秒。 */
export const WIPE_SECONDS = [0.05, 10] as const;

const round6 = (value: number) => Math.round(value * 1e6) / 1e6;

export function readWipe(raw: unknown): ClipWipe | null {
  if (!raw || typeof raw !== "object") return null;
  const { duration, angle = 0 } = raw as { duration?: unknown; angle?: unknown };
  if (typeof duration !== "number" || typeof angle !== "number" || !Number.isFinite(duration) || !Number.isFinite(angle)) return null;
  if (duration <= 0) return null;
  return {
    duration: Math.max(WIPE_SECONDS[0], Math.min(WIPE_SECONDS[1], duration)),
    angle: Math.max(-180, Math.min(180, angle)),
  };
}

/** 这一段的擦除入场、出场;两段加起来比片段长就按比例一起缩(和淡变同一条)。 */
export function readClipWipes(effects: unknown, duration: number): ClipWipes {
  const raw = (effects ?? {}) as { wipe_in?: unknown; wipe_out?: unknown };
  const entrance = readWipe(raw.wipe_in);
  const exit = readWipe(raw.wipe_out);
  const total = (entrance?.duration ?? 0) + (exit?.duration ?? 0);
  if (total <= duration) return { entrance, exit };
  const ratio = duration / total;
  const shorten = (wipe: ClipWipe | null) => wipe && { ...wipe, duration: round6(wipe.duration * ratio) };
  return { entrance: shorten(entrance), exit: shorten(exit) };
}

/** 擦到哪儿了:从**看得见的形状**(`corners`,元素像素)在这个方向上的一头走到另一头,进度走 in-out 二次缓动。 */
export function wipeThreshold(angle: number, corners: Array<[number, number]>, progress: number): number {
  const { cos, sin } = direction(angle);
  const along = corners.map(([x, y]) => x * cos + y * sin);
  const low = Math.min(...along);
  const high = Math.max(...along);
  const f = Math.max(0, Math.min(1, progress));
  const eased = f < 0.5 ? 2 * f * f : 1 - 2 * (1 - f) * (1 - f);
  return low + (high - low) * eased;
}

/** 片段开始 `elapsed` 秒时,元素被哪几条线挡着(没在擦 = 空)。 */
export function activeWipes(
  wipes: ClipWipes, corners: Array<[number, number]>, elapsed: number, duration: number,
): HalfPlane[] {
  const out: HalfPlane[] = [];
  const { entrance, exit } = wipes;
  if (entrance && elapsed < entrance.duration) {
    out.push({ ...direction(entrance.angle), threshold: wipeThreshold(entrance.angle, corners, elapsed / entrance.duration), keep: "below" });
  }
  if (exit && elapsed > duration - exit.duration) {
    const progress = (elapsed - (duration - exit.duration)) / exit.duration;
    out.push({ ...direction(exit.angle), threshold: wipeThreshold(exit.angle, corners, progress), keep: "above" });
  }
  return out;
}

/** 一圈角和半平面的交(Sutherland–Hodgman)。 */
export function clipToHalfPlane(points: Array<[number, number]>, plane: HalfPlane): Array<[number, number]> {
  const side = ([x, y]: [number, number]) => {
    const past = plane.threshold - (x * plane.cos + y * plane.sin);
    return plane.keep === "below" ? past : -past;
  };
  return points.flatMap((current, index) => {
    const previous = points[(index + points.length - 1) % points.length];
    const a = side(previous);
    const b = side(current);
    const out: Array<[number, number]> = [];
    if (a >= 0 !== b >= 0) {
      const f = a / (a - b);
      out.push([previous[0] + (current[0] - previous[0]) * f, previous[1] + (current[1] - previous[1]) * f]);
    }
    if (b >= 0) out.push(current);
    return out;
  });
}

function direction(angle: number): { cos: number; sin: number } {
  const radians = (angle * Math.PI) / 180;
  return { cos: Math.cos(radians), sin: Math.sin(radians) };
}
