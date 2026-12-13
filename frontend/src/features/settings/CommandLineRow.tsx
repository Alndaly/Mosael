import React from "react";
import { Terminal } from "lucide-react";
import { toast } from "sonner";

import { useI18n } from "@/app/preferences";
import type { MessageKey } from "@/app/messages";
import { SettingsGroup, SettingsRow } from "@/components/settings/settings-layout";
import { Button } from "@/components/ui/button";

/**
 * 「安装命令行工具」(ADR 0125 决定 5):在用户的 bin 目录放一个 `mosael`(electron/cli-shim.cjs),
 * 终端里 `mosael agent run "…"`、只会起子进程的宿主里 `mosael mcp` 就能用。钥匙是上面建的应用的令牌(`MOSAEL_TOKEN`)。
 *
 * **只在打包的桌面版里摆**:浏览器里没有桥;开发模式主进程回 null(没有打包的后端二进制)—— 和「开机自启」那行同一个判据。
 */
export function CommandLineRow() {
  const t = useI18n();
  const bridge = window.mosaelDesktop?.commandLine;
  const [status, setStatus] = React.useState<CommandLineStatus | null | "unsupported">(null);
  const [pending, setPending] = React.useState(false);
  React.useEffect(() => {
    if (!bridge) return;
    void bridge.status().then((value) => setStatus(value ?? "unsupported"));
  }, [bridge]);
  if (!bridge || status === null || status === "unsupported") return null;

  const install = () => {
    setPending(true);
    void bridge
      .install()
      .then((value) => {
        setStatus(value ?? "unsupported");
        if (value?.installed) toast.success(t("cliInstalled"));
      })
      .catch((error: unknown) => toast.error(String(error)))
      .finally(() => setPending(false));
  };
  const [key, params] = describe(status);
  const text = Object.entries(params).reduce((line, [name, value]) => line.replaceAll(`{${name}}`, value), t(key));

  return (
    <SettingsGroup title={t("cliTitle")}>
      <SettingsRow
        label={
          <span className="inline-flex items-center gap-2">
            <Terminal size={14} /> mosael
          </span>
        }
        description={text}
      >
        <Button variant="outline" size="sm" loading={pending} disabled={status.foreign} onClick={install}>
          {t(status.installed ? "cliReinstall" : "cliInstall")}
        </Button>
      </SettingsRow>
    </SettingsGroup>
  );
}

/** 这一刻该说哪句话。顺序就是优先级:别人的文件 > 指向旧位置 > 装着(在不在 PATH 上) > 没装。 */
function describe(status: CommandLineStatus): [MessageKey, Record<string, string>] {
  if (status.foreign) return ["cliForeign", { file: status.file }];
  if (status.outdated) return ["cliOutdated", { file: status.file }];
  if (!status.installed) return ["cliNotInstalled", { dir: status.dir }];
  return status.onPath ? ["cliReady", { file: status.file }] : ["cliNotOnPath", { file: status.file, dir: status.dir }];
}
