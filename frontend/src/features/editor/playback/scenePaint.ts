import type { Transform } from "@/features/editor/TransformOverlay";
import type { ClipAppearance, MaskShape } from "@/features/editor/clipAppearance";
import { fillFit } from "@/features/editor/playback/fillFit";

/**
 * The preview's canvas-drawing step: given already-resolved media + sampled transforms, paint one
 * frame. It does NOT decode, seek, sample keyframes or pick which clips are visible — callers hand
 * it a finished layer list (bottom→top).
 *
 * This paints the PREVIEW only. Export does its own compositing in ffmpeg
 * (`render_plan.py` + `render_executor.py`) and never comes through here — see
 * docs/adr/0004-preview-export-parity-by-contract.md for why the two renderers stay separate.
 * The geometry below therefore has a counterpart in the ffmpeg overlay expressions
 * (`_element_fit` + `_element_transform`): fit the media to the frame at its own aspect ratio (cover;
 * an unstyled base follows the fill mode even when transformed) → scale → rotate → opacity → translate
 * by (x·50%, y·50%). Keep the two in step; what MUST agree literally (which layers are visible, their
 * z-order, which one is the base) is pinned by contracts/scene-cases.json.
 *
 * Text/subtitles are a separate layer either way (DOM in preview, ffmpeg CSS→PNG in export).
 */
export interface ScenePaintLayer {
  /** A decoded VideoFrame, a loaded <img>, or any other drawable source. */
  img: CanvasImageSource;
  /** Intrinsic media size (VideoFrame.displayWidth/Height or img.naturalWidth/Height). */
  mw: number;
  mh: number;
  /** Already-sampled transform at this instant (keyframes/drag resolved by the caller). */
  tf: Transform;
  /** CSS filter string (colour grade), or "" for none. May reference an in-DOM SVG curve filter. */
  filter: string;
  /** The base layer follows the sequence fill mode (cover/contain/blur); overlays always cover.
      Carried explicitly, NOT inferred from array position, so a base whose media hasn't resolved
      (dropped from the list) never lets an overlay inherit base framing. */
  isBase: boolean;
  /** Geometry and drop shadow, resolved from clip.effects.appearance. */
  appearance: ClipAppearance;
}

export interface ScenePaintOptions {
  width: number;
  height: number;
  fillMode: "cover" | "contain" | "blur";
}

type Ctx2D = CanvasRenderingContext2D | OffscreenCanvasRenderingContext2D;

function maskPath(ctx: Ctx2D, shape: MaskShape, x: number, y: number, width: number, height: number, radius: number): void {
  ctx.beginPath();
  if (shape === "circle") {
    ctx.arc(0, 0, width / 2, 0, Math.PI * 2);
  } else if (shape === "rounded") {
    ctx.roundRect(x, y, width, height, Math.min(width, height) * radius);
  } else {
    ctx.rect(x, y, width, height);
  }
}

function shadowColor(color: string, opacity: number): string {
  const r = Number.parseInt(color.slice(1, 3), 16);
  const g = Number.parseInt(color.slice(3, 5), 16);
  const b = Number.parseInt(color.slice(5, 7), 16);
  return `rgba(${r}, ${g}, ${b}, ${opacity})`;
}

/**
 * 模糊背景那道压暗背景的模糊强度:σ(输出画幅像素)。
 *
 * 导出把它直接交给 ffmpeg 的 `gblur=sigma=…`;预览的 `ctx.filter = "blur(…)"` 里那个长度
 * **就是** σ(CSS 滤镜的 `blur()` 以标准差为单位,和 `shadowBlur` 的 2σ 不是一回事)。
 * 预览画布按 DPR 放大,而 canvas filter 以**设备像素**计,所以下面还要乘当前变换的比例 ——
 * 否则同一份场景在 Retina 上的预览会比成片清楚一档。
 *
 * 两边必须相等,由 `contracts/shared-constants.json` 钉住;错开时不会报错,只是成片和预览
 * 看起来不一样,而用户没法靠预览判断交付效果。
 */
export const BACKGROUND_BLUR_SIGMA = 20;

/** Clear the frame and draw every layer bottom→top. Pure with respect to `layers`/`opts`; the only
    effect is on `ctx`. Identical output whether `ctx` is an on-screen canvas or an OffscreenCanvas. */
