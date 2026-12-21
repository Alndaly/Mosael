import { describe, expect, it } from "vitest";

import catalog from "../../../../../backend/app/media/catalog/looks.json";
import { IDENTITY_CURVES } from "@/features/editor/colorCurves";
import { readPictureGrade, TABLE_SIZE, type ClipEffects } from "@/features/editor/grade/pictureGrade";

const LOOKS = {
  categories: catalog.categories,
  looks: (catalog.looks as Array<{ curves?: unknown; grain?: number }>).map((look) => ({ ...look, curves: look.curves ?? {}, grain: look.grain ?? 0 })),
} as never;

/** 第 `row` 行查表在 `x` 处的红色通道。 */
const red = (tables: Float32Array, row: number, x: number) => tables[(row * TABLE_SIZE + Math.round(x * (TABLE_SIZE - 1))) * 4];

describe("片段的调色", () => {
  it("一样都没动就不调色:滑杆全 0、没有滤镜、曲线是直线", () => {
    expect(readPictureGrade({}, LOOKS)).toBeNull();
    expect(readPictureGrade({ color: { contrast: 0, curves: IDENTITY_CURVES } } as unknown as ClipEffects, LOOKS)).toBeNull();
  });

  it("目录还没到、滤镜不在目录里:按没有滤镜画", () => {
    expect(readPictureGrade({ look: { id: "film-kodak", intensity: 1 } }, undefined)).toBeNull();
    expect(readPictureGrade({ look: { id: "nope", intensity: 1 } }, LOOKS)).toBeNull();
  });

  it("滤镜和滑杆各是一级,互不覆盖", () => {
    const grade = readPictureGrade({ look: { id: "film-kodak", intensity: 1 }, color: { saturation: -1 } }, LOOKS)!;
    expect(grade.grain).toBeCloseTo(0.35);
    expect(grade.manual.saturation).toBe(0);
    expect(grade.look.saturation).toBeGreaterThan(0);
  });

  it("只选了 LUT 也要过着色器", () => {
    expect(readPictureGrade({ color: { lut: "lut-1" } } as unknown as ClipEffects, LOOKS)?.lut).toBe("lut-1");
  });

  it("高光、阴影、黑场这些滑杆落进影调表,四级各占一行", () => {
    const { tables } = readPictureGrade({ color: { highlights: 1, blacks: 1 } }, LOOKS)!;
    expect(red(tables, 0, 0.5)).toBeCloseTo(0.5, 2);
    expect(red(tables, 2, 0)).toBeCloseTo(0.2, 2);
    expect(red(tables, 2, 0.75)).toBeCloseTo(0.9, 2);
  });

  it("手动曲线先过通道自己的,再过总曲线", () => {
    const curves = { ...IDENTITY_CURVES, luma: [[0, 0], [0.5, 1], [1, 1]] };
    const { tables } = readPictureGrade({ color: { curves } } as unknown as ClipEffects, LOOKS)!;
    expect(red(tables, 3, 0.25)).toBeCloseTo(0.625, 2);
  });
});
