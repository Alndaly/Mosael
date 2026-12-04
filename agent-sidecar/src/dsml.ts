/**
 * DeepSeek V4 的 DSML 工具调用兜底。
 *
 * 正常的 OpenAI 兼容服务把工具调用放在 `tool_calls` 里;有些中转 / 本地模板不会解析 DeepSeek 的特殊 token,
 * 把整段调用原样塞进正文:
 *
 * ```text
 * <｜｜​DSML｜｜ calls>
 * <｜｜​DSML｜｜ invoke name="analyze_asset">
 * <｜｜​DSML｜｜ parameter name="asset_id" string="true">…</｜｜​DSML｜｜ parameter>
 * </｜｜​DSML｜｜ invoke>
 * </｜｜​DSML｜｜ calls>
 * ```
 *
 * 模型本身做对了(思考、选工具、参数都对),只是协议层没把它变成 `toolCall`。这里在 sidecar 的流外面补这一层:
 * - 正文流里把 DSML 段扣掉,用户不再看到乱码;
 * - 一轮结束时把解析出的调用写进 `assistant.content[].toolCall`,并把 `stopReason` 改成 `toolUse`,
 *   让 pi 的 Agent 循环照常执行工具、把结果交回模型。
 *
 * 不碰原生 `tool_calls`:只有正文里真的出现 DSML 才改写。
 */
import type { AssistantMessage, AssistantMessageEvent, ToolCall } from "@earendil-works/pi-ai";
import { createAssistantMessageEventStream } from "@earendil-works/pi-ai/utils/event-stream";

const ZW = "\\u200b";
const BAR = "[｜|]";
/** `<｜｜​DSML｜｜ calls>` / `<｜​DSML｜function_calls>` / `<| | DSML | | invoke>` 都认。 */
const START = new RegExp(`<[\\s${ZW}]*${BAR}[\\s${ZW}]*${BAR}?[\\s${ZW}]*DSML`, "i");
const BLOCK_END = new RegExp(`<\\/[^>]*DSML[^>]*?(?:tool_calls|calls|function_calls)[\\s${ZW}]*>`, "i");
const INVOKE_END = new RegExp(`<\\/[^>]*DSML[^>]*?invoke[\\s${ZW}]*>`, "i");
const BLOCK = new RegExp(
  `<[\\s${ZW}]*${BAR}[\\s${ZW}]*${BAR}?[\\s${ZW}]*DSML[^>]*?(?:tool_calls|calls|function_calls)[\\s${ZW}]*>[\\s\\S]*?<\\/[^>]*DSML[^>]*?(?:tool_calls|calls|function_calls)[\\s${ZW}]*>`,
  "gi",
);
const INVOKE = new RegExp(
  `<[\\s${ZW}]*${BAR}[\\s${ZW}]*${BAR}?[\\s${ZW}]*DSML[^>]*?invoke\\s+name=["']([^"']+)["'][^>]*>([\\s\\S]*?)<\\/[^>]*DSML[^>]*?invoke[\\s${ZW}]*>`,
  "gi",
);
const PARAM = new RegExp(
  `<[\\s${ZW}]*${BAR}[\\s${ZW}]*${BAR}?[\\s${ZW}]*DSML[^>]*?parameter\\s+name=["']([^"']+)["']([^>]*)>([\\s\\S]*?)<\\/[^>]*DSML[^>]*?parameter[\\s${ZW}]*>`,
  "gi",
);

/** 正文里有没有 DSML(给 stall 判断 / 测试用)。 */
export function hasDsml(text: string): boolean {
  START.lastIndex = 0;
  return START.test(text);
}

function valueOf(raw: string, attrs: string): unknown {
  const value = raw.trim();
  if (/string\s*=\s*"true"/i.test(attrs)) return value;
  // DeepSeek 对非字符串参数不写 string="true";能解析成 JSON 就按 JSON,否则保持字符串。
  try {
    return JSON.parse(value);
  } catch {
    return value;
  }
}

type ParsedPart = { type: "text"; text: string } | { type: "toolCall"; toolCall: ToolCall };
type Parsed = { text: string; calls: ToolCall[] };

/** 按原文顺序拆:文字、调用、文字…… 工具卡必须留在它出现的位置,不能全堆到段尾。 */
export function parseDsmlParts(text: string): ParsedPart[] {
  const invokes = [...text.matchAll(INVOKE)];
  if (invokes.length === 0) return [{ type: "text", text: cleanMarkup(text) }];
  const parts: ParsedPart[] = [];
  let cursor = 0;
  let index = 0;
  for (const invoke of invokes) {
    const startIndex = invoke.index ?? 0;
    const before = cleanMarkup(text.slice(cursor, startIndex));
    if (before.trim()) parts.push({ type: "text", text: before });
    const name = (invoke[1] ?? "").trim();
    if (name) {
      const args: Record<string, unknown> = {};
      PARAM.lastIndex = 0;
      for (const param of invoke[2].matchAll(PARAM)) args[param[1]] = valueOf(param[3], param[2]);
      parts.push({
        type: "toolCall",
        toolCall: { type: "toolCall", id: `dsml_${index}_${Date.now().toString(36)}`, name, arguments: args as never },
      });
      index += 1;
    }
    cursor = startIndex + invoke[0].length;
  }
  const after = cleanMarkup(text.slice(cursor));
  if (after.trim()) parts.push({ type: "text", text: after });
  return parts;
}

/** 去掉包裹 / 孤立的 DSML 标记,只留下普通文字。 */
function cleanMarkup(text: string): string {
  return text.replace(/<[^>]*DSML[^>]*>/gi, "");
}

