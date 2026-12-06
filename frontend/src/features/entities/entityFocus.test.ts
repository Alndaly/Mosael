import { describe, expect, it } from "vitest";

import type { Entity } from "@/api/client";
import { focusChoices, focusForRequest } from "./entityFocus";

const ref = (role: string, label: string) => ({ role, label }) as Entity["references"][number];

describe("这次用哪一套", () => {
  it("选项是这种用途下起过的名字:同名一套只列一次、按先后,没起名的不算", () => {
    const entity = { references: [ref("outfit", "冬装"), ref("expression", "微笑"), ref("outfit", ""), ref("outfit", "夏装"), ref("outfit", "冬装")] };
    expect(focusChoices(entity, "outfit")).toEqual(["冬装", "夏装"]);
    expect(focusChoices(entity, "mood")).toEqual([]);
  });

  it("请求里只带还引用着、确实点了名的资产", () => {
    const focus = { e1: { outfit: "冬装" }, e2: {}, gone: { expression: "微笑" } };
    expect(focusForRequest([{ id: "e1" }, { id: "e2" }], focus)).toEqual({ e1: { outfit: "冬装" } });
    expect(focusForRequest([], focus)).toEqual({});
  });
});
