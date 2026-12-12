import { useI18n } from "@/app/preferences";
import { Checkbox } from "@/components/ui/checkbox";
import { useCardChoices } from "@/features/agent/cardChoices";

/**
 * Computer Use 那张卡(`computer_act`,ADR 0123)上「要批的是什么」之外的那一样:授权开关。
 *
 * 每一步做什么已经写在卡的那一句里(后端按步骤逐条写成人话,元素用名字而不是 e12),这里不再列第二遍;
 * 通用参数表也不画 —— 一堆像素坐标和 ref 对人没有意义,原始载荷仍在「原始数据」里。
 *
 * 开关勾着批 = 这一轮里同一个应用的后续几步不再问(撤不回的一步、碰剪贴板的仍每次问,那几张卡上没有这个开关的
 * 用武之地,后端 `always_asks` 会让卡底写明「每次都要你确认」)。
 */
export function ComputerActPreview({ payload }: { payload: Record<string, unknown> }) {
  const t = useI18n();
  const { values, set } = useCardChoices();
  if (!("keep_app" in values)) return null;
  const app = typeof payload._app === "string" ? payload._app : "";
  return (
    <label className="flex w-fit cursor-pointer items-center gap-2 text-ui-sm" data-slot="computer-card-keep-app">
      <Checkbox checked={values.keep_app} onCheckedChange={(value) => set("keep_app", value === true)} />
      {t("computerCardKeepApp").replace("{app}", app)}
    </label>
  );
}