export function paintScene(ctx: Ctx2D, layers: ScenePaintLayer[], opts: ScenePaintOptions): void {
  const { width, height, fillMode } = opts;
  // Shadow offsets/blur are canvas pixels and deliberately ignore the current
  // transform. The DPR-aware compositor paints sequence coordinates through a
  // scale matrix, so compensate here: otherwise the element gets sharper while
  // its shadow silently shrinks to half size on a Retina monitor. Export passes
  // an identity transform and is unchanged.
  const matrix = typeof ctx.getTransform === "function" ? ctx.getTransform() : null;
  const shadowScaleX = matrix ? Math.hypot(matrix.a, matrix.b) : 1;
  const shadowScaleY = matrix ? Math.hypot(matrix.c, matrix.d) : 1;
  ctx.clearRect(0, 0, width, height);
  for (const layer of layers) {
    const { img, mw, mh, tf, filter, isBase, appearance } = layer;
    // Only an unstyled base layer follows the sequence fill mode. Once it has a mask/shadow it is
    // a free visual element over black (the export path makes the same transition); otherwise a
    // blurred/contained base would leak a full-frame backdrop behind a supposedly circular clip.
    // "blur" paints a full-frame blurred cover backdrop, then the sharp contain-fit picture.
    const freeElement = appearance.mask.shape !== "none" || appearance.shadow.enabled;
    const followsBaseFill = isBase && !freeElement;
    const fit = fillFit(followsBaseFill ? fillMode : "cover", { width, height }, { width: mw, height: mh });
    if (followsBaseFill && fit.backdropScale !== null) {
      const bs = fit.backdropScale;
      ctx.save();
      //: 设备像素 = 输出像素 × 当前缩放(canvas filter 不看变换矩阵,见上面的常量)。
      ctx.filter = `blur(${BACKGROUND_BLUR_SIGMA * shadowScaleX}px)`;
      ctx.drawImage(img, (width - mw * bs) / 2, (height - mh * bs) / 2, mw * bs, mh * bs);
      ctx.restore();
    }
    const dw = mw * fit.scale;
    const dh = mh * fit.scale;

    ctx.save();
    ctx.globalAlpha = Math.max(0, Math.min(1, tf.opacity));
    ctx.filter = filter || "none";
    // Match Monitor's CSS: translate(x·50%, y·50%) of the frame, scale + rotate about center.
    // `shiftX` moves the element sideways in canvas pixels (the shadow pass below needs that).
    const centerX = width / 2 + tf.x * 0.5 * width;
    const centerY = height / 2 + tf.y * 0.5 * height;
    const place = (shiftX: number) => {
      ctx.translate(centerX + shiftX, centerY);
      ctx.rotate((tf.rotation * Math.PI) / 180);
      ctx.scale(tf.scale, tf.scale);
    };
    // **自由元素就是画幅那么大,和素材自身的宽高比无关。** 导出那边是
    // `scale=W:H:force_original_aspect_ratio=increase,crop=W:H` —— 铺满**再裁到画幅**。
    // 这里此前只铺满、不裁,拿的是 min(dw,dh):素材比例和画幅一致时两者相等(所以一直没露),
    // 一旦不一致就分叉 —— 竖素材进横画幅差 1.78 倍,成片里的圆比预览小一圈。
    const elementWidth = freeElement ? width : dw;
    const elementHeight = freeElement ? height : dh;
    const circle = appearance.mask.shape === "circle";
    const drawWidth = circle ? Math.min(elementWidth, elementHeight) : elementWidth;
    const drawHeight = circle ? drawWidth : elementHeight;
    const drawX = -drawWidth / 2;
    const drawY = -drawHeight / 2;

    // Shadow first (under the media), from the silhouette so the mask's clip doesn't cut it off.
    //
    // **投影按画面像素**(契约 contracts/clip-shadow-cases.json):canvas 的 shadowOffset / shadowBlur 本来就
    // 不受当前变换影响,σ = shadowBlur / 2 —— 片段缩放、旋转时投影的偏移和模糊都不变。导出那边是
    // render_executor._with_shadow,在元素摆好之后、在画幅坐标里画同一个投影。
    //
    // **只要影子,不要剪影本身。** 剪影整块挪到画布左边外面(画布像素),横向偏移再把影子补回原处。此前剪影
    // 就画在元素底下、靠媒体盖住 —— 片段半透明时,那块实色剪影透上来,预览比成片暗一截(成片里元素底下
    // 只有偏开、糊开的影子)。
    if (appearance.shadow.enabled && appearance.shadow.opacity > 0) {
      const away = Math.abs(centerX) + width + Math.hypot(drawWidth, drawHeight) * tf.scale;
      ctx.save();
      place(-away);
      ctx.filter = "none";
      ctx.fillStyle = appearance.shadow.color;
      ctx.shadowColor = shadowColor(appearance.shadow.color, appearance.shadow.opacity);
      ctx.shadowBlur = appearance.shadow.blur * ((shadowScaleX + shadowScaleY) / 2);
      ctx.shadowOffsetX = (appearance.shadow.offsetX + away) * shadowScaleX;
      ctx.shadowOffsetY = appearance.shadow.offsetY * shadowScaleY;
      maskPath(ctx, appearance.mask.shape, drawX, drawY, drawWidth, drawHeight, appearance.mask.radius);
      ctx.fill();
      ctx.restore();
    }

    place(0);
    if (appearance.mask.shape !== "none") {
      maskPath(ctx, appearance.mask.shape, drawX, drawY, drawWidth, drawHeight, appearance.mask.radius);
      ctx.clip();
    }
    ctx.filter = filter || "none";
    if (freeElement) {
      // **源区域 = 元素的输出尺寸 ÷ 铺满系数。** 导出那边是两次连续裁剪:
      // 源 →(`scale=W:H:force_original_aspect_ratio=increase` 铺满后 `crop=W:H`)→
      // 圆形再 `crop=min(W,H)` 中心裁一次。把最终那块换算回源坐标,就是这一行。
      //
      // 直觉上容易写成"取源的中心正方 min(mw,mh)" —— 那是**多取**:1080×1920 的源进
      // 1920×1080 的画幅,正确的是 607.5 而不是 1080,多取 1.78 倍,于是圆里的内容被缩小
      // 同样的倍数(圆本身一样大,里面的东西小了一圈)。同比例的素材两者相等,所以很难看出来。
      const sourceWidth = drawWidth / fit.scale;
      const sourceHeight = drawHeight / fit.scale;
      ctx.drawImage(
        img,
        (mw - sourceWidth) / 2,
        (mh - sourceHeight) / 2,
        sourceWidth,
        sourceHeight,
        drawX,
        drawY,
        drawWidth,
        drawHeight,
      );
    } else {
      ctx.drawImage(img, drawX, drawY, drawWidth, drawHeight);
    }
    ctx.restore();
  }
}
