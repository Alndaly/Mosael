/**
 * 字幕契约的前端一侧:跑 contracts/subtitle-cases.json(后端 backend/tests/test_subtitle_parity.py 跑同一份)。
 *
 * 字幕长什么样、摆在哪儿只有前端一份(监视器和成片同一个组件);两侧仍各自实现的是读样式:补默认、钳范围、认锚点与动效。
 */
import { describe, expect, it } from "vitest";

import contract from "../../../../contracts/subtitle-cases.json";
import { readSubtitleStyle } from "@/features/editor/subtitleStyle";

describe("字幕契约", () => {
  it("语料在,且带版本号", () => {
    expect(contract.contract).toBe("subtitle");
    expect(contract.version).toBeGreaterThanOrEqual(5);
  });

  for (const testCase of contract.cases) {
    it(`${testCase.name}:读出来的样式`, () => {
      expect(readSubtitleStyle(testCase.style as Record<string, unknown>), testCase.why).toEqual(testCase.expect_style);
    });
  }
});
