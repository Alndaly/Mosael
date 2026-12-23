import { afterEach, expect, it, vi } from "vitest";

import { UNTOUCHED } from "./pictureGrade";
import { PictureGrader } from "./pictureGrader";

afterEach(() => vi.unstubAllGlobals());

it("同一张解码画面只上传一次，逐层照常绘制，可变画布、换帧和重建上下文要重新上传", () => {
  const upload = vi.fn();
  const draw = vi.fn();
  const lost = vi.fn(() => false);
  const gl = new Proxy<Record<string, unknown>>({
    isContextLost: lost, getShaderParameter: () => true, texImage2D: upload, drawArrays: draw,
  }, { get: (target, name: string) => target[name] ?? (() => {}) });
  vi.stubGlobal("OffscreenCanvas", class {
    constructor(public width: number, public height: number) {}
    getContext() { return gl; }
  });
  vi.stubGlobal("VideoFrame", class {
    constructor(_canvas: OffscreenCanvas, readonly init: VideoFrameInit) {}
  });

  const size = { width: 320, height: 180 };
  const canvas = new OffscreenCanvas(size.width, size.height);
  const first = new VideoFrame(canvas, { timestamp: 0 });
  const second = new VideoFrame(canvas, { timestamp: 1 });
  const grader = new PictureGrader();
  for (const [frame, image] of [first, first, second, canvas, canvas, second].entries()) {
    grader.apply(image, size, UNTOUCHED, { laidOut: size, vignetteOver: size, frame });
  }
  lost.mockReturnValueOnce(true);
  grader.apply(second, size, UNTOUCHED, { laidOut: size, vignetteOver: size, frame: 6 });

  // texImage2D 的六参数形式是上传画面,九参数形式是上传曲线表。
  const images = upload.mock.calls.filter((args) => args.length === 6).map((args) => args[5]);
  expect(images).toEqual([first, second, canvas, canvas, second, second]);
  expect(draw).toHaveBeenCalledTimes(7);

  // 没有 WebCodecs 的浏览器也能渲染静态滤镜缩略图。
  vi.stubGlobal("VideoFrame", undefined);
  grader.apply(canvas, size, UNTOUCHED, { laidOut: size, vignetteOver: size, frame: 0 });
  expect(draw).toHaveBeenCalledTimes(8);
});
