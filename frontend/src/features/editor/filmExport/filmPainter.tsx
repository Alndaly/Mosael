import type { ReactNode } from "react";
import { flushSync } from "react-dom";
import { createRoot, type Root } from "react-dom/client";

import type { Asset, Clip } from "@/api/client";
import { readClipAppearance } from "@/features/editor/clipAppearance";
import { pictureBrightness } from "@/features/editor/clipFade";
import { readClipWipes } from "@/features/editor/clipWipe";
import type { Film, FilmMoment, Footage } from "@/features/editor/filmExport/film";
import { FilmOverlay } from "@/features/editor/filmExport/FilmOverlay";
import { FilmMedia } from "@/features/editor/filmExport/videoFrames";
import { fetchCubeLut } from "@/features/editor/grade/cubeLut";
import { readPictureGrade, type ClipEffects, type PictureGrade } from "@/features/editor/grade/pictureGrade";
import { PictureGrader } from "@/features/editor/grade/pictureGrader";
import { clipProgress, sampleTransform } from "@/features/editor/keyframes";
import { AnimatedImage } from "@/features/editor/playback/animatedImage";
import { sceneLayersAt, type SceneLayer } from "@/features/editor/playback/sceneModel";
import { paintScene, type ScenePaintLayer } from "@/features/editor/playback/scenePaint";
import { canvasOf } from "@/features/editor/sequenceCanvas";
import { readTransform } from "@/features/editor/TransformOverlay";

/** HTML-in-canvas(Chrome 的新接口,TypeScript 还没有它的类型)。 */
export type LayoutCanvas = HTMLCanvasElement & { requestPaint(): void };
type LayoutContext = CanvasRenderingContext2D & { drawElementImage(element: Element, x: number, y: number): void };

/** 把时间线上的任意一刻画到画布上。画法全是监视器那一套:谁在场、怎么摆、怎么调色、字长什么样。 */
export class FilmPainter {
  readonly context: LayoutContext;
  private readonly overlayRoot: Root;
  readonly assets: Map<string, Asset>;
  private readonly grader = new PictureGrader();
  private readonly grades = new WeakMap<Clip, PictureGrade | null>();
  private readonly media = new Map<string, FilmMedia>();
  private readonly images = new Map<string, Promise<ImageBitmap | AnimatedImage>>();
  private readonly playing = new Set<FilmMedia>();
  private overlayShown = "";

  constructor(readonly film: Film, private readonly canvas: LayoutCanvas, readonly overlay: HTMLElement) {
    const { width, height } = film.output;
    Object.assign(canvas, { width, height });
    for (const element of [canvas, overlay]) Object.assign(element.style, { width: `${width}px`, height: `${height}px` });
    this.context = canvas.getContext("2d", { alpha: false }) as LayoutContext;
    this.context.imageSmoothingQuality = "high";
    //: 画法只看素材的 id 和种类,后端也只给这两项。
    this.assets = new Map(film.assets.map((asset) => [asset.id, asset as Asset]));
    this.overlayRoot = createRoot(overlay);
  }

  async prepare(): Promise<void> {
    const { fonts, luts } = this.film;
    await Promise.all([
      ...fonts.map(async ({ family, url }) => document.fonts.add(await new FontFace(family, `url(${JSON.stringify(url)})`).load())),
      ...Object.entries(luts).map(async ([id, url]) => this.grader.setLut(id, await fetchCubeLut(url))),
    ]);
  }

  /** `frame` 只管胶片颗粒换到哪一张。 */
  async paint(moment: FilmMoment, frame: number): Promise<void> {
    const { sequence, output } = this.film;
    const scene = this.sceneAt(moment);
    const layers = await Promise.all(scene.map((layer) => this.paintLayer(layer, moment)));
    //: 画法用的都是序列像素;成片小一号时整体缩着画,和监视器按窗口大小画是同一回事。
    this.context.setTransform(output.width / sequence.width, 0, 0, output.height / sequence.height, 0, 0);
    paintScene(this.context, layers, { ...canvasOf(sequence), grader: this.grader, frame });
    for (const media of this.playing) {
      if (!media.finishFrame()) this.playing.delete(media);
    }
    this.context.setTransform(1, 0, 0, 1, 0, 0);
    await this.showOverlay(<FilmOverlay sequence={sequence} moment={moment} aiLabels={this.film.aiLabels} catalog={this.film.text} />);
    if (this.overlayShown !== "") this.context.drawElementImage(this.overlay, 0, 0);
  }

