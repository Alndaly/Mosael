import React from "react";
import { X } from "lucide-react";

import type { Entity, EntityPaletteColor, EntityPatch } from "@/api/client";
import type { WriteBlock } from "@/components/layout/useWriteBlocked";
import { useI18n } from "@/app/preferences";
import { AddRow } from "@/components/ui/add-row";
import { DraftInput, DraftTextarea } from "@/components/ui/draft-text";
import { IconButton } from "@/components/ui/icon-button";
import { Input } from "@/components/ui/input";
import { Truncate } from "@/components/ui/truncate";
import { isImeKeystroke } from "@/lib/shortcuts";
import { cn } from "@/lib/utils";

/** 和后端 catalog 的上限同一组数(MAX_KEYWORDS / MAX_PALETTE):到了就不再给加,而不是加了再被 422 打回来。 */
const MAX_KEYWORDS = 24;
const MAX_PALETTE = 12;
const HEX = /^#?[0-9a-fA-F]{6}$/;

const FIELD =
  "w-full rounded-md border border-field-border bg-field px-3 py-2 text-ui-sm text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring";
//: 色块下面的名字和色值:平时是一行字,悬停、聚焦显出框(和设定卡上图的名字同一种「点进去能改」)。
const SWATCH_FIELD =
  "h-6 w-full rounded border border-transparent bg-transparent px-1 text-ui-2xs text-foreground outline-none transition-colors placeholder:text-muted-foreground hover:border-border focus-visible:border-primary";

/**
 * 设定卡右边那一栏:关键词、配色、提示词描述 —— 三样都是「生成时拼进提示词的字」(ADR 0058 §3),
 * 所以放在一起,和左边的图分开。标签不在这里:标签只用来筛,不进提示词。
 *
 * 变体的关键词、配色空着时沿用母体的(后端 mentions 里同一条规则),这里说一句,免得人以为没有。
 */
export function SheetTraits({
  entity,
  onPatch,
  writeBlocked = null,
}: {
  entity: Entity;
  onPatch: (body: EntityPatch) => void;
  writeBlocked?: WriteBlock | null;
}) {
  const t = useI18n();
  const blocked = Boolean(writeBlocked);
  const inherit = entity.parent_id ? t("entityTraitsInherit").replace("{name}", entity.parent_name) : "";
  return (
    <aside className="grid min-w-0 content-start gap-3" aria-label={t("entityTraits")} data-sheet-traits="">
      <Trait title={t("entityKeywords")} hint={[t("entityKeywordsHint"), inherit].filter(Boolean).join(" ")}>
        <KeywordsEditor value={entity.keywords} disabled={blocked} onChange={(keywords) => onPatch({ keywords })} />
      </Trait>
      <Trait title={t("entityPalette")} hint={[t("entityPaletteHint"), inherit].filter(Boolean).join(" ")}>
        <PaletteEditor value={entity.palette} disabled={blocked} onChange={(palette) => onPatch({ palette })} />
      </Trait>
      <Trait title={t("entityPrompt")} hint={t(entity.parent_id ? `entityVariantPromptHint_${entity.kind}` : `entityPromptHint_${entity.kind}`)}>
        <DraftTextarea
          aria-label={t("entityPrompt")}
          disabled={blocked}
          className={cn(FIELD, "min-h-32 resize-y font-mono leading-relaxed")}
          value={entity.prompt}
          commit="blur"
          onValueChange={(prompt) => onPatch({ prompt })}
        />
      </Trait>
    </aside>
  );
}

function Trait({ title, hint, children }: { title: string; hint: string; children: React.ReactNode }) {
  return (
    <section className="grid min-w-0 gap-2 border-t border-divider pt-3 first-of-type:border-t-0 first-of-type:pt-0" aria-label={title}>
      <div className="grid gap-1">
        <h3 className="m-0 text-ui-md font-semibold">{title}</h3>
        <p className="m-0 text-ui-xs leading-relaxed text-muted-foreground">{hint}</p>
      </div>
      {children}
    </section>
  );
}

/** 拆开一段输入:逗号、顿号、换行都算分隔(一次贴进一串「银发、机械义肢、冷静」)。 */
function splitWords(text: string): string[] {
  return text.split(/[,，、;；\n]/).map((one) => one.trim()).filter(Boolean);
}

