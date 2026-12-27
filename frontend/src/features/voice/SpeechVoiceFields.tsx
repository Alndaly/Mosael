import React from "react";

import { useI18n } from "@/app/preferences";
import { Input } from "@/components/ui/input";
import { OptionPicker } from "@/components/ui/option-picker";
import { Hint } from "@/components/ui/tooltip";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import type { MessageKey } from "@/app/messages";
import { runtimeState, type SpeechVoice } from "@/features/voice/useSpeechVoice";
import { cn } from "@/lib/utils";
import { CLONE_ENGINE, type SpeechTargetRef, type VoiceOption } from "@/api/domains/speech";

/** 带小标签的紧凑表单格:下拉全长一个样,没有标签就分不清「音色」「语速」「发音人 B」谁是谁 ——
    标签贴在控件上方而不是靠占位符。 */
export function VoiceField({
  label,
  children,
  className,
  labelClassName = "text-ui-xs font-medium leading-snug",
}: {
  label: string;
  children: React.ReactNode;
  className?: string;
  /** 标签的字号、字重。默认是剪辑台配音页那一档(12px);放进别的面板时跟那个面板的标签走(创作页右栏是 ParameterField 那一档)。 */
  labelClassName?: string;
}) {
  return (
    <div className={cn("grid min-w-0 content-start gap-1.5", className)}>
      <span className={cn("text-muted-foreground", labelClassName)}>{label}</span>
      {children}
    </div>
  );
}

/** 一行控件。**容器宽度是会变的**(剪辑台左栏可拖、窗口可缩),所以行按内容需要换行,
    不按写死的列数排 —— 实测 250px 下 `grid-cols-[1fr_1fr_88px]` 把引擎那一格压到 65px,
    选项读成「F5…」「Fi…」。**读不出选项的选择器等于没有这个功能。** */
export function FieldRow({ children, className }: { children: React.ReactNode; className?: string }) {
  return <div className={cn("flex flex-wrap items-start gap-1.5", className)}>{children}</div>;
}

//: 引擎名后会带运行状态，给这一格多留一些宽度。
export const FIELD = "min-w-[9rem] flex-1";
const FIELD_WIDE = "min-w-[min(100%,13rem)] flex-1";
//: 语速永远是「1.25×」这种两三个字符,给固定窄宽,不参与瓜分。
export const FIELD_SPEED = "w-[76px] shrink-0";

export function VoicePicker({
  value,
  onChange,
  choices,
  ariaLabel,
}: {
  value: string;
  onChange: (value: string) => void;
  choices: { value: string; label: string; group?: string }[];
  ariaLabel: string;
}) {
  // 一个引擎挂几十个音色是常态 —— 超过阈值 OptionPicker 自己换成可搜索的那一版。
  return <OptionPicker value={value} onChange={onChange} options={choices} ariaLabel={ariaLabel} className="w-full min-w-0" />;
}

