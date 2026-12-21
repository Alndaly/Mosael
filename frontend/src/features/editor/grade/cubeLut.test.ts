import { describe, expect, it } from "vitest";

import { parseCubeLut } from "@/features/editor/grade/cubeLut";

const CORNERS = ["0 0 0", "1 0 0", "0 1 0", "1 1 0", "0 0 1", "1 0 1", "0 1 1", "1 1 1"];

describe(".cube", () => {
  it("读出边长、取值范围和每一格", () => {
    const lut = parseCubeLut(['TITLE "x"', "# 注释", "LUT_3D_SIZE 2", "DOMAIN_MIN 0 0 0", "DOMAIN_MAX 1 1 2", ...CORNERS].join("\r\n"));
    expect(lut.size).toBe(2);
    expect(lut.domainMax).toEqual([1, 1, 2]);
    expect([...lut.texels.slice(4, 8)]).toEqual([1, 0, 0, 1]);
  });

  it("缺格子的文件直接报错,不拿半张表去套", () => {
    expect(() => parseCubeLut(["LUT_3D_SIZE 2", ...CORNERS.slice(1)].join("\n"))).toThrow();
  });
});
