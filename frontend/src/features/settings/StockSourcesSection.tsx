import React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { clearStockKey, listStockProviders, setStockKey, type StockProvider } from "@/api/client";
import { errorText } from "@/api/errorMessage";
import { stockKeys } from "@/api/queryKeys";
import type { MessageKey } from "@/app/messages";
import { useI18n } from "@/app/preferences";
import { SettingsGroup, SettingsRow } from "@/components/settings/settings-layout";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";

/**
 * 「设置 → 网络素材」(ADR 0117 §4):三家平台的钥匙。
 *
 * 钥匙**归人**:免费的 Pexels / Pixabay Key 有调用配额,谁搜就花谁的。Openverse 不需要钥匙,
 * 这里只说明它已经可用;没配钥匙的那家不报错,写清去哪儿申请。
 */
export function StockSourcesSection() {
  const t = useI18n();
  const qc = useQueryClient();
  const providers = useQuery({ queryKey: stockKeys.providers(), queryFn: listStockProviders });
  const [drafts, setDrafts] = React.useState<Record<string, string>>({});
  const save = useMutation({
    mutationFn: ({ provider, key }: { provider: string; key: string }) => setStockKey(provider, key),
    onSuccess: (_, { provider }) => {
      setDrafts((current) => ({ ...current, [provider]: "" }));
      void qc.invalidateQueries({ queryKey: stockKeys.providers() });
      toast.success(t("stockKeySaved").replace("{provider}", providerLabel(providers.data, provider)));
    },
    onError: (error) => toast.error(errorText(error)),
  });
  const clear = useMutation({
    mutationFn: (provider: string) => clearStockKey(provider),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: stockKeys.providers() });
      toast.success(t("stockKeyRemoved"));
    },
    onError: (error) => toast.error(errorText(error)),
  });

  if (providers.isPending) {
    return (
      <SettingsGroup title={t("settingsStockProviders")}>
        {[0, 1, 2].map((index) => (
          <SettingsRow key={index} label={<Skeleton className="h-4 w-24" />}>
            <Skeleton className="h-8 w-40" />
          </SettingsRow>
        ))}
      </SettingsGroup>
    );
  }

  return (
    <SettingsGroup title={t("settingsStockProviders")} description={t("settingsStockProvidersDesc")}>
      {(providers.data ?? []).map((provider) => (
        <SettingsRow
          key={provider.id}
          label={provider.label}
          description={
            <span className="grid gap-1">
              <span>{kindsLabel(t, provider)}</span>
              {provider.requires_key ? (
                <span>
                  {t("stockKeyApplyHint")}{" "}
                  <a className="text-primary underline underline-offset-2" href={provider.key_url} target="_blank" rel="noreferrer noopener">
                    {t("stockKeyApply")}
                  </a>
                </span>
              ) : (
                <span>{t("stockKeyFree")}</span>
              )}
            </span>
          }
        >
          {provider.requires_key ? (
            <div className="flex min-w-0 flex-wrap items-center justify-end gap-2">
              <Input
                type="password"
                autoComplete="off"
                size="sm"
                aria-label={t("stockKeyPlaceholder").replace("{provider}", provider.label)}
                className="w-52"
                value={drafts[provider.id] ?? ""}
                placeholder={provider.configured ? t("stockKeyKeepPlaceholder") : t("stockKeyPlaceholder").replace("{provider}", provider.label)}
                onChange={(event) => setDrafts((current) => ({ ...current, [provider.id]: event.target.value }))}
              />
              <Button
                size="sm"
                loading={save.isPending && save.variables?.provider === provider.id}
                disabled={!drafts[provider.id]?.trim()}
                onClick={() => save.mutate({ provider: provider.id, key: drafts[provider.id] ?? "" })}
              >
                {t("stockKeySave")}
              </Button>
              {provider.configured && (
                <Button
                  size="sm"
                  variant="outline"
                  loading={clear.isPending && clear.variables === provider.id}
                  onClick={() => clear.mutate(provider.id)}
                >
                  {t("stockKeyClear")}
                </Button>
              )}
              <small className="basis-full text-right text-ui-xs text-muted-foreground">
                {provider.configured
                  ? t("stockKeyConfigured").replace("{hint}", provider.key_hint || "…")
                  : t("stockKeyMissing")}
              </small>
            </div>
          ) : (
            <small className="text-ui-sm text-muted-foreground">{t("stockKeyFreeReady")}</small>
          )}
        </SettingsRow>
      ))}
    </SettingsGroup>
  );
}

function providerLabel(providers: StockProvider[] | undefined, id: string): string {
  return providers?.find((provider) => provider.id === id)?.label ?? id;
}

function kindsLabel(t: (key: MessageKey) => string, provider: StockProvider): string {
  const labels = (provider.kinds ?? []).map((kind) => t(kind === "image" ? "kindImage" : kind === "video" ? "kindVideo" : "kindAudio"));
  return t("stockProviderKinds").replace("{kinds}", labels.join(" / "));
}
