import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
import type { Asset, Track } from "@/api/client";
import { audioGainAt, buildAudioSources } from "./audioMix";
const contract = JSON.parse(readFileSync(new URL("../../../../../contracts/audio-mix-cases.json", import.meta.url), "utf8"));
const assets = new Map([["a", { id: "a", kind: "audio" } as Asset], ["v", { id: "v", kind: "video" } as Asset]]);
for (const c of contract.cases) {
  it(c.name, () => {
    const tracks = c.clips.map((clip: Record<string, unknown>) => ({ id: clip.id, kind: "audio", solo: clip.solo, duck: clip.duck, clips: [{ asset_id: "a", timeline_start: 0, src_in: 0, speed: 1, gain: 1, ...clip }] })) as Track[];
    // 基底视频轨:一段 0 秒起的带声视频。duck / solo 是轨道开关,muted 是片段静音。
    if (c.base) {
      const { duck, solo, ...clip } = c.base as Record<string, unknown>;
      tracks.unshift({ id: "base-track", kind: "video", solo, duck, clips: [{ id: "base", asset_id: "v", timeline_start: 0, src_in: 0, speed: 1, gain: 1, ...clip }] } as unknown as Track);
    }
    const sources = buildAudioSources(tracks, assets);
    for (const sample of c.samples) for (const source of sources) {
      expect(audioGainAt(source, sources, sample.t)).toBeCloseTo(sample.gains[source.key], 6);
      expect(audioGainAt(source, sources, sample.t, 0.5)).toBeCloseTo(sample.gains[source.key] * 0.5, 6);
      expect(audioGainAt(source, sources, sample.t, 1, true)).toBe(0);
    }
  });
}

it("同轨相邻有声片段各补十毫秒微淡变,空档和用户淡变不补", () => {
  const tracks = [{
    id: "audio-track", kind: "audio", solo: false, duck: false,
    clips: [
      { id: "a", asset_id: "a", timeline_start: 0, src_in: 0, src_out: 1, speed: 1, gain: 1 },
      { id: "b", asset_id: "a", timeline_start: 1, src_in: 0, src_out: 1, speed: 1, gain: 1 },
      { id: "c", asset_id: "a", timeline_start: 3, src_in: 0, src_out: 1, speed: 1, gain: 1,
        effects: { fade_in: 0.2 } },
    ],
  }] as unknown as Track[];
  const sources = buildAudioSources(tracks, assets);
  const [a, b, c] = sources;
  expect(a.microFadeOut).toBe(true);
  expect(b.microFadeIn).toBe(true);
  expect(c.microFadeIn).toBeUndefined();
  expect(audioGainAt(a, sources, 0.9999)).toBeCloseTo(0.01, 2);
  expect(audioGainAt(b, sources, 1.0001)).toBeCloseTo(0.01, 2);
});
