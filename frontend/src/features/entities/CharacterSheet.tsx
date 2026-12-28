import React from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { DndContext, PointerSensor, closestCenter, useSensor, useSensors, type DragEndEvent } from "@dnd-kit/core";
import { SortableContext, arrayMove, rectSortingStrategy, useSortable } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import {
  ArrowLeft,
  ArrowRight,
  ChevronDown,
  Film,
  FolderOpen,
  ImagePlus,
  Import,
  Loader2,
  MoreHorizontal,
  Star,
  Trash2,
  Upload,
} from "lucide-react";
import { toast } from "sonner";

import { useImagePreview, type ImagePreviewItem } from "@/components/app/image-preview";
import { useDndAccessibility } from "@/components/app/dndAccessibility";
import type { WriteBlock } from "@/components/layout/useWriteBlocked";
import { DrawMenu } from "@/features/entities/DrawDialog";
import { useCatalogLabels, type CatalogLabels } from "@/features/entities/entityMeta";
import { LibraryPickerDialog } from "@/features/entities/LibraryPickerDialog";
import { assetKeys } from "@/api/queryKeys";
import {
  addEntityReference,
  assetFileUrl,
  assetPreviewUrl,
  assetThumbnailUrl,
  entityKeys,
  importAsset,
  removeEntityReference,
  reorderEntityReferences,
  updateEntity,
  updateEntityReference,
  type Entity,
  type EntityReference,
  type EntitySection,
} from "@/api/client";
import { errorText } from "@/api/errorMessage";
import type { MessageKey } from "@/app/messages";
import { useI18n } from "@/app/preferences";
import { Button } from "@/components/ui/button";
import { DraftInput } from "@/components/ui/draft-text";
import { FallbackImage } from "@/components/ui/fallback-image";
import { GRID_CARD, GRID_CARD_MEDIA } from "@/components/ui/grid-card";
import { IconButton } from "@/components/ui/icon-button";
import { MenuContent, MenuItem } from "@/components/ui/menu";
import { Popover, PopoverClose, PopoverTrigger } from "@/components/ui/popover";
import { Hint } from "@/components/ui/tooltip";
import { Truncate } from "@/components/ui/truncate";
import { importEach, importFailureText } from "@/lib/importEach";
import { isImeKeystroke } from "@/lib/shortcuts";
import { useFileDrop } from "@/lib/useFileDrop";
import { cn } from "@/lib/utils";

/** 参考图能收的素材:图片和视频(一段转身的视频也是参考)。 */
function referable(file: File): boolean {
  return /^(image|video)\//.test(file.type);
}

/** 一组参考图在灯箱里的样子:按给的先后,图是图、视频就地播放。设定卡上点开和资产封面点开用的是同一种。 */
export function referenceGallery(refs: readonly Pick<EntityReference, "asset_id" | "asset_kind" | "asset_name">[]): ImagePreviewItem[] {
  return refs.map((ref) => ({
    src: ref.asset_kind === "image" ? assetPreviewUrl(ref.asset_id) : assetFileUrl(ref.asset_id),
    title: ref.asset_name,
    video: ref.asset_kind !== "image",
    //: 灯箱里的「保存到本地」按它取原始文件(参考图**就是**素材库里的素材)。
    assetId: ref.asset_id,
  }));
}

/** 「多角度」这一组的标识(后端 catalog.SECTIONS_BY_KIND 的第一组):它有固定的几格,其余组是一排带名字的图。 */
const VIEWS = "views";

/** 每组标题下那句说明:这组放什么、生成时怎么用。 */
const SECTION_HINTS: Record<string, MessageKey> = {
  views: "entitySectionHint_views",
  expressions: "entitySectionHint_expressions",
  outfits: "entitySectionHint_outfits",
  moods: "entitySectionHint_moods",
  details: "entitySectionHint_details",
  scenes: "entitySectionHint_scenes",
};

/** 往一组里加图时落在哪个角度:点了某一格就是那一格;否则按空着的格子依次放,放满了落在这组的默认角度。 */
type Target = { section: EntitySection; role?: string };

