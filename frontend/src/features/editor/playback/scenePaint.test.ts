import { describe, expect, it, vi } from "vitest";

import { DEFAULT_CLIP_APPEARANCE } from "../clipAppearance";
import { BACKGROUND_BLUR_SIGMA, paintScene, type ScenePaintLayer } from "./scenePaint";

function context() {
  return {
    fillRect: vi.fn(), moveTo: vi.fn(), lineTo: vi.fn(), closePath: vi.fn(), stroke: vi.fn(), save: vi.fn(), restore: vi.fn(), translate: vi.fn(), rotate: vi.fn(), scale: vi.fn(),
    drawImage: vi.fn(), beginPath: vi.fn(), rect: vi.fn(), roundRect: vi.fn(), arc: vi.fn(), fill: vi.fn(), clip: vi.fn(),
    globalAlpha: 1, filter: "none", fillStyle: "", shadowColor: "", shadowBlur: 0, shadowOffsetX: 0, shadowOffsetY: 0,
  };
}

/** 画布按 DPR 缩放时的那份假上下文:变换矩阵换成真的,其余照旧只记调用。 */
function scaledContext(scale: number) {
  return Object.assign(context(), {
    getTransform: () => ({ a: scale, b: 0, c: 0, d: scale, e: 0, f: 0 }) as DOMMatrix,
  });
}

const baseLayer = (): ScenePaintLayer => ({
  img: {} as CanvasImageSource,
  mw: 1600,
  mh: 900,
  tf: { scale: 1, x: 0, y: 0, rotation: 0, opacity: 1 },
  filter: "",
  isBase: false,
  appearance: DEFAULT_CLIP_APPEARANCE,
});

describe("paintScene clip appearance", () => {
  it("centre-crops a true circle instead of stretching the video into an ellipse", () => {
    const ctx = context();
    const layer = baseLayer();
    layer.appearance = { ...layer.appearance, mask: { shape: "circle", radius: 0.5, points: [] } };

    paintScene(ctx as unknown as CanvasRenderingContext2D, [layer], { width: 800, height: 450, fillMode: "cover", background: "#000000" });

    expect(ctx.arc).toHaveBeenCalledWith(0, 0, 225, 0, Math.PI * 2);
    expect(ctx.clip).toHaveBeenCalledTimes(1);
    expect(ctx.drawImage).toHaveBeenCalledWith(layer.img, 350, 0, 900, 900, -225, -225, 450, 450);
  });

  it("DPR 缩放画布时阴影按设备像素补偿,视觉尺寸不缩水", () => {
    const ctx = scaledContext(2);
    const layer = baseLayer();
    layer.appearance = {
      ...layer.appearance,
      mask: { shape: "rounded", radius: 0.2, points: [] },
      shadow: { enabled: true, color: "#000000", opacity: 0.5, blur: 20, offsetX: 5, offsetY: 7 },
    };
    ctx.fill.mockImplementationOnce(() => {
      expect(ctx.shadowBlur).toBe(40);
      expect(ctx.shadowOffsetY).toBe(14);
    });

    paintScene(ctx as unknown as CanvasRenderingContext2D, [layer], { width: 800, height: 450, fillMode: "cover", background: "#000000" });

    expect(ctx.fill).toHaveBeenCalledTimes(1);
  });

  it("模糊背景:预览按设备像素放大 σ,和导出同一个常量", () => {
    //: canvas 的 filter 以设备像素计,而画布按 DPR 放大 —— 不乘缩放,Retina 上的预览会比成片
    //: 清楚一档(导出那边是 gblur=sigma=BACKGROUND_BLUR_SIGMA,单位是输出画幅像素)。
    const ctx = scaledContext(2);
    let backdropFilter = "";
    ctx.drawImage.mockImplementationOnce(() => {
      backdropFilter = ctx.filter;
    });
    const layer = { ...baseLayer(), isBase: true };

    paintScene(ctx as unknown as CanvasRenderingContext2D, [layer], { width: 800, height: 450, fillMode: "blur", background: "#000000" });

    expect(backdropFilter).toBe(`blur(${BACKGROUND_BLUR_SIGMA * 2}px)`);
  });

  it("draws a shadow behind the masked shape", () => {
    const ctx = context();
    const layer = baseLayer();
    layer.appearance = {
      ...layer.appearance,
      mask: { shape: "rounded", radius: 0.2, points: [] },
      shadow: { enabled: true, color: "#123456", opacity: 0.6, blur: 20, offsetX: 5, offsetY: 7 },
    };
    let offsetX = 0;
    ctx.fill.mockImplementationOnce(() => {
      expect(ctx.shadowColor).toBe("rgba(18, 52, 86, 0.6)");
      expect(ctx.shadowBlur).toBe(20);
      expect(ctx.shadowOffsetY).toBe(7);
      offsetX = ctx.shadowOffsetX;
    });

    paintScene(ctx as unknown as CanvasRenderingContext2D, [layer], { width: 800, height: 450, fillMode: "cover", background: "#000000" });

    expect(ctx.roundRect).toHaveBeenCalled();
    expect(ctx.fill).toHaveBeenCalledTimes(1);
    // 剪影挪到了画布外面(第一次 translate),横向偏移把影子补回来:落在媒体(第二次 translate)右边 5 像素。
    // 跟着变换矩阵量的对账见 clipShadow.parity.test.ts。
    const [[silhouetteX], [mediaX]] = ctx.translate.mock.calls as Array<[number, number]>;
    expect(silhouetteX + offsetX - mediaX).toBe(5);
  });
});

