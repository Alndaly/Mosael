import { describe, expect, it } from "vitest";

import corpus from "@/features/editor/cases/clipFade.json";
import { pictureBrightness, readPictureFades } from "@/features/editor/clipFade";

describe("画面淡变", () => {
  for (const { name, effects, duration, expected } of corpus.cases) {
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
