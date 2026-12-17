import React from "react";
import { useQuery } from "@tanstack/react-query";

import { assetPreviewUrl, assetThumbnailUrl, entityKeys, getEntity, type Entity, type EntitySummary } from "@/api/client";
import { useImagePreview } from "@/components/app/image-preview";
import { useI18n } from "@/app/preferences";
import { ModalShell } from "@/components/app/modals";
import { FailureCard, rawFailureFields } from "@/components/failure/FailureCard";
import { InlineMarkdown } from "@/components/markdown/InlineMarkdown";
import { Button } from "@/components/ui/button";
import { FallbackImage } from "@/components/ui/fallback-image";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Truncate } from "@/components/ui/truncate";
import { isImeKeystroke } from "@/lib/shortcuts";
import { focusChoices, type EntityFocusPick } from "./entityFocus";
import { entityDisplayName, useCatalogLabels, type CatalogLabels } from "./entityMeta";


/**
 * 点输入框里的 `@资产` 小条时先看这一眼:封面、种类、描述、提示词描述、标签和参考图。
 * 不把整个资产详情页塞进弹窗 —— 那里能改名、加图、跑任务;这里只回答「这次带上的是谁」。
 *
 * 给了 `onFocusChange`(AI Studio 创作页)时,还能点名**这次用它的哪一套**:设定卡上有名字的造型、表情、氛围
 * 各一个下拉,选了的那一套先挂、写进描述;不选就不挂那一组(后端 entities.mentions)。
 */
