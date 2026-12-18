import { useEffect, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Save } from "lucide-react";
import { toast } from "sonner";
import { patchPublishAccount, type PublishAccount, type PublishPlatform } from "@/api/client";
import { useI18n } from "@/app/preferences";
import { InlineMarkdown } from "@/components/markdown/InlineMarkdown";
import { DIALOG_FIELD, ModalShell } from "@/components/app/modals";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

interface Props {
  open: boolean;
  account: PublishAccount | null;
  platform: PublishPlatform | null;
  onClose: () => void;
  onSaved?: () => void;
}

export function EditAccountConfigDialog({ open, account, platform, onClose, onSaved }: Props) {
  const t = useI18n();
  const specs = (platform?.config ?? {}) as Record<
    string,
    { label?: string; description?: string; required?: boolean }
  >;
  const [values, setValues] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!open || !account) return;
    const next: Record<string, string> = {};
    for (const key of Object.keys(specs)) {
      const raw = account.config?.[key];
      next[key] = typeof raw === "string" && raw !== "••••••" ? raw : "";
    }
    setValues(next);
    // 只在打开账号/弹窗时重置，避免配置对象引用变化覆盖正在输入的内容。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, account?.id]);

  const save = useMutation({
    mutationFn: () => {
      if (!account) throw new Error("missing account");
      const config: Record<string, unknown> = { ...(account.config ?? {}) };
      for (const key of Object.keys(specs)) {
        const value = (values[key] ?? "").trim();
        const secret = /secret|token|password/i.test(key);
        if (secret) {
          if (value) config[key] = value;
          else delete config[key];
        } else {
          config[key] = value;
        }
      }
      return patchPublishAccount(account.id, { config });
    },
    onSuccess: () => {
      toast.success(t("publishAccountConfigSaved"));
      onSaved?.();
      onClose();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  if (!account || !platform) return null;
  return (
    <ModalShell
      open={open}
      onOpenChange={(next) => !next && onClose()}
      title={t("publishAccountConfigEdit")}
      footer={
        <>
          <Button variant="outline" size="sm" onClick={onClose}>
            {t("close")}
          </Button>
          <Button size="sm" loading={save.isPending} onClick={() => save.mutate()}>
            <Save size={13} /> {t("save")}
          </Button>
        </>
      }
    >
      <div className="grid gap-2">
        <small>{t("publishAccountConfigHint")}</small>
        {Object.entries(specs).map(([key, spec]) => {
          const secret = /secret|token|password/i.test(key);
          const configured = secret && Boolean(account.config?.[key]);
          return (
            <label key={key} className={DIALOG_FIELD}>
              <span>
                {spec.label || key}
                {spec.required ? " *" : ""}
              </span>
              <Input
                type={secret ? "password" : "text"}
                autoComplete={secret ? "new-password" : "off"}
                value={values[key] ?? ""}
                placeholder={configured ? t("publishConfigSecretKept") : undefined}
                onChange={(event) => setValues((prev) => ({ ...prev, [key]: event.target.value }))}
              />
              {spec.description ? (
                <small>
                  <InlineMarkdown text={spec.description} />
                </small>
              ) : null}
            </label>
          );
        })}
      </div>
    </ModalShell>
  );
}
