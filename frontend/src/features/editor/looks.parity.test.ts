/**
 * 滤镜库强度换算的前端一侧(ADR 0117 §1):和后端 app/media/looks.apply 跑同一份 contracts/look-intensity-cases.json。
 * 目录直接读后端包里的 looks.json —— 运行时它经 /api/editing/catalog 下发,测试里不起后端。
 */
import { describe, expect, it } from "vitest";

import contract from "../../../../contracts/look-intensity-cases.json";
import catalog from "../../../../backend/app/media/catalog/looks.json";
import { applyLook } from "@/features/editor/looks";
import { computeFilters, type ClipEffects } from "@/features/editor/monitorFilters";

type CatalogLook = { id: string; grade: Record<string, number>; curves?: Record<string, number[][]>; grain?: number };
const looks = catalog.looks as unknown as CatalogLook[];
const lookOf = (id: string) => {
  const look = looks.find((one) => one.id === id)!;
  return { grade: look.grade, curves: (look.curves ?? {}) as Record<string, [number, number][]>, grain: look.grain ?? 0 };
};

describe("滤镜强度换算", () => {
  for (const testCase of contract.cases) {
    it(`${testCase.look} @ ${testCase.intensity}`, () => {
      const applied = applyLook(lookOf(testCase.look), testCase.intensity);
      expect(applied.grade).toEqual(testCase.expect.grade);
      expect(applied.curves).toEqual(testCase.expect.curves);
      expect(applied.grain).toBeCloseTo(testCase.expect.grain, 6);
    });
  }
});

describe("预览滤镜:滤镜那一级在前,片段自己的调色在后", () => {
  const lookCatalog = {
    categories: catalog.categories,
    looks: looks.map((look) => ({ ...look, curves: look.curves ?? {}, grain: look.grain ?? 0, category: "", name: { zh: "", en: "" } })),
  } as never;

  it("先排滤镜的 CSS,再排手动调色;曲线各是一级", () => {
    const filters = computeFilters(
      { look: { id: "film-kodak", intensity: 1 }, color: { brightness: 0.3, curves: { luma: [[0, 0.1], [1, 1]], r: [[0, 0], [1, 1]], g: [[0, 0], [1, 1]], b: [[0, 0], [1, 1]] } } } as unknown as ClipEffects,
      lookCatalog,
    );
    expect(filters.cssFilter.indexOf("sepia")).toBeLessThan(filters.cssFilter.indexOf("brightness(1.300)"));
    expect(filters.curveStages).toHaveLength(2);
    expect(filters.grain).toBeCloseTo(0.35);
  });

  it("目录还没到 / id 不在目录里:按没有滤镜画", () => {
    expect(computeFilters({ look: { id: "film-kodak", intensity: 1 } }, undefined)).toEqual({ cssFilter: "", vignette: 0, grain: 0, curveStages: [] });
    expect(computeFilters({ look: { id: "nope", intensity: 1 } }, lookCatalog).grain).toBe(0);
  });
});
