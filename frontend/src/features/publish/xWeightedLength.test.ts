import { describe, expect, it } from "vitest";
import { xWeightedLength } from "./xWeightedLength";

describe("xWeightedLength", () => {
  it("counts CJK as 2 and ASCII as 1", () => {
    expect(xWeightedLength("你好")).toBe(4);
    expect(xWeightedLength("a".repeat(280))).toBe(280);
  });

  it("counts URLs as 23", () => {
    expect(xWeightedLength(`a https://example.com/${"x".repeat(100)}`)).toBe(25);
  });
});
