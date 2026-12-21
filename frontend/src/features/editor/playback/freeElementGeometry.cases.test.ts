/**
 * 自由元素(带蒙版 / 描边 / 阴影的片段)的几何。用例里的素材故意和画幅不同比例:同比例的那一档,写错的算法也全对 ——
 * 圆的大小、圆里的内容各错过一次 1.78 倍,都是等到看成片才发现的。
 */
import { describe, expect, it, vi } from "vitest";

import cases from "@/features/editor/cases/freeElementGeometry.json";
import { DEFAULT_CLIP_APPEARANCE, type ClipAppearance } from "../clipAppearance";
import { paintScene, type ScenePaintLayer } from "./scenePaint";

/** 不调色的画面用不着着色器,也没有颗粒。 */
const FLAT = { grader: { apply: () => { throw new Error("这一层没有调色"); } }, frame: 0 };

const corpus = cases as {
  cases: Array<{
    name: string;
    source: { width: number; height: number };
    frame: { width: number; height: number };
    style: "circle" | "rounded" | "shadow" | "polygon" | "border";
    expected: {
      element: { width: number; height: number };
      source_rect: { x: number; y: number; width: number; height: number };
    };
  }>;
};

const shadow = { ...DEFAULT_CLIP_APPEARANCE.shadow, enabled: true };
/** 用例里的 style → 一份这样的外观。 */
const STYLES: Record<(typeof corpus.cases)[number]["style"], ClipAppearance> = {
  circle: { ...DEFAULT_CLIP_APPEARANCE, mask: { shape: "circle", radius: 0.5, points: [] } },
  rounded: { ...DEFAULT_CLIP_APPEARANCE, shadow, mask: { shape: "rounded", radius: 0.1, points: [] } },
  shadow: { ...DEFAULT_CLIP_APPEARANCE, shadow },
  polygon: { ...DEFAULT_CLIP_APPEARANCE, shadow, mask: { shape: "polygon", radius: 0, points: [[0.1, 0], [1, 0], [0.9, 1]] } },
  border: { ...DEFAULT_CLIP_APPEARANCE, border: { enabled: true, color: "#ffffff", width: 8 } },
};

function context() {
  return {
    fillRect: vi.fn(), moveTo: vi.fn(), lineTo: vi.fn(), closePath: vi.fn(), stroke: vi.fn(), save: vi.fn(), restore: vi.fn(), translate: vi.fn(), rotate: vi.fn(), scale: vi.fn(),
    drawImage: vi.fn(), beginPath: vi.fn(), rect: vi.fn(), roundRect: vi.fn(), arc: vi.fn(), fill: vi.fn(), clip: vi.fn(),
    globalAlpha: 1, filter: "none", fillStyle: "", shadowColor: "", shadowBlur: 0, shadowOffsetX: 0, shadowOffsetY: 0,
  };
}

describe("自由元素几何", () => {
  for (const one of corpus.cases) {
    it(one.name, () => {
      const ctx = context();
      const layer: ScenePaintLayer = {
        img: {} as CanvasImageSource,
        mw: one.source.width,
        mh: one.source.height,
        tf: { scale: 1, x: 0, y: 0, rotation: 0, opacity: 1 },
        grade: null,
        isBase: false,
        appearance: STYLES[one.style],
      };

      paintScene(ctx as unknown as CanvasRenderingContext2D, [layer], {
        width: one.frame.width, height: one.frame.height, fillMode: "cover", background: "#000000", ...FLAT,
      });

      // 阴影那一档会先画一次剪影(fill),真正的媒体绘制是最后一次 drawImage。
      // 不裁源的那几种(圆以外都是)用五个参数的画法:源就是整张素材。
      const args = ctx.drawImage.mock.calls.at(-1)!.slice(1) as number[];
      const [sx, sy, sw, sh, dx, dy, dw, dh] = args.length === 8 ? args : [0, 0, one.source.width, one.source.height, ...args];
      const want = one.expected;
      expect({ sx, sy, sw, sh }).toEqual({
        sx: want.source_rect.x, sy: want.source_rect.y, sw: want.source_rect.width, sh: want.source_rect.height,
      });
      expect(dw).toBeCloseTo(want.element.width, 5);
      expect(dh).toBeCloseTo(want.element.height, 5);
      // 元素以中心为原点绘制 —— transform 的平移/旋转/缩放都绕中心。
      expect(dx).toBeCloseTo(-want.element.width / 2, 5);
      expect(dy).toBeCloseTo(-want.element.height / 2, 5);
    });
  }
});