export function SpeedPicker({ value, onChange, ariaLabel }: { value: number; onChange: (value: number) => void; ariaLabel: string }) {
  return (
    <Select value={String(value)} onValueChange={(next) => onChange(Number(next))}>
      {/* text-foreground:创作页右栏把它放在 ParameterField(整个 label 是次级色)里,不写的话「1×」跟着变灰,和旁边的发音人不是一个颜色 */}
      <SelectTrigger className="w-full min-w-0 text-foreground" aria-label={ariaLabel}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {[0.75, 1, 1.25, 1.5, 2].map((option) => (
          <SelectItem key={option} value={String(option)}>
            {option}×
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

//: 本地引擎名后面缀什么。装好了不缀 —— 只有异常才值得占地方。
const RUNTIME_SUFFIX: Record<ReturnType<typeof runtimeState>, MessageKey | null> = {
  checking: "runtimeChecking",
  ready: null,
  unready: "voiceCloneEngineUnready",
};

//: 「自己填音色 id」那一项的值。只在引擎报不出系统音色、而下拉里又有克隆音色时出现(见 remoteVoiceChoices)。
const TYPED_VOICE = "__typed_voice_id__";

// 只把连接 id 和型号作为选择值，改显示名或排序不影响当前项。部分引擎由音色决定型号，其型号为空。
const targetValue = ({ connection, model }: SpeechTargetRef) => JSON.stringify([connection, model]);

/**
 * 远端引擎的音色下拉:系统音色在前;能复刻的引擎(CosyVoice)后面多一组「我的克隆音色」(ADR 0037)。
 *
 * 没有克隆音色时和从前一模一样(不分组、不多一项)。引擎报不出系统音色(百炼认不出的模型,要手填 id)而又有
 * 克隆音色时,下拉里多一项「自己填音色 id」,选它才露出输入框 —— 不然有了克隆音色就再也填不了 id。
 */
function remoteVoiceChoices(voice: SpeechVoice, t: ReturnType<typeof useI18n>) {
  const { stockVoices, clonedVoices, activeEngine } = voice;
  const typing = voice.catalogReady && Boolean(activeEngine?.needs_voice_id) && stockVoices.length === 0;
  const option = (item: VoiceOption, group?: string) => ({ value: item.id, label: item.label, ...(group ? { group } : {}) });
  if (clonedVoices.length === 0) {
    return { typing, choices: stockVoices.map((item) => option(item)), value: voice.engineVoice, showInput: typing };
  }
  const stockGroup = t("voiceGroupStock");
  const clonedGroup = t("voiceGroupCloned");
  const choices = [
    ...stockVoices.map((item) => option(item, stockGroup)),
    ...clonedVoices.map((item) => option(item, clonedGroup)),
    ...(typing ? [{ value: TYPED_VOICE, label: t("voiceTypeVoiceId"), group: t("voiceGroupOther") }] : []),
  ];
  const value = typing && !voice.speaksClonedVoice ? TYPED_VOICE : voice.engineVoice;
  return { typing, choices, value, showInput: typing && !voice.speaksClonedVoice };
}

/** 引擎 → (克隆引擎 + 音色 | 发音人 | 手填 id) → 语速。状态全在 `voice` 里。
 *  `hideEngine`:引擎在别处挑(创作页的模型下拉,ADR 0055),这里只摆音色和语速;引擎用不了的那句也归那边说。
 *  `voiceAction`:贴在音色那一格右边的东西(创作页右栏的试听键),和音色同一行、同高 —— 播客的发音人旁边也是这样摆的。
 *  `speedOwnRow`:语速另起一行、铺满。窄栏(创作页右栏)里音色那一格要装名字和试听键,再和语速分一行就只剩一百来像素。 */
export function SpeechVoiceFields({
  voice,
  hideEngine = false,
  voiceAction,
  speedOwnRow = false,
  labelClassName,
}: {
  voice: SpeechVoice;
  hideEngine?: boolean;
  voiceAction?: React.ReactNode;
  speedOwnRow?: boolean;
  /** 每一格标签的字号(见 VoiceField 的 labelClassName)。 */
  labelClassName?: string;
}) {
  const t = useI18n();
  const withAction = (picker: React.ReactNode) =>
    voiceAction ? <span className="flex min-w-0 items-center gap-1.5">{picker}{voiceAction}</span> : picker;
  const { engine, activeEngine } = voice;
  const remote = remoteVoiceChoices(voice, t);
  const runtimeSuffix = (runtime: Parameters<typeof runtimeState>[0]) => {
    const key = RUNTIME_SUFFIX[runtimeState(runtime)];
    return key ? ` · ${t(key)}` : "";
  };
  return (
    <div className="grid gap-3">
      {!hideEngine && (
      <VoiceField labelClassName={labelClassName} label={t("voiceEngine")}>
        <Select value={engine} onValueChange={voice.setEngine}>
          <SelectTrigger className="w-full min-w-0" aria-label={t("voiceEngine")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {voice.engines.map((item) => (
              <SelectItem key={item.id} value={item.id} truncate>
                {item.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </VoiceField>
      )}

      {/* 本地克隆:**音色也在这里选**,和远端引擎的发音人同一个位置 ——
          此前唯一的选法是去下面的音色库点卡片,没点之前悄悄用第一个。 */}
      {engine === CLONE_ENGINE && (
        <FieldRow>
          {/* 没装好的照样列出来但标明白,而不是藏起来让人猜为什么少了一个。 */}
          <VoiceField labelClassName={labelClassName} label={t("voicePanelCloneEngine")} className={FIELD_WIDE}>
            <Select value={voice.cloneEngine} onValueChange={voice.setCloneEngine} disabled={!voice.cloneRuntimes.length}>
              <Hint label={voice.cloneRuntime?.label ?? null}>
                <SelectTrigger className="w-full min-w-0" aria-label={t("voicePanelCloneEngine")}>
                  <SelectValue placeholder={t(voice.clonePlaceholder)} />
                </SelectTrigger>
              </Hint>
              <SelectContent>
                {voice.cloneRuntimes.map((item) => (
                  <SelectItem key={item.id} value={item.id} truncate>
                    {item.label}
                    {/* 「还没测过」不能显示成「未装好」—— 那是拿一个未知冒充结论。 */}
                    {runtimeSuffix(item)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </VoiceField>
          {/* 音色和语速**一起**换行:语速只有「1.25×」那么宽,单独甩到下一行最难看。 */}
          <FieldRow className="min-w-[12rem] flex-1 flex-nowrap">
            <VoiceField labelClassName={labelClassName} label={t("voiceLibraryPick")} className="min-w-0 flex-1">
              {withAction(voice.library.length > 0 ? (
                <OptionPicker
                  value={voice.voiceId}
                  onChange={voice.setVoiceId}
                  options={voice.library.map((item) => ({ value: item.id, label: item.name }))}
                  ariaLabel={t("voiceLibraryPick")}
                  placeholder={t("voiceLibraryPickPlaceholder")}
                  className="w-full min-w-0"
                />
              ) : (
                <Input value="" disabled readOnly aria-label={t("voiceLibraryPick")} placeholder={t("voiceLibraryPickEmpty")} />
              ))}
            </VoiceField>
            {!speedOwnRow && (
              <VoiceField labelClassName={labelClassName} label={t(voice.speedStretched ? "voiceSpeedStretched" : "voiceSpeed")} className={FIELD_SPEED}>
                <SpeedPicker value={voice.speed} onChange={voice.setSpeed} ariaLabel={t("voiceSpeed")} />
              </VoiceField>
            )}
          </FieldRow>
        </FieldRow>
      )}

      {engine !== CLONE_ENGINE && voice.targets.length > 0 && (
        <VoiceField labelClassName={labelClassName} label={t("speechConnectionModel")}>
          <OptionPicker
            className="w-full min-w-0"
            ariaLabel={t("speechConnectionModel")}
            placeholder={t("speechPickTarget")}
            missingLabel={voice.voiceBlocker === "speechTargetUnavailable" ? t("speechTargetUnavailable") : null}
            value={voice.target ? targetValue(voice.target) : ""}
            options={voice.targets.map((item) => ({
              value: targetValue(item),
              label: [item.connection_name || item.connection, item.model].filter(Boolean).join(" · "),
            }))}
            onChange={(value) => {
              const next = voice.targets.find((item) => targetValue(item) === value);
              if (next) voice.setTarget({ connection: next.connection, model: next.model });
            }}
          />
        </VoiceField>
      )}
      {voice.voiceBlocker === "speechVoicesFailed" && (
        <p className="m-0 text-ui-xs leading-[1.45] text-destructive">{t(voice.voiceBlocker)}</p>
      )}

      {engine !== CLONE_ENGINE && remote.choices.length > 0 && (
        <FieldRow className="flex-nowrap">
          {/* 语速另起一行(speedOwnRow)或挪去手填 id 那一行时,音色独占一行 —— flex-1 自然铺满,不必另给宽度。 */}
          <VoiceField labelClassName={labelClassName} label={t("voiceEngineVoice")} className="min-w-0 flex-1">
            {withAction(
              <VoicePicker
                value={remote.value}
                onChange={(next) => voice.setEngineVoice(next === TYPED_VOICE ? "" : next)}
                choices={remote.choices}
                ariaLabel={t("voiceEngineVoice")}
              />,
            )}
          </VoiceField>
          {!remote.showInput && !speedOwnRow && (
            <VoiceField labelClassName={labelClassName} label={t(voice.speedStretched ? "voiceSpeedStretched" : "voiceSpeed")} className={FIELD_SPEED}>
              <SpeedPicker value={voice.speed} onChange={voice.setSpeed} ariaLabel={t("voiceSpeed")} />
            </VoiceField>
          )}
        </FieldRow>
      )}

      {/* 目录拉不到、需要手填发音人 id 的引擎。两样都没有就**整行不渲染** ——
          此前这里会剩下一个 76px 宽、孤零零的语速下拉。 */}
      {engine !== CLONE_ENGINE && voice.catalogReady &&
        (remote.showInput || (remote.choices.length === 0 && !speedOwnRow)) && (
        <FieldRow className="flex-nowrap">
          {remote.showInput && (
            <VoiceField labelClassName={labelClassName} label={t("voiceEngineVoiceId")} className="min-w-0 flex-1">
              {withAction(
                <Input
                  className="min-w-0"
                  value={voice.engineVoiceChoice}
                  placeholder={t("voiceEngineVoiceIdHint")}
                  aria-label={t("voiceEngineVoiceId")}
                  onChange={(event) => voice.setEngineVoice(event.target.value)}
                />,
              )}
            </VoiceField>
          )}
          {!speedOwnRow && (
            <VoiceField labelClassName={labelClassName} label={t(voice.speedStretched ? "voiceSpeedStretched" : "voiceSpeed")} className={remote.showInput ? FIELD_SPEED : "min-w-0 flex-1"}>
              <SpeedPicker value={voice.speed} onChange={voice.setSpeed} ariaLabel={t("voiceSpeed")} />
            </VoiceField>
          )}
        </FieldRow>
      )}

      {voice.voiceBlocker === "speechBlockedReferenceText" && (
        <p className="m-0 text-ui-xs leading-[1.45] text-destructive">{t(voice.voiceBlocker)}</p>
      )}
      {engine !== CLONE_ENGINE && remote.showInput && !voice.engineVoiceChoice.trim() && (
        <p className="m-0 text-ui-xs leading-[1.45] text-muted-foreground">{t("voiceNeedEngineVoice")}</p>
      )}
      {/* 点的是配音库里的嗓子:说清念的是它在百炼上的副本,第一次用要同意上传(确认框在点生成时弹)。 */}
      {engine !== CLONE_ENGINE && voice.speaksClonedVoice && (
        <p data-speaks-cloned-voice="" className="m-0 text-ui-xs leading-[1.45] text-muted-foreground">
          {t("voiceClonedOnEngineHint")}
        </p>
      )}
      {/* 语速自成一行(speedOwnRow):排在说音色的那几句后面,不把「要填音色 id」那句和音色那一格隔开 */}
      {speedOwnRow && (engine === CLONE_ENGINE || voice.catalogReady) && (
        <VoiceField labelClassName={labelClassName} label={t(voice.speedStretched ? "voiceSpeedStretched" : "voiceSpeed")}>
          <SpeedPicker value={voice.speed} onChange={voice.setSpeed} ariaLabel={t("voiceSpeed")} />
        </VoiceField>
      )}
      {/* 引擎在别处挑时(hideEngine),「用不了」由那边的提示条说(带去配置的出路),这里不再写一遍。 */}
      {engine !== CLONE_ENGINE && activeEngine?.note && !(hideEngine && activeEngine.ready === false) && (
        <p className={cn("m-0 text-ui-xs leading-[1.45] text-muted-foreground", activeEngine.ready === false && "text-destructive")}>
          {activeEngine.note}
        </p>
      )}
    </div>
  );
}
