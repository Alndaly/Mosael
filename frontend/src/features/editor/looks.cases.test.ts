/**
 * 滤镜库的强度换算(ADR 0117 §1)。
 * 目录直接读后端包里的 looks.json —— 运行时它经 /api/editing/catalog 下发,测试里不起后端。
 */
import { describe, expect, it } from "vitest";

import corpus from "@/features/editor/cases/lookIntensity.json";
import catalog from "../../../../backend/app/media/catalog/looks.json";
import { applyLook } from "@/features/editor/looks";

type CatalogLook = { id: string; grade: Record<string, number>; curves?: Record<string, number[][]>; grain?: number };
const looks = catalog.looks as unknown as CatalogLook[];
const lookOf = (id: string) => {
  const look = looks.find((one) => one.id === id)!;
  return { grade: look.grade, curves: (look.curves ?? {}) as Record<string, [number, number][]>, grain: look.grain ?? 0 };
};

describe("滤镜强度换算", () => {
  for (const testCase of corpus.cases) {
    it(`${testCase.look} @ ${testCase.intensity}`, () => {
      const applied = applyLook(lookOf(testCase.look), testCase.intensity);
      expect(applied.grade).toEqual(testCase.expect.grade);
      expect(applied.curves).toEqual(testCase.expect.curves);
      expect(applied.grain).toBeCloseTo(testCase.expect.grain, 6);
    });
  }
});
