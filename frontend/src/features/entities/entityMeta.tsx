import React from "react";
import { useQuery } from "@tanstack/react-query";
import { MapPin, Package, PersonStanding, Shirt, UserRound, type LucideIcon } from "lucide-react";

import { toast } from "sonner";

import {
  entityKeys,
  entityReceipt,
  getEntityCatalog,
  getJob,
  type Entity,
  type EntityAttachReceipt,
  type EntityCatalog,
  type EntityKind,
  type EntitySection,
  type EntitySummary,
  type ShotAngle,
} from "@/api/client";
import type { MessageKey } from "@/app/messages";
import { useI18n } from "@/app/preferences";

/**
 * 资产的图标和名字。**名字从后端的词表来**(`GET /api/entities/catalog`,按界面语言翻好):种类、参考图的角度、
 * 授权声明的选项和说明都只在后端存一份 —— 这里不另抄一张中英对照表。图标是界面自己的事。
 */
export const ENTITY_KIND_ICONS: Record<EntityKind, LucideIcon> = {
  character: UserRound,
  location: MapPin,
  prop: Package,
  pose: PersonStanding,
  costume: Shirt,
};

export function entityKindIcon(kind: string): LucideIcon {
  return ENTITY_KIND_ICONS[kind as EntityKind] ?? Package;
}

/** 词表只取一次:它随界面语言变,语言一换 App 会整页重取。`enabled`:还用不上时(弹窗没开)先不取。 */
export function useEntityCatalog(enabled = true) {
  return useQuery({ queryKey: entityKeys.catalog(), queryFn: getEntityCatalog, staleTime: Infinity, enabled });
}

export type CatalogLabels = {
  kind: (kind: string) => string;
  role: (role: string) => string;
  /** 这种资产的参考图能标成什么(人物有表情;场景的角度是全景 / 反打 / 俯视,没有正面)。 */
  rolesFor: (kind: string) => { value: string; label: string }[];
  consent: EntityCatalog["consent_kinds"];
  /** 这种资产生成时挑参考图的先后(角度的名字),其余排在后面:人物三视图 > 正面 > 全身,场景全景 > 设定图。 */
  priorityFor: (kind: string) => string[];
  /** 「这一镜的机位」有哪几档(后端 entities.shot_angles),名字和参考图角度共用一份。 */
  shotAngles: { value: ShotAngle; label: string }[];
  /** 新挂一张参考图、没说角度时按种类给的缺省(后端 catalog.DEFAULT_ROLE,不在这里另抄一份)。 */
  defaultRole: (kind: string) => string;
  /** 取值有限的专有字段能选什么(姿势的体位、人数),名字已经按界面语言翻好。 */
  choicesFor: (kind: string, field: string) => { value: string; label: string }[];
  /** 设定卡上的几组(ADR 0058):多角度、表情、造型……每组含哪些角度,第一个是往这组里加图时的默认角度。 */
  sectionsFor: (kind: string) => EntitySection[];
  /** 「多角度」那一组固定摆出来的几格(人物:正面、斜侧、侧面、背面),空着也占位。 */
  viewSlotsFor: (kind: string) => string[];
  /** 引用这个资产时能点名用哪一套的角度(人物:造型、表情;场景:氛围)。 */
  focusRolesFor: (kind: string) => string[];
};

/** 词表还没到的时候用原值兜底 —— 一格空白比一个英文标识符更让人以为坏了。 */
export function catalogLabels(catalog: EntityCatalog | undefined): CatalogLabels {
  const kinds = new Map((catalog?.kinds ?? []).map((one) => [one.kind, one.label]));
  const roles = new Map((catalog?.roles ?? []).map((one) => [one.role, one.label]));
  return {
    kind: (kind) => kinds.get(kind) ?? kind,
    role: (role) => roles.get(role) ?? role,
    rolesFor: (kind) => (catalog?.roles_by_kind[kind] ?? []).map((role) => ({ value: role, label: roles.get(role) ?? role })),
    consent: catalog?.consent_kinds ?? [],
    priorityFor: (kind) => (catalog?.attach_priority[kind] ?? []).map((role) => roles.get(role) ?? role),
    shotAngles: (catalog?.shot_angles ?? []).map((angle) => ({ value: angle as ShotAngle, label: roles.get(angle) ?? angle })),
    defaultRole: (kind) => catalog?.default_role[kind] ?? "",
    choicesFor: (kind, field) => catalog?.attribute_choices[kind]?.[field] ?? [],
    sectionsFor: (kind) => catalog?.sections_by_kind[kind] ?? [],
    viewSlotsFor: (kind) => catalog?.view_slots[kind] ?? [],
    focusRolesFor: (kind) => catalog?.focus_roles[kind] ?? [],
  };
}

