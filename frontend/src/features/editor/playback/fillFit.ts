/**
 * 底图「怎么放进画幅」:cover 铺满再裁、contain 整张放进、四周留边(画布底色)、blur 全幅模糊背板 + 整张放前面。
 *
 * 这三个数此前内联在 `paintScene` 的两处(`bs` 与 `fit`),只有「调用 drawImage 了」这种断言看得到它们,
 * 算错不会红 —— 真出过:自由元素那条路只铺满不裁,竖素材进横画幅时预览比成片小 1.78 倍。
 *
 * 导出侧不做同一份算术:它把取景交给 ffmpeg(`force_original_aspect_ratio=increase,crop` /
 * `decrease,pad`,`gblur` 背板),数值由滤镜自己算。两侧唯一必须相同的数字是模糊半径,
 * 它钉在 `contracts/shared-constants.json`(见 render_executor 的 BACKGROUND_BLUR_SIGMA)。
 */

export type FillMode = "cover" | "contain" | "blur";

export interface FillFit {
  /** 前景(真正那张画面)相对素材原始尺寸的缩放。 */
  scale: number;
  /** blur 模式下铺满画幅的背板缩放;其他模式没有背板。 */
  backdropScale: number | null;
}

export function fillFit(
  mode: FillMode,
  frame: { width: number; height: number },
  media: { width: number; height: number },
): FillFit {
  const cover = Math.max(frame.width / media.width, frame.height / media.height);
  const contain = Math.min(frame.width / media.width, frame.height / media.height);
  if (mode === "blur") return { scale: contain, backdropScale: cover };
  return { scale: mode === "contain" ? contain : cover, backdropScale: null };
}
