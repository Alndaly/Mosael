import React from "react";
import { useQuery } from "@tanstack/react-query";
import { CircleAlert } from "lucide-react";

import { assetThumbnailUrl, entityKeys, listEntities, type EntitySummary, type ShotAngle } from "@/api/client";
import { useI18n } from "@/app/preferences";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Truncate } from "@/components/ui/truncate";
import { Checkbox } from "@/components/ui/checkbox";
import { Hint } from "@/components/ui/tooltip";
import type { ComposerChip } from "@/lib/composerChip";
import { cn } from "@/lib/utils";
import { entityDisplayName, entityKindIcon, useCatalogLabels } from "@/features/entities/entityMeta";

/** 一个资产的小方块:有封面画封面,没有画种类的图标。菜单行、弹窗行、正文里的 chip 共用。 */
export function EntityThumb({ entity, className }: { entity: Pick<EntitySummary, "kind" | "cover_asset_id">; className?: string }) {
  const Icon = entityKindIcon(entity.kind);
  const [broken, setBroken] = React.useState(false);
  return entity.cover_asset_id && !broken ? (
    <img
      src={assetThumbnailUrl(entity.cover_asset_id)}
      alt=""
      className={cn("h-8 w-8 shrink-0 rounded bg-control object-cover", className)}
      onError={() => setBroken(true)}
    />
  ) : (
    <span className={cn("grid h-8 w-8 shrink-0 place-items-center rounded bg-control text-muted-foreground", className)}>
      <Icon size={15} />
    </span>
  );
}

/** 画板提示词框的 `@` 菜单中，一行显示资产封面、名字和种类。 */
export function EntityMentionRow({ entity, showKind = true }: { entity: EntitySummary; showKind?: boolean }) {
  const labels = useCatalogLabels();
  const Icon = entityKindIcon(entity.kind);
  return (
    <>
      <span className="relative shrink-0">
        <EntityThumb entity={entity} className="h-8 w-10" />
        <span className="absolute -bottom-0.5 -right-0.5 grid h-3.5 w-3.5 place-items-center rounded-full bg-panel text-muted-foreground">
          <Icon size={9} />
        </span>
      </span>
      <Truncate className="flex-1 text-ui-xs text-foreground">{entityDisplayName(entity)}</Truncate>
      {showKind && <span className="shrink-0 text-ui-2xs text-muted-foreground">{labels.kind(entity.kind)}</span>}
    </>
  );
}

/** 这个工作区的资产(含变体),`@` 菜单的候选。按名字筛,由调用方截断。 */
export function useMentionableEntities(workspaceId: string | undefined) {
  return useQuery({
    queryKey: entityKeys.list(workspaceId ?? "", { includeVariants: true }),
    queryFn: () => listEntities(workspaceId ?? "", { includeVariants: true }),
    enabled: Boolean(workspaceId),
    staleTime: 30_000,
  });
}

export function matchEntities(entities: EntitySummary[] | undefined, query: string): EntitySummary[] {
  const needle = query.trim().toLowerCase();
  return (entities ?? []).filter((one) => !needle || entityDisplayName(one).toLowerCase().includes(needle));
}

