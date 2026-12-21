/**
 * 花字描边。画的是 DOM(TextLook):描边单独一层垫在下面(`-webkit-text-stroke`,线宽是外圈的两倍),填充层盖在上面,
 * 描边向内的那一半被字本身盖回去,只剩字外一圈 —— 描边盖在字上面的话,细笔画字体(霞鹜文楷)的白芯几乎被吃光。
 *
 * 线宽写成 cqw(随预览缩放),这里在画幅原生宽度上解析回像素再和用例比。
 */
import { describe, expect, it } from "vitest";

import corpus from "@/features/editor/cases/textStroke.json";
import { DEFAULT_TEXT_STYLE, outerStrokePx, TEXT_STROKE_MAX_OUTER_RATIO, textLookCss } from "@/features/editor/textStyle";

const FRAME_W = 1920;

/** `12.5cqw` → 在画幅原生宽度上的像素(浏览器会做的那件事)。 */
function cqwToPx(value: unknown): number {
  const m = /^(-?[\d.e-]+)cqw$/.exec(String(value ?? ""));
  if (!m) throw new Error(`描边线宽不是 cqw:${String(value)}`);
  return (Number(m[1]) / 100) * FRAME_W;
}

describe("花字描边", () => {
  it("封顶比例与用例一致", () => {
    expect(TEXT_STROKE_MAX_OUTER_RATIO).toBe(corpus.max_outer_ratio);
  });

  for (const c of corpus.cases) {
    it(`${c.name}:外圈宽度`, () => {
      expect(outerStrokePx({ ...DEFAULT_TEXT_STYLE, ...c.style })).toBeCloseTo(c.expected.outer_px, 6);
    });

    it(`${c.name}:描边垫在填充下面,线宽 = 外圈 × 2`, () => {
      const css = textLookCss({ ...DEFAULT_TEXT_STYLE, ...c.style }, FRAME_W);
      expect(css.fill.WebkitTextStrokeWidth).toBeUndefined();
      if (c.expected.css_stroke_width_px === 0) {
        expect(css.under?.WebkitTextStrokeWidth).toBeUndefined();
        return;
      }
      expect(css.under?.position).toBe("absolute");
      expect(css.fill.position).toBe("relative"); // 填充层排在后面、盖在描边层上
      expect(cqwToPx(css.under?.WebkitTextStrokeWidth)).toBeCloseTo(c.expected.css_stroke_width_px, 6);
    });
  }
});
