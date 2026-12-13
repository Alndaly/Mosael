/**
 * 一串消息里供应商报回来的真实用量 —— 主智能体、轮前压缩、子智能体共用这一份算法。
 *
 * 以前这里只回 `{ requests: 1 }`,一个 token 数都没有 —— 于是后端的 `_turn_metering` 走兜底分支,
 * **按字符数估算**并打上 `token_estimate: true`。也就是说用量图表与费用统计一直是估算值,
 * 而 pi 本来就在每条助手消息上带着供应商回报的真实数字。
 *
 * 一轮可能有多条助手消息(工具调用会触发后续 LLM 调用),所以要累加而不是取最后一条。
 * 字段名对齐后端 `_turn_metering` 认的那组(input_tokens / output_tokens / total_tokens),
 * 认到了就不会再估算。cacheRead/cacheWrite 另记:它们计价不同,压平进 input 会让费用偏高。
 */

/** 助手消息报的用量之和。**一条都没读到就是空对象** —— 要不要退回估算由调用方定(见 `collectUsage`)。 */
export function spentIn(messages: readonly unknown[], startIndex = 0): Record<string, number> {
  let input = 0, output = 0, cacheRead = 0, cacheWrite = 0, reasoning = 0, requests = 0;
  for (const message of messages.slice(startIndex)) {
    const usage = (message as { role?: string; usage?: Record<string, number> }).usage;
    if (!usage || (message as { role?: string }).role !== "assistant") continue;
    requests += 1;
    input += usage.input ?? 0;
    output += usage.output ?? 0;
    cacheRead += usage.cacheRead ?? 0;
    cacheWrite += usage.cacheWrite ?? 0;
    reasoning += usage.reasoning ?? 0;
  }
  if (requests === 0) return {};
  const out: Record<string, number> = {
    requests,
    input_tokens: input,
    output_tokens: output,
    total_tokens: input + output,
  };
  if (cacheRead) out.cache_read_tokens = cacheRead;
  if (cacheWrite) out.cache_write_tokens = cacheWrite;
  if (reasoning) out.reasoning_tokens = reasoning;
  return out;
}

/**
 * 一轮的用量:读到了就是真实数字;一条都没读到就别硬报 0 —— 那会让后端以为拿到了真实用量而跳过估算,
 * 结果是费用恒为 0,比估算更糟。宁可报一次请求,让后端退回估算。
 */
export function collectUsage(messages: readonly unknown[], startIndex = 0): Record<string, number> {
  const spent = spentIn(messages, startIndex);
  return Object.keys(spent).length > 0 ? spent : { requests: 1 };
}

/** 摘要与正式回答、几个子智能体都是各自真实的调用;逐字段相加,不能把历史消息的 usage 再扫一遍。 */
export function mergeUsage(...records: readonly Record<string, number>[]): Record<string, number> {
  const out: Record<string, number> = {};
  for (const record of records) {
    for (const [key, value] of Object.entries(record)) out[key] = (out[key] ?? 0) + value;
  }
  return out;
}
