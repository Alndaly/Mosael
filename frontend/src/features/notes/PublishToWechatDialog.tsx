import React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, Send } from "lucide-react";
import { toast } from "sonner";

import { FailureCard, rawFailureFields } from "@/components/failure/FailureCard";

import { createPublishTask, listAssetPage, listPublishAccounts } from "@/api/client";
import { errorText } from "@/api/errorMessage";
import { useI18n, usePreferences } from "@/app/preferences";
import { assetKeys, publishKeys } from "@/api/queryKeys";
import { DIALOG_FIELD, ModalShell } from "@/components/app/modals";
import { Combobox } from "@/components/app/combobox";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { OptionPicker } from "@/components/ui/option-picker";
import { useNoteStrings } from "./strings";
import { renderNoteForWechat, WECHAT_THEMES, type WechatTheme } from "./wechatExport";

const WECHAT_TITLE_MAX = 64;
const WECHAT_BODY_MAX = 40_000;

/**
 * 文档编辑器 → 微信公众号草稿。
 *
 * 没有单独的公众号图文编辑器:正文就是当前这篇笔记的 Markdown,经与编辑器同款 Tiptap 解析后
 * 套公众号内联样式,任务只保存最终 HTML;浏览器池执行器把它写入公众号后台并点「保存为草稿」。
 */
