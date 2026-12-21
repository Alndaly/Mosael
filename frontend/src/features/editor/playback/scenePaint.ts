import type { Transform } from "@/features/editor/TransformOverlay";
import { fillsFrame, isFreeElement, type ClipAppearance } from "@/features/editor/clipAppearance";
import { activeWipes, clipToHalfPlane, type ClipWipes, type HalfPlane } from "@/features/editor/clipWipe";
import { UNTOUCHED, type PictureGrade } from "@/features/editor/grade/pictureGrade";
import type { PictureGrader } from "@/features/editor/grade/pictureGrader";
import { fillFit } from "@/features/editor/playback/fillFit";

/**
 * The one place a frame's pictures are painted: the monitor and the film (docs/adr/0132-…) both call it, so what
 * the editor shows is what comes out. Given already-resolved media + sampled transforms, it paints one frame; it
 * does NOT decode, seek, sample keyframes or pick which clips are visible — callers hand it a finished layer list
 * (bottom→top).
 *
 * Geometry: fit the media to the frame at its own aspect ratio (cover; an unstyled base follows the fill mode even
 * when transformed) → scale → rotate → opacity → translate by (x·50%, y·50%). Text and subtitles go on top
 * (SceneText).
 */
export interface ScenePaintLayer {
  /** A decoded VideoFrame, a loaded <img>, or any other drawable source. */
  img: CanvasImageSource;
  /** Intrinsic media size (VideoFrame.displayWidth/Height or img.naturalWidth/Height). */
  mw: number;
  mh: number;
  /** `img` 是上下两半:上半是颜色(乘过透明度),下半是透明度。带透明的视频这么存(后端 media/transparency);`mh` 是一半的高。 */
  matted?: boolean;
  /** Already-sampled transform at this instant (keyframes/drag resolved by the caller). */
  tf: Transform;
  /** 调色;null 是原样画。 */
  grade: PictureGrade | null;
  /** 画面淡变此刻有多亮:1 是原样,0 是全黑(见 clipFade)。缺省 1。 */
  brightness?: number;
  /** The base layer follows the sequence fill mode (cover/contain/blur); overlays always cover.
      Carried explicitly, NOT inferred from array position, so a base whose media hasn't resolved
      (dropped from the list) never lets an overlay inherit base framing. */
  isBase: boolean;
  /** Mask, border and drop shadow, resolved from clip.effects.appearance. */
  appearance: ClipAppearance;
  /** 擦除入场 / 出场,和此刻片段走到第几秒。 */
  wipe?: { wipes: ClipWipes; elapsed: number; duration: number };
}

export interface ScenePaintOptions {
  width: number;
  height: number;
  fillMode: "cover" | "contain" | "blur";
  /** 画布底色(#rrggbb):没有画面的地方、contain 留的边、底图缩小之后露出来的地方。 */
  background: string;
  grader: Pick<PictureGrader, "apply">;
  /** 第几帧:胶片颗粒按它换。 */
  frame: number;
}

type Ctx2D = CanvasRenderingContext2D | OffscreenCanvasRenderingContext2D;

type Box = { x: number; y: number; width: number; height: number };
type Point = [number, number];

/** 元素的外形(蒙版那一圈,没有蒙版就是整个矩形)。 */
function silhouettePath(ctx: Ctx2D, mask: ClipAppearance["mask"], box: Box): void {
  ctx.beginPath();
  if (mask.shape === "circle") {
    ctx.arc(box.x + box.width / 2, box.y + box.height / 2, box.width / 2, 0, Math.PI * 2);
  } else if (mask.shape === "rounded") {
    ctx.roundRect(box.x, box.y, box.width, box.height, Math.min(box.width, box.height) * mask.radius);
  } else if (mask.shape === "polygon") {
    tracePoints(ctx, mask.points.map(([x, y]): Point => [box.x + x * box.width, box.y + y * box.height]));
  } else {
    ctx.rect(box.x, box.y, box.width, box.height);
  }
}

function tracePoints(ctx: Ctx2D, points: Point[]): void {
  points.forEach(([x, y], index) => (index === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y)));
  if (points.length > 0) ctx.closePath();
}

/** 看得见的形状的角(左上角为原点):多边形是它自己的角,别的按整个元素的矩形算。 */
export function visibleCorners(mask: ClipAppearance["mask"], size: { width: number; height: number }): Point[] {
  const points: Point[] = mask.shape === "polygon" ? mask.points : [[0, 0], [1, 0], [1, 1], [0, 1]];
  return points.map(([x, y]): Point => [x * size.width, y * size.height]);
}

/** 一层画面在变换之前怎么摆进画幅。 */
export interface LayerFrame {
  /** 素材按自己的宽高比铺成多大(画幅像素),放大了几倍。 */
  laidOut: { width: number; height: number };
  zoom: number;
  /** 元素本身多大:圆取画幅中间的正方形,别的就是 `laidOut`。 */
  drawn: { width: number; height: number };
  /** 模糊填充时,底下那张铺满的图放大几倍;没有是 null。 */
  backdropScale: number | null;
  /** 没加蒙版、描边、投影的底图:跟随序列的填充方式。 */
  followsFill: boolean;
}

