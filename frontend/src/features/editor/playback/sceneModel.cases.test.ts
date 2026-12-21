import { describe, expect, it } from "vitest";

import cases from "@/features/editor/cases/sceneLayers.json";
import type { Asset, Clip, Track } from "@/api/client";
import { sceneLayersAt } from "@/features/editor/playback/sceneModel";

type ExpectedLayer = { clip: string; track: string; isBase: boolean };
type SceneCase = {
  name: string;
  why?: string;
  assets: Record<string, { kind: string }>;
  tracks: unknown[];
  samples: { t: number; layers: ExpectedLayer[] }[];
};

const corpus = cases as unknown as { cases: SceneCase[] };

function assetMap(assets: Record<string, { kind: string }>): Map<string, Asset> {
  return new Map(Object.entries(assets).map(([id, a]) => [id, { id, ...a } as unknown as Asset]));
}

describe("t 时刻画面上有哪些层", () => {
  for (const testCase of corpus.cases) {
    describe(testCase.name, () => {
      const tracks = testCase.tracks as unknown as Track[];
      const assets = assetMap(testCase.assets);

      for (const sample of testCase.samples) {
        it(`layers @ t=${sample.t}`, () => {
          const actual = sceneLayersAt(tracks, assets, sample.t).map((layer) => ({
            clip: (layer.clip as Clip).id,
            track: layer.trackId,
            isBase: layer.isBase,
          }));
          expect(actual, testCase.why).toEqual(sample.layers);
        });
      }
    });
  }
});
