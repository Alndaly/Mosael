/**
 * 文字动效烘焙的前端一侧(ADR 0117 §2):和后端 app/media/text_looks 跑同一份 contracts/text-animation-cases.json。
 * 目录直接读后端包里的 text_animations.json —— 运行时它经 /api/editing/catalog 下发。
 */
import { describe, expect, it } from "vitest";

import contract from "../../../../contracts/text-animation-cases.json";
import catalog from "../../../../backend/app/media/catalog/text_animations.json";
import type { Keyframe } from "@/features/editor/keyframes";
import {
  bakeAnimation,
  glyphPhase,
  readAnimation,
  type GlyphPhase,
  type TextAnimationSpec,
  type TransformBase,
} from "@/features/editor/textAnimation";

type CatalogEntry = Omit<TextAnimationSpec, "unit" | "unit_duration"> & Partial<Pick<TextAnimationSpec, "unit" | "unit_duration">>;
//: 缺省值和后端 text_looks._load 一致(接口下发时已经补齐)。
const animations: TextAnimationSpec[] = (catalog.animations as unknown as CatalogEntry[]).map(
  (one) => ({ ...one, unit: one.unit ?? "text", unit_duration: one.unit_duration ?? 0 }),
);

describe("动效烘焙", () => {
  for (const testCase of contract.bake) {
    it(testCase.name, () => {
      const plan = readAnimation(testCase.animation, testCase.duration, animations);
      const baked = bakeAnimation(testCase.base as TransformBase, testCase.keyframes as Keyframe[], plan, testCase.duration);
      expect(baked).toHaveLength(testCase.expect.length);
      baked.forEach((point, index) => {
        const expected = testCase.expect[index] as Record<string, number>;
        for (const [key, value] of Object.entries(expected)) expect(point[key as keyof Keyframe]).toBeCloseTo(value, 5);
      });
    });
  }
});

describe("逐字入场", () => {
  for (const testCase of contract.glyphs) {
    it(`${testCase.animation.id}:${testCase.text}`, () => {
      const plan = readAnimation({ in: testCase.animation }, testCase.duration, animations);
      // 预览逐时刻取:导出切出来的每一段,开头和中间都得是同一个样子
      // (契约里的时刻只留六位小数,所以从边界里面一点点开始取)。
      for (const [start, end, expected] of testCase.expect as Array<[number, number, GlyphPhase]>) {
        for (const at of [start + 1e-5, (start + end) / 2]) {
          const phase = glyphPhase(testCase.text, plan, at, testCase.duration);
          expect(phase.shown).toBe(expected.shown);
          expect(phase.settling).toHaveLength(expected.settling.length);
          phase.settling.forEach((pose, index) => {
            for (const [key, value] of Object.entries(expected.settling[index])) {
              expect(pose[key as keyof typeof pose]).toBeCloseTo(value, 3);
            }
          });
        }
      }
    });
  }
});