export function layerFrame(
  layer: Pick<ScenePaintLayer, "mw" | "mh" | "isBase" | "appearance">,
  canvas: Pick<ScenePaintOptions, "width" | "height" | "fillMode">,
): LayerFrame {
  // Only an unstyled base layer follows the sequence fill mode. Once it has a mask/border/shadow it is a free visual
  // element over the background; otherwise a blurred/contained base would leak a full-frame backdrop behind a
  // supposedly circular clip.
  const followsFill = layer.isBase && !isFreeElement(layer.appearance);
  const fit = fillFit(followsFill ? canvas.fillMode : "cover", canvas, { width: layer.mw, height: layer.mh });
  const laidOut = { width: layer.mw * fit.scale, height: layer.mh * fit.scale };
  // **只有圆是从画幅里取的**(铺满、裁到画幅、再取中间的正方形),和素材自身的宽高比无关。
  // 别的都保持素材自己的宽高比:多边形的点记在素材的坐标里,圆角、描边、投影只是装饰。只问 fillsFrame。
  const side = Math.min(canvas.width, canvas.height);
  const drawn = fillsFrame(layer.appearance) ? { width: side, height: side } : laidOut;
  return { laidOut, zoom: fit.scale, drawn, backdropScale: followsFill ? fit.backdropScale : null, followsFill };
}

/** 同一圈外形写成一串角(弧线切成小段),左上角为原点 —— 擦除到一半时拿它和半平面求交,给投影当剪影。 */
function silhouettePoints(mask: ClipAppearance["mask"], box: Box): Point[] {
  const { width, height } = box;
  const radius = mask.shape === "circle" ? width / 2 : mask.shape === "rounded" ? Math.min(width, height) * mask.radius : 0;
  if (radius <= 0) return visibleCorners(mask, box);
  const centers: Point[] = [[radius, radius], [width - radius, radius], [width - radius, height - radius], [radius, height - radius]];
  return centers.flatMap(([cx, cy], corner) =>
    Array.from({ length: ARC_STEPS + 1 }, (_, step): Point => {
      const angle = Math.PI + (corner + step / ARC_STEPS) * (Math.PI / 2);
      return [cx + Math.cos(angle) * radius, cy + Math.sin(angle) * radius];
    }),
  );
}

/** 四分之一圈切成多少段。 */
const ARC_STEPS = 24;

