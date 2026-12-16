import { describe, expect, it } from "vitest";

import { applyTextPreset, DEFAULT_TEXT_STYLE, emphasisSegments, emphasisVisibleText, fitFontSize, outerStrokePx, readTextStyle, strokeSliderMax, textLookCss, textPlacementCss } from "@/features/editor/textStyle";
import type { Transform } from "@/features/editor/TransformOverlay";

const tf = (over: Partial<Transform> = {}): Transform => ({ scale: 1, x: 0, y: 0, rotation: 0, opacity: 1, ...over });

describe("readTextStyle", () => {
  it("falls back to defaults when empty", () => {
    expect(readTextStyle(undefined)).toEqual(DEFAULT_TEXT_STYLE);
    expect(readTextStyle({})).toEqual(DEFAULT_TEXT_STYLE);
  });

  it("clamps numbers and rejects bad colors / aligns", () => {
    const st = readTextStyle({ font_size: 9999, stroke_width: 999, color: "nope", align: "sideways" });
    expect(st.font_size).toBe(800);
    expect(st.stroke_width).toBe(40);
    expect(st.color).toBe("#ffffff");
    expect(st.align).toBe("center");
  });

  it("keeps valid values", () => {
    const st = readTextStyle({ color: "#ff0066", stroke_color: "#101010", stroke_width: 3, bold: false, italic: true, align: "left" });
    expect(st.color).toBe("#ff0066");
    expect(st.stroke_color).toBe("#101010");
    expect(st.stroke_width).toBe(3);
    expect(st.bold).toBe(false);
    expect(st.italic).toBe(true);
    expect(st.align).toBe("left");
  });

  it("reads gradient / box only when their colors are valid", () => {
    expect(readTextStyle({ gradient: { from: "#ff0000", to: "#0000ff", angle: 720 } }).gradient).toEqual({ from: "#ff0000", to: "#0000ff", angle: 360 });
    expect(readTextStyle({ gradient: { from: "red", to: "#0000ff" } }).gradient).toBeNull();
    expect(readTextStyle({ box: { color: "#000000", opacity: 2 } }).box).toEqual({ color: "#000000", opacity: 1, radius: 0.2, padding_x: 0.3, padding_y: 0.15 });
  });

  it("keeps font_id for uploaded fonts", () => {
    expect(readTextStyle({ font_id: "f123" }).font_id).toBe("f123");
    expect(readTextStyle({}).font_id).toBe("");
  });

  it("reads typography layout fields only when present", () => {
    const st = readTextStyle({ line_height: 1.6, max_width: 0.75, auto_shrink: true });
    expect(st).toMatchObject({ line_height: 1.6, max_width: 0.75, auto_shrink: true });
    expect(readTextStyle({})).not.toHaveProperty("line_height");
  });
});

describe("重点词(ADR 0117 §6)", () => {
  it("只切出重点段,标记本身不进可见文字", () => {
    expect(emphasisSegments("今天**真的**很好")).toEqual([
      { text: "今天", emphasis: false },
      { text: "真的", emphasis: true },
      { text: "很好", emphasis: false },
    ]);
    expect(emphasisVisibleText("今天**真的**很好")).toBe("今天真的很好");
  });

  it("没有配对的 ** 和空的 **** 按普通文字留着", () => {
    expect(emphasisSegments("2**3=6")).toEqual([{ text: "2**3=6", emphasis: false }]);
    expect(emphasisSegments("****")).toEqual([{ text: "****", emphasis: false }]);
    expect(emphasisVisibleText("****")).toBe("****");
  });

  it("连续的几段重点都认(相邻同色段并成一段)", () => {
    expect(emphasisSegments("**一****二**")).toEqual([{ text: "一二", emphasis: true }]);
  });
});

