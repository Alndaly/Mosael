import type { Clip } from "@/api/client";
import { clipEnd } from "@/domain/timeline/geometry";
import { momentAt, type FilmMoment } from "@/features/editor/filmExport/film";
import { FilmOverlay } from "@/features/editor/filmExport/FilmOverlay";
import type { FilmPainter } from "@/features/editor/filmExport/filmPainter";
import { stackedSubtitleText, textLayers } from "@/features/editor/playback/textLayers";
import { layerFrame } from "@/features/editor/playback/scenePaint";
import { canvasOf } from "@/features/editor/sequenceCanvas";
import { readSubtitleStyle, subtitleLayout, subtitleLook } from "@/features/editor/subtitleStyle";
import { TextLook } from "@/features/editor/TextLook";
import { emphasisVisibleText, readTextStyle, type TextLayout, type TextStyle } from "@/features/editor/textStyle";

/** 画幅里的一块,成片像素:左、上、右、下。 */
type Box = [number, number, number, number];

/** 画面上的一块实际落在哪儿。后端据此说版面哪里不对劲(media/frame_layout)。 */
export type MeasuredElement = {
  kind: "picture" | "title" | "subtitle";
  clip_id: string;
  /** 画面用的是哪份素材;字没有。 */
  asset_id: string;
  box: Box;
  /** 观众看得见的那一截:有底框是整块,没有就是笔画的外接框。 */
  visible: Box;
  opacity: number;
  text: string;
  align: string;
  /** 这一刻字画出来多大。 */
  text_px: number;
  /** 字直接压在画面上(没有底框、没有描边)时是字色(渐变取起点),不然是空串。 */
  bare_color: string;
  /** 笔画的形状:`inks` 里的第几张;看不出来(歪着、正淡入)是 null。 */
  ink: number | null;
  /** 素材的一个像素画成几个。 */
  zoom: number;
  masked: boolean;
  /** 加了投影或描边。 */
  outlined: boolean;
};

export type FilmLayout = {
  /** 每个要量的时刻一组,从下到上。 */
  moments: MeasuredElement[][];
  /** 用到的笔画,PNG 的 data URL,和字没缩放时的框一样大,白的是字芯。 */
  inks: string[];
};

/** 素材 id → 看上去多大(像素,旋转过的已经转正)。 */
export type MediaSizes = Record<string, [width: number, height: number]>;

/** 一种字排出来的框里,笔画占着哪一截(0..1),和它是 `inks` 的第几张。 */
type Strokes = { part: Box; ink: number };

const WHOLE: Box = [0, 0, 1, 1];

/** 量每一块的位置和大小。片子要按序列原尺寸装进来(`film.output` 和序列一样大),量出来的才是序列像素。 */
export class FilmMeasurer {
  private readonly inks: string[] = [];
  private readonly strokes = new Map<string, Strokes>();

  constructor(private readonly painter: FilmPainter) {}

  /** 只量摆在哪儿,不取画面:`sizes` 里没有的素材(读不了)不算。 */
  async measure(times: number[], sizes: MediaSizes): Promise<FilmLayout> {
    const moments: MeasuredElement[][] = [];
    for (const at of times) moments.push([...this.pictures(momentAt(at), sizes), ...(await this.texts(momentAt(at)))]);
    return { moments, inks: this.inks };
  }

  private pictures(moment: FilmMoment, sizes: MediaSizes): MeasuredElement[] {
    const { sequence } = this.painter.film;
    return this.painter.sceneAt(moment).filter((layer) => layer.asset.id in sizes).map((layer): MeasuredElement => {
      const { isBase, appearance, tf } = this.painter.look(layer, moment);
      const [mw, mh] = sizes[layer.asset.id];
      const { drawn, zoom } = layerFrame({ mw, mh, isBase, appearance }, canvasOf(sequence));
      const place = new DOMMatrix()
        .translate((0.5 + tf.x * 0.5) * sequence.width, (0.5 + tf.y * 0.5) * sequence.height)
        .rotate(tf.rotation).scale(tf.scale).translate(-drawn.width / 2, -drawn.height / 2);
      const outline = appearance.mask.shape === "polygon" ? appearance.mask.points : [[0, 0], [1, 0], [1, 1], [0, 1]];
      const corners = outline.map(([x, y]) => place.transformPoint(new DOMPoint(x * drawn.width, y * drawn.height)));
      const [xs, ys] = [corners.map((one) => one.x), corners.map((one) => one.y)];
      const box: Box = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
      return {
        kind: "picture", clip_id: layer.clip.id, asset_id: layer.asset.id, box, visible: box, opacity: tf.opacity, zoom: zoom * tf.scale,
        masked: appearance.mask.shape !== "none", outlined: appearance.border.enabled || appearance.shadow.enabled,
        text: "", align: "", text_px: 0, bare_color: "", ink: null,
      };
    });
  }