export function useCatalogLabels(enabled = true): CatalogLabels {
  const catalog = useEntityCatalog(enabled);
  return React.useMemo(() => catalogLabels(catalog.data), [catalog.data]);
}

/** 详情 → 列表里的那一行(资产详情「用它生成」带过去时,创作页的引用小条吃的是列表那一行的形状)。 */
export function entitySummaryOf(entity: Entity): EntitySummary {
  return {
    id: entity.id,
    kind: entity.kind,
    parent_id: entity.parent_id,
    parent_name: entity.parent_name,
    name: entity.name,
    cover_asset_id: entity.display_cover_asset_id,
    tags: entity.tags,
    reference_count: entity.references.length,
    variant_count: entity.variants.length,
    updated_at: entity.updated_at,
  };
}

/** 变体显示成「母体 · 变体」—— 「张三 · 冬装」和「张三」是同一个人。 */
export function entityDisplayName(entity: { name: string; parent_name?: string | null }): string {
  return entity.parent_name ? `${entity.parent_name} · ${entity.name}` : entity.name;
}

const NOTE_KEYS: Record<string, MessageKey> = {
  limit: "entityNote_limit",
  no_reference_role: "entityNote_no_reference_role",
  unknown_limits: "entityNote_unknown_limits",
  exclusive: "entityNote_exclusive",
  subject_too_few: "entityNote_subject_too_few",
  prompt_skipped: "entityNote_prompt_skipped",
  pose_reference_unsupported: "entityNote_pose_reference_unsupported",
  pose_angle_required: "entityNote_pose_angle_required",
  pose_angle_missing: "entityNote_pose_angle_missing",
  focus_missing: "entityNote_focus_missing",
};

/**
 * 一次生成里 `@` 到的资产挂了几张参考图、没挂上的为什么 —— 每个资产一行。全挂上了、也没别的话要说的资产不写。
 * AI 工作台的生成记录和画板提交之后的提示读的是同一份。
 */
export function receiptLines(receipt: EntityAttachReceipt[], t: (key: MessageKey) => string): string[] {
  return receipt
    .filter((row) => row.dropped.length > 0 || row.notes.length > 0)
    .map((row) => {
      const head = t("entityReceiptLine")
        .replace("{name}", row.name)
        .replace("{attached}", String(row.attached.length))
        .replace("{dropped}", String(row.dropped.length));
      const why = row.notes.map((note) => (NOTE_KEYS[note] ? t(NOTE_KEYS[note]) : note)).join(";");
      return why ? `${head} —— ${why}` : head;
    });
}

/** 生成记录上那一小段「挂了哪几张」。没有要说的就什么都不画。 */
export function EntityReceiptNote({ receipt }: { receipt: EntityAttachReceipt[] }) {
  const t = useI18n();
  const lines = receiptLines(receipt, t);
  if (lines.length === 0) return null;
  return (
    <div role="note" data-entity-receipt="" className="grid gap-0.5 rounded-md bg-secondary px-2.5 py-1.5 text-ui-xs text-muted-foreground">
      {lines.map((line) => (
        <span key={line}>{line}</span>
      ))}
    </div>
  );
}

/**
 * 画板上一格生成提交之后:`@` 到的资产(或连进来的资产格)有参考图没挂上,弹一句说明。回执在任务的请求里
 * (`payload.request.entities`),和 AI 工作台生成记录上那一段读的是同一份。取不到就不说 —— 这是补充说明,不是主流程。
 */
export async function announceEntityReceipt(jobId: string, t: (key: MessageKey) => string): Promise<void> {
  try {
    const job = await getJob(jobId);
    const request = (job.payload as Record<string, unknown> | undefined)?.request as Record<string, unknown> | undefined;
    const lines = receiptLines(entityReceipt(request), t);
    if (lines.length > 0) toast.info(t("entityReceiptTitle"), { description: lines.join("\n") });
  } catch {
    // 任务查不到(已被清掉)时没什么可说的 —— 生成本身照常进行。
  }
}
