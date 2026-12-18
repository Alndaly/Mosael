/** @vitest-environment jsdom */
import { describe, expect, it } from "vitest";
import { renderNoteForWechat, WECHAT_THEMES } from "./wechatExport";

describe("笔记 → 公众号内联 HTML", () => {
  it("把文档编辑器的 Markdown 结构排成内联样式 HTML", () => {
    const out = renderNoteForWechat(
      "# 标题\n\n正文 **加粗** 和[链接](https://example.com)\n\n- 第一项\n- 第二项\n\n> 引用\n\n`code`",
      "w1",
      "zh-CN",
      { theme: "classic" },
    );
    expect(out.html).toContain("data-wechat-publisher");
    expect(out.html).toContain("font-weight: 700");
    expect(out.html).toContain("border-left:");
    expect(out.html).toContain("https://example.com");
    expect(out.text).toContain("标题");
    expect(out.localImages).toEqual([]);
  });

  it("列表显式保留项目符号/编号,任务列表转成公众号可粘贴标记", () => {
    const out = renderNoteForWechat(
      "- 第一项\n- 第二项\n\n1. 甲\n2. 乙\n\n- [x] 完成\n- [ ] 未完成",
      "w1",
      "zh-CN",
      { theme: "classic" },
    );
    expect(out.html).toContain("list-style-type: disc");
    expect(out.html).toContain("list-style-type: decimal");
    expect(out.html).toContain("☑");
    expect(out.html).toContain("☐");
  });

  it("深色模式输出可读的浅色正文,浅色模式仍用深色正文", () => {
    const light = renderNoteForWechat("正文", "w1", "zh-CN", { theme: "classic" }).html;
    const dark = renderNoteForWechat("正文", "w1", "zh-CN", { theme: "classic", mode: "dark" }).html;
    expect(light.toLowerCase()).toContain("#262626");
    expect(dark.toLowerCase()).toContain("#e6e6e6");
    expect(dark.toLowerCase()).not.toContain("#262626");
  });

  it("每个主题都产出不同样式,且本地图片会被单独识别", () => {
    const raw = `正文\n\n## 小标题\n\n![图](mosael-asset:abc)`;
    const html = new Set(WECHAT_THEMES.map((theme) => renderNoteForWechat(raw, "w1", "zh-CN", { theme }).html));
    expect(html.size).toBe(WECHAT_THEMES.length);
    const withImage = renderNoteForWechat(raw, "w1", "zh-CN", { theme: "classic" });
    expect(withImage.localImages).toEqual(["abc"]);
    expect(withImage.html).toContain("MOSAEL_WX_IMAGE_abc");
  });
});
