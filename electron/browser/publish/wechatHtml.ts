import { renderWechatMarkdown, WECHAT_THEMES, type WechatTheme } from "../../../frontend/src/shared/wechatFormat";

function isHtmlBody(body: string): boolean {
  return body.includes("data-wechat-publisher") || /^\s*<(?:section|div|article|p|h[1-6]|ul|ol|blockquote|pre|table|figure|img)\b/i.test(body);
}

/** 工作流/智能体交来的 Markdown/纯文本与文档编辑器使用同一份公众号排版实现。 */
export function ensureWechatHtml(body: string, theme?: string): string {
  const source = body.trim();
  if (!source || isHtmlBody(source)) return source;
  const resolved: WechatTheme = WECHAT_THEMES.includes(theme as WechatTheme) ? (theme as WechatTheme) : "classic";
  return renderWechatMarkdown(source, { theme: resolved }).html;
}
