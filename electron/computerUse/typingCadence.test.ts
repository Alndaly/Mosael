import { createRequire } from "node:module";
import { describe, expect, it } from "vitest";

const require = createRequire(import.meta.url);
const { typingPlan, atOnce, KEYSTROKE_MS, TYPING_BUDGET_MS } = require("./typingCadence.cjs") as {
  typingPlan: (text: string, options?: { random?: () => number }) => { text: string; delayMs: number }[];
  atOnce: (text: string) => { text: string; delayMs: number }[];
  KEYSTROKE_MS: number;
  TYPING_BUDGET_MS: number;
};

const middle = () => 0.5;

describe("打字的节奏", () => {
  it("一个字一下;按字形切，中文和 emoji 不会被切成半个", () => {
    const plan = typingPlan("备忘👍🏽a", { random: middle });
    expect(plan.map((stroke) => stroke.text)).toEqual(["备", "忘", "👍🏽", "a"]);
    expect(plan.map((stroke) => stroke.text).join("")).toBe("备忘👍🏽a");
  });

  it("平均每字一个间隔;空格和标点之后停得久一些;最后一下不停", () => {
    const plan = typingPlan("ab, c", { random: middle });
    expect(plan.map((stroke) => stroke.delayMs)).toEqual([KEYSTROKE_MS, KEYSTROKE_MS, 84, 84, 0]);
  });

  it("间隔会抖，不是节拍器", () => {
    const fast = typingPlan("aaa", { random: () => 0 })[0].delayMs;
    const slow = typingPlan("aaa", { random: () => 1 })[0].delayMs;
    expect(fast).toBeLessThan(KEYSTROKE_MS);
    expect(slow).toBeGreaterThan(KEYSTROKE_MS);
  });

  it("长文几个字一组，总时长不超过预算;字一个不少", () => {
    const text = "长".repeat(1000);
    const plan = typingPlan(text, { random: () => 1 });
    expect(plan.length).toBeLessThanOrEqual(Math.floor(TYPING_BUDGET_MS / KEYSTROKE_MS));
    expect(plan.map((stroke) => stroke.text).join("")).toBe(text);
    const total = plan.reduce((sum, stroke) => sum + stroke.delayMs, 0);
    expect(total).toBeLessThanOrEqual(TYPING_BUDGET_MS * 1.35);
  });

  it("空字没有一下;粘贴是一下送完", () => {
    expect(typingPlan("")).toEqual([]);
    expect(atOnce("你好")).toEqual([{ text: "你好", delayMs: 0 }]);
    expect(atOnce("")).toEqual([]);
  });
});
