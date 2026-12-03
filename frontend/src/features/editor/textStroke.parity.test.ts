/**
 * 花字描边契约的前端一侧:跑 contracts/text-stroke-cases.json。
 *
 * 后端 `backend/tests/test_text_stroke_parity.py` 跑**同一份文件**,并且真渲导出 PNG 与 libass
 * 两条路径量像素(字芯在不在、外轮廓动没动、两条路径外圈一样不一样宽)。
 *
 * 预览这一侧画的是 DOM(TextLook):描边单独一层垫在下面(`-webkit-text-stroke`,线宽是外圈的两倍),
 * 填充层盖在上面,描边向内的那一半被字本身盖回去,只剩字外一圈。修复前描边居中盖在字上面,细笔画字体
 * (霞鹜文楷)的白芯几乎被吃光。导出 PNG 用的是同一个组件(text-raster.html),于是两边一起对。
 *
 * 线宽写成 cqw(随预览缩放),这里在画幅原生宽度上解析回像素再和语料比。
 */
import { describe, expect, it } from "vitest";

import contract from "../../../../contracts/text-stroke-cases.json";
import { DEFAULT_TEXT_STYLE, outerStrokePx, TEXT_STROKE_MAX_OUTER_RATIO, textLookCss } from "@/features/editor/textStyle";

const FRAME_W = 1920;

/** `12.5cqw` → 在画幅原生宽度上的像素(浏览器会做的那件事)。 */
function cqwToPx(value: unknown): number {
  const m = /^(-?[\d.e-]+)cqw$/.exec(String(value ?? ""));
  if (!m) throw new Error(`描边线宽不是 cqw:${String(value)}`);
  return (Number(m[1]) / 100) * FRAME_W;
}

describe("花字描边契约", () => {
  it("语料在,且带版本号 —— 找不到就静默跳过是最坏的结果", () => {
    expect(contract.contract).toBe("text-stroke");
    expect(typeof contract.version).toBe("number");
    expect(contract.cases.length).toBeGreaterThan(0);
  });

  it("封顶比例与语料一致", () => {
    expect(TEXT_STROKE_MAX_OUTER_RATIO).toBe(contract.max_outer_ratio);
  });

  for (const c of contract.cases) {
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