describe("自由元素的尺寸不跟着素材比例走", () => {
  // 导出那边是 `scale=W:H:force_original_aspect_ratio=increase,crop=W:H` —— **铺满再裁到画幅**,
  // 于是带蒙版/阴影的元素就是 W×H,和素材自身的宽高比无关。预览此前只铺满、不裁,拿的是
  // min(dw,dh);素材比例和画幅一致时两者相等(上面那条用例正是 1600×900 进 800×450),
  // 一旦不一致就分叉 —— 竖素材进横画幅差 1.78 倍,成片里的圆明显比预览小一圈。
  const portraitIntoLandscape = () => {
    const layer = baseLayer();
    layer.mw = 1080;
    layer.mh = 1920;
    return layer;
  };

  it("圆形蒙版的直径来自画幅的短边,不是素材铺满之后的短边", () => {
    const ctx = context();
    const layer = portraitIntoLandscape();
    layer.appearance = { ...layer.appearance, mask: { shape: "circle", radius: 0.5, points: [] } };

    paintScene(ctx as unknown as CanvasRenderingContext2D, [layer], { width: 1920, height: 1080, fillMode: "cover", background: "#000000" });

    // 画幅短边 1080 → 半径 540。按旧算法是 min(1920, 3413)=1920 → 半径 960。
    expect(ctx.arc).toHaveBeenCalledWith(0, 0, 540, 0, Math.PI * 2);
    // **圆里装多少源**也要对得上。导出是两次连续裁剪:源 →(铺满到 W×H 并裁)→(再中心裁成
    // min(W,H) 的正方)。换回源坐标就是 min(W,H)/铺满系数 = 1080/1.7778 = 607.5,居中。
    // 取源的中心正方 min(mw,mh)=1080 会**多取 1.78 倍**,于是圆里的内容被缩小同样的倍数。
    expect(ctx.drawImage).toHaveBeenCalledWith(layer.img, 236.25, 656.25, 607.5, 607.5, -540, -540, 1080, 1080);
  });

  it("只有阴影时保持素材自己的宽高比:加个投影不裁掉任何画面", () => {
    const ctx = context();
    const layer = portraitIntoLandscape();
    layer.appearance = {
      ...layer.appearance,
      mask: { shape: "none", radius: 0, points: [] },
      shadow: { enabled: true, color: "#000000", opacity: 0.5, blur: 10, offsetX: 0, offsetY: 0 },
    };

    paintScene(ctx as unknown as CanvasRenderingContext2D, [layer], { width: 1920, height: 1080, fillMode: "cover", background: "#000000" });

    // 整张竖图都在,铺满画幅宽 → 1920×3413.3。
    const [, x, y, w, h] = ctx.drawImage.mock.calls.at(-1) as [unknown, number, number, number, number];
    expect([x, y, w, h].map(Math.round)).toEqual([-960, -1707, 1920, 3413]);
  });

  it("没有蒙版也没有阴影的基础层不受影响 —— 它走的是画幅填充模式那条路", () => {
    const ctx = context();
    const layer = portraitIntoLandscape();
    layer.isBase = true;

    paintScene(ctx as unknown as CanvasRenderingContext2D, [layer], { width: 1920, height: 1080, fillMode: "cover", background: "#000000" });

    // 基础层照旧把整张源铺满画幅(溢出的部分由画布自己裁掉),不走中心裁那条。
    const [img, x, y, w, h] = ctx.drawImage.mock.calls[0] as [unknown, number, number, number, number];
    expect(img).toBe(layer.img);
    expect(x).toBe(-960);
    expect(w).toBe(1920);
    expect(h).toBeCloseTo(3413.333, 2);
    expect(y).toBeCloseTo(-1706.667, 2);
  });
});

describe("画面淡变", () => {
  it("只调暗画面,排在调色之后;底图的模糊铺底跟着一起暗", () => {
    const ctx = context();
    const filters: string[] = [];
    ctx.drawImage.mockImplementation(() => filters.push(ctx.filter));
    const layer: ScenePaintLayer = { ...baseLayer(), mw: 900, mh: 1600, filter: "saturate(1.2)", isBase: true, brightness: 0.4 };

    paintScene(ctx as unknown as CanvasRenderingContext2D, [layer], { width: 1600, height: 900, fillMode: "blur", background: "#000000" });

    expect(filters).toEqual([`blur(${BACKGROUND_BLUR_SIGMA}px) brightness(0.4)`, "saturate(1.2) brightness(0.4)"]);
  });
});