/** AI Studio 输入卡顶部的引用小条显示从资产详情带入的资产，提交时以 `entity_ids` 发送。 */
export function entityMentionChips(
  value: EntitySummary[],
  onChange: (next: EntitySummary[]) => void,
  options?: {
    pose?: {
      /** 「按普通参考图发送」是否选中。 */
      checked: boolean;
      /** 当前模型收不收 `pose_reference`;决定提示文案。 */
      supported: boolean;
      onChange: (checked: boolean) => void;
    };
    /** 点小条打开预览;不给就保持不可点。 */
    onPreview?: (entity: EntitySummary) => void;
    /** 这条资产引用不会按预期发送时的说明。 */
    warning?: (entity: EntitySummary) => string | null;
    /** 这次点名用它的哪一套(「冬装」「生气」),写在小条的名字后面;没点名就是空的。 */
    focus?: (entity: EntitySummary) => string[];
  },
): ComposerChip[] {
  //: 一次请求只有一档姿势发送方式(`pose_mentions_role`),所以开关挂在第一条姿势引用上;
  //: 多个姿势引用共用这一档,再各挂一个只会让人以为它们能分开设。
  const firstPose = value.findIndex((one) => one.kind === "pose");
  return value.map((one, index) => {
    const Icon = entityKindIcon(one.kind);
    return {
      id: `entity-${one.id}`,
      label: [`@${entityDisplayName(one)}`, ...(options?.focus?.(one) ?? [])].join(" · "),
      thumbnail: one.cover_asset_id ? assetThumbnailUrl(one.cover_asset_id) : undefined,
      icon: <Icon size={14} />,
      accessory: index === firstPose && options?.pose ? (
        <PoseReferenceToggle checked={options.pose.checked} supported={options.pose.supported} onChange={options.pose.onChange} compact />
      ) : undefined,
      onOpen: options?.onPreview ? () => options.onPreview!(one) : undefined,
      warning: options?.warning?.(one) ?? null,
      onRemove: () => onChange(value.filter((other) => other.id !== one.id)),
    };
  });
}

/** 姿势引用的小勾选:勾上就把姿势图当普通参考图发。悬停说明由 Hint 给。AI Studio 和画板都挂在第一条姿势引用的小条里。 */
export function PoseReferenceToggle({ checked, supported, onChange, className, compact = false }: {
  checked: boolean;
  supported: boolean;
  onChange: (checked: boolean) => void;
  /** 外边距由所在的小条定:AI Studio 后面还跟着一颗 ×,画板正文里的小条到它就收尾了。 */
  className?: string;
  /** 画板正文的小条更窄,和旁边的警告圆点同尺寸。 */
  compact?: boolean;
}) {
  const t = useI18n();
  return (
    <Hint label={t("genPoseAsReference")} hint={supported ? t("genPoseAsReferenceHint") : t("genPoseReferenceUnsupported")}>
      <span className={cn("relative ml-1 mr-2 grid shrink-0 place-items-center", compact ? "size-3.5" : "size-4", className)}>
        <Checkbox
          checked={checked}
          onCheckedChange={(value) => onChange(value === true)}
          aria-label={t("genPoseAsReference")}
          data-pose-reference-toggle=""
          className={cn(
            "rounded-full bg-transparent",
            compact ? "size-3.5 [&_svg]:size-2.5" : "size-4",
            supported
              ? "border-border-strong data-[state=checked]:border-primary data-[state=checked]:bg-primary data-[state=checked]:text-primary-foreground"
              : "border-transparent bg-transparent hover:border-warning/50 data-[state=checked]:border-warning data-[state=checked]:bg-warning/15 data-[state=checked]:text-warning",
          )}
        />
        {!supported && !checked && <CircleAlert size={14} aria-hidden className="pointer-events-none absolute text-warning" />}
      </span>
    </Hint>
  );
}

//: Radix 的 Select 不收空串当值:「不选」用一个哨兵。
const NO_ANGLE = "none";

/**
 * 「这一镜的机位」下拉:`@` 了姿势时摆出来,姿势参考只发同机位的那张、不选就不发(后端 entities.mentions.PoseUse)。
 * 选项来自资产目录的 `shot_angles`,名字和参考图角度共用一份 —— AI Studio 和画板的生成格是同一个控件。
 */
export function ShotAngleSelect({ value, onChange }: { value: ShotAngle | null | undefined; onChange: (next: ShotAngle | null) => void }) {
  const t = useI18n();
  const labels = useCatalogLabels();
  return (
    <label className="flex items-center gap-1.5 text-ui-xs text-muted-foreground">
      {t("genPoseAngle")}
      <Select value={value ?? NO_ANGLE} onValueChange={(next) => onChange(next === NO_ANGLE ? null : (next as ShotAngle))}>
        <SelectTrigger size="sm" className="w-fit min-w-24" data-shot-angle="">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={NO_ANGLE}>{t("genPoseAngleNone")}</SelectItem>
          {labels.shotAngles.map((one) => (
            <SelectItem key={one.value} value={one.value}>{one.label}</SelectItem>
          ))}
        </SelectContent>
      </Select>
    </label>
  );
}
