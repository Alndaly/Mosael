import type { Sequence } from "@/api/client";

export const FILL_MODES = ["cover", "contain", "blur"] as const;
export type FillMode = (typeof FILL_MODES)[number];

/** 整条序列的画布:画幅、底图怎么铺、底色(#rrggbb)。 */
export interface SequenceCanvas {
  width: number;
  height: number;
  fillMode: FillMode;
  background: string;
}

/** 没设过画布底色时的黑(后端 clip_limits.DEFAULT_BACKGROUND)。 */
const DEFAULT_BACKGROUND = "#000000";

/** 序列存着的画布设置;没设过的回落到和后端一样的默认。 */
export function canvasOf(sequence: Pick<Sequence, "width" | "height" | "reframe">): SequenceCanvas {
  const raw = (sequence.reframe ?? {}) as { fill_mode?: unknown; background?: unknown };
  return {
    width: sequence.width,
    height: sequence.height,
    fillMode: FILL_MODES.find((mode) => mode === raw.fill_mode) ?? "cover",
    background: typeof raw.background === "string" && /^#[0-9a-f]{6}$/i.test(raw.background) ? raw.background : DEFAULT_BACKGROUND,
  };
}
