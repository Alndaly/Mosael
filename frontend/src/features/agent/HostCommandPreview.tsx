import { useI18n } from "@/app/preferences";
import { Checkbox } from "@/components/ui/checkbox";
import { useCardChoices } from "@/features/agent/cardChoices";

/**
 * 本机命令那张卡(`host_run_command`)上的授权开关:「本会话允许 `<前缀>` 在 `<信任目录>` 里运行」(ADR 0125 决定 6)。
 *
 * 命令和工作目录已经写在卡的那一句里,这里不再列第二遍;只放这一个开关。前缀和信任目录是后端开卡时算好的
 * (`_prefix`、`_root`)—— 勾着批,记下的就是这里写的那一条。后端给不出前缀的命令(`ls`、带选项开头的 `git -C …`)
 * 卡上没有 `_prefix`,这里就什么都不画。开关缺省关:这是 `external` 档里唯一能「本会话允许」的口子,要人自己勾。
 */
export function HostCommandPreview({ payload }: { payload: Record<string, unknown> }) {
  const t = useI18n();
  const { values, set } = useCardChoices();
  const prefix = Array.isArray(payload._prefix) ? payload._prefix.map(String) : null;
  const root = typeof payload._root === "string" ? payload._root : "";
  if (!prefix || !root || !("allow_prefix" in values)) return null;
  return (
    <label className="flex w-fit cursor-pointer items-start gap-2 text-ui-sm" data-slot="host-command-allow-prefix">
      <Checkbox
        className="mt-[3px]"
        checked={values.allow_prefix}
        onCheckedChange={(value) => set("allow_prefix", value === true)}
      />
      <span className="min-w-0 [overflow-wrap:anywhere]">
        {t("hostCommandAllowPrefix")
          .replace("{prefix}", prefix.join(" "))
          .replace("{root}", root)}
      </span>
    </label>
  );
}