/** 一组在设定卡上的样子:多角度是「固定的几格 + 其余」,别的组是一排按先后的图。 */
export type SectionLayout = {
  section: EntitySection;
  /** 多角度的固定几格:每格是那个角度的第一张,没有就空着。 */
  slots: { role: string; ref: EntityReference | null }[];
  /** 能拖着排、能前后挪的那一排(多角度里是没占格子的那些)。 */
  ordered: EntityReference[];
};

export function sheetLayout(refs: EntityReference[], sections: EntitySection[], slots: string[]): SectionLayout[] {
  return sections.map((section) => {
    const inSection = refs.filter((ref) => section.roles.includes(ref.role));
    if (section.section !== VIEWS) return { section, slots: [], ordered: inSection };
    const slotted = slots.map((role) => ({ role, ref: inSection.find((ref) => ref.role === role) ?? null }));
    const taken = new Set(slotted.flatMap((one) => (one.ref ? [one.ref.asset_id] : [])));
    return { section, slots: slotted, ordered: inSection.filter((ref) => !taken.has(ref.asset_id)) };
  });
}

/**
 * 设定卡(ADR 0058):参考图按组摆 —— 多角度(正面、斜侧、侧面、背面固定占格,空着也看得见缺哪张)、表情、造型、
 * 氛围、细节、场景参考……组由角度推出来(后端 catalog.SECTIONS_BY_KIND),不另存。
 *
 * - 表情、造型、氛围这些组里每张图有个名字(「微笑」「冬装」),同名的几张是一套;生成时点名用哪套才挂;
 * - 每组能上传、从素材库挑、把文件拖进来(先导进素材库,再挂上 —— 参考图**就是**素材库里的素材,不另存一份);
 * - 图上的角标是角度,点开能换,换了就挪到对应的组;⋯ 里设封面、在组里前后挪、移出(素材本身不动);
 * - 写不了(`writeBlocked`)时只看:加图、拖动、换角度、改名都关掉,原因写在悬停提示里。
 */
