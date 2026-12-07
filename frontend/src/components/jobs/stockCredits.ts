/**
 * 导出任务结果里的网络素材署名(ADR 0117 §6,后端 media/credits.py 收的那一份)→ 一份能直接贴进视频简介的纯文本。
 *
 * 一条素材一段:第一行「标题 · 作者 · 许可」,下面依次是来源页、许可原文链接(有才写)。纯文本而不是 Markdown ——
 * 发布平台的简介框大多不认 Markdown,链接原样贴进去反而能点。
 */

export interface StockCredit {
  title: string;
  creator: string;
  license: string;
  page_url: string;
  license_url: string;
  provider: string;
}

/** 从任务结果里认出署名条目;认不出的(不是对象、全空)不要。 */
export function readStockCredits(result: unknown): StockCredit[] {
  const raw = result && typeof result === "object" ? (result as { credits?: unknown }).credits : undefined;
  if (!Array.isArray(raw)) return [];
  const text = (value: unknown) => (typeof value === "string" ? value.trim() : "");
  return raw.flatMap((one) => {
    if (!one || typeof one !== "object") return [];
    const entry = one as Record<string, unknown>;
    const credit = {
      title: text(entry.title) || text(entry.asset_name),
      creator: text(entry.creator),
      license: text(entry.license),
      page_url: text(entry.page_url),
      license_url: text(entry.license_url),
      provider: text(entry.provider),
    };
    return Object.values(credit).some(Boolean) ? [credit] : [];
  });
}

export function stockCreditsText(credits: readonly StockCredit[], heading: string): string {
  const blocks = credits.map((one) => {
    const head = [one.title || one.provider, one.creator, one.license].filter(Boolean).join(" · ");
    return [head, one.page_url, one.license_url].filter(Boolean).join("\n");
  });
  return `${[heading, ...blocks].join("\n\n")}\n`;
}
