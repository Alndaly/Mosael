/**
 * 字幕契约的前端一侧:跑 contracts/subtitle-cases.json(后端 backend/tests/test_subtitle_parity.py 跑同一份)。
 *
 * 字幕(ADR 0117 §3)的外观是 TextLook —— 预览和导出画的是同一个组件;两侧仍各自实现的是读样式、和一个多大的框放在哪个像素上。
 * 预览的定位是 CSS(锚点用 left / top 百分比,再按锚点那条边平移自己),这里把它在画幅原生尺寸上解析回像素,和语料比。
 */
import { describe, expect, it } from "vitest";

import contract from "../../../../contracts/subtitle-cases.json";
import { readSubtitleStyle, subtitleBoxOrigin, subtitlePlacementCss } from "@/features/editor/subtitleStyle";

/** 浏览器会做的那件事:left / top 百分比 + translate(-50%, 锚点平移) → 框左上角的像素(按 .5 进位取整)。 */
function resolvePlacement(css: React.CSSProperties, box: { w: number; h: number }, frame: { w: number; h: number }) {
  const left = (parseFloat(String(css.left)) / 100) * frame.w;
  const top = (parseFloat(String(css.top)) / 100) * frame.h;
  const shift = /calc\((-?[\d.]+)% \+ 0cqw\)\) scale/.exec(String(css.transform));
  const dy = shift ? (Number(shift[1]) / 100) * box.h : 0;
  return { x: Math.round(left - box.w / 2), y: Math.round(top + dy) };
}

describe("字幕契约", () => {
  it("语料在,且带版本号", () => {
    expect(contract.contract).toBe("subtitle");
    expect(contract.version).toBeGreaterThanOrEqual(5);
  });

  for (const testCase of contract.cases) {
    it(`${testCase.name}:读出来的样式`, () => {
      expect(readSubtitleStyle(testCase.style as Record<string, unknown>), testCase.why).toEqual(testCase.expect_style);
    });

    it(`${testCase.name}:框落在同一个像素上`, () => {
      const style = readSubtitleStyle(testCase.style as Record<string, unknown>);
      const { box, frame } = testCase;
      //: 导出框的位置:开了安全区时这里是吸回后的点。
      expect(subtitleBoxOrigin(style, box.w, box.h, frame.w, frame.h), testCase.why).toEqual(testCase.placement);
      //: 监视器真正用的是 CSS,画的是**存下来**的位置 —— 没开安全区(或本来就在里面)和上面同一个点;
      //: 开着的框可以停在安全区外,拖动时才吸回去(subtitleBoxOrigin 那一侧则永远在安全区内)。
      const saved = "placement_raw" in testCase ? testCase.placement_raw : testCase.placement;
      expect(resolvePlacement(subtitlePlacementCss(style), box, frame), testCase.why).toEqual(saved);
    });
  }
});