export function CharacterSheet({
  entity,
  workspaceId,
  writeBlocked = null,
}: {
  entity: Entity;
  workspaceId: string;
  writeBlocked?: WriteBlock | null;
}) {
  const t = useI18n();
  const qc = useQueryClient();
  const labels = useCatalogLabels();
  const blocked = Boolean(writeBlocked);
  const [order, setOrder] = React.useState<string[]>(() => entity.references.map((one) => one.asset_id));
  React.useEffect(() => setOrder(entity.references.map((one) => one.asset_id)), [entity.references]);
  const byId = new Map(entity.references.map((one) => [one.asset_id, one]));
  const refs = order.map((id) => byId.get(id)).filter((one): one is EntityReference => Boolean(one));
  const layout = sheetLayout(refs, labels.sectionsFor(entity.kind), labels.viewSlotsFor(entity.kind));

  const { openImagePreview } = useImagePreview();
  //: 点一张放大看;灯箱里左右翻的是整张设定卡(按卡上从上到下的先后),视频就地播放。
  const shown = layout.flatMap((one) => [...one.slots.flatMap((slot) => (slot.ref ? [slot.ref] : [])), ...one.ordered]);
  const gallery = referenceGallery(shown);
  const preview = (assetId: string) => {
    const at = shown.findIndex((one) => one.asset_id === assetId);
    if (at >= 0) openImagePreview({ ...gallery[at], gallery });
  };

  const settle = (next: Entity) => {
    qc.setQueryData(entityKeys.detail(workspaceId, entity.id), next);
    void qc.invalidateQueries({ queryKey: entityKeys.all(workspaceId) });
  };
  const fail = (error: unknown) => toast.error(errorText(error));
  //: 一批挂到一半失败时,前面几张其实已经挂上了:重新取一遍这个资产,卡上照实显示(不然要刷新页面才看得到)。
  const refetch = () => void qc.invalidateQueries({ queryKey: entityKeys.all(workspaceId) });

  //: 这一批各落在哪个角度:点了哪一格就是哪一格;从组上加的,先填这组空着的格子,填满了落在组的默认角度。
  const rolesFor = (target: Target, count: number): string[] => {
    if (target.role) return Array.from({ length: count }, () => target.role!);
    const empty =
      layout.find((one) => one.section.section === target.section.section)?.slots.filter((slot) => !slot.ref).map((slot) => slot.role) ?? [];
    return Array.from({ length: count }, (_, index) => empty[index] ?? target.section.roles[0] ?? "");
  };

  const [picking, setPicking] = React.useState<Target | null>(null);
  const uploadTarget = React.useRef<Target | null>(null);
  const fileInput = React.useRef<HTMLInputElement | null>(null);
  const add = useMutation({
    //: 一张一张挂:接口一次收一张;挂的先后就是挑的先后,落在这组的末尾。
    mutationFn: async ({ assetIds, target }: { assetIds: string[]; target: Target }) => {
      const roles = rolesFor(target, assetIds.length);
      let last: Entity | null = null;
      for (const [index, assetId] of assetIds.entries()) last = await addEntityReference(entity.id, { asset_id: assetId, role: roles[index] });
      return last;
    },
    onSuccess: (next) => {
      setPicking(null);
      if (next) settle(next);
    },
    onError: (error) => {
      refetch();
      fail(error);
    },
  });
  const change = useMutation({
    mutationFn: ({ assetId, changes }: { assetId: string; changes: { role?: string; label?: string } }) =>
      updateEntityReference(entity.id, assetId, changes),
    onSuccess: settle,
    onError: fail,
  });
  const remove = useMutation({
    mutationFn: (assetId: string) => removeEntityReference(entity.id, assetId),
    onSuccess: settle,
    onError: fail,
  });
  const cover = useMutation({
    mutationFn: (assetId: string) => updateEntity(entity.id, { cover_asset_id: assetId }),
    onSuccess: settle,
    onError: fail,
  });
  const reorder = useMutation({
    mutationFn: (ids: string[]) => reorderEntityReferences(entity.id, ids),
    onSuccess: settle,
    onError: (error) => {
      setOrder(entity.references.map((one) => one.asset_id));
      fail(error);
    },
  });
  //: 逐个传、一个失败不拦后面的(lib/importEach,和素材库的导入同一条):进了库的素材库照样刷新、挂上的卡上照样显示,
  //: 没进来的最后一并说。
  const upload = useMutation({
    mutationFn: ({ files, target }: { files: File[]; target: Target }) => {
      const roles = rolesFor(target, files.length);
      return importEach(files, async (file) => {
        const asset = await importAsset({ workspaceId, file });
        return addEntityReference(entity.id, { asset_id: asset.id, role: roles[files.indexOf(file)] });
      });
    },
    onSuccess: ({ imported, failed }) => {
      //: 失败的那一个可能已经进了素材库、只是没挂上 —— 素材库和这个资产都照实刷新(settle 里也会重取)。
      void qc.invalidateQueries({ queryKey: assetKeys.all(workspaceId) });
      const last = imported[imported.length - 1];
      if (last) settle(last);
      else refetch();
      const partial = importFailureText(t, imported.length, failed);
      if (partial) toast.error(partial);
    },
  });
  const chooseFiles = (target: Target) => {
    uploadTarget.current = target;
    fileInput.current?.click();
  };

  //: 只在同一组里排:跨组换的是角度(点角标),不是先后。组里的先后映射回整份先后(接口收的是整份)。
  const commitOrder = (from: number, to: number) => {
    if (from < 0 || to < 0 || from === to) return;
    const next = arrayMove(order, from, to);
    setOrder(next);
    reorder.mutate(next);
  };
  const move = (row: EntityReference[], assetId: string, offset: number) => {
    const at = row.findIndex((one) => one.asset_id === assetId);
    const neighbour = row[at + offset];
    if (at < 0 || !neighbour) return;
    commitOrder(order.indexOf(assetId), order.indexOf(neighbour.asset_id));
  };
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }));
  const dndAccessibility = useDndAccessibility();
  const onDragEnd = (event: DragEndEvent) => {
    if (blocked) return;
    const active = String(event.active.id);
    const over = event.over ? String(event.over.id) : null;
    if (!over || active === over) return;
    const row = layout.find((one) => one.ordered.some((ref) => ref.asset_id === active))?.ordered ?? [];
    if (!row.some((ref) => ref.asset_id === over)) return;
    commitOrder(order.indexOf(active), order.indexOf(over));
  };

  const tile = (ref: EntityReference, row: EntityReference[] | null, named: boolean) => {
    const at = row ? row.findIndex((one) => one.asset_id === ref.asset_id) : -1;
    return (
      <SheetTile
        key={ref.asset_id}
        reference={ref}
        named={named}
        isCover={entity.display_cover_asset_id === ref.asset_id}
        labels={labels}
        roles={labels.rolesFor(entity.kind)}
        sortable={Boolean(row) && !blocked}
        disabled={blocked}
        canEarlier={at > 0}
        canLater={row !== null && at >= 0 && at < row.length - 1}
        onRole={(role) => change.mutate({ assetId: ref.asset_id, changes: { role } })}
        onLabel={(label) => change.mutate({ assetId: ref.asset_id, changes: { label } })}
        onCover={() => cover.mutate(ref.asset_id)}
        onRemove={() => remove.mutate(ref.asset_id)}
        onMove={(offset) => row && move(row, ref.asset_id, offset)}
        onPreview={() => preview(ref.asset_id)}
      />
    );
  };
  const notes = [
    refs.some((one) => one.asset_kind !== "image") ? t("entityVideoReferenceHint") : "",
    entity.parent_id ? t("entityInheritedReferenceHint").replace("{name}", entity.parent_name) : "",
  ].filter(Boolean);

  return (
    <DndContext sensors={blocked ? [] : sensors} accessibility={dndAccessibility} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
      <div className="grid min-w-0 content-start gap-3" role="region" aria-label={t("entitySheet")} data-character-sheet="">
        {notes.map((note) => (
          <p key={note} className="m-0 text-ui-xs text-muted-foreground" role="note">
            {note}
          </p>
        ))}
        {layout.map(({ section, slots, ordered }) => (
          <SheetSection
            key={section.section}
            section={section}
            count={slots.filter((one) => one.ref).length + ordered.length}
            hint={t(SECTION_HINTS[section.section] ?? "entitySectionHint_details").replace(
              "{order}",
              labels.priorityFor(entity.kind).join(" > "),
            )}
            busy={upload.isPending && uploadTarget.current?.section.section === section.section}
            onFiles={
              blocked
                ? undefined
                : (files) => {
                    uploadTarget.current = { section };
                    upload.mutate({ files, target: { section } });
                  }
            }
            actions={
              section.section === VIEWS ? (
                //: 照现有的图再画几张同一个:一张图片参考都没有时画不出「同一个」,先传一张。
                <DrawMenu
                  entity={entity}
                  workspaceId={workspaceId}
                  disabled={blocked || !refs.some((one) => one.asset_kind === "image")}
                  disabledReason={writeBlocked?.reason}
                />
              ) : null
            }
          >
            {slots.map((slot) =>
              slot.ref ? (
                tile(slot.ref, null, false)
              ) : (
                <AddTile
                  key={`slot-${slot.role}`}
                  title={labels.role(slot.role)}
                  slot={slot.role}
                  writeBlocked={writeBlocked}
                  onUpload={() => chooseFiles({ section, role: slot.role })}
                  onLibrary={() => setPicking({ section, role: slot.role })}
                />
              ),
            )}
            <SortableContext items={ordered.map((one) => one.asset_id)} strategy={rectSortingStrategy}>
              {ordered.map((ref) => tile(ref, ordered, section.section !== VIEWS))}
            </SortableContext>
            <AddTile
              title={t(section.section === VIEWS ? "entitySheetMoreViews" : "entitySheetAdd")}
              writeBlocked={writeBlocked}
              onUpload={() => chooseFiles({ section })}
              onLibrary={() => setPicking({ section })}
            />
          </SheetSection>
        ))}
        <input
          ref={fileInput}
          type="file"
          accept="image/*,video/*"
          multiple
          hidden
          onChange={(event) => {
            const files = Array.from(event.currentTarget.files ?? []).filter(referable);
            event.currentTarget.value = "";
            const target = uploadTarget.current;
            if (files.length && target) upload.mutate({ files, target });
          }}
        />
      </div>
      <LibraryPickerDialog
        open={picking !== null}
        onOpenChange={(open) => !open && setPicking(null)}
        workspaceId={workspaceId}
        attached={new Set(order)}
        pending={add.isPending}
        onAdd={(assetIds) => picking && add.mutate({ assetIds, target: picking })}
      />
    </DndContext>
  );
}

