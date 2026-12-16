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
  readAnimation,
  revealedCount,
  revealSteps,
  type TextAnimationSpec,
  type TransformBase,
} from "@/features/editor/textAnimation";

const animations: TextAnimationSpec[] = (catalog.animations as unknown as Array<Omit<TextAnimationSpec, "reveal"> & { reveal?: boolean }>).map(
  (one) => ({ ...one, reveal: one.reveal ?? false }),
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

describe("打字机与逐词显示", () => {
  for (const testCase of contract.reveal) {
    it(`${"unit" in testCase ? testCase.unit : "char"}:${[...testCase.text].length} 个字`, () => {
      const unit = "unit" in testCase && testCase.unit === "word" ? "word" : "char";
      expect(revealSteps(testCase.text, testCase.entry_duration, testCase.duration, unit)).toEqual(testCase.expect);
    });
  }

  it("预览按播到的秒数显示前几个字", () => {
    const plan = readAnimation({ in: { id: "typewriter" } }, 3, animations);
    expect(revealedCount("你好世界", plan, 0.1, 3)).toBe(1);
    expect(revealedCount("你好世界", plan, 0.6, 3)).toBe(3);
    expect(revealedCount("你好世界", plan, 2.9, 3)).toBe(4);
    expect(revealedCount("你好世界", readAnimation({ in: { id: "pop" } }, 3, animations), 0, 3)).toBe(4);
    const words = readAnimation({ in: { id: "word-reveal", duration: 1 } }, 3, animations);
    expect(revealedCount("Hi 你好", words, 0.2, 3)).toBe(2);
    expect(revealedCount("Hi 你好", words, 0.5, 3)).toBe(4);
    expect(revealedCount("Hi 你好", words, 2.9, 3)).toBe(5);
  });
});
