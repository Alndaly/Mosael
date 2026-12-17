/** @vitest-environment jsdom */
import { afterEach, describe, expect, it, vi } from "vitest";

import { OriginalVideoSource } from "./OriginalVideoSource";

type Listener = () => void;

function fakeVideo() {
  const listeners = new Map<string, Listener[]>();
  let currentTime = 0;
  let seeks = 0;
  const video = {
    preload: "",
    muted: false,
    playsInline: false,
    src: "",
    readyState: 1,
    videoWidth: 320,
    videoHeight: 180,
    seeking: false,
    get currentTime() {
      return currentTime;
    },
    set currentTime(value: number) {
      seeks += 1;
      currentTime = value;
      video.seeking = true;
    },
    addEventListener(type: string, listener: Listener) {
      listeners.set(type, [...(listeners.get(type) ?? []), listener]);
    },
    dispatch(type: string) {
      if (type === "seeked") {
        video.seeking = false;
        video.readyState = 2;
      }
      for (const listener of listeners.get(type) ?? []) listener();
    },
    pause() {},
    removeAttribute() {},
    load() {},
  };
  return { video, seeks: () => seeks };
}

afterEach(() => vi.restoreAllMocks());

describe("OriginalVideoSource", () => {
  it("同一目标只在元数据到达时 seek 一次,不会每帧重置 currentTime", () => {
    const { video, seeks } = fakeVideo();
    vi.spyOn(document, "createElement").mockReturnValue(video as unknown as HTMLVideoElement);
    const onFrame = vi.fn();
    const source = new OriginalVideoSource("/api/assets/a/file", onFrame);

    source.frameAt(0);
    source.frameAt(0);
    expect(seeks()).toBe(0);

    video.dispatch("loadedmetadata");
    expect(seeks()).toBe(1);
    source.frameAt(0);
    source.frameAt(0);
    expect(seeks()).toBe(1);

    video.dispatch("seeked");
    expect(onFrame).toHaveBeenCalledTimes(1);
    expect(source.frameAt(0)).toEqual({ source: video, w: 320, h: 180 });
  });

  it("播放头换了目标才发新的 seek", () => {
    const { video, seeks } = fakeVideo();
    vi.spyOn(document, "createElement").mockReturnValue(video as unknown as HTMLVideoElement);
    const source = new OriginalVideoSource("/api/assets/a/file", () => undefined);
    source.frameAt(0);
    video.dispatch("loadedmetadata");
    video.dispatch("seeked");
    expect(seeks()).toBe(1);
    source.frameAt(2);
    expect(seeks()).toBe(2);
    video.dispatch("seeked");
    source.frameAt(2);
    expect(seeks()).toBe(2);
  });
});
