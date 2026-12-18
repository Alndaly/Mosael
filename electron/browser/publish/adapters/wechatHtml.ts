const ACCENT = "#07c160";

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function renderInline(raw: string): string {
  let text = escapeHtml(raw);
  text = text.replace(/`([^`]+)`/g, '<code style="padding:0.15em 0.35em;color:#c7254e;background-color:#f7f7f7;font-family:Menlo,Monaco,Consolas,monospace;font-size:0.88em;border-radius:3px;">$1</code>');
  text = text.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, `<a href="$2" style="color:${ACCENT};text-decoration:none;border-bottom:1px solid ${ACCENT};">$1</a>`);
  text = text.replace(/\*\*([^*]+)\*\*/g, `<strong style="color:${ACCENT};font-weight:700;">$1</strong>`);
  text = text.replace(/(?<!\*)\*([^*]+)\*(?!\*)/g, '<em style="color:#595959;">$1</em>');
  text = text.replace(/~~([^~]+)~~/g, '<del style="color:#8c8c8c;">$1</del>');
  return text;
}

function isHtmlBody(body: string): boolean {
  return body.includes("data-wechat-publisher") || /^\s*<(?:section|div|article|p|h[1-6]|ul|ol|blockquote|pre|table|figure|img)\b/i.test(body);
}

/**
 * 工作流/智能体交来的正文可能是 Markdown 或纯文本;文档编辑器那条路交来的已经是从 Tiptap 排版好的
 * 内联样式 HTML。这里只负责把前者转成能直接写入腾讯编辑器的基础图文 HTML,不覆盖后者。
 */
export function ensureWechatHtml(body: string): string {
  const source = body.trim();
  if (!source || isHtmlBody(source)) return source;

  const lines = source.replace(/\r\n?/g, "\n").split("\n");
  const blocks: string[] = [];
  const paragraph: string[] = [];
  const flushParagraph = () => {
    if (!paragraph.length) return;
    const content = paragraph.map((line) => renderInline(line)).join("<br>");
    blocks.push(`<p style="margin:1em 0;text-align:justify;">${content}</p>`);
    paragraph.length = 0;
  };

  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const fence = line.match(/^```([\w+-]*)\s*$/);
    if (fence) {
      flushParagraph();
      const code: string[] = [];
      i += 1;
      while (i < lines.length && !/^```\s*$/.test(lines[i])) {
        code.push(lines[i]);
        i += 1;
      }
      i += 1;
      blocks.push(
        `<pre style="margin:1.2em 0;padding:1em;overflow:auto;color:#e6edf3;background-color:#24292f;font-family:Menlo,Monaco,Consolas,monospace;font-size:0.82em;line-height:1.65;border-radius:6px;white-space:pre-wrap;"><code>${escapeHtml(code.join("\n"))}</code></pre>`,
      );
      continue;
    }

    const heading = line.match(/^(#{1,6})\s+(.+)$/);
    if (heading) {
      flushParagraph();
      const level = heading[1].length;
      const sizes: Record<number, string> = { 1: "1.65em", 2: "1.35em", 3: "1.15em", 4: "1em", 5: "1em", 6: "1em" };
      const accent = level === 2 ? `padding:0.15em 0 0.15em 0.65em;border-left:4px solid ${ACCENT};` : "";
      blocks.push(
        `<h${level} style="margin:1.6em 0 0.9em;font-size:${sizes[level]};line-height:1.4;font-weight:700;color:#1f1f1f;${accent}">${renderInline(heading[2])}</h${level}>`,
      );
      i += 1;
      continue;
    }

    if (/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(line)) {
      flushParagraph();
      blocks.push('<hr style="margin:2em auto;border:0;border-top:1px solid #e8e8e8;width:60%;">');
      i += 1;
      continue;
    }

    if (/^\s*>\s?/.test(line)) {
      flushParagraph();
      const quoted: string[] = [];
      while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
        quoted.push(lines[i].replace(/^\s*>\s?/, ""));
        i += 1;
      }
      blocks.push(
        `<blockquote style="margin:1.2em 0;padding:0.8em 1em;color:#595959;background-color:#f7f7f7;border-left:4px solid ${ACCENT};border-radius:2px;"><p style="margin:0.35em 0;">${quoted.map(renderInline).join("<br>")}</p></blockquote>`,
      );
      continue;
    }

    const unordered = /^\s*[-*+]\s+(.+)$/.test(line);
    const ordered = /^\s*\d+[.)]\s+(.+)$/.test(line);
    if (unordered || ordered) {
      flushParagraph();
      const items: string[] = [];
      const matcher = unordered ? /^\s*[-*+]\s+(.+)$/ : /^\s*\d+[.)]\s+(.+)$/;
      while (i < lines.length) {
        const matched = lines[i].match(matcher);
        if (!matched) break;
        items.push(matched[1]);
        i += 1;
      }
      const tag = unordered ? "ul" : "ol";
      const listStyle = unordered ? "disc" : "decimal";
      blocks.push(
        `<${tag} style="margin:1em 0;padding:0 0 0 1.6em;list-style-type:${listStyle};">${items.map((item) => `<li style="margin:0.35em 0;">${renderInline(item)}</li>`).join("")}</${tag}>`,
      );
      continue;
    }

    if (!line.trim()) {
      flushParagraph();
      i += 1;
      continue;
    }

    paragraph.push(line);
    i += 1;
  }
  flushParagraph();

  return `<section data-wechat-publisher="true" style="color:#262626;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Hiragino Sans GB','Microsoft YaHei',Arial,sans-serif;font-size:16px;line-height:1.75;letter-spacing:0.03em;line-break:strict;word-break:normal;overflow-wrap:break-word;">${blocks.join("")}</section>`;
}