describe("textPlacementCss", () => {
  it("centers on transform position (matches backend \\pos)", () => {
    expect(textPlacementCss(tf())).toMatchObject({ left: "50%", top: "50%" });
    expect(textPlacementCss(tf({ x: 1 })).left).toBe("100%");
    expect(textPlacementCss(tf({ x: -1 })).left).toBe("0%");
    expect(textPlacementCss(tf({ y: -1 })).top).toBe("0%");
  });

  it("maps scale/rotation/opacity", () => {
    const css = textPlacementCss(tf({ scale: 2, rotation: 30, opacity: 0.5 }));
    expect(css.transform).toBe("translate(-50%,-50%) scale(2) rotate(30deg)");
    expect(css.opacity).toBe(0.5);
  });
});

describe("textLookCss", () => {
  it("scales font by frame width", () => {
    expect(textLookCss({ ...DEFAULT_TEXT_STYLE, font_size: 96 }, 1920).box.fontSize).toBe("5cqw"); // 96/1920*100
  });

  it("applies line height and max width wrapping for titles", () => {
    const css = textLookCss({ ...DEFAULT_TEXT_STYLE, line_height: 1.7, max_width: 0.5 }, 1000);
    expect(css.box.lineHeight).toBe(1.7);
    expect(css.box.maxWidth).toBe("50cqw");
    expect(css.fill.whiteSpace).toBe("pre-wrap");
  });

  it("emits the stroke layer only when there is a stroke or a text shadow", () => {
    expect(textLookCss(DEFAULT_TEXT_STYLE, 1920).under).toBeNull();
    expect(textLookCss({ ...DEFAULT_TEXT_STYLE, stroke_width: 4 }, 1920).under?.WebkitTextStrokeColor).toBe("#000000");
    expect(textLookCss({ ...DEFAULT_TEXT_STYLE, shadow: 4, shadow_color: "#00d9ff" }, 1920).under?.filter).toContain("rgba(0,217,255,0.65)");
  });
});

describe("自动缩字号", () => {
  it("fits the longest line into max_width with the injected measurer", () => {
    const style = { ...DEFAULT_TEXT_STYLE, font_size: 100, max_width: 0.5, auto_shrink: true };
    const size = fitFontSize(style, 1000, "十一个字的一句话", undefined, (text, px) => [...text].length * px);
    expect(size * 8).toBeLessThanOrEqual(500);
    expect(size).toBeGreaterThan(60);
  });

  it("does nothing without auto_shrink or max_width", () => {
    expect(fitFontSize({ ...DEFAULT_TEXT_STYLE, font_size: 80, max_width: 0.2 }, 1000, "很长很长的一句话")).toBe(80);
    expect(fitFontSize({ ...DEFAULT_TEXT_STYLE, font_size: 80, auto_shrink: true }, 1000, "很长很长的一句话")).toBe(80);
  });
});

describe("花字模板", () => {
  it("换的是外观:字体、字号、对齐、斜体留着,模板没写的外观回到默认", () => {
    const mine = readTextStyle({ font_size: 120, font_family: "Serif", align: "left", italic: true, letter_spacing: 0.2, box: { color: "#ffffff" } });
    const next = applyTextPreset(mine, { color: "#ffe14d", stroke_width: 6 });
    expect(next).toMatchObject({ font_size: 120, font_family: "Serif", align: "left", italic: true, color: "#ffe14d", stroke_width: 6 });
    expect(next.letter_spacing).toBe(0);
    expect(next.box).toBeNull();
  });
});

describe("外描边封顶", () => {
  it("外圈 = 存储线宽的一半,按字号的 15% 封顶", () => {
    expect(outerStrokePx({ font_size: 48, stroke_width: 6 })).toBe(3);
    expect(outerStrokePx({ font_size: 12, stroke_width: 6 })).toBeCloseTo(1.8, 6);
  });

  it("滑杆上限跟着字号走,最多到 20,至少留 1 格", () => {
    expect(strokeSliderMax(48)).toBe(14);
    expect(strokeSliderMax(200)).toBe(20);
    expect(strokeSliderMax(4)).toBe(1);
  });
});
