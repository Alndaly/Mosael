import {
  renderWechatMarkdown,
  WECHAT_THEMES,
  type WechatFormatOptions,
  type WechatRenderResult,
  type WechatTheme,
} from "@/shared/wechatFormat";

export { WECHAT_THEMES, type WechatFormatOptions, type WechatRenderResult, type WechatTheme };

/** 文档编辑器与工作流/智能体共用同一份公众号排版实现。 */
export function renderNoteForWechat(
  markdown: string,
  _workspaceId: string,
  _locale: string,
  options: WechatFormatOptions,
): WechatRenderResult {
  return renderWechatMarkdown(markdown, options);
}
