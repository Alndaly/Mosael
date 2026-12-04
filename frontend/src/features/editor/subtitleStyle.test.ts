import { describe, expect, it } from "vitest";

import { readSubtitleStyle, subtitleBoxOrigin, subtitleSafeInsets, SUBTITLE_SAFE_INSETS } from "@/features/editor/subtitleStyle";

describe("字幕平台安全区(ADR 0117 §6)", () => {
  it("按画幅朝向取避让区:竖屏右侧 15%、底部 20%,横屏各 8% / 12%", () => {
    expect(subtitleSafeInsets(1920, 1080)).toEqual(SUBTITLE_SAFE_INSETS.landscape);
    expect(subtitleSafeInsets(1080, 1920)).toEqual(SUBTITLE_SAFE_INSETS.portrait);
    expect(subtitleSafeInsets(1080, 1080)).toEqual(SUBTITLE_SAFE_INSETS.landscape);
  });

  it("关着时位置一字不改,开着时把框拉进避让区", () => {
    const off = readSubtitleStyle({ x: 0, y: 0.84 });
    expect(subtitleBoxOrigin(off, 220, 56, 1920, 1080)).toEqual({ x: 850, y: 938 });
    const on = readSubtitleStyle({ x: 0, y: 0.84, safe_area: true });
    //: 横屏底部说明栏 12% → 框的下沿压在 1080-129.6 之上。
    expect(subtitleBoxOrigin(on, 220, 56, 1920, 1080)).toEqual({ x: 850, y: 894 });
  });

  it("竖屏同时撞右侧和底部时两条边一起吸回", () => {
    const style = readSubtitleStyle({ x: 0.6, y: 0.9, anchor: "center", safe_area: true });
    expect(subtitleBoxOrigin(style, 500, 70, 1080, 1920)).toEqual({ x: 418, y: 1466 });
  });

  it("框比安全区还宽 / 高时贴住安全区的左上角", () => {
    const style = readSubtitleStyle({ x: 0, y: 0, anchor: "center", safe_area: true });
    expect(subtitleBoxOrigin(style, 200, 100, 100, 100)).toEqual({ x: 8, y: 8 });
  });
});
