import type { MessageKey } from "@/app/messages";

/** 下拉里列哪几档:模型发得出的那几档,前面总有一档 `off`(关不掉的模型上它叫「模型默认」,见 ThinkingLevelPicker 里的说明)。 */
export function offeredThinkingLevels(levels: readonly string[]): string[] {
  return levels.includes("off") ? [...levels] : ["off", ...levels];
}

/**
 * 一档叫什么。会话的思考档与「设置 → 子智能体」那一格共用这一份(ADR 0126 决定 1),两处读起来是同一套词。
 *
 * - `off` 在关得掉的模型上是「关闭」,关不掉的(k3)上是「模型默认」—— 我们确实没关掉它,只是没提要求;
 * - 只有开 / 关两档时,「低」这个名字没有意义 —— 它不是三档里的低,它就是"开"。判据看**列出来的**有几档:
 *   k3 补上「模型默认」之后是三档,那时「低」就是低。
 */
export function thinkingLevelLabel(level: string, levels: readonly string[], t: (key: MessageKey) => string): string {
  if (level === "off") return levels.includes("off") ? t("agentThinkingOff") : t("agentThinkingModelDefault");
  if (level === "low") return offeredThinkingLevels(levels).length === 2 ? t("agentThinkingOn") : t("agentThinkingLow");
  return level === "medium" ? t("agentThinkingMedium") : t("agentThinkingHigh");
}