/**
 * 设定卡上的一组:标题、张数、一句「这组怎么用」,下面是一格格的图;整块是一个拖放区。
 * 组和组之间只用一条分隔线隔开 —— 不再给每组套一圈框(一层结构只表达一件事)。
 */
function SheetSection({
  section,
  count,
  hint,
  busy,
  onFiles,
  actions,
  children,
}: {
  section: EntitySection;
  count: number;
  hint: string;
  busy: boolean;
  /** 不给 = 写不了,不收拖进来的文件。 */
  onFiles?: (files: File[]) => void;
  actions: React.ReactNode;
  children: React.ReactNode;
}) {
  const t = useI18n();
  const drop = useFileDrop((files) => onFiles?.(files), referable);
  const lit = Boolean(onFiles) && (drop.active || busy);
  return (
    <section
      className="grid min-w-0 gap-3 border-t border-divider pt-3 first-of-type:border-t-0 first-of-type:pt-0"
      aria-label={section.label}
      data-sheet-section={section.section}
    >
      <header className="flex min-w-0 flex-wrap items-end justify-between gap-2">
        <div className="grid min-w-0 gap-1">
          <h3 className="m-0 flex items-baseline gap-2 text-ui-md font-semibold">
            {section.label}
            <span className="text-ui-xs font-normal tabular-nums text-muted-foreground">{count}</span>
          </h3>
          <p className="m-0 text-ui-xs leading-relaxed text-muted-foreground" data-section-hint="">
            {hint}
          </p>
        </div>
        {actions}
      </header>
      <div
        {...(onFiles ? drop.handlers : {})}
        data-reference-drop=""
        className={cn(
          "relative grid grid-cols-[repeat(auto-fill,minmax(148px,1fr))] content-start gap-3 rounded-xl border border-transparent",
          lit && "border-primary",
        )}
      >
        {lit && (
          <div className="pointer-events-none absolute inset-0 z-10 grid place-items-center rounded-xl bg-[color-mix(in_oklab,var(--primary)_10%,var(--background))]">
            <span className="flex items-center gap-2 text-ui-sm font-semibold text-primary">
              {busy ? <Loader2 size={16} className="animate-mosael-spin" /> : <Import size={16} />}
              {busy ? t("entityImporting") : t("entityDropToSection").replace("{section}", section.label)}
            </span>
          </div>
        )}
        {children}
      </div>
    </section>
  );
}