export function PublishToWechatDialog({
  open,
  workspaceId,
  title,
  markdown,
  onClose,
}: {
  open: boolean;
  workspaceId: string;
  title: string;
  markdown: string;
  onClose: () => void;
}) {
  const s = useNoteStrings();
  const t = useI18n();
  const { locale, theme: appTheme } = usePreferences();
  const qc = useQueryClient();
  const accounts = useQuery({
    queryKey: publishKeys.accounts(workspaceId),
    queryFn: () => listPublishAccounts(workspaceId),
    enabled: open,
  });
  const wechatAccounts = React.useMemo(
    () =>
      (accounts.data ?? []).filter(
        (account) => account.platform === "wechat-official" && account.enabled && account.binding_status === "bound",
      ),
    [accounts.data],
  );
  const [titleValue, setTitleValue] = React.useState("");
  const [theme, setTheme] = React.useState<WechatTheme>("classic");
  const [accountId, setAccountId] = React.useState("");
  const [coverId, setCoverId] = React.useState("__none__");

  React.useEffect(() => {
    if (!open) return;
    setTitleValue(Array.from(title.trim()).slice(0, WECHAT_TITLE_MAX).join(""));
    setTheme("classic");
  }, [open, title]);

  React.useEffect(() => {
    if (!open) return;
    setAccountId((current) =>
      wechatAccounts.some((account) => account.id === current) ? current : (wechatAccounts[0]?.id ?? ""),
    );
  }, [open, wechatAccounts]);

  const formatted = React.useMemo(() => {
    if (!open) return { html: "", text: "", localImages: [] as string[], error: "" };
    try {
      return { ...renderNoteForWechat(markdown, workspaceId, locale, { theme, mode: "light" }), error: "" };
    } catch (error) {
      return { html: "", text: "", localImages: [] as string[], error: errorText(error) };
    }
  }, [open, markdown, workspaceId, locale, theme]);

  const [systemDark, setSystemDark] = React.useState(
    () => window.matchMedia?.("(prefers-color-scheme: dark)")?.matches ?? false,
  );
  React.useEffect(() => {
    if (appTheme !== "system") return;
    const media = window.matchMedia?.("(prefers-color-scheme: dark)");
    if (!media) return;
    const sync = () => setSystemDark(media.matches);
    sync();
    media.addEventListener("change", sync);
    return () => media.removeEventListener("change", sync);
  }, [appTheme]);
  const previewDark = appTheme === "dark" || (appTheme === "system" && systemDark);
  const previewFormatted = React.useMemo(() => {
    if (!open || !previewDark) return formatted;
    try {
      return { ...renderNoteForWechat(markdown, workspaceId, locale, { theme, mode: "dark" }), error: "" };
    } catch {
      return formatted;
    }
  }, [open, previewDark, markdown, workspaceId, locale, theme, formatted]);

  const titleLength = Array.from(titleValue).length;
  const titleTooLong = titleLength > WECHAT_TITLE_MAX;
  const bodyTooLong = formatted.html.length > WECHAT_BODY_MAX;
  const empty = !formatted.text.replace(/\s+/g, "");
  const hasLocalImages = formatted.localImages.length > 0;
  const canSubmit =
    Boolean(accountId) &&
    Boolean(titleValue.trim()) &&
    !titleTooLong &&
    !bodyTooLong &&
    !empty &&
    !formatted.error;

  const imageAssets = useQuery({
    queryKey: assetKeys.pages({ workspace_id: workspaceId, kind: ["image"], limit: 50 }),
    queryFn: () => listAssetPage({ workspace_id: workspaceId, kind: ["image"], limit: 50 }),
    enabled: open,
    staleTime: 60_000,
  });

  const create = useMutation({
    mutationFn: () =>
      createPublishTask({
        workspace_id: workspaceId,
        account_id: accountId,
        asset_ids: coverId === "__none__" ? [] : [coverId],
        content_kind: "article",
        title: titleValue.trim(),
        description: formatted.text.replace(/\s+/g, " ").slice(0, 160),
        tags: [],
        body: formatted.html,
        options: { action: "draft" },
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: publishKeys.tasks(workspaceId) });
      toast.success(s.wechat.queued);
      onClose();
    },
    onError: (error: Error) => toast.error(s.wechat.saveFailed, { description: error.message }),
  });

  return (
    <ModalShell
      open={open}
      onOpenChange={(next) => !next && onClose()}
      title={s.wechat.dialogTitle}
      footer={
        <>
          <Button variant="outline" size="sm" onClick={onClose} disabled={create.isPending}>
            {t("cancel")}
          </Button>
          <Button size="sm" loading={create.isPending} disabled={!canSubmit} onClick={() => create.mutate()}>
            <Send size={13} /> {create.isPending ? s.wechat.saving : s.wechat.saveDraft}
          </Button>
        </>
      }
    >
      <div className="grid gap-3">
        <label className={DIALOG_FIELD}>
          <span>{s.wechat.account}</span>
          <Combobox
            value={accountId}
            options={wechatAccounts.map((account) => ({ value: account.id, label: account.name }))}
            placeholder={s.wechat.pickAccount}
            emptyText={s.wechat.noBoundAccount}
            className="w-full"
            onValueChange={setAccountId}
          />
          {accounts.isSuccess && wechatAccounts.length === 0 && (
            <small data-note-wechat-no-account="">{s.wechat.noBoundAccount}</small>
          )}
        </label>
        <label className={DIALOG_FIELD}>
          <span>
            {s.wechat.title}
            <small className="ml-auto font-normal">
              {s.wechat.titleHint(titleLength, WECHAT_TITLE_MAX)}
            </small>
          </span>
          <Input
            value={titleValue}
            maxLength={WECHAT_TITLE_MAX}
            disabled={create.isPending}
            onChange={(event) => setTitleValue(event.target.value)}
          />
          {titleTooLong && (
            <small role="alert" className="text-destructive">
              {s.wechat.titleTooLong(WECHAT_TITLE_MAX)}
            </small>
          )}
        </label>
        <label className={DIALOG_FIELD}>
          <span>{s.wechat.cover}</span>
          <Combobox
            value={coverId}
            options={[
              { value: "__none__", label: s.wechat.coverNone },
              ...(imageAssets.data?.items ?? []).map((asset) => ({ value: asset.id, label: asset.name })),
            ]}
            placeholder={s.wechat.coverNone}
            emptyText={s.wechat.coverNone}
            className="w-full"
            onValueChange={setCoverId}
          />
        </label>
        <label className={DIALOG_FIELD}>
          <span>{s.wechat.theme}</span>
          <OptionPicker
            value={theme}
            onChange={(value) => setTheme(value as WechatTheme)}
            options={WECHAT_THEMES.map((one) => ({ value: one, label: s.wechat.themes[one] }))}
            className="w-full"
          />
        </label>
        {formatted.error && (
          <FailureCard
            status="failed"
            title={s.wechat.formatFailed}
            {...rawFailureFields(formatted.error, s.wechat.formatFailed)}
            size="compact"
          />
        )}
        {empty && (
          <p role="note" className="m-0 text-ui-xs leading-[1.45] text-warning">
            {s.wechat.empty}
          </p>
        )}
        {hasLocalImages && (
          <p role="alert" className="m-0 flex items-start gap-1.5 text-ui-xs leading-[1.45] text-warning">
            <CircleAlert size={13} className="mt-[1px] shrink-0" />
            <span>{s.wechat.localImages(formatted.localImages.length)}</span>
          </p>
        )}
        {bodyTooLong && (
          <p role="alert" className="m-0 text-ui-xs leading-[1.45] text-warning">
            {s.wechat.bodyTooLong(WECHAT_BODY_MAX)}
          </p>
        )}
        <section aria-label={s.wechat.preview} data-note-wechat-preview="" className="grid gap-1.5">
          <span className="text-ui-sm font-medium text-foreground">{s.wechat.preview}</span>
          <div
            className="max-h-[300px] overflow-auto rounded-md bg-secondary/40 p-4"
            dangerouslySetInnerHTML={{ __html: previewFormatted.html }}
          />
        </section>
      </div>
    </ModalShell>
  );
}
