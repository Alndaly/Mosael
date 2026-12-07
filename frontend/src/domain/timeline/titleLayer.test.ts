import { describe, expect, it } from "vitest";

import { freeTitleLayer } from "@/domain/timeline/titleLayer";

const clip = (id: string, start: number, end: number, asset_id: string | null = null) =>
  ({ id, timeline_start: start, src_in: 0, src_out: end - start, asset_id });

describe("freeTitleLayer", () => {
  it("skips footage tracks, locked layers and layers whose span is taken", () => {
    const tracks = [
      { id: "footage", kind: "video", clips: [clip("v", 0, 10, "asset")] },
      { id: "locked", kind: "video", locked: true, clips: [] },
      { id: "busy", kind: "video", clips: [clip("t", 2, 4)] },
      { id: "free", kind: "video", clips: [clip("t2", 4, 6)] },
    ];
    expect(freeTitleLayer(tracks, [{ start: 2.5, end: 4 }])?.id).toBe("free");
  });

  it("needs every span free and reports none when no layer fits", () => {
    const tracks = [{ id: "busy", kind: "video", clips: [clip("t", 5, 6)] }, { id: "s", kind: "subtitle", clips: [] }];
    expect(freeTitleLayer(tracks, [{ start: 0, end: 1 }, { start: 5.5, end: 7 }])).toBeUndefined();
    expect(freeTitleLayer(tracks, [{ start: 0, end: 1 }, { start: 6, end: 7 }])?.id).toBe("busy");
  });
});