/**
 * 一格空位:多角度里缺的那个角度(写着「斜侧」),或每组末尾的「添加」。虚线框 = 这里还空着;
 * 里面两颗:上传、从素材库挑 —— 加进来的就落在这一格的角度上。框和有图的卡同样大小、同样圆角(方图 + 名字那一行)。
 */
function AddTile({
  title,
  slot,
  writeBlocked,
  onUpload,
  onLibrary,
}: {
  title: string;
  /** 多角度里的一格:写着它是哪个角度。组末尾的「添加」不带。 */
  slot?: string;
  writeBlocked: WriteBlock | null;
  onUpload: () => void;
  onLibrary: () => void;
}) {
  const t = useI18n();
  return (
    <div
      className="relative min-w-0 rounded-xl border border-dashed border-border text-muted-foreground transition-colors hover:border-border-strong"
      role="group"
      aria-label={title}
      data-sheet-slot={slot ?? undefined}
      data-sheet-add={slot ? undefined : ""}
    >
      {/* 撑出和有图的卡一样的大小;内容在整个框里居中,不是只在图那一块里居中。 */}
      <div aria-hidden="true" className="aspect-square" />
      <div aria-hidden="true" className={CAPTION_ROW} />
      <div className="absolute inset-0 grid content-center justify-items-center gap-2 px-3 text-center">
        <ImagePlus size={20} strokeWidth={1.4} />
        <span className="text-ui-xs font-medium text-foreground">{title}</span>
        <span className="flex flex-wrap justify-center gap-1">
          <Hint disabledReason={writeBlocked?.reason}>
            <Button variant="ghost" size="xs" disabled={Boolean(writeBlocked)} onClick={onUpload}>
              <Upload />
              {t("entityUpload")}
            </Button>
          </Hint>
          <Hint disabledReason={writeBlocked?.reason}>
            <Button variant="ghost" size="xs" disabled={Boolean(writeBlocked)} onClick={onLibrary}>
              <FolderOpen />
              {t("entityFromLibrary")}
            </Button>
          </Hint>
        </span>
      </div>
    </div>
  );
}

