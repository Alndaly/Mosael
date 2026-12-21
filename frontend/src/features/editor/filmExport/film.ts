import type { Asset, LookCatalog, Sequence, TextCatalog } from "@/api/client";

/**
 * 一部要画的片子。时间线、风格、花字目录和剪辑台从接口读到的同名同形,只是时间线和素材**只带画法要看的几项**(后端
 * domain/render 的 `_CLIP_FIELDS`)。
 */
export type Film = {
  sequence: Pick<Sequence, "width" | "height" | "reframe" | "subtitle_style" | "tracks">;
  assets: Array<Pick<Asset, "id" | "kind">>;
  looks: LookCatalog;
  text: TextCatalog;
  /** 画多大、每秒几帧。画幅的比例和序列一样;尺寸、帧率可以不同(导出时选的)。 */
  output: { width: number; height: number; fps: number };
  aiLabels: AiLabelSpec[];
  /** 片段 id → 它的画面。 */
  footage: Record<string, Footage>;
  luts: Record<string, string>;
  fonts: Array<{ family: string; url: string }>;
};

/**
 * 一个片段的画面在哪儿取:图片,或者浏览器解得开的 mp4。mp4 只是原片里的一截,`startsAt` 是它的开头在素材的第几秒;
 * `matted` 见 scenePaint 的同名项。 */
export type Footage = { url: string; startsAt: number; matted: boolean };

/** 「AI 生成」显式标识的一块(ADR 0028 §5)。字号和边距都是成片像素。 */
export type AiLabelSpec = {
  text: string;
  start: number;
  duration: number;
  font_size: number;
  placement: "top_left" | "top_right";
  margin: number;
};

/** 画一帧要问的两个时刻:`shown` 决定哪几段在场(第几帧归哪一段,四舍五入),`at` 用来取样动画和画面。 */
export type FilmMoment = { at: number; shown: number };

/** 第几帧归哪一段按「四舍五入,正好半帧往后」;画面和动画取这一帧开始的那一刻。 */
export function momentOfFrame(frame: number, fps: number): FilmMoment {
  return { at: frame / fps, shown: (frame + 0.5) / fps - 1e-6 };
}

/** 单独取某一刻的画面:就是播放头停在那儿时监视器里的样子。 */
export const momentAt = (at: number): FilmMoment => ({ at, shown: at });
