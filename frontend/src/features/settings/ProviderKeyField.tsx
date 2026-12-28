import React from "react";

import { useI18n } from "@/app/preferences";
import { SETTINGS_FIELD_WIDTH } from "@/components/settings/settings-layout";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

type ProviderKeyFieldProps = {
  label: string;
  value: string;
  configured: boolean;
  pending: "save" | "clear" | null;
  onChange: (value: string) => void;
  onSave: () => void;
  onClear: () => void;
  note?: string;
};

/** 密钥和操作共用设置页的右栏宽度。窄屏放不下时，两个操作一起换行。 */
export function ProviderKeyField({ label, value, configured, pending, onChange, onSave, onClear, note }: ProviderKeyFieldProps) {
  const t = useI18n();
  const noteId = React.useId();
  return (
    <div data-slot="provider-key-field" className={cn(SETTINGS_FIELD_WIDTH, "grid min-w-0 gap-1")}>
      <div className="flex min-w-0 flex-wrap items-center gap-2">
        <Input
          type="password"
          autoComplete="off"
          aria-label={label}
          aria-describedby={note ? noteId : undefined}
          className="min-w-0 flex-[1_1_6rem]"
          placeholder={t(configured ? "stockKeyKeepPlaceholder" : "stockKeyEntry")}
          disabled={pending !== null}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        />
        <div className="ml-auto flex flex-wrap justify-end gap-2">
          <Button disabled={pending !== null || !value.trim()} loading={pending === "save"} onClick={onSave}>
            {t("stockKeySave")}
          </Button>
          {configured && (
            <Button variant="outline" disabled={pending !== null} loading={pending === "clear"} onClick={onClear}>
              {t("stockKeyClear")}
            </Button>
          )}
        </div>
      </div>
      {note && <small id={noteId} className="text-right text-ui-xs text-muted-foreground">{note}</small>}
    </div>
  );
}
