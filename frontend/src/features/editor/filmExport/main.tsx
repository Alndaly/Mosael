// 画成片的那张页(frontend/film-export.html,ADR 0132):后端用无头 Chromium 打开它,交给它一条时间线,它用**监视器的画法**
// 一帧帧画出来发回去编码。画面只有这一份实现,ffmpeg 只管解不开的格式、混音和编码。
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "lxgw-wenkai-screen-webfont/lxgwwenkaigbscreen.css";
import "@/design/tokens.css";
import "@/app/styles.css";
import "./filmExport.css";

import { momentAt, momentOfFrame, type Film } from "@/features/editor/filmExport/film";
import { dataUrl, FilmMeasurer, type FilmLayout, type MediaSizes } from "@/features/editor/filmExport/filmMeasure";
import { FilmPainter, type LayoutCanvas } from "@/features/editor/filmExport/filmPainter";
import { chooseEncoding, openSink, type FrameEncoding } from "@/features/editor/filmExport/frameEncoder";

declare global {
  interface Window {
    mosaelFilm?: {
      /** 这几种画面编码里,这个浏览器解得开的。 */
      decodable(codecs: string[]): Promise<string[]>;
      /** `render` 会发来什么:接在另一头的 ffmpeg 要先知道。 */
      frameFormat(quantizer: number | null): Promise<FrameEncoding["format"]>;
      load(film: Film): Promise<void>;
      /** 画 [first, last) 这些帧,发到 `sink`。 */
      render(first: number, last: number, sink: string): Promise<void>;
      /** 这一刻的画面,JPEG 或 PNG 的 data URL。 */
      still(at: number, type: string): Promise<string>;
      /** 这几个时刻画面上的每一块落在哪儿。 */
      measure(times: number[], sizes: MediaSizes): Promise<FilmLayout>;
    };
  }
}

/** 一帧最多画这么久(毫秒)。浏览器的解码器偶尔会再也不出画面,那时要报错,不能让导出永远停在那儿。 */
const FRAME_DEADLINE = 60_000;

const canvas = document.getElementById("film") as LayoutCanvas;
let painter: FilmPainter;
let measurer: FilmMeasurer;
let encoding: FrameEncoding;

window.mosaelFilm = {
  async decodable(codecs) {
    const answers = await Promise.all(codecs.map((codec) => VideoDecoder.isConfigSupported({ codec, codedWidth: 1920, codedHeight: 1080 })));
    return codecs.filter((_, index) => answers[index].supported);
  },
  async frameFormat(quantizer) {
    encoding = await chooseEncoding(painter.film.output, quantizer);
    return encoding.format;
  },
  async load(film) {
    painter = new FilmPainter(film, canvas, document.getElementById("overlay")!);
    measurer = new FilmMeasurer(painter);
    await painter.prepare();
  },
  async render(first, last, address) {
    const { fps } = painter.film.output;
    const sink = openSink(canvas, fps, address, encoding);
    for (let frame = first; frame < last; frame += 1) {
      await inTime(painter.paint(momentOfFrame(frame, fps), frame), frame);
      await sink.add(frame - first);
    }
    await sink.finish();
  },
  async still(at, type) {
    await painter.paint(momentAt(at), Math.floor(at * painter.film.output.fps));
    return dataUrl(await new Promise<Blob>((resolve, reject) => canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("no picture"))), type, 0.95)));
  },
  measure: (times, sizes) => measurer.measure(times, sizes),
};

async function inTime(painting: Promise<void>, frame: number): Promise<void> {
  let timer = 0;
  const late = new Promise<never>((_, reject) => {
    timer = window.setTimeout(() => reject(new Error(`frame ${frame} was still not drawn after ${FRAME_DEADLINE / 1000} s`)), FRAME_DEADLINE);
  });
  try {
    await Promise.race([painting, late]);
  } finally {
    window.clearTimeout(timer);
  }
}