  private async texts(moment: FilmMoment): Promise<MeasuredElement[]> {
    const { painter } = this;
    const { sequence, text: catalog } = painter.film;
    const { titles, subtitles, subtitleLanes } = textLayers(sequence.tracks ?? []);
    const present = (clip: Clip) => clip.timeline_start <= moment.shown && moment.shown < clipEnd(clip);
    const showing: Array<{ clipId: string; text: string; style: TextStyle; layout?: TextLayout }> = titles.filter(present).map((clip) => (
      { clipId: clip.id, text: clip.text_override ?? "", style: readTextStyle((clip.effects as { text_style?: unknown } | undefined)?.text_style) }
    ));
    const subtitle = stackedSubtitleText(subtitles.filter(present), subtitleLanes);
    if (subtitle) {
      showing.unshift({
        clipId: "", text: subtitle, style: subtitleLook(readSubtitleStyle(sequence.subtitle_style as Record<string, unknown>)), layout: subtitleLayout(sequence.width),
      });
    }
    if (showing.length === 0) return [];
    const strokes: Strokes[] = [];
    for (const one of showing) strokes.push(await this.strokesOf(one.text, one.style, one.layout));

    await painter.showOverlay(<FilmOverlay sequence={sequence} moment={moment} aiLabels={[]} catalog={catalog} />);
    return showing.map(({ clipId, text, style }, index) => {
      const element = painter.overlay.querySelector<HTMLElement>(`[data-film-text="${clipId}"]`)!;
      const shown = getComputedStyle(element);
      const { a, b } = new DOMMatrix(shown.transform);
      const opacity = Number(shown.opacity);
      const bare = !style.box && style.stroke_width <= 0;
      return {
        kind: clipId ? "title" : "subtitle", clip_id: clipId, asset_id: "", opacity,
        box: partOf(element, WHOLE), visible: partOf(element, style.box ? WHOLE : strokes[index].part),
        text: emphasisVisibleText(text), align: style.align, text_px: style.font_size * Math.hypot(a, b),
        bare_color: bare ? (style.gradient?.from ?? style.color) : "", ink: bare && Math.abs(b) < 1e-6 && opacity > 0.9 ? strokes[index].ink : null,
        zoom: 0, masked: false, outlined: false,
      };
    });
  }

  /** 整句排出来(不带投影、底框)画一遍,看笔画落在框里的哪一截。一种字只画一次。 */
  private async strokesOf(text: string, style: TextStyle, layout: TextLayout | undefined): Promise<Strokes> {
    const key = JSON.stringify([text, style, layout]);
    const known = this.strokes.get(key);
    if (known) return known;
    const { painter } = this;
    const { width: canvasWidth, height: canvasHeight } = painter.film.output;
    const plain: TextStyle = {
      ...style, color: "#ffffff", emphasis_color: "#ffffff", gradient: null, stroke_width: 0, shadow: 0, box: style.box && { ...style.box, opacity: 0 },
    };
    await painter.showOverlay(
      <TextLook data-film-ink="" style={plain} frameWidth={painter.film.sequence.width} text={text} layout={layout} containerStyle={{ position: "absolute", left: 0, top: 0 }} />,
    );
    const element = painter.overlay.querySelector<HTMLElement>("[data-film-ink]")!;
    const { width, height } = element.getBoundingClientRect();
    const size = { width: Math.max(1, Math.round(width)), height: Math.max(1, Math.round(height)) };
    const { context } = painter;
    context.fillStyle = "#000000";
    context.fillRect(0, 0, canvasWidth, canvasHeight);
    context.drawElementImage(painter.overlay, 0, 0);
    const pixels = context.getImageData(0, 0, size.width, size.height);
    const part = keepStrokes(pixels);
    const canvas = new OffscreenCanvas(size.width, size.height);
    canvas.getContext("2d")!.putImageData(pixels, 0, 0);
    this.inks.push(await dataUrl(await canvas.convertToBlob({ type: "image/png" })));
    const found: Strokes = { part, ink: this.inks.length - 1 };
    this.strokes.set(key, found);
    return found;
  }
}

/** `element` 里 `part` 那一截(0..1)在画幅上的外接框。放一个占着那一截的空元素进去,由浏览器把缩放、旋转都算上。 */
function partOf(element: HTMLElement, part: Box): Box {
  const marker = document.createElement("i");
  const [left, top, right, bottom] = part.map((one) => one * 100);
  marker.style.cssText = `position:absolute;visibility:hidden;left:${left}%;top:${top}%;width:${right - left}%;height:${bottom - top}%`;
  element.append(marker);
  const box = marker.getBoundingClientRect();
  marker.remove();
  return [box.left, box.top, box.right, box.bottom];
}

/** 只留字芯(白),其余涂黑;回笔画占着哪一截(一笔都没有就是整块)。 */
function keepStrokes({ data, width, height }: ImageData): Box {
  let [left, top, right, bottom] = [width, height, 0, 0];
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      const at = (y * width + x) * 4;
      const level = data[at] > 240 ? 255 : 0;
      data.fill(level, at, at + 3);
      if (!level) continue;
      left = Math.min(left, x);
      right = Math.max(right, x + 1);
      top = Math.min(top, y);
      bottom = Math.max(bottom, y + 1);
    }
  }
  return right > left ? [left / width, top / height, right / width, bottom / height] : WHOLE;
}

export function dataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as string);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}