/** 关键词:一排小胶囊,每个能去掉;下面一格写新的,回车(或离开)加进去。大小写不同的同一个词只留一个。 */
function KeywordsEditor({ value, disabled, onChange }: { value: string[]; disabled: boolean; onChange: (next: string[]) => void }) {
  const t = useI18n();
  const [draft, setDraft] = React.useState("");
  const full = value.length >= MAX_KEYWORDS;
  const commit = () => {
    const seen = new Set(value.map((one) => one.toLowerCase()));
    const fresh = splitWords(draft).filter((one) => {
      const key = one.toLowerCase();
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
    setDraft("");
    if (fresh.length) onChange([...value, ...fresh].slice(0, MAX_KEYWORDS));
  };
  return (
    <div className="grid gap-2" data-keywords="">
      {value.length > 0 && (
        <ul className="m-0 flex list-none flex-wrap gap-1 p-0" aria-label={t("entityKeywords")}>
          {value.map((word) => (
            <li
              key={word}
              className="inline-flex h-7 max-w-full items-center gap-1 rounded-full border border-border bg-badge pl-2.5 pr-1.5 text-ui-xs text-secondary-foreground"
            >
              <Truncate>{word}</Truncate>
              {!disabled && <IconButton
                unstyled
                label={t("entityKeywordRemove").replace("{word}", word)}
                onClick={() => onChange(value.filter((one) => one !== word))}
                className="grid cursor-pointer place-items-center border-0 bg-transparent text-muted-foreground hover:text-foreground"
              >
                <X size={12} />
              </IconButton>}
            </li>
          ))}
        </ul>
      )}
      <Input
        aria-label={t("entityKeywordAdd")}
        placeholder={t(full ? "entityKeywordsFull" : "entityKeywordAdd")}
        disabled={full || disabled}
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
        onBlur={commit}
        onKeyDown={(event) => {
          if (event.key !== "Enter" || isImeKeystroke(event)) return;
          event.preventDefault();
          commit();
        }}
      />
    </div>
  );
}

/**
 * 配色:一格格色块,色块下面是名字和色值 —— 和设定卡上那一排色卡一个样子。点色块用取色器换,色值也能直接贴一个
 * `#RRGGBB` 进去。拖着取色时只改这一格,松手(取色器合上)才存:不然一拖就是几十个请求。
 */
function PaletteEditor({
  value,
  disabled,
  onChange,
}: {
  value: EntityPaletteColor[];
  disabled: boolean;
  onChange: (next: EntityPaletteColor[]) => void;
}) {
  const t = useI18n();
  const replace = (index: number, color: EntityPaletteColor) => onChange(value.map((one, at) => (at === index ? color : one)));
  const add = () => {
    //: 新的一格给一个还没用过的灰,免得和已有的撞色(后端按色值去重,撞了会被吞掉)。
    const used = new Set(value.map((one) => one.hex));
    const hex = ["#9aa0a6", "#5f6368", "#dadce0", "#3c4043", "#bdc1c6"].find((one) => !used.has(one)) ?? "#808080";
    onChange([...value, { hex, name: "" }]);
  };
  return (
    <div className="grid gap-3" data-palette="">
      {value.length > 0 && (
        <ul className="m-0 grid list-none grid-cols-3 gap-2 p-0" aria-label={t("entityPalette")}>
          {value.map((color, index) => (
            <Swatch
              key={`${index}-${color.hex}`}
              color={color}
              index={index}
              disabled={disabled}
              onChange={(next) => replace(index, next)}
              onRemove={() => onChange(value.filter((_, at) => at !== index))}
            />
          ))}
        </ul>
      )}
      {value.length < MAX_PALETTE && !disabled && <AddRow label={t("entityPaletteAdd")} onClick={add} />}
    </div>
  );
}

function Swatch({
  color,
  index,
  disabled,
  onChange,
  onRemove,
}: {
  color: EntityPaletteColor;
  index: number;
  disabled: boolean;
  onChange: (next: EntityPaletteColor) => void;
  onRemove: () => void;
}) {
  const t = useI18n();
  const [live, setLive] = React.useState(color.hex);
  //: 色值框写错了不存;换一个 key 让它重新从存着的色值开始(草稿框只在外面那份变了时才采用,这里外面没变)。
  const [retype, setRetype] = React.useState(0);
  React.useEffect(() => setLive(color.hex), [color.hex]);
  const picker = React.useRef<HTMLInputElement | null>(null);
  const latest = React.useRef({ color, onChange });
  latest.current = { color, onChange };
  //: React 的 onChange 是 input 事件(拖着就一直发);原生的 change 只在取色器合上时发一次 —— 存这一次。
  React.useEffect(() => {
    const node = picker.current;
    if (!node) return;
    const settle = () => {
      const { color: current, onChange: save } = latest.current;
      if (node.value.toLowerCase() !== current.hex) save({ ...current, hex: node.value.toLowerCase() });
    };
    node.addEventListener("change", settle);
    return () => node.removeEventListener("change", settle);
  }, []);
  const label = `${t("entityPaletteColor")} ${index + 1}`;
  return (
    <li className="group relative grid min-w-0 content-start gap-1" data-palette-color={color.hex}>
      <label className="relative block aspect-[4/3] cursor-pointer overflow-hidden rounded-md border border-border" style={{ background: live }}>
        <input
          ref={picker}
          type="color"
          aria-label={label}
          disabled={disabled}
          className="absolute inset-0 size-full cursor-pointer opacity-0"
          value={live}
          onChange={(event) => setLive(event.target.value)}
        />
      </label>
      {!disabled && <IconButton
        size="icon-xs"
        variant="secondary"
        label={`${t("entityPaletteRemove")} ${color.name || color.hex}`}
        onClick={onRemove}
        className="absolute right-1 top-1 opacity-0 transition-opacity group-hover:opacity-100 focus-visible:opacity-100"
      >
        <X />
      </IconButton>}
      <DraftInput
        aria-label={`${t("entityPaletteName")} ${index + 1}`}
        placeholder={t("entityPaletteNamePlaceholder")}
        maxLength={24}
        disabled={disabled}
        className={cn(SWATCH_FIELD, "font-medium")}
        value={color.name}
        commit="blur"
        onValueChange={(name) => name.trim() !== color.name && onChange({ ...color, name: name.trim() })}
      />
      <DraftInput
        key={retype}
        aria-label={`${t("entityPaletteHex")} ${index + 1}`}
        spellCheck={false}
        disabled={disabled}
        className={cn(SWATCH_FIELD, "font-mono uppercase text-muted-foreground")}
        value={color.hex}
        commit="blur"
        onValueChange={(text) => {
          const hex = text.trim();
          //: 写错的(不是六位十六进制)不存,框里回到原来的色值。
          if (!HEX.test(hex)) {
            setRetype((n) => n + 1);
            return;
          }
          const next = (hex.startsWith("#") ? hex : `#${hex}`).toLowerCase();
          if (next !== color.hex) onChange({ ...color, hex: next });
        }}
      />
    </li>
  );
}
