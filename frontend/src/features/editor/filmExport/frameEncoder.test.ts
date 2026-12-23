import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { chooseEncoding, openSink } from "./frameEncoder";

const picture = { width: 1920, height: 1080, fps: 30 };
const canvas = {} as HTMLCanvasElement;
const support = vi.fn(async (config: VideoEncoderConfig) => ({ supported: true, config }));
const configure = vi.fn();
const encode = vi.fn();
const post = vi.fn(async () => ({ ok: true }));
const metadata = { decoderConfig: { codec: "avc1.640033", colorSpace: {
  matrix: "bt709", fullRange: false, primaries: "bt709", transfer: "iec61966-2-1",
} } } as const;
let callbacks: VideoEncoderInit;

beforeEach(() => {
  vi.resetAllMocks();
  vi.stubGlobal("fetch", post);
  vi.stubGlobal("VideoEncoder", class {
    static isConfigSupported = support;
    configure = configure;
    encode = encode;
    constructor(init: VideoEncoderInit) { callbacks = init; }
    async flush() {}
    close() {}
  });
  vi.stubGlobal("VideoFrame", class { close() {} });
});

afterEach(() => vi.unstubAllGlobals());

const chunk = (timestamp: number, byteLength = 1) => ({ timestamp, type: "key", byteLength, copyTo: vi.fn() }) as unknown as EncodedVideoChunk;

describe("成片编码", () => {
  it("协商和真正开编使用同一套配置,逐帧给出量化参数", async () => {
    const encoding = await chooseEncoding(picture, 22);
    expect(encoding.format).toBe("final-h264");
    const sink = openSink(canvas, picture.fps, "/encoded", encoding);
    await sink.add(0);
    callbacks.output(chunk(0), metadata);
    await sink.finish();
    expect(support).toHaveBeenCalledTimes(1);
    expect(configure).toHaveBeenCalledWith(expect.objectContaining({ bitrateMode: "quantizer", hardwareAcceleration: "prefer-hardware" }));
    expect(encode).toHaveBeenCalledWith(expect.anything(), { keyFrame: true, avc: { quantizer: 22 } });
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("缺少恒定量化能力时不能把中间码流当成片", async () => {
    support.mockImplementation(async (config) => ({ supported: config.bitrateMode !== "quantizer", config }));
    await expect(chooseEncoding(picture, 22)).rejects.toThrow();
    expect((await chooseEncoding(picture, null)).format).toBe("h264");
    support.mockImplementation(async (config) => ({ supported: false, config }));
    expect((await chooseEncoding(picture, null)).format).toBe("rgba");
  });

  it("后端落后两批时暂停送帧,解除阻塞后继续且不发送空批次", async () => {
    const sink = openSink(canvas, picture.fps, "/encoded", await chooseEncoding(picture, null));
    let resume!: () => void;
    const blocked = new Promise<void>((resolve) => { resume = resolve; });
    post.mockImplementationOnce(async () => { await blocked; return { ok: true }; });
    for (let index = 0; index < 2; index++) {
      await sink.add(index);
      callbacks.output(chunk(index * 33333, 1024 * 1024));
    }
    const third = sink.add(2);
    await vi.waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    expect(encode).toHaveBeenCalledTimes(2);
    resume();
    await third;
    callbacks.output(chunk(66667, 1024 * 1024));
    await sink.finish();
    expect(encode).toHaveBeenCalledTimes(3);
    expect(post).toHaveBeenCalledTimes(3);
  });

  it.each(["错序", "丢帧", "色域错误"])("%s 时拒绝直接封装", async (problem) => {
    const sink = openSink(canvas, picture.fps, "/encoded", await chooseEncoding(picture, 22));
    await sink.add(0);
    if (problem !== "丢帧") callbacks.output(chunk(problem === "错序" ? 33333 : 0), problem === "色域错误" ? {} : metadata);
    await expect(sink.finish()).rejects.toThrow();
    expect(post).not.toHaveBeenCalled();
  });
});
