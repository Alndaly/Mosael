import React from "react";
import { Brain } from "lucide-react";

import type { CapabilityModel, ProviderDefault } from "@/api/client";
import { useI18n } from "@/app/preferences";
import { SETTINGS_FIELD_WIDTH } from "@/components/settings/settings-layout";
import { OptionPicker } from "@/components/ui/option-picker";
import { offeredThinkingLevels, thinkingLevelLabel } from "@/features/agent/thinkingLevels";

export type ThinkingLevel = NonNullable<ProviderDefault["thinking_level"]>;

/** 跟随对话时不知道会是哪个模型:四档都列,发不出的那一档由运行时按模型能发的就近取(pi 的 clampThinkingLevel)。 */
const ANY_MODEL_LEVELS: readonly ThinkingLevel[] = ["off", "low", "medium", "high"];

/**
 * 子智能体思考到哪一档(ADR 0126 决定 1)。
 *
 * 和会话的思考档同一套词、同一套规则(`thinkingLevelLabel`):选了具体模型,就只列**这个模型发得出的**那几档 ——
 * 猜错一个值就是整轮 400;跟随对话时模型未知,四档都列,运行时按模型就近取。
 * 一档都发不出的模型只剩「模型默认」,按不动 —— 位置留着,读得出为什么。
 */
export function SubagentThinkingPicker({
  value,
  model,
  onChange,
  disabled,
}: {
  value: ThinkingLevel;
  /** 选定的模型;`null` = 跟随对话的模型。 */
  model: CapabilityModel | null;
  onChange: (level: ThinkingLevel) => void;
  disabled?: boolean;
}) {
  const t = useI18n();
  const levels: readonly string[] = model ? model.thinking_levels ?? [] : ANY_MODEL_LEVELS;
  const offered = offeredThinkingLevels(levels).filter((level): level is ThinkingLevel =>
    (ANY_MODEL_LEVELS as readonly string[]).includes(level),
  );
  return (
    <OptionPicker
      key={value}
      value={offered.includes(value) ? value : "off"}
      onChange={(next) => onChange(offered.find((level) => level === next) ?? "off")}
      disabled={disabled || offered.length < 2}
      ariaLabel={t("agentSubagentThinking")}
      icon={<Brain className="size-3.5 opacity-70" />}
      options={offered.map((level) => ({ value: level, label: thinkingLevelLabel(level, levels, t) }))}
      className={SETTINGS_FIELD_WIDTH}
    />
  );
}
