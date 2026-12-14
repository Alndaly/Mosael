/**
 * 帧预算与 ref 登记表(ADR 0123 P3)—— 两块纯计算，钉住边界。
 */
import { describe, expect, it } from "vitest";

import { FRAME_BUDGET, fitted, shrinkFactor } from "./frameBudget.cjs";
import { RefRegistry, identities } from "./refRegistry.cjs";

describe("帧预算:长边 ≤ 1280、短边 ≤ 768,各家看图接口都不会再缩", () => {
  it.each([
    [[1000, 700], { width: 1000, height: 700, factor: 1 }],
    //: Retina 下的 1440×900 窗口 = 2880×1800:长边要缩 2.25,短边要缩 2.34 —— 取大的那个。
    [[2880, 1800], { width: 1229, height: 768 }],
    //: 竖长的手机投屏:短边是宽。
    [[600, 1300], { width: 591, height: 1280 }],
  ])("%j → %j", ([width, height], expected) => {
    expect(fitted(width, height, FRAME_BUDGET)).toMatchObject(expected);
  });

  it("缩出来的帧总在预算之内", () => {
    for (const [width, height] of [[5120, 2880], [3024, 1964], [1920, 1080], [768, 4000]]) {
      const frame = fitted(width, height);
      expect(Math.max(frame.width, frame.height)).toBeLessThanOrEqual(FRAME_BUDGET.longEdge);
      expect(Math.min(frame.width, frame.height)).toBeLessThanOrEqual(FRAME_BUDGET.shortEdge);
    }
    expect(shrinkFactor(0, 100)).toBe(1);
  });
});

describe("ref 登记表", () => {
  it("身份:有 AXIdentifier 用它;否则角色 + 标题 + 同名里的第几个", () => {
    expect(identities([
      { role: "AXButton", title: "OK" },
      { role: "AXButton", title: "OK" },
      { role: "AXButton", title: "Cancel", identifier: "cancel" },
    ])).toEqual(["AXButton|OK|0", "AXButton|OK|1", "#cancel|0"]);
    //: 标识不唯一(备忘录列表里每一格同一个)时，靠序号分开 —— 一帧里不会有两个控件同一个 ref。
    expect(identities([{ identifier: "cell" }, { identifier: "cell" }])).toEqual(["#cell|0", "#cell|1"]);
    expect(identities([{ role: "button", name: "生成" }], (one) => (one as { name: string }).name)).toEqual(["button|生成|0"]);
  });

  it("号只增不减;界面之间互不影响;超出上限先忘最久没出现的那个", () => {
    const refs = new RefRegistry({ maxPerSurface: 2 });
    expect(refs.assign("pid:1", ["a", "b"])).toEqual(["e1", "e2"]);
    expect(refs.assign("pid:2", ["a"])).toEqual(["e1"]);
    expect(refs.assign("pid:1", ["b", "c"])).toEqual(["e2", "e3"]);
    //: a 最久没出现，被忘了;再出现就拿新号，不会顶回 e1。
    expect(refs.assign("pid:1", ["a"])).toEqual(["e4"]);
  });
});
