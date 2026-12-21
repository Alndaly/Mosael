/**
 * 底图「怎么放进画幅」:cover 铺满再裁、contain 整张放进、四周留边(画布底色)、blur 全幅模糊背板 + 整张放前面。
 *
 * 单独成一个函数,因为在 `paintScene` 里只看得见「调用 drawImage 了」,算错不会红 —— 真出过:自由元素那条路只铺满不裁,
 * 竖素材进横画幅时小了 1.78 倍。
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
