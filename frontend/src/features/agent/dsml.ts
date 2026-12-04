/** 旧消息 / 模型偶发把 DeepSeek DSML 工具标记写进正文:展示前扣掉,不让乱码留在对话里。
 *
 * 新轮次由 sidecar 的 dsml.ts 在流里处理;这里只负责已经落库的历史消息和兜底。
 * 标记可能是 `<｜｜​DSML｜｜ calls>`、`<｜​DSML｜function_calls>`、`tool_calls` 或带空格变体。
 */
const BAR = "[｜|]";
const ZW = "\\u200b";
const BLOCK = new RegExp(
  `<[\\s${ZW}]*${BAR}[\\s${ZW}]*${BAR}?[\\s${ZW}]*DSML[^>]*?(?:tool_calls|calls|function_calls)[\\s${ZW}]*>[\\s\\S]*?<\\/[^>]*DSML[^>]*?(?:tool_calls|calls|function_calls)[\\s${ZW}]*>`,
  "gi",
);
const INVOKE = new RegExp(
  `<[\\s${ZW}]*${BAR}[\\s${ZW}]*${BAR}?[\\s${ZW}]*DSML[^>]*?invoke[^>]*>[\\s\\S]*?<\\/[^>]*DSML[^>]*?invoke[\\s${ZW}]*>`,
  "gi",
);

export function stripDsml(text: string): string {
  return text
    .replace(INVOKE, "")
    .replace(BLOCK, "")
    // 没闭合的块多半是草稿被中断:把已出现的标记行扣掉,正文照常留着。
    .replace(/<[^>]*DSML[^>]*>/gi, "")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}
