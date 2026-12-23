/** @vitest-environment jsdom */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { readTrackIndex } from "@/features/editor/playback/mp4Index";
import { paintScene } from "@/features/editor/playback/scenePaint";
import { momentOfFrame, type Film } from "./film";
import { FilmPainter, type LayoutCanvas } from "./filmPainter";

vi.mock("../playback/mp4Index", async (original) => ({
  ...await original<typeof import("../playback/mp4Index")>(),
  readTrackIndex: vi.fn(),
}));
vi.mock("../playback/scenePaint", () => ({ paintScene: vi.fn() }));

class TestFrame {
  readonly displayWidth = 1280;
  readonly displayHeight = 720;
  readonly close = vi.fn();
  constructor(readonly timestamp: number) {}
}

/** 一秒四帧,中间有 B 帧。按解码顺序收,按展示顺序吐。 */
class TestDecoder {
  private readonly queued: TestFrame[] = [];
  readonly configure = vi.fn();
  readonly close = vi.fn();
  constructor(private readonly callbacks: VideoDecoderInit) {
    decoders.push(this);
  }
  decode(chunk: EncodedVideoChunk) {
    this.queued.push(new TestFrame(chunk.timestamp));
  }
  async flush() {
    if (!this.queued.length) throw new Error("requested a missing frame");
    for (const frame of this.queued.splice(0).sort((a, b) => a.timestamp - b.timestamp)) {
      this.callbacks.output(frame as unknown as VideoFrame);
    }
  }
}

const decoders: TestDecoder[] = [];
beforeEach(() => {
  decoders.length = 0;
  vi.clearAllMocks();
  vi.mocked(readTrackIndex).mockResolvedValue({
    codec: "avc1.64001f", width: 1280, height: 720, sampleRate: 0, channels: 0,
    samples: [0, 0.5, 0.25, 0.75].map((time, offset) => ({ time, offset, duration: 0.25, size: 1, sync: offset === 0 })),
  });
  vi.stubGlobal("fetch", vi.fn(async () => new Response(new Uint8Array(4))));
  vi.stubGlobal("VideoFrame", TestFrame);
  vi.stubGlobal("VideoDecoder", TestDecoder);
  vi.stubGlobal("EncodedVideoChunk", class {
    constructor(readonly init: EncodedVideoChunkInit) {}
    get timestamp() { return this.init.timestamp; }
  });
});
afterEach(() => vi.unstubAllGlobals());

const clip = (id: string, start: number, source: number, duration: number, url = "/video") => ({
  id, asset_id: url, timeline_start: start, src_in: 10 + source, src_out: 10 + source + duration, speed: 1,
});

function renderTracks(...tracks: ReturnType<typeof clip>[][]) {
  const size = { width: 1280, height: 720 };
  const film = {
    sequence: { ...size, tracks: tracks.map((clips, position) => ({ id: String(position), clips, position, kind: "video" })) },
    output: { ...size, fps: 4 },
    assets: tracks.flat().map(({ asset_id }) => ({ id: asset_id, kind: "video" })),
    footage: Object.fromEntries(tracks.flat().map(({ id, asset_id }) => [id, { url: asset_id, startsAt: 10, matted: false }])),
    aiLabels: [], text: { animations: [] },
  } as unknown as Film;
  const canvas = { style: {}, getContext: () => ({ setTransform: vi.fn() }) } as unknown as LayoutCanvas;
  const painter = new FilmPainter(film, canvas, document.createElement("div"));
  return async (frame: number) => {
    await painter.paint(momentOfFrame(frame, 4), frame);
    return vi.mocked(paintScene).mock.lastCall![1].map(({ img }) => img as VideoFrame);
  };
}

describe("成片逐帧解码", () => {
  it("画中画与底图落在同一个源样本时只解一次,连续剪口不从关键帧重解", async () => {
    const render = renderTracks([clip("pip", 0, 0.01, 0.5)], [clip("a", 0, 0, 0.5), clip("b", 0.5, 0.5, 0.5)]);
    const [base, pip] = await render(0);
    expect(pip).toBe(base);
    expect(base.close).not.toHaveBeenCalled();
    expect((await render(1)).map((img) => img.timestamp)).toEqual([250_000, 250_000]);
    expect((await render(2))[0].timestamp).toBe(500_000);
    expect(decoders).toHaveLength(1);
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("分叉时保留两个时刻的画面,重合时只关闲置的解码器,离场后全部释放", async () => {
    const render = renderTracks([clip("pip", 0, 0.5, 0.25), clip("same", 0.25, 0.25, 0.25)], [clip("base", 0, 0, 0.5)]);
    const [first, later] = await render(0);
    expect([first.timestamp, later.timestamp]).toEqual([0, 500_000]);
    expect(first.close).not.toHaveBeenCalled();
    expect(later.close).not.toHaveBeenCalled();
    const [base, pip] = await render(1);
    expect(pip).toBe(base);
    expect(base.close).not.toHaveBeenCalled();
    expect(later.close).toHaveBeenCalledOnce();
    expect(decoders).toHaveLength(2);
    expect(await render(2)).toEqual([]);
    expect(base.close).toHaveBeenCalledOnce();
    for (const decoder of decoders) expect(decoder.close).toHaveBeenCalledOnce();
  });

  it("不同来源不能混帧,倒退取样必须能重新定位", async () => {
    const render = renderTracks([clip("pip", 0, 0, 1, "/other")], [clip("base", 0, 0, 1)]);
    const [base, pip] = await render(3);
    expect(pip).not.toBe(base);
    expect((await render(1)).map((img) => img.timestamp)).toEqual([250_000, 250_000]);
  });

  it("同一个源帧可以分别调色,同一片段跨帧复用曲线表", async () => {
    const darker = { ...clip("pip", 0, 0, 1), effects: { color: { brightness: -0.25 } } };
    const lighter = { ...clip("base", 0, 0, 1), effects: { color: { brightness: 0.25 } } };
    const render = renderTracks([darker], [lighter]);
    await render(0);
    const [base, pip] = vi.mocked(paintScene).mock.lastCall![1];
    expect(base.grade?.manual.brightness).toBe(0.25);
    expect(pip.grade?.manual.brightness).toBe(-0.25);
    await render(1);
    const next = vi.mocked(paintScene).mock.lastCall![1];
    expect(next[0].grade?.tables).toBe(base.grade?.tables);
    expect(next[1].grade?.tables).toBe(pip.grade?.tables);
    expect(vi.mocked(paintScene).mock.lastCall![2].frame).toBe(1);
  });
});
