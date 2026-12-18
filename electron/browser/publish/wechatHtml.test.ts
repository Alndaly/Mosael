import { describe, expect, it } from "vitest";
import { ensureWechatHtml } from "./wechatHtml";

describe("ensureWechatHtml", () => {
  it("已排版的公众号 HTML 原样通过", () => {
    const html = '<div data-wechat-publisher="true" style="color:#262626"><p>正文</p></div>';
    expect(ensureWechatHtml(html)).toBe(html);
  });

  it("Markdown / 纯文本转成内联样式公众号 HTML", () => {
    const html = ensureWechatHtml("# 标题\n\n**加粗** 和[链接](https://example.com)\n\n- 一\n- 二\n\n> 引用");
    expect(html).toContain("data-wechat-publisher");
    expect(html).toContain("font-size: 1.65em");
    expect(html).toContain("color: #07c160");
    expect(html).toContain("https://example.com");
    expect(html).toContain("list-style-type: disc");
    expect(html).toContain("<blockquote");
  });

  it("纯文本转义 HTML 并保留段落", () => {
    const html = ensureWechatHtml("a < b & c");
    expect(html).toContain("a &lt; b &amp; c");
  });
});
