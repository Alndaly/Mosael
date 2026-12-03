/**
 * 花字外观读取的前端一侧(ADR 0117 §2):和后端 render_plan._read_text_style(...).view() 跑同一份 contracts/text-style-cases.json。
 * 两侧读出一样的样式,导出时交给 text-raster.html 的那份才和监视器里画的是同一个东西。
 */
import { describe, expect, it } from "vitest";

import contract from "../../../../contracts/text-style-cases.json";
import { readTextStyle } from "@/features/editor/textStyle";

describe("花字外观读取契约", () => {
  it("语料在,且带版本号", () => {
    expect(contract.contract).toBe("text-style");
    expect(contract.cases.length).toBeGreaterThan(0);
  });

  for (const testCase of contract.cases) {
    it(testCase.name, () => {
      expect(readTextStyle(testCase.raw)).toEqual(testCase.expect);
    });
  }
});
