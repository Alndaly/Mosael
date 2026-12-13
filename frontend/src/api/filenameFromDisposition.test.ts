import { describe, expect, it } from "vitest";

import { filenameFromDisposition } from "@/api/transport";

/** 导出类接口的文件名由后端定(`Content-Disposition`),界面照它存(见 transport.apiFile)。 */
describe("filenameFromDisposition", () => {
  it("优先 RFC 5987 那一格:中文名原样还原", () => {
    expect(
      filenameFromDisposition(`attachment; filename="____ 2026-12-14.md"; filename*=UTF-8''${encodeURIComponent("整理素材 2026-12-14.md")}`),
    ).toBe("整理素材 2026-12-14.md");
  });

  it("只有 ASCII 那格就用它,带不带引号都认", () => {
    expect(filenameFromDisposition('attachment; filename="notes.md"')).toBe("notes.md");
    expect(filenameFromDisposition("attachment; filename=notes.md")).toBe("notes.md");
  });

  it("编码坏了退到 ASCII 那格;什么都没有是 null(调用方用自己的兜底名)", () => {
    expect(filenameFromDisposition(`attachment; filename="ok.md"; filename*=UTF-8''%E5%AF`)).toBe("ok.md");
    expect(filenameFromDisposition(null)).toBeNull();
    expect(filenameFromDisposition("inline")).toBeNull();
  });
});
