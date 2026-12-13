import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  listCapabilityModels,
  listProviderDefaults,
  listProviderProfiles,
  setProviderDefault,
  type ProviderDefault,
} from "@/api/client";
import { providerKeys } from "@/api/queryKeys";
import { useI18n } from "@/app/preferences";
import { SETTINGS_FIELD_WIDTH, SettingsGroup, SettingsRow } from "@/components/settings/settings-layout";
import { OptionPicker } from "@/components/ui/option-picker";
import { gotoSettings } from "@/lib/deepLink";
import { BrokenChoiceNotice, modelChoiceOptions, modelChoiceValue, NO_MODEL, parseModelChoice } from "./defaultModelChoice";
import { SubagentThinkingPicker, type ThinkingLevel } from "./SubagentThinkingPicker";

/** 后端 `DEFAULT_ROLES` 里的那一格:按用途存,挑的是对话模型(`backend/app/domain/providers/defaults.py`)。 */
const SUBAGENT_SLOT = "subagent";
const SUBAGENT_MODELS = "chat";

type SubagentChoice = { provider_profile_id: string | null; model: string; thinking_level: ThinkingLevel };

/**
 * 「智能体 → 子智能体」:子智能体用哪个模型、思考到哪一档(ADR 0126 决定 1)。
 * 页名与说明在声明层(`settingsSections` 的 `withPageHeader`),这里只画那一组。
 *
 * **为什么在智能体页、不在「AI 对话」供应商页。** 供应商页回答的是「这种能力用哪一家的哪个模型、连接怎么配」;
 * 这一格回答的是「智能体派活时怎么做」—— 和记忆、技能、自动放行同一类。它挑的虽然也是对话模型,
 * 存的地方也和默认模型同一张表(按用途的一格),但那是存储上的事,不是它归哪。
 *
 * - 模型空着 = **跟随对话的模型**,是一个有答案的选项,不是「没设」;
 * - 一次写整格(模型 + 思考档):后端整格覆盖,只改一样时另一样照当前值带上,漏带就被清掉;
 * - 选的模型所在的连接坏了,运行时跟随对话 —— 这里照样标出来,修它要去「AI 对话」那一页。
 */
export function SubagentModelSection() {
  const t = useI18n();
  const qc = useQueryClient();
  const defaults = useQuery({ queryKey: providerKeys.defaults(), queryFn: listProviderDefaults });
  const providers = useQuery({ queryKey: providerKeys.profiles(), queryFn: listProviderProfiles });
  //: 和「AI 对话」那页的默认模型读同一份清单(同一个 queryKey,不多打一次请求)。
  const candidates = useQuery({
    queryKey: providerKeys.capabilityModels(SUBAGENT_MODELS),
    queryFn: () => listCapabilityModels(SUBAGENT_MODELS),
    staleTime: 30_000,
  });

  const current: ProviderDefault | undefined = (defaults.data ?? []).find((row) => row.capability === SUBAGENT_SLOT);
  const choice: SubagentChoice = {
    provider_profile_id: current?.provider_profile_id ?? null,
    model: current?.model ?? "",
    thinking_level: current?.thinking_level ?? "off",
  };
  const currentValue = modelChoiceValue(choice.provider_profile_id, choice.model);
  const options = candidates.data ?? [];
  const selected = options.find((item) => modelChoiceValue(item.provider_profile_id, item.model) === currentValue) ?? null;
  const connection = (providers.data ?? []).find((profile) => profile.id === choice.provider_profile_id);

  const save = useMutation({
    mutationFn: (next: SubagentChoice) => setProviderDefault(SUBAGENT_SLOT, next),
    onSuccess: () => void qc.invalidateQueries({ queryKey: providerKeys.defaults() }),
  });

  return (
    <SettingsGroup title={t("agentSubagentGroup")}>
      <SettingsRow label={t("agentSubagentModel")} description={t("agentSubagentModelDesc")}>
        <div className="grid min-w-0 justify-items-end gap-1.5">
          {/* 一条连接下几十个模型是常态,超过阈值 OptionPicker 自己换成可搜索的那一版。 */}
          <OptionPicker
            key={currentValue}
            value={currentValue}
            ariaLabel={t("agentSubagentModel")}
            onChange={(value) => save.mutate({ ...choice, ...parseModelChoice(value) })}
            options={[
              { value: NO_MODEL, label: t("agentSubagentFollow"), description: t("agentSubagentFollowHint") },
              ...modelChoiceOptions(options, t),
            ]}
            className={SETTINGS_FIELD_WIDTH}
          />
          {currentValue !== NO_MODEL && (
            <BrokenChoiceNotice
              connection={connection}
              message="agentSubagentBroken"
              fixConnection={() => gotoSettings("providers:chat")}
            />
          )}
        </div>
      </SettingsRow>
      <SettingsRow label={t("agentSubagentThinking")} description={t("agentSubagentThinkingDesc")}>
        <SubagentThinkingPicker
          value={choice.thinking_level}
          model={selected}
          onChange={(level) => save.mutate({ ...choice, thinking_level: level })}
        />
      </SettingsRow>
    </SettingsGroup>
  );
}