/** 把一段正文拆成「普通文字」和「DSML 工具调用」。解析不了的标记按原文留着,不吞内容。 */
export function parseDsml(text: string): Parsed {
  const parts = parseDsmlParts(text);
  return {
    text: parts.filter((part) => part.type === "text").map((part) => part.text).join(""),
    calls: parts.filter((part) => part.type === "toolCall").map((part) => part.toolCall),
  };
}

/** 只去掉正文里的 DSML,不执行(流式过滤和兜底清洗共用)。 */
export function stripDsml(text: string): string {
  return cleanMarkup(text.replace(INVOKE, "").replace(BLOCK, ""));
}

/**
 * 流式正文过滤:DSML 可能跨好几个 delta 到达,所以从可能的 `<` 起先扣住,确认不是标记再放出去。
 * 一轮结束时 `flush()`;没闭合的 DSML 直接丢掉,不把半截 token 漏到界面。
 */
export class DsmlTextFilter {
  private buffered = "";

  push(delta: string): string {
    this.buffered += delta;
    let out = "";
    for (;;) {
      const start = this.buffered.search(START);
      if (start < 0) {
        const keep = lastPossibleStart(this.buffered);
        out += this.buffered.slice(0, keep);
        this.buffered = this.buffered.slice(keep);
        return out;
      }
      out += this.buffered.slice(0, start);
      const tail = this.buffered.slice(start);
      const opener = tail.slice(0, tail.indexOf(">") + 1);
      const closing = /invoke/i.test(opener) ? INVOKE_END : BLOCK_END;
      const end = tail.search(closing);
      if (end < 0) {
        this.buffered = tail;
        return out;
      }
      const match = tail.match(closing);
      this.buffered = tail.slice(end + (match?.[0].length ?? 0));
    }
  }

  flush(): string {
    const buffered = this.buffered;
    this.buffered = "";
    const start = buffered.search(START);
    return start < 0 ? buffered : buffered.slice(0, start);
  }
}

/** 普通正文里最后一个可能是 DSML 开头的 `<`;没有就全放。最多扣 40 字,避免把正常 `<` 拖太久。 */
function lastPossibleStart(text: string): number {
  const at = text.lastIndexOf("<");
  if (at < 0 || text.length - at > 40) return text.length;
  return at;
}

/** 把一轮的助手消息里的 DSML 正文改写成真正的 toolCall。 */
export function normalizeDsmlMessage(message: AssistantMessage): AssistantMessage {
  let changed = false;
  const content: AssistantMessage["content"] = [];
  const calls: ToolCall[] = [];
  for (const part of message.content) {
    if (part.type !== "text") {
      content.push(part);
      continue;
    }
    const parts = parseDsmlParts(part.text);
    const parsed = parseDsml(part.text);
    if (parsed.calls.length === 0) {
      content.push(part);
      continue;
    }
    changed = true;
    for (const piece of parts) {
      if (piece.type === "toolCall") {
        content.push(piece.toolCall);
        calls.push(piece.toolCall);
      } else if (piece.text.trim()) {
        content.push({ ...part, text: piece.text });
      }
    }
  }
  if (!changed) {
    // 没有完整 block,但可能留了半截标记:清掉再交出去。
    const cleaned = message.content.map((part) =>
      part.type === "text" && hasDsml(part.text) ? { ...part, text: stripDsml(part.text) } : part,
    );
    return cleaned.some((part, index) => part !== message.content[index]) ? { ...message, content: cleaned } : message;
  }
  return { ...message, content, stopReason: calls.length > 0 ? "toolUse" : message.stopReason, endTurn: false };
}

/** 给底层事件流套一层:过滤正文、结束时改写最终消息并补 toolcall 事件。 */
export function dsmlStream(
  source: AsyncIterable<AssistantMessageEvent> & { result?: () => Promise<AssistantMessage> },
): ReturnType<typeof createAssistantMessageEventStream> {
  const out = createAssistantMessageEventStream();
  const filter = new DsmlTextFilter();
  const emitText = (event: Extract<AssistantMessageEvent, { type: "text_delta" }>, text: string) => {
    if (text) out.push({ ...event, delta: text });
  };
  void (async () => {
    try {
      for await (const event of source) {
        if (event.type === "text_delta") {
          emitText(event, filter.push(event.delta));
          continue;
        }
        if (event.type === "text_end") {
          emitText({ type: "text_delta", contentIndex: event.contentIndex, delta: "", partial: event.partial }, filter.flush());
          out.push({ ...event, content: stripDsml(event.content) });
          continue;
        }
        if (event.type === "done") {
          const pending = filter.flush();
          if (pending) out.push({ type: "text_delta", contentIndex: 0, delta: pending, partial: event.message });
          const message = normalizeDsmlMessage(event.message);
          if (message !== event.message) {
            let contentIndex = 0;
            for (const part of message.content) {
              if (part.type !== "toolCall" || !part.id.startsWith("dsml_")) {
                contentIndex += 1;
                continue;
              }
              out.push({ type: "toolcall_start", contentIndex, partial: message });
              out.push({ type: "toolcall_end", contentIndex, toolCall: part, partial: message });
              contentIndex += 1;
            }
          }
          out.push({ ...event, reason: message.stopReason === "toolUse" ? "toolUse" : event.reason, message });
          out.end(message);
          return;
        }
        if (event.type === "error") {
          filter.flush();
          out.push(event);
          out.end(event.error);
          return;
        }
        out.push(event);
      }
      out.end(await source.result?.());
    } catch (error) {
      out.push({
        type: "error",
        reason: "error",
        error: {
          role: "assistant",
          content: [{ type: "text", text: error instanceof Error ? error.message : String(error) }],
          stopReason: "error",
          timestamp: Date.now(),
        } as AssistantMessage,
      });
    }
  })();
  return out;
}
