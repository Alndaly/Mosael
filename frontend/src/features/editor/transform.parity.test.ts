/**
 * 片段变换契约的前端一侧:跑 contracts/transform-cases.json。后端 `backend/tests/test_transform_parity.py` 跑**同一份文件**。
 *
 * 画由前端画;后端写入时钳范围,切开、裁剪片段时在切点上算关键帧的值。两边算出不同的数,切一刀画面就跳一下。
 */
import { describe, expect, it } from "vitest";

import contract from "../../../../contracts/transform-cases.json";
import { TRANSFORM_BOUNDS, TRANSFORM_DEFAULTS, readTransform } from "@/features/editor/TransformOverlay";
import { sampleProp, type KfProp, type Keyframe } from "@/features/editor/keyframes";

describe("变换契约", () => {
  it("语料在,且带版本号 —— 找不到就静默跳过是最坏的结果", () => {
    expect(contract.contract).toBe("transform");
    expect(typeof contract.version).toBe("number");
    expect(contract.normalize.length).toBeGreaterThan(0);
    expect(contract.sample.length).toBeGreaterThan(0);
  });

  it("合法范围与默认值只有一份 —— 语料说了算", () => {
    expect(TRANSFORM_DEFAULTS).toEqual(contract.defaults);
    expect(TRANSFORM_BOUNDS).toEqual(contract.bounds);
  });

  it.each(contract.normalize.map((c) => [c.name, c] as const))("%s · 读出来是什么", (_name, testCase) => {
    const tf = readTransform(testCase.raw as Record<string, unknown>);

    const actual = { scale: tf.scale, x: tf.x, y: tf.y, rotation: tf.rotation, opacity: tf.opacity };

    expect(actual, `${testCase.name}\n  用例理由: ${testCase.why ?? ""}`).toEqual(testCase.transform);
  });

  it.each(contract.sample.map((c) => [c.name, c] as const))("%s · 关键帧采样", (_name, testCase) => {
    const actual = sampleProp(
      testCase.keyframes as Keyframe[],
      testCase.prop as KfProp,
      testCase.base,
      testCase.progress,
    );

    expect(actual, `${testCase.name}\n  用例理由: ${testCase.why ?? ""}`).toBeCloseTo(testCase.value, 9);
  });
});
