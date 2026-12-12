/**
 * 取景算术的三个数:竖素材进横画幅、横素材进竖画幅、以及 blur 的背板。
 *
 * 这些断言值不是从实现里抄的,而是手算的:1920×1080 画幅 + 1080×1920 素材,
 * cover 要放大到短边铺满 → 1080 高撑到 1080 需要 0.5625,而宽撑到 1920 需要 1.777…,取大的;
 * contain 反过来。此前它们内联在 `paintScene` 里,只有「drawImage 被调用过」的断言看得到。
 */
import { describe, expect, it } from "vitest";

import { fillFit } from "@/features/editor/playback/fillFit";

const FRAME = { width: 1920, height: 1080 };
const PORTRAIT = { width: 1080, height: 1920 };
const LANDSCAPE = { width: 1920, height: 1080 };

describe("fillFit", () => {
  it("cover:铺满画幅,取较大的那个缩放(竖素材要裁上下)", () => {
    expect(fillFit("cover", FRAME, PORTRAIT)).toEqual({ scale: 1920 / 1080, backdropScale: null });
    expect(fillFit("cover", FRAME, LANDSCAPE)).toEqual({ scale: 1, backdropScale: null });
  });

  it("contain:整张放进画幅,取较小的那个缩放(竖素材留左右黑边)", () => {
    expect(fillFit("contain", FRAME, PORTRAIT)).toEqual({ scale: 1080 / 1920, backdropScale: null });
  });

  it("blur:前景按 contain,背板按 cover —— 两个数不一样,不能共用一个", () => {
    expect(fillFit("blur", FRAME, PORTRAIT)).toEqual({
      scale: 1080 / 1920,
      backdropScale: 1920 / 1080,
    });
  });

  it("素材比画幅小也一样放大到铺满,不保留原始尺寸", () => {
    expect(fillFit("cover", FRAME, { width: 480, height: 270 })).toEqual({ scale: 4, backdropScale: null });
  });
});
