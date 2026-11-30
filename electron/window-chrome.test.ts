import { createRequire } from "node:module";

import { describe, expect, it } from "vitest";

const require = createRequire(import.meta.url);
const { WINDOW_CHROME_HEIGHT, TITLE_BAR_OVERLAY_HEIGHT } = require("./window-chrome.cjs");

describe("Windows 原生窗口按钮叠层", () => {
  it("比顶栏矮 1px,顶栏的 border-b 才不会被它整条盖掉", () => {
    //: 叠层高度就是它盖住页面的高度。等于 56px 时右上角三颗按钮下面没有分割线,
    //: 2026-12-01 维护者从截图里报出来的就是这个。
    expect(TITLE_BAR_OVERLAY_HEIGHT).toBe(WINDOW_CHROME_HEIGHT - 1);
  });
});
