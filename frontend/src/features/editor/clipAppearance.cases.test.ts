import { describe, expect, it } from "vitest";

import corpus from "@/features/editor/cases/clipAppearance.json";
import { clipAppearancePayload, readClipAppearance } from "./clipAppearance";

describe("片段外观", () => {
  for (const testCase of corpus.cases) {
    it(testCase.name, () => {
      expect(clipAppearancePayload(readClipAppearance(testCase.effects))).toEqual(testCase.expected);
    });
  }
});
