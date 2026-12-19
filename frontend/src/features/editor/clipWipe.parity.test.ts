/** 擦除入场 / 出场的前端一侧(ADR 0128):和后端 tests/test_clip_wipe_parity.py 跑同一份 contracts/clip-wipe-cases.json。 */
import { describe, expect, it } from "vitest";

import contract from "../../../../contracts/clip-wipe-cases.json";
import { activeWipes, clipToHalfPlane, readClipWipes } from "@/features/editor/clipWipe";
import type { MaskPoint } from "@/features/editor/clipAppearance";
import { visibleCorners } from "@/features/editor/playback/scenePaint";

describe("擦除", () => {
  for (const testCase of contract.cases) {
    it(testCase.name, () => {
      const wipes = readClipWipes(testCase.effects, testCase.duration);
      expect(wipes.entrance).toEqual(testCase.expected.entrance);
      expect(wipes.exit).toEqual(testCase.expected.exit);
      const points = testCase.mask_points as MaskPoint[];
      const [width, height] = testCase.size;
      const corners = visibleCorners({ shape: points.length ? "polygon" : "none", radius: 0, points }, { width, height });
      for (const moment of testCase.expected.at) {
        const planes = activeWipes(wipes, corners, moment.elapsed, testCase.duration);
        expect(planes.map((plane) => plane.keep), `${moment.elapsed}s`).toEqual(moment.planes.map((plane) => plane.keep));
        planes.forEach((plane, index) => {
          const { angle, threshold } = moment.planes[index];
          expect(plane.threshold).toBeCloseTo(threshold, 2);
          expect(plane.cos).toBeCloseTo(Math.cos((angle * Math.PI) / 180), 6);
        });
      }
    });
  }

  it("一圈角和半平面求交:只留看得见的那一半", () => {
    const square: Array<[number, number]> = [[0, 0], [10, 0], [10, 10], [0, 10]];
    const left = clipToHalfPlane(square, { cos: 1, sin: 0, threshold: 4, keep: "below" });
    expect(left.map(([x]) => x).sort((a, b) => a - b)).toEqual([0, 0, 4, 4]);
    expect(clipToHalfPlane(square, { cos: 1, sin: 0, threshold: 20, keep: "above" })).toEqual([]);
  });
});
