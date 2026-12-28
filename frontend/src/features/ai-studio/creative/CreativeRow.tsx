import type { ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check } from "lucide-react";

import { listCapabilityChoices, setCapabilityDefault } from "@/api/domains/capabilities";
import { capabilityKeys } from "@/api/queryKeys";
import { useI18n } from "@/app/preferences";
import { FailureCard, rawFailureFields } from "@/components/failure/FailureCard";
import { Button } from "@/components/ui/button";

export function CreativeRow({ title, detail, children, actions }: {
  title: string;
  detail?: ReactNode;
  children?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="grid min-w-0 gap-2 border-b py-3 last:border-0">
      <div className="flex min-w-0 flex-wrap items-center gap-3">
        <div className="grid min-w-0 flex-[1_1_12rem] gap-1 [overflow-wrap:anywhere]">
          <div className="text-ui-sm font-medium">{title}</div>
          {detail && <div className="text-ui-xs text-muted-foreground">{detail}</div>}
        </div>
        {actions && <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {children}
    </div>
  );
}

export function CreativeError({ error }: { error?: Error | null }) {
  const t = useI18n();
  const title = t("creativeFailed");
  return error ? <FailureCard size="inline" title={title} {...rawFailureFields(error.message, title)} /> : null;
}

/** Always resolve the exact user-facing provider id against the server choices.
 * Installation never silently switches the default for this user or this device. */
export function PersonalDefault({ capability, provider }: { capability: string; provider: string }) {
  const t = useI18n();
  const qc = useQueryClient();
  const queryKey = capabilityKeys.choices();
  const choices = useQuery({ queryKey, queryFn: listCapabilityChoices, staleTime: 30_000 });
  const choice = choices.data?.find((item) => item.capability === capability && item.defaultable);
  const option = choice?.options?.find((item) => item.id === provider);
  const select = useMutation({
    mutationFn: () => setCapabilityDefault(capability, provider),
    onSuccess: () => qc.invalidateQueries({ queryKey }),
  });
  if (choices.error) return <CreativeError error={choices.error} />;
  if (!choice || !option || option.missing?.length) return null;
  if (choice.current === provider) return (
    <span className="flex items-center gap-1 text-ui-xs text-muted-foreground">
      <Check size={14} />{t("creativeChosen").replace("{name}", choice.label)}
    </span>
  );
  return (
    <>
      <Button size="sm" variant="outline" loading={select.isPending} onClick={() => select.mutate()}>
        {t("creativePersonal").replace("{name}", choice.label)}
      </Button>
      <CreativeError error={select.error} />
    </>
  );
}
