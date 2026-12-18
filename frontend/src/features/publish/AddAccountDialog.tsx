import React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { toast } from "sonner";

import { createPublishAccount, listPublishPlatforms, type PublishPlatform, type Workspace } from "@/api/client";
import { publishKeys } from "@/api/queryKeys";
import { useI18n } from "@/app/preferences";
import { InlineMarkdown } from "@/components/markdown/InlineMarkdown";
import { Button } from "@/components/ui/button";
import { DIALOG_FIELD, ModalShell } from "@/components/app/modals";
import { Input } from "@/components/ui/input";
import { OptionPicker } from "@/components/ui/option-picker";

/** 添加发布账号(= 挂平台的浏览器池档案):选平台 + 配置 + 代理。归口「浏览器池」——账号的「增」和
 *  「管」都在池里,发布页专心做发布。建成后同时刷新 publish-accounts 与 browser-profiles 两处列表。 */
export function AddAccountDialog({
  open,
  workspace,
  onClose,
}: {
  open: boolean;
  workspace: Workspace;
  onClose: () => void;
}) {
  const t = useI18n();
  const qc = useQueryClient();
  const [platform, setPlatform] = React.useState("douyin");
  const [name, setName] = React.useState("");
  const [config, setConfig] = React.useState<Record<string, string>>({});
  const [proxy, setProxy] = React.useState("");

  const platforms = useQuery({ queryKey: publishKeys.platforms(), queryFn: listPublishPlatforms, enabled: open, staleTime: Infinity });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: publishKeys.accounts(workspace.id) });
    void qc.invalidateQueries({ queryKey: ["browser-profiles", workspace.id] });
  };

  const meta = (platforms.data ?? []).find((item) => item.platform === platform) ?? null;
  const configSpecs = Object.entries(
    (meta?.config ?? {}) as Record<string, { label?: string; description?: string; required?: boolean }>,
  );

  const create = useMutation({
    mutationFn: () =>
      createPublishAccount({
        workspace_id: workspace.id,
        platform,
        name: name.trim() || meta?.label || platform,
        config,
        proxy: proxy.trim() || null,
      }),
    onSuccess: () => {
      setName("");
      setConfig({});
      setProxy("");
      refresh();
      toast.success(t("publishAccountAdded"));
      onClose();
    },
    onError: (error: Error) => toast.error(t("publishAccountFailed"), { description: error.message }),
  });

  return (
    <ModalShell
      open={open}
      onOpenChange={(next) => !next && onClose()}
      title={t("publishAccountAdd")}
      footer={
        <>
          <Button variant="outline" size="sm" onClick={onClose}>{t("close")}</Button>
          <Button size="sm" loading={create.isPending} onClick={() => create.mutate()}>
            <Plus size={13} /> {t("publishAccountAdd")}
          </Button>
        </>
      }
    >
      <div className="grid gap-2">
        <label className={DIALOG_FIELD}>
          <span>{t("publishPlatform")}</span>
          <OptionPicker
            value={platform}
            onChange={(value) => {
              setPlatform(value);
              setConfig({});
            }}
            options={(platforms.data ?? []).map((item: PublishPlatform) => ({
              value: item.platform,
              label: item.label,
              keywords: [item.platform],
            }))}
          />
          {meta && (
            <small>
              <InlineMarkdown text={meta.description} />
            </small>
          )}
        </label>
        <label className={DIALOG_FIELD}>
          <span>{t("publishAccountName")}</span>
          <Input value={name} placeholder={meta?.label} onChange={(event) => setName(event.target.value)} />
        </label>
        {configSpecs.map(([key, spec]) => (
          <label className={DIALOG_FIELD} key={key}>
            <span>
              {spec?.label ?? key}
              {spec?.required ? " *" : ""}
            </span>
            <Input
              value={config[key] ?? ""}
              type={key.toLowerCase().includes("secret") ? "password" : "text"}
              autoComplete={key.toLowerCase().includes("secret") ? "new-password" : "off"}
              onChange={(event) => setConfig((current) => ({ ...current, [key]: event.target.value }))}
            />
            {spec?.description && (
              <small>
                <InlineMarkdown text={spec.description} />
              </small>
            )}
          </label>
        ))}
        <label className={DIALOG_FIELD}>
          <span>{t("publishProxy")}</span>
          <Input
            value={proxy}
            placeholder="http://user:pass@host:port"
            spellCheck={false}
            onChange={(event) => setProxy(event.target.value)}
          />
          <small>{t("publishProxyHint")}</small>
        </label>
      </div>
    </ModalShell>
  );
}
