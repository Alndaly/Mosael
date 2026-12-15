import React from "react";

import { assetThumbnailUrl, type EntitySummary } from "@/api/client";
import { useI18n } from "@/app/preferences";
import { Truncate } from "@/components/ui/truncate";
import { GRID_CARD, GRID_CARD_BODY, GRID_CARD_MEDIA } from "@/components/ui/grid-card";
import { cn } from "@/lib/utils";
import { entityKindIcon } from "@/features/entities/entityMeta";

/**
 * 一张封面卡:封面、名字、参考图和变体的张数、标签。没有封面时是种类的图标。
 *
 * `tile`:封面裁成正方形的小卡 —— 详情页里变体和参考图挨着看,都是方的才读得出是一类东西。
 * 外框、信息区和默认的大卡是同一套(`GRID_CARD`),只有封面的比例和名字的字号不同。
 */
export function EntityCard({
  entity,
  onOpen,
  selected = false,
  tile = false,
}: {
  entity: EntitySummary;
  onOpen: () => void;
  selected?: boolean;
  tile?: boolean;
}) {
  const t = useI18n();
  const Icon = entityKindIcon(entity.kind);
  const [broken, setBroken] = React.useState(false);
  const meta = [
    t("entityRefCount").replace("{n}", String(entity.reference_count)),
    entity.variant_count ? t("entityVariantCount").replace("{n}", String(entity.variant_count)) : "",
  ].filter(Boolean);
  return (
    <button
      type="button"
      data-entity-card={entity.id}
      aria-pressed={selected || undefined}
      onClick={onOpen}
      className={cn(
        "w-full cursor-pointer text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        GRID_CARD,
        "p-0",
        selected && "border-primary shadow-[0_0_0_1px_var(--primary)]",
      )}
      data-entity-card-style={tile ? "tile" : "card"}
    >
      <div
        className={cn(
          GRID_CARD_MEDIA,
          "grid place-items-center text-muted-foreground",
          tile ? "aspect-square" : "aspect-[4/5]",
        )}
      >
        {entity.cover_asset_id && !broken ? (
          <img
            src={assetThumbnailUrl(entity.cover_asset_id)}
            alt=""
            loading="lazy"
            className="absolute inset-0 h-full w-full object-cover object-top"
            onError={() => setBroken(true)}
          />
        ) : (
          <Icon size={tile ? 24 : 32} strokeWidth={tile ? 1.4 : 1.3} />
        )}
        {entity.tags.length > 0 && (
          <span className="absolute bottom-1.5 left-1.5 flex max-w-[80%] flex-wrap gap-1">
            {entity.tags.slice(0, 3).map((tag) => (
              <span key={tag} className="rounded-sm bg-[rgba(10,12,15,0.7)] px-1.5 py-px text-ui-2xs text-[#e8eaed]">
                {tag}
              </span>
            ))}
          </span>
        )}
      </div>
      <div className={GRID_CARD_BODY}>
        <Truncate as="strong" className={cn("font-semibold", tile ? "text-ui-sm" : "text-ui-md")}>
          {entity.name}
        </Truncate>
        <Truncate className="text-ui-xs text-muted-foreground">{meta.join(" · ")}</Truncate>
      </div>
    </button>
  );
}