  sceneAt(moment: FilmMoment): SceneLayer[] {
    return sceneLayersAt(this.film.sequence.tracks ?? [], this.assets, moment.shown);
  }

  private async paintLayer(layer: SceneLayer, moment: FilmMoment): Promise<ScenePaintLayer> {
    const { clip, asset } = layer;
    const at = Math.max(moment.at, clip.timeline_start);
    const sourceAt = clip.src_in + (at - clip.timeline_start) * (clip.speed || 1);
    const picture = await (asset.kind === "image" ? this.image(clip, sourceAt) : this.frame(clip, sourceAt));
    const { matted } = this.footage(clip);
    const [mw, height] = picture instanceof VideoFrame ? [picture.displayWidth, picture.displayHeight] : [picture.width, picture.height];
    return { img: picture, mw, mh: matted ? height / 2 : height, matted, ...this.look(layer, moment) };
  }

  /** 这一层此刻怎么摆、怎么调色、剪成什么样 —— 除了画面本身。 */
  look({ clip, isBase }: SceneLayer, moment: FilmMoment): Omit<ScenePaintLayer, "img" | "mw" | "mh" | "matted"> {
    const duration = (clip.src_out - clip.src_in) / (clip.speed || 1);
    const at = Math.max(moment.at, clip.timeline_start);
    const elapsed = at - clip.timeline_start;
    return {
      isBase,
      tf: sampleTransform(readTransform(clip.transform), clipProgress(clip, at)),
      grade: this.gradeFor(clip),
      brightness: pictureBrightness(clip.effects, elapsed, duration),
      appearance: readClipAppearance(clip.effects),
      wipe: { wipes: readClipWipes(clip.effects, duration), elapsed, duration },
    };
  }

  /** 成片加载后片段和滤镜目录都固定。只复用静态参数和曲线表,颗粒、淡变和变换仍逐帧取样。 */
  private gradeFor(clip: Clip): PictureGrade | null {
    const known = this.grades.get(clip);
    if (known !== undefined) return known;
    const grade = readPictureGrade((clip.effects ?? {}) as ClipEffects, this.film.looks);
    this.grades.set(clip, grade);
    return grade;
  }

  /** 让浏览器把字排好,可以画了才回来。和上一次一模一样时不用重排。 */
  async showOverlay(content: ReactNode): Promise<void> {
    flushSync(() => this.overlayRoot.render(content));
    if (this.overlay.innerHTML === this.overlayShown) return;
    if (this.overlay.innerHTML !== "") {
      //: 字体要到排版用上它时才开始加载:先排一次版再等。
      void this.overlay.offsetWidth;
      if (document.fonts.status !== "loaded") await document.fonts.ready;
      await this.repainted();
    }
    this.overlayShown = this.overlay.innerHTML;
  }

  private repainted(): Promise<void> {
    return new Promise((resolve) => {
      this.canvas.addEventListener("paint", () => resolve(), { once: true });
      this.canvas.requestPaint();
    });
  }

  /** 一张图;会动的是第 `sec` 秒那一帧。 */
  private async image(clip: Clip, sec: number): Promise<ImageBitmap | VideoFrame> {
    const { url } = this.footage(clip);
    let found = this.images.get(url);
    if (!found) {
      found = fetch(url).then((answer) => answer.blob()).then(async (blob) => (await AnimatedImage.open(blob)) ?? createImageBitmap(blob));
      this.images.set(url, found);
    }
    const opened = await found;
    return opened instanceof AnimatedImage ? opened.frameAt(sec) : opened;
  }

  /** 素材第 `sec` 秒的那一帧。 */
  private frame(clip: Clip, sec: number): Promise<VideoFrame> {
    const { url, startsAt } = this.footage(clip);
    let media = this.media.get(url);
    if (!media) this.media.set(url, (media = new FilmMedia(url)));
    this.playing.add(media);
    return media.frameAt(sec - startsAt);
  }

  private footage(clip: Clip): Footage {
    const found = this.film.footage[clip.id];
    if (!found) throw new Error(`no footage for clip ${clip.id}`);
    return found;
  }
}
