/**
 * 画面淡变:片段开头从黑里亮起来、结尾暗到黑(`effects.video_fade_in` / `video_fade_out`,秒)。
 * 声音的淡入淡出是另一对字段,归混音管。和后端 `render_plan._video_fades` 跑同一份 contracts/clip-fade-cases.json。
 */
export interface PictureFades {
  fadeIn: number;
  fadeOut: number;
}

/** 两段淡变加起来比片段还长时,按比例一起收短:亮起来的尾巴不和暗下去的开头叠在一起。 */
export function readPictureFades(effects: unknown, duration: number): PictureFades {
  const { video_fade_in, video_fade_out } = (effects ?? {}) as { video_fade_in?: unknown; video_fade_out?: unknown };
  const fadeIn = Math.max(0, Number(video_fade_in) || 0);
  const fadeOut = Math.max(0, Number(video_fade_out) || 0);
  const total = fadeIn + fadeOut;
  const shrink = total > duration ? duration / total : 1;
  return { fadeIn: fadeIn * shrink, fadeOut: fadeOut * shrink };
}

/** 片段播到 `elapsed` 秒时画面有多亮:1 是原样,0 是全黑。 */
export function pictureBrightness(effects: unknown, elapsed: number, duration: number): number {
  const { fadeIn, fadeOut } = readPictureFades(effects, duration);
  const rising = fadeIn > 0 ? elapsed / fadeIn : 1;
  const falling = fadeOut > 0 ? (duration - elapsed) / fadeOut : 1;
  return Math.max(0, Math.min(1, rising, falling));
}
