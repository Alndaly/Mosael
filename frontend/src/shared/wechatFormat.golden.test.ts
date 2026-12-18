import { describe, expect, it } from "vitest";

import { renderWechatMarkdown } from "./wechatFormat";

describe("wechatFormat golden", () => {
  it("protects Chinese punctuation and strips internal note links", () => {
    const out = renderWechatMarkdown("你好，[笔记](mosael-note:abc) 世界", { theme: "classic" });
    expect(out.html).toContain("你好\u2060，");
    expect(out.html).toContain("笔记");
    expect(out.html).not.toContain("mosael-note:");
  });

  it("renders nested lists", () => {
    const out = renderWechatMarkdown("- 父项\n  - 子项\n- 兄项", { theme: "classic" });
    expect(out.html).toContain("<ul");
    expect(out.html).toContain("父项");
    expect(out.html).toContain("子项");
    expect((out.html.match(/<ul/g) ?? []).length).toBe(2);
  });

  it("highlights known code fence tokens without leaking HTML", () => {
    const out = renderWechatMarkdown("```ts\nconst value = 42 // note\nconst html = \"<b>\"\n```", { theme: "classic" });
    expect(out.html).toContain('style="color: #D73A49;">const</span>');
    expect(out.html).toContain('style="color: #005CC5;">42</span>');
    expect(out.html).toContain('style="color: #6A737D;">// note</span>');
    expect(out.html).toContain("&lt;b&gt;");
    expect(out.html).not.toContain("<b>");
  });

  it("renders tables, code languages and task markers", () => {
    const md = "| 列A | 列B |\n| --- | --- |\n| 1 | 2 |\n\n```ts\nconst a = 1\n```\n\n- [x] 完成\n- [ ] 未完成";
    const out = renderWechatMarkdown(md, { theme: "classic" });
    expect(out.html).toContain("<table");
    expect(out.html).toContain("<th");
    expect(out.html).toContain('data-language="ts"');
    expect(out.html).toContain("☑");
    expect(out.html).toContain("☐");
  });

});

describe("wechatFormat table and continuation parity", () => {
  it("handles aligned tables, escaped pipes and list continuation lines", () => {
    const md = "| 名称 | 值 | 备注 |\n| :--- | :---: | ---: |\n| A\\|B | 1 | 右对齐 |\n\n- 第一项\n  续行内容";
    const out = renderWechatMarkdown(md, { theme: "classic" });
    expect(out.html).toContain("text-align: left;");
    expect(out.html).toContain("text-align: center;");
    expect(out.html).toContain("text-align: right;");
    expect(out.html).toContain("A|B");
    expect(out.html).toContain("第一项<br>续行内容");
  });
});
