/**
 * X 帖子加权长度：URL 固定 23，ASCII/Latin 1，CJK/全角/emoji 2。
 * 与后端 `backend/app/domain/publish/__init__.py` 的 x_weighted_length 保持同一口径。
 */
export function xWeightedLength(text: string): number {
  const links = text.match(/https?:\/\/\S+|www\.\S+/g) ?? [];
  const stripped = text.replace(/https?:\/\/\S+|www\.\S+/g, "");
  let weight = 23 * links.length;
  for (const ch of stripped) {
    const cp = ch.codePointAt(0) ?? 0;
    weight += cp <= 0x10ff || (cp >= 0x2000 && cp <= 0x206f) ? 1 : 2;
  }
  return weight;
}
