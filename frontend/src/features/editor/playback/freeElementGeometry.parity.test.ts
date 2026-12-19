/**
 * 自由元素(带蒙版/阴影的片段)的几何:预览和导出必须算出同一块。
 *
 * 这条对账语料是**两侧共用**的一份(contracts/clip-free-element-geometry.json),后端
 * tests/test_free_element_geometry_parity.py 跑同一份。各写一遍的结果已经见过两次:
 * 先是圆的大小差 1.78 倍,修好大小之后圆里的**内容**又差 1.78 倍 —— 两次都要等到看成片才发现,
 * 而单元测试的素材恰好和画幅同比例(那一档两种写法都对),所以一次都没拦住。
 */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it, vi } from "vitest";

import { DEFAULT_CLIP_APPEARANCE, type ClipAppearance } from "../clipAppearance";
import { paintScene, type ScenePaintLayer } from "./scenePaint";

const path = fileURLToPath(new URL("../../../../../contracts/clip-free-element-geometry.json", import.meta.url));
const contract = JSON.parse(readFileSync(path, "utf8")) as {
  contract: string;
  version: number;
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
/** 语料里的 style → 一份这样的外观(后端 test_free_element_geometry_parity._STYLES 同义)。 */
const STYLES: Record<(typeof contract.cases)[number]["style"], ClipAppearance> = {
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

describe("自由元素几何 · 前后端共用语料", () => {
  it("语料在,且带版本", () => {
    expect(contract.contract).toBe("clip-free-element-geometry");
    expect(contract.version).toBe(3);
    expect(contract.cases.length).toBeGreaterThan(0);
  });

  for (const one of contract.cases) {
    it(one.name, () => {
      const ctx = context();
      const layer: ScenePaintLayer = {
        img: {} as CanvasImageSource,
        mw: one.source.width,
        mh: one.source.height,
        tf: { scale: 1, x: 0, y: 0, rotation: 0, opacity: 1 },
        filter: "",
        isBase: false,
        appearance: STYLES[one.style],
      };

      paintScene(ctx as unknown as CanvasRenderingContext2D, [layer], {
        width: one.frame.width, height: one.frame.height, fillMode: "cover", background: "#000000",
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