/** 半平面写成一块够大的四边形(盖得住整个元素)。 */
function halfPlanePath(ctx: Ctx2D, plane: HalfPlane, box: Box): void {
  const { cos, sin, threshold } = plane;
  const reach = box.width + box.height + Math.abs(threshold);
  const away = plane.keep === "below" ? -reach : reach;
  const foot: Point = [box.x + cos * threshold, box.y + sin * threshold];
  ctx.beginPath();
  tracePoints(ctx, [
    [foot[0] - sin * reach, foot[1] + cos * reach],
    [foot[0] + sin * reach, foot[1] - cos * reach],
    [foot[0] + sin * reach + cos * away, foot[1] - cos * reach + sin * away],
    [foot[0] - sin * reach + cos * away, foot[1] + cos * reach + sin * away],
  ]);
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
 * `ctx.filter = "blur(…)"` 里那个长度**就是** σ(CSS 滤镜的 `blur()` 以标准差为单位,和 `shadowBlur` 的 2σ
 * 不是一回事)。canvas filter 以**设备像素**计,监视器的画布又按 DPR 放大,所以下面还要乘当前变换的比例 ——
 * 否则同一份场景在 Retina 上的预览会比成片清楚一档。
 */
export const BACKGROUND_BLUR_SIGMA = 20;

/** Clear the frame and draw every layer bottom→top. Pure with respect to `layers`/`opts`; the only
    effect is on `ctx`. Identical output whether `ctx` is an on-screen canvas or an OffscreenCanvas. */
export function paintScene(ctx: Ctx2D, layers: ScenePaintLayer[], opts: ScenePaintOptions): void {
  const { width, height, background, grader, frame } = opts;
  // Shadow offsets/blur are canvas pixels and deliberately ignore the current
  // transform. The DPR-aware compositor paints sequence coordinates through a
  // scale matrix, so compensate here: otherwise the element gets sharper while
  // its shadow silently shrinks to half size on a Retina monitor. Export passes
  // an identity transform and is unchanged.
  const matrix = typeof ctx.getTransform === "function" ? ctx.getTransform() : null;
  const shadowScaleX = matrix ? Math.hypot(matrix.a, matrix.b) : 1;
  const shadowScaleY = matrix ? Math.hypot(matrix.c, matrix.d) : 1;
  ctx.fillStyle = background;
  ctx.fillRect(0, 0, width, height);
  for (const layer of layers) {
    const { mw, mh, tf, appearance, wipe, brightness = 1 } = layer;
    //: 淡变在调色之后,只动画面本身,不动描边和投影。
    const fading = brightness < 1 ? `brightness(${brightness})` : "none";
    // "blur" paints a full-frame blurred cover backdrop, then the sharp contain-fit picture.
    const { laidOut, zoom, drawn, backdropScale, followsFill } = layerFrame(layer, opts);
    const grade = layer.grade ?? (layer.matted ? UNTOUCHED : null);
    const img = grade
      ? grader.apply(layer.img, { width: mw, height: mh }, grade, {
          laidOut, vignetteOver: followsFill ? { width, height } : laidOut, frame, matted: layer.matted,
        })
      : layer.img;
    if (backdropScale !== null) {
      const bs = backdropScale;
      ctx.save();
      //: 设备像素 = 输出像素 × 当前缩放(canvas filter 不看变换矩阵,见上面的常量)。
      ctx.filter = `blur(${BACKGROUND_BLUR_SIGMA * shadowScaleX}px)${brightness < 1 ? ` ${fading}` : ""}`;
      ctx.drawImage(img, (width - mw * bs) / 2, (height - mh * bs) / 2, mw * bs, mh * bs);
      ctx.restore();
    }

    ctx.save();
    ctx.globalAlpha = Math.max(0, Math.min(1, tf.opacity));
    // Match Monitor's CSS: translate(x·50%, y·50%) of the frame, scale + rotate about center.
    // `shiftX` moves the element sideways in canvas pixels (the shadow pass below needs that).
    const centerX = width / 2 + tf.x * 0.5 * width;
    const centerY = height / 2 + tf.y * 0.5 * height;
    const place = (shiftX: number) => {
      ctx.translate(centerX + shiftX, centerY);
      ctx.rotate((tf.rotation * Math.PI) / 180);
      ctx.scale(tf.scale, tf.scale);
    };
    const { width: drawWidth, height: drawHeight } = drawn;
    const box: Box = { x: -drawWidth / 2, y: -drawHeight / 2, width: drawWidth, height: drawHeight };
    const planes = wipe ? activeWipes(wipe.wipes, visibleCorners(appearance.mask, box), wipe.elapsed, wipe.duration) : [];

    // Shadow first (under the media), from the silhouette so the mask's clip doesn't cut it off.
    //
    // **投影按画面像素**:canvas 的 shadowOffset / shadowBlur 本来就
    // 不受当前变换影响,σ = shadowBlur / 2 —— 片段缩放、旋转时投影的偏移和模糊都不变。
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
      if (planes.length === 0) {
        silhouettePath(ctx, appearance.mask, box);
      } else {
        // 擦到一半时投影的是露出来的那一块。不能用 clip 去切:clip 连影子也一起切掉。
        const visible = planes.reduce(clipToHalfPlane, silhouettePoints(appearance.mask, box));
        ctx.beginPath();
        tracePoints(ctx, visible.map(([x, y]): Point => [box.x + x, box.y + y]));
      }
      ctx.fill();
      ctx.restore();
    }

    place(0);
    for (const plane of planes) {
      halfPlanePath(ctx, plane, box);
      ctx.clip();
    }
    if (appearance.mask.shape !== "none") {
      silhouettePath(ctx, appearance.mask, box);
      ctx.clip();
    }
    ctx.filter = fading;
    if (fillsFrame(appearance)) {
      // **源区域 = 元素的输出尺寸 ÷ 铺满系数。** 先铺满画幅、裁到画幅,圆形再从中间裁一个正方形;
      // 把最终那块换算回源坐标,就是这一行。
      //
      // 直觉上容易写成"取源的中心正方 min(mw,mh)" —— 那是**多取**:1080×1920 的源进
      // 1920×1080 的画幅,正确的是 607.5 而不是 1080,多取 1.78 倍,于是圆里的内容被缩小
      // 同样的倍数(圆本身一样大,里面的东西小了一圈)。同比例的素材两者相等,所以很难看出来。
      const sourceWidth = drawWidth / zoom;
      const sourceHeight = drawHeight / zoom;
      ctx.drawImage(
        img,
        (mw - sourceWidth) / 2,
        (mh - sourceHeight) / 2,
        sourceWidth,
        sourceHeight,
        box.x,
        box.y,
        drawWidth,
        drawHeight,
      );
    } else {
      ctx.drawImage(img, box.x, box.y, drawWidth, drawHeight);
    }
    if (appearance.border.enabled && appearance.border.width > 0) {
      // 描边在边的里面:线宽画两倍,外面那一半切掉。不吃片段的调色。
      ctx.filter = "none";
      silhouettePath(ctx, appearance.mask, box);
      ctx.clip();
      ctx.strokeStyle = appearance.border.color;
      ctx.lineWidth = appearance.border.width * 2;
      ctx.lineJoin = "round";
      ctx.stroke();
    }
    ctx.restore();
  }
}
