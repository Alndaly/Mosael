import { describe, expect, it } from "vitest";

import { readSubtitleStyle, subtitlePlacementCss, subtitleSafeInsets, SUBTITLE_SAFE_INSETS } from "@/features/editor/subtitleStyle";

type Size = { width: number; height: number };

/** 浏览器会做的那件事:left / top 的百分比、平移里的 cqw 和占自己的百分比、max / min → 框左上角的像素。 */
function placed(raw: Record<string, unknown>, box: Size, frame: Size): { x: number; y: number } {
  const css = subtitlePlacementCss(readSubtitleStyle(raw), frame);
  const [, across, down] = /^translate\((calc\(.*\)), (calc\(.*\))\) scale/.exec(String(css.transform))!;
  const resolve = (expression: string, own: number) => {
    const js = expression.replace(/calc/g, "").replace(/\b(max|min)\(/g, "Math.$1(")
      .replace(/(-?[\d.]+(?:e-?\d+)?)cqw/g, (_, value) => `(${(Number(value) / 100) * frame.width})`)
      .replace(/(-?[\d.]+)%/g, (_, value) => `(${(Number(value) / 100) * own})`);
    return new Function(`return ${js}`)() as number;
  };
  return {
    x: Math.round((parseFloat(String(css.left)) / 100) * frame.width + resolve(across, box.width)),
    y: Math.round((parseFloat(String(css.top)) / 100) * frame.height + resolve(down, box.height)),
  };
}

const LANDSCAPE = { width: 1920, height: 1080 };
const PORTRAIT = { width: 1080, height: 1920 };

describe("字幕框摆在哪儿", () => {
  it("锚点决定哪条边不动:底部的往上长,顶部的往下长,居中的两边长", () => {
    expect(placed({ x: 0, y: 0.84 }, { width: 220, height: 56 }, LANDSCAPE)).toEqual({ x: 850, y: 938 });
    expect(placed({ x: 0, y: 0.84 }, { width: 220, height: 156 }, LANDSCAPE)).toEqual({ x: 850, y: 838 });
    expect(placed({ x: 0, y: -0.84, anchor: "top" }, { width: 220, height: 156 }, LANDSCAPE)).toEqual({ x: 850, y: 86 });
    expect(placed({ x: 0, y: 0, anchor: "center" }, { width: 220, height: 80 }, LANDSCAPE)).toEqual({ x: 850, y: 500 });
  });
});

describe("字幕平台安全区(ADR 0117 §6)", () => {
  it("按画幅朝向取避让区:竖屏右侧 15%、底部 20%,横屏各 8% / 12%", () => {
    expect(subtitleSafeInsets(1920, 1080)).toEqual(SUBTITLE_SAFE_INSETS.landscape);
    expect(subtitleSafeInsets(1080, 1920)).toEqual(SUBTITLE_SAFE_INSETS.portrait);
    expect(subtitleSafeInsets(1080, 1080)).toEqual(SUBTITLE_SAFE_INSETS.landscape);
  });

  it("把框拉进避让区:横屏底部说明栏 12%", () => {
    expect(placed({ x: 0, y: 0.84, safe_area: true }, { width: 220, height: 56 }, LANDSCAPE)).toEqual({ x: 850, y: 894 });
  });

  it("竖屏同时撞右侧和底部时两条边一起吸回", () => {
    expect(placed({ x: 0.6, y: 0.9, anchor: "center", safe_area: true }, { width: 500, height: 70 }, PORTRAIT)).toEqual({ x: 418, y: 1466 });
  });

  it("框比安全区还宽 / 高时贴住安全区的左上角", () => {
    expect(placed({ x: 0, y: 0, anchor: "center", safe_area: true }, { width: 200, height: 100 }, { width: 100, height: 100 })).toEqual({ x: 8, y: 8 });
  });
});
