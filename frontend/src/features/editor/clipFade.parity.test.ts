/** 画面淡变的前端一侧:和后端 tests/test_clip_fade_parity.py 跑同一份 contracts/clip-fade-cases.json。 */
import { describe, expect, it } from "vitest";

import contract from "../../../../contracts/clip-fade-cases.json";
import { pictureBrightness, readPictureFades } from "@/features/editor/clipFade";

describe("画面淡变", () => {
  for (const { name, effects, duration, expected } of contract.cases) {
    it(name, () => {
      const { fadeIn, fadeOut } = readPictureFades(effects, duration);
      expect(fadeIn).toBeCloseTo(expected.fade_in, 5);
      expect(fadeOut).toBeCloseTo(expected.fade_out, 5);
      for (const { elapsed, brightness } of expected.at) {
        expect(pictureBrightness(effects, elapsed, duration), `${elapsed}s`).toBeCloseTo(brightness, 5);
      }
    });
  }
});
