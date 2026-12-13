import type { CapabilityModel, ProviderProfile } from "@/api/client";
import type { MessageKey } from "@/app/messages";
import { useI18n } from "@/app/preferences";
import { Button } from "@/components/ui/button";
import type { PickerOption } from "@/components/ui/option-picker";
import { gotoSettings } from "@/lib/deepLink";
import { formedGroups, generationPickerEntry } from "@/lib/entryNames";
import { PROVIDER_FIX_ATTR, providerProblem, providerRowId, type ProviderProblem } from "./providerProblem";

/**
 * 「在设置里挑一个模型」的几样共用零件:供应商页的默认模型(`ProviderDefaultsSection`)和
 * 智能体页的子智能体模型(`SubagentModelSection`)挑的是同一种东西 —— 一条连接下的一个模型 ——
 * 选项长什么样、值怎么编、默认的那条连接坏了怎么说,两处必须一样。
 */

/** 「没挑」那一项的值。这一格永远有值,没挑也是一个能读的选项(各处自己写它叫什么)。 */
export const NO_MODEL = "__none__";

type Choice = { provider_profile_id: string | null; model: string };

/** 值必须同时含连接与模型:同一个模型 id 可能出现在两条连接下(同一端点配了两把 key)。 */
export function modelChoiceValue(providerId: string | null | undefined, model: string | null | undefined): string {
  return providerId && model ? `${providerId}::${model}` : NO_MODEL;
}

export function parseModelChoice(value: string): Choice {
  if (value === NO_MODEL) return { provider_profile_id: null, model: "" };
  const [providerId, ...rest] = value.split("::");
  return { provider_profile_id: providerId, model: rest.join("::") };
}

/**
 * 候选模型的选项。两层名字(ADR 0045):主名是这个模型自己的,第二行说它来自哪条连接;有表单的工作流的几个入口挨着、
 * 各自一行(第二行写「完整工作流」/「来自 X」)。和 AI Studio、画板同一种样子;记得住原始 model id 的人仍然搜得到。
 */
export function modelChoiceOptions(items: readonly CapabilityModel[], t: (key: MessageKey) => string): PickerOption[] {
  const formed = formedGroups(items);
  return items.map((item) => ({
    value: modelChoiceValue(item.provider_profile_id, item.model),
    ...generationPickerEntry(
      { model: item.model, model_label: item.display_name || item.model, profile_name: item.provider_name, group: item.group },
      formed,
      t,
    ),
  }));
}

const PROBLEM_TEXT: Record<ProviderProblem, MessageKey> = {
  disabled: "providerDefaultBroken_disabled",
  unauthorized: "providerDefaultBroken_unauthorized",
  expired: "providerDefaultBroken_expired",
  noKey: "providerDefaultBroken_noKey",
  cloudSignedOut: "providerDefaultBroken_cloudSignedOut",
};

/** 那条连接就在这一页上(供应商页):滚过去,把焦点交给修它的那颗按钮(授权 / 填密钥);停用的交给那一行本身。 */
export function focusConnectionRow(profileId: string): void {
  const row = document.getElementById(providerRowId(profileId));
  if (!row) return;
  row.scrollIntoView({ behavior: "smooth", block: "center" });
  (row.querySelector<HTMLElement>(`[${PROVIDER_FIX_ATTR}]`) ?? row).focus({ preventScroll: true });
}

/**
 * 选中的模型所在的连接现在用不了(未授权、没填密钥、停用、Cloud 没登录)。此前默认模型那一行毫无提示,
 * 用到时才报错,回到设置页也看不出就是坏的那条(体检 UM-23)。没问题时什么都不画。
 *
 * `fixConnection` 由所在页决定:连接在本页就滚过去,不在就跳到它那一页。Cloud 没登录一律去账户页登录。
 * `message` 给后果和默认模型不一样的那一格用(子智能体的连接坏了不报错,而是跟随对话的模型)。
 */
export function BrokenChoiceNotice({
  connection,
  fixConnection,
  message,
}: {
  connection: ProviderProfile | undefined;
  fixConnection: (profileId: string) => void;
  message?: MessageKey;
}) {
  const t = useI18n();
  const problem = connection ? providerProblem(connection) : null;
  if (!connection || !problem) return null;
  return (
    <p data-default-broken={problem} className="m-0 flex flex-wrap items-center gap-x-2 gap-y-1 text-ui-xs text-destructive">
      <span>{t(message ?? PROBLEM_TEXT[problem]).replace("{name}", connection.name)}</span>
      <Button
        variant="outline"
        size="xs"
        onClick={() => (problem === "cloudSignedOut" ? gotoSettings("account") : fixConnection(connection.id))}
      >
        {t("providerDefaultFix")}
      </Button>
    </p>
  );
}