/**
 * 一张参考图:和素材库、资产库同一套卡片(`GRID_CARD`)—— 外框包住整张卡,图在上面通栏铺满,名字在框里。
 * 封面、拖动、悬停都落在整张卡上,图自己不再画第二圈框。
 */
function SheetTile({
  reference,
  named,
  isCover,
  labels,
  roles,
  sortable,
  disabled,
  canEarlier,
  canLater,
  onRole,
  onLabel,
  onCover,
  onRemove,
  onMove,
  onPreview,
}: {
  reference: EntityReference;
  /** 这组的图要起名字(表情、造型、氛围、细节、场景):图下面是名字;多角度的图下面是文件名。 */
  named: boolean;
  isCover: boolean;
  labels: CatalogLabels;
  roles: { value: string; label: string }[];
  /** 多角度里占着固定格子的不能拖、不能前后挪(它的位置就是那个角度)。 */
  sortable: boolean;
  /** 写不了:只能点开看。 */
  disabled: boolean;
  canEarlier: boolean;
  canLater: boolean;
  onRole: (next: string) => void;
  onLabel: (next: string) => void;
  onCover: () => void;
  onRemove: () => void;
  onMove: (offset: number) => void;
  /** 放大看这一张。拖着排序不会触发它(拖动要先挪 6px,见 sensors),点角度、⋯ 也不会。 */
  onPreview: () => void;
}) {
  const t = useI18n();
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: reference.asset_id,
    disabled: !sortable,
  });
  const image = reference.asset_kind === "image";
  const roleLabel = labels.role(reference.role);
  const [menuOpen, setMenuOpen] = React.useState(false);
  //: 压在图上的小控件:半透明深底、白字,在任何图上都读得清;和画板格子上的角标同一种样子。
  const overlay =
    "inline-flex items-center gap-1 rounded-md border-0 bg-[rgba(10,12,15,0.72)] text-ui-2xs font-medium text-[#e8eaed] backdrop-blur-sm";
  return (
    <figure
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      data-reference={reference.asset_id}
      className={cn(
        GRID_CARD,
        "m-0 content-start",
        isCover && "border-primary shadow-[0_0_0_1px_var(--primary)] hover:border-primary",
        isDragging && "z-20 opacity-70",
      )}
    >
      <div
        {...attributes}
        {...(sortable ? listeners : {})}
        onClick={(event) => {
          if (!(event.target as HTMLElement).closest("button")) onPreview();
        }}
        onKeyDown={(event) => {
          if (sortable) listeners?.onKeyDown?.(event);
          if (event.key === "Enter" && !isImeKeystroke(event) && event.target === event.currentTarget) onPreview();
        }}
        //: 键盘焦点画在图里面一圈:外框裁切(overflow-hidden),画在外面会被剪掉。
        className={cn(
          GRID_CARD_MEDIA,
          "grid aspect-square cursor-zoom-in place-items-center text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
        )}
        aria-label={`${reference.asset_name} · ${roleLabel}`}
      >
        {image ? (
          <FallbackImage
            src={assetThumbnailUrl(reference.asset_id)}
            alt=""
            loading="lazy"
            //: 从顶上裁:全身图、半身图居中裁成方的会把头裁掉。
            className="absolute inset-0 h-full w-full object-cover object-top"
          />
        ) : (
          <Film size={24} strokeWidth={1.4} />
        )}
        {/* 角度就写在图上,点它就能换 —— 换了角度也就换了组(表情挪进造型……)。 */}
        <Popover>
          <Hint label={t("entityRole")}>
            <PopoverTrigger asChild>
              <button
                type="button"
                aria-label={`${t("entityRole")}: ${reference.asset_name}`}
                aria-haspopup="menu"
                disabled={disabled}
                className={cn(overlay, "absolute left-2 top-2 cursor-pointer px-2 py-1 hover:bg-[rgba(10,12,15,0.88)]")}
              >
                <span data-reference-role={reference.role}>{roleLabel}</span>
                {!disabled && <ChevronDown size={11} className="opacity-70" />}
              </button>
            </PopoverTrigger>
          </Hint>
          <MenuContent label={`${t("entityRole")}: ${reference.asset_name}`} align="start" className="max-h-72 overflow-y-auto">
            {roles.map((one) => (
              <PopoverClose asChild key={one.value}>
                <MenuItem
                  role="menuitemradio"
                  checked={one.value === reference.role}
                  label={one.label}
                  onClick={() => one.value !== reference.role && onRole(one.value)}
                />
              </PopoverClose>
            ))}
          </MenuContent>
        </Popover>
        {!disabled && (
          <Popover open={menuOpen} onOpenChange={setMenuOpen}>
            <PopoverTrigger asChild>
              <IconButton
                unstyled
                label={`${t("studioActions")}: ${reference.asset_name}`}
                aria-haspopup="menu"
                className={cn(
                  overlay,
                  "absolute right-2 top-2 grid size-7 cursor-pointer place-items-center p-0 transition-opacity hover:bg-[rgba(10,12,15,0.88)]",
                  //: 平时收着,鼠标移上来、键盘聚焦、菜单开着时才出现 —— 一卡的图上不该顶着一排圆点。
                  menuOpen ? "opacity-100" : "opacity-0 group-hover:opacity-100 focus-visible:opacity-100",
                )}
              >
                <MoreHorizontal size={14} />
              </IconButton>
            </PopoverTrigger>
            <MenuContent label={`${t("studioActions")}: ${reference.asset_name}`} align="end">
              {image && !isCover && (
                <PopoverClose asChild>
                  <MenuItem icon={<Star />} label={t("entitySetCover")} onClick={onCover} />
                </PopoverClose>
              )}
              {canEarlier && (
                <PopoverClose asChild>
                  <MenuItem icon={<ArrowLeft />} label={t("entityMoveEarlier")} onClick={() => onMove(-1)} />
                </PopoverClose>
              )}
              {canLater && (
                <PopoverClose asChild>
                  <MenuItem icon={<ArrowRight />} label={t("entityMoveLater")} onClick={() => onMove(1)} />
                </PopoverClose>
              )}
              <PopoverClose asChild>
                <MenuItem icon={<Trash2 />} label={t("entityRemoveReference")} destructive onClick={onRemove} />
              </PopoverClose>
            </MenuContent>
          </Popover>
        )}
        {isCover && (
          <span className="absolute bottom-2 left-2 inline-flex items-center gap-1 rounded-md bg-primary px-2 py-0.5 text-ui-2xs font-medium text-primary-foreground">
            <Star size={10} />
            {t("entityCoverBadge")}
          </span>
        )}
      </div>
      {named ? (
        //: 在组里叫什么(「微笑」「冬装」):看起来是一行字,点进去就能改,离开时存。同名的几张是一套。
        <figcaption className={CAPTION_ROW}>
          <DraftInput
            aria-label={`${t("entityRefLabel")}: ${reference.asset_name}`}
            placeholder={t("entityRefLabelPlaceholder")}
            maxLength={40}
            disabled={disabled}
            className={CAPTION_FIELD}
            value={reference.label}
            commit="blur"
            onValueChange={(label) => label.trim() !== reference.label && onLabel(label.trim())}
          />
        </figcaption>
      ) : (
        <figcaption className={CAPTION_ROW}>
          <Truncate className="block px-2 text-ui-xs leading-7 text-muted-foreground">{reference.asset_name}</Truncate>
        </figcaption>
      )}
    </figure>
  );
}

//: 卡片底下名字那一行(空位也留同样高):外边距 4 加上字段自己的 8,字的左边和别处卡片的信息区对齐在 12。
const CAPTION_ROW = "h-9 min-w-0 p-1";

//: 图下面的名字:平时是一行字(没有框),悬停、聚焦才显出框 —— 和详情顶上名字、描述那几格同一种「点进去能改」。
const CAPTION_FIELD =
  "h-7 w-full rounded-md border border-transparent bg-transparent px-2 text-ui-xs font-medium text-foreground outline-none transition-colors placeholder:font-normal placeholder:text-muted-foreground hover:border-border focus-visible:border-primary";