export function EntityPreviewDialog({
  workspaceId,
  entity,
  onClose,
  focus,
  onFocusChange,
}: {
  workspaceId: string;
  entity: EntitySummary | null;
  onClose: () => void;
  focus?: EntityFocusPick;
  onFocusChange?: (next: EntityFocusPick) => void;
}) {
  const t = useI18n();
  const { openImagePreview } = useImagePreview();
  const labels = useCatalogLabels(Boolean(entity));
  const detail = useQuery({
    queryKey: entityKeys.detail(workspaceId, entity?.id ?? ""),
    queryFn: () => getEntity(entity!.id),
    enabled: Boolean(entity),
  });
  const shown = detail.data ?? entity;
  const cover = detail.data?.display_cover_asset_id || shown?.cover_asset_id || "";
  const references = (detail.data?.references ?? []).filter((one) => one.asset_kind === "image");
  const gallery = references.map((one) => ({
    src: assetPreviewUrl(one.asset_id),
    title: one.asset_name,
    assetId: one.asset_id,
  }));
  const referenceCount = detail.data ? detail.data.references.length : entity?.reference_count ?? 0;
  const openDetail = () => {
    if (!entity) return;
    window.location.hash = `#/entities?entity=${encodeURIComponent(entity.id)}`;
    onClose();
  };
  return (
    <ModalShell
      open={Boolean(entity)}
      onOpenChange={(open) => !open && onClose()}
      title={shown ? entityDisplayName(shown) : ""}
      className="w-[min(640px,calc(100vw-32px))]"
      bodyClassName="grid gap-4"
      footer={
        <>
          <Button variant="outline" onClick={onClose}>{t("close")}</Button>
          <Button onClick={openDetail}>{t("entitiesOpen")}</Button>
        </>
      }
    >
      {entity && (
        <div className="grid gap-4" data-entity-preview="">
          {cover && (
            <div
              role="button"
              tabIndex={0}
              aria-label={t("imagePreviewTitle")}
              onClick={() => openImagePreview({ src: assetPreviewUrl(cover), title: shown ? entityDisplayName(shown) : "", assetId: cover })}
              onKeyDown={(event) => {
                if (isImeKeystroke(event)) return;
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  openImagePreview({ src: assetPreviewUrl(cover), title: shown ? entityDisplayName(shown) : "", assetId: cover });
                }
              }}
              className="relative aspect-[16/9] cursor-zoom-in overflow-hidden rounded-lg border border-border bg-panel-inset text-muted-foreground transition-colors hover:border-border-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <FallbackImage src={assetPreviewUrl(cover)} alt="" className="h-full w-full object-cover" />
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2 text-ui-xs text-muted-foreground">
            <span className="rounded-full bg-badge px-2 py-0.5 text-secondary-foreground">{labels.kind(shown?.kind ?? entity.kind)}</span>
            <span>{t("entityRefCount").replace("{n}", String(referenceCount))}</span>
            {detail.data && detail.data.variants.length > 0 && (
              <span>{t("entityVariantCount").replace("{n}", String(detail.data.variants.length))}</span>
            )}
          </div>

          {detail.data && onFocusChange && (
            <FocusPicker entity={detail.data} labels={labels} value={focus ?? {}} onChange={onFocusChange} />
          )}

          {detail.isPending ? (
            <div className="grid gap-2">
              <Skeleton className="h-4 w-1/3" />
              <Skeleton className="h-16 w-full" />
            </div>
          ) : (
            <>
              {detail.data?.description && (
                <section className="grid gap-1.5">
                  <h3 className="m-0 text-ui-xs font-medium text-muted-foreground">{t("entityDescription")}</h3>
                  <div className="text-ui-sm leading-6 text-foreground"><InlineMarkdown text={detail.data.description} /></div>
                </section>
              )}
              {detail.data?.prompt && (
                <section className="grid gap-1.5">
                  <h3 className="m-0 text-ui-xs font-medium text-muted-foreground">{t("entityPrompt")}</h3>
                  <p className="m-0 whitespace-pre-wrap rounded-md bg-muted px-3 py-2 text-ui-sm leading-6 text-foreground">{detail.data.prompt}</p>
                </section>
              )}
              {detail.data?.tags?.length ? (
                <div className="flex flex-wrap gap-1.5">
                  {detail.data.tags.map((tag) => <span key={tag} className="rounded-sm bg-badge px-1.5 py-0.5 text-ui-2xs text-secondary-foreground">{tag}</span>)}
                </div>
              ) : null}
              {references.length > 0 && (
                <section className="grid gap-1.5">
                  <h3 className="m-0 text-ui-xs font-medium text-muted-foreground">{t("entityReferences")}</h3>
                  <div className="grid grid-cols-4 gap-2">
                    {references.slice(0, 8).map((one, index) => (
                      <div
                        key={one.asset_id}
                        role="button"
                        tabIndex={0}
                        aria-label={`${t("imagePreviewTitle")} ${one.asset_name}`}
                        onClick={() => openImagePreview({ ...gallery[index], gallery })}
                        onKeyDown={(event) => {
                          if (isImeKeystroke(event)) return;
                          if (event.key === "Enter" || event.key === " ") {
                            event.preventDefault();
                            openImagePreview({ ...gallery[index], gallery });
                          }
                        }}
                        className="relative aspect-square cursor-zoom-in overflow-hidden rounded-md border border-border bg-panel-inset hover:border-border-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                      >
                        <FallbackImage src={assetThumbnailUrl(one.asset_id)} alt="" className="h-full w-full object-cover" loading="lazy" />
                        <Truncate className="absolute inset-x-0 bottom-0 bg-[rgba(10,12,15,0.72)] px-1 py-0.5 text-[10px] text-[#e8eaed]">
                          {labels.role(one.role)}
                        </Truncate>
                      </div>
                    ))}
                  </div>
                </section>
              )}
            </>
          )}
          {detail.isError && (
            <FailureCard size="compact" title={t("pageLoadError")} {...rawFailureFields(detail.error.message, t("pageLoadError"))} />
          )}
        </div>
      )}
    </ModalShell>
  );
}

/**
 * 「这次用哪一套」:每种能点名的用途一个下拉(选项是设定卡上起过的名字)。一套都没起名的用途不出现 ——
 * 没有可选的东西就不摆一个空下拉。
 */
function FocusPicker({
  entity,
  labels,
  value,
  onChange,
}: {
  entity: Entity;
  labels: CatalogLabels;
  value: EntityFocusPick;
  onChange: (next: EntityFocusPick) => void;
}) {
  const t = useI18n();
  const rows = labels
    .focusRolesFor(entity.kind)
    .map((role) => ({ role, choices: focusChoices(entity, role) }))
    .filter((row) => row.choices.length > 0);
  if (rows.length === 0) return null;
  return (
    <section className="grid gap-2" aria-label={t("entityFocusTitle")} data-entity-focus="">
      <div className="grid gap-1">
        <h3 className="m-0 text-ui-xs font-medium text-muted-foreground">{t("entityFocusTitle")}</h3>
        <p className="m-0 text-ui-2xs text-muted-foreground">{t("entityFocusHint")}</p>
      </div>
      <div className="flex flex-wrap gap-3">
        {rows.map(({ role, choices }) => (
          <label key={role} className="flex items-center gap-2 text-ui-xs text-muted-foreground">
            {labels.role(role)}
            <Select
              value={value[role] && choices.includes(value[role]) ? value[role] : NO_FOCUS}
              onValueChange={(next) => {
                const { [role]: _dropped, ...rest } = value;
                onChange(next === NO_FOCUS ? rest : { ...rest, [role]: next });
              }}
            >
              <SelectTrigger size="sm" className="w-fit min-w-24" data-focus-role={role}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={NO_FOCUS}>{t("entityFocusAny")}</SelectItem>
                {choices.map((choice) => (
                  <SelectItem key={choice} value={choice}>{choice}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </label>
        ))}
      </div>
    </section>
  );
}

//: Radix 的 Select 不收空串当值:「不指定」用一个哨兵(名字最长 40 字、去过空白,撞不上它)。
const NO_FOCUS = "__any__";
