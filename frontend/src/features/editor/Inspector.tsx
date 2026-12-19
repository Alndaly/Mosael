import React from "react";
import { AlignCenter, AlignLeft, AlignRight, Bold, Diamond, Italic, RotateCcw, Tag, Trash2, Type, Upload, X } from "lucide-react";

import { assetThumbnailUrl, type Asset, type Clip, type Font } from "@/api/client";
import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/ui/icon-button";
import { Input } from "@/components/ui/input";
import { OptionPicker } from "@/components/ui/option-picker";
import { Slider } from "@/components/ui/slider";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { Hint } from "@/components/ui/tooltip";
import { Truncate } from "@/components/ui/truncate";
import { useI18n } from "@/app/preferences";
import { clipEnd, formatFrameTimecode } from "@/domain/timeline/geometry";
import { ColorSwatchInput } from "@/features/editor/ColorSwatchInput";
import { clipProgress, hasActiveKeyframes, propTimes, sampleProp, togglePropKeyframe, upsertKeyframe, sampleGain, gainKeyTimes, toggleGainKeyframe, upsertGainKeyframe, type GainKeyframe, type Keyframe, type KfProp } from "@/features/editor/keyframes";
import { readTextStyle, strokeSliderMax, type TextStyle } from "@/features/editor/textStyle";
import { TextAnimationSection } from "@/features/editor/TextAnimationSection";
import { TextPresetGrid } from "@/features/editor/TextPresetGrid";
import { SUBTITLE_FONTS } from "@/features/editor/subtitleStyle";
import { FONT_FILE_ACCEPT, uploadedFontStack } from "@/features/editor/FontFaces";
import { useEditorStore } from "@/features/editor/editorStore";
import { CurveEditor } from "@/features/editor/CurveEditor";
import type { ColorCurves } from "@/features/editor/colorCurves";
import { LookLibrary } from "@/features/editor/LookLibrary";
import { ClipAppearancePanel } from "@/features/editor/ClipAppearancePanel";
import { ClipWipeSection } from "@/features/editor/ClipWipeSection";
import { InspectorSection } from "@/features/editor/InspectorSection";
import { LutPicker } from "@/features/editor/LutPicker";
import { kindHasSound, kindIsVisual } from "@/lib/assetKinds";
import { usePersistentTab } from "@/lib/usePersistentTab";
import { cn } from "@/lib/utils";

const SPEED_OPTIONS = [0.5, 0.75, 1, 1.25, 1.5, 2];

/** 调色面板的完整参数集,沿用前身项目的分组。 */
const GRADE_GROUPS = [
  {
    label: "gradeGroupLight",
    keys: ["exposure", "brightness", "contrast", "gamma", "highlights", "shadows", "whites", "blacks"],
  },
  { label: "gradeGroupColor", keys: ["temperature", "tint", "saturation", "vibrance", "hue"] },
  { label: "gradeGroupFx", keys: ["fade", "sharpen", "vignette"] },
] as const;
const POSITIVE_ONLY = new Set(["fade", "sharpen", "vignette"]);
const GRADE_KEYS = GRADE_GROUPS.flatMap((group) => group.keys);
type GradeKey = (typeof GRADE_KEYS)[number];


const INSPECTOR_TABS = ["props", "color"] as const;

/**
 * 右栏检查器:**只管选中的片段**,没选中就不出现(EditorView)。序列级的设置(画幅、填充方式)
 * 在时间线工具栏的「序列设置」里(SequenceSettings)。
 */
export function Inspector({
  workspaceId,
  selectedClip,
  assets,
  isTitleText,
  onDeleteClip,
  onSetEffects,
  onSetTransform,
  onSetSpeed,
  onSetGain,
  onSetText,
  onSubtitleToTitle,
  onMarkIllustration,
  fonts,
  onUploadFont,
  onDeleteFont,
  uploadingFont,
  onClose,
  fps = 30,
}: {
  workspaceId: string;
  selectedClip: Clip;
  assets: Asset[];
  /** 花字(video 轨上的文本元素):复用画面元素的 transform 面板(定位/缩放/旋转 + 关键帧)。 */
  isTitleText?: boolean;
  onDeleteClip: (clipId: string) => void;
  onSetEffects: (clipId: string, effects: Record<string, unknown>) => void;
  onSetTransform?: (clipId: string, transform: Record<string, unknown>) => void;
  onSetSpeed?: (clipId: string, speed: number) => void;
  onSetGain?: (clipId: string, gain: number, muted: boolean) => void;
  onSetText?: (clipId: string, text: string) => void;
  /** 字幕「转成花字」(ADR 0117 §3):这一条要单独的样子时。只对字幕轨上的字幕给。 */
  onSubtitleToTitle?: (clipId: string) => void;
  /** 网络素材当示意画面用时,在画面角上标「场景示意」(ADR 0117 §6)。只对来自网络素材的画面片段给。 */
  onMarkIllustration?: (clipId: string) => void;
  /** 花字字体:工作区上传字体列表 + 上传/删除(与字幕共用一套基础设施)。 */
  fonts?: Font[];
  onUploadFont?: (file: File) => void;
  onDeleteFont?: (fontId: string) => void;
  uploadingFont?: boolean;
  /** 紧凑模式抽屉需要显式关闭入口(桌面三栏布局不传)。 */
  onClose?: () => void;
  /** 序列帧率:起止与时长按帧显示(HH:MM:SS:FF)。 */
  fps?: number;
}) {
  const t = useI18n();
  const timecode = (seconds: number) => formatFrameTimecode(seconds, fps);
  // 同上:切走再回来还在这一栏。
  const [tab, setTab] = usePersistentTab<"props" | "color">("editor-inspector", "props", INSPECTOR_TABS);
  const asset = selectedClip.asset_id ? assets.find((item) => item.id === selectedClip.asset_id) : null;
  const offlineAsset = (selectedClip.offline_asset ?? null) as { name?: string } | null;
  //: 脱机片段的 asset_id 同样为空,但它不是文字片段 —— 少了这一项,一段被删掉素材的画面
  //: 会被当成花字,右栏给出一个空的文本框让用户去改。
  //: 素材是从网络素材导入的(导入时平台、作者、许可写进 media_info.stock)。
  const fromStock = Boolean((asset?.media_info as { stock?: unknown } | undefined)?.stock);
  const isTextClip = !selectedClip.asset_id && !offlineAsset && selectedClip.text_override != null;
  // 哪些区块出现由**素材类型**决定,不由轨道决定:音频没有画面(调色、变换、画面淡入淡出),
  // 图片没有声音(音量、声音淡入淡出)。
  const clipKind = selectedClip.asset_kind ?? "";
  const isVisualClip = kindIsVisual(clipKind);
  const hasSound = kindHasSound(clipKind);
  // 没有画面的片段(音频、字幕、花字)没有调色页;记住的页签不改,换回画面片段时还在原处。
  const activeTab = isVisualClip ? tab : "props";
  const effects = (selectedClip.effects ?? {}) as {
    fade_in?: number;
    fade_out?: number;
    video_fade_in?: number;
    video_fade_out?: number;
    filter?: string;
    color?: Partial<Record<GradeKey, number>>;
  };

  const applyFade = (
    key: "fade_in" | "fade_out" | "video_fade_in" | "video_fade_out",
    raw: string,
  ) => {
    const value = Math.max(0, Number(raw) || 0);
    onSetEffects(selectedClip.id, { ...selectedClip.effects, [key]: value });
  };

  const rawTransform = (selectedClip.transform as Record<string, unknown>) ?? {};
  const keyframes: Keyframe[] = Array.isArray(rawTransform.keyframes) ? (rawTransform.keyframes as Keyframe[]) : [];
  const transform = {
    scale: typeof rawTransform.scale === "number" ? rawTransform.scale : 1,
    x: typeof rawTransform.x === "number" ? rawTransform.x : 0,
    y: typeof rawTransform.y === "number" ? rawTransform.y : 0,
    rotation: typeof rawTransform.rotation === "number" ? rawTransform.rotation : 0,
    opacity: typeof rawTransform.opacity === "number" ? rawTransform.opacity : 1,
    keyframes,
  };
  // 关键帧按属性独立成轨(AE/PR 风):每个属性有自己的关键帧点,互不绑定。滑块作用于 playhead
  // 所在的片段进度——该属性已有关键帧时写该进度点,否则改静态基值;钻石按钮在该属性上打/删点。
  const setPlayhead = useEditorStore((s) => s.setPlayhead);
  const gainKeyframeCount = Array.isArray((effects as { gain_keyframes?: unknown }).gain_keyframes)
    ? ((effects as { gain_keyframes: unknown[] }).gain_keyframes.length)
    : 0;
  // **只在这一段有关键帧时才跟着播放头重渲。** 没有关键帧时显示的是基值,和播放头无关;此前无条件
  // 订阅播放头,播放时检查器每一帧整体重渲一遍。有关键帧时显示值随进度采样、钻石按当前进度点亮,
  // 这时才需要它 —— 进度取到千分之一,片段外夹在 0/1 不再变化。
  // 动作(打点、写值)发生在点下去那一刻,直接读 store 里此刻的播放头(progressNow),不靠订阅。
  const hasKeyframes = keyframes.length > 0 || gainKeyframeCount > 0;
  const progress = useEditorStore((s) =>
    hasKeyframes ? Math.round(clipProgress(selectedClip, s.playhead) * 1000) / 1000 : 0,
  );
  const progressNow = () => clipProgress(selectedClip, useEditorStore.getState().playhead);
  const clipDuration = (selectedClip.src_out - selectedClip.src_in) / (selectedClip.speed || 1);
  const commitTransform = (next: Record<string, unknown>) => {
    if (!onSetTransform) return;
    onSetTransform(selectedClip.id, next);
  };
  const propKeyed = (prop: KfProp) => propTimes(keyframes, prop).length > 0;
  // 某属性当前显示值:有关键帧→按进度采样(随播放头动),否则基值。
  const shownProp = (prop: KfProp, at = progress): number => (propKeyed(prop) ? sampleProp(keyframes, prop, transform[prop], at) : transform[prop]);
  const shown = { scale: shownProp("scale"), rotation: shownProp("rotation"), opacity: shownProp("opacity"), x: shownProp("x"), y: shownProp("y") } as const;
  // 调某属性:该属性有关键帧则写当前进度点,否则改基值。
  const setProp = (prop: KfProp, value: number) => {
    if (propKeyed(prop)) commitTransform({ ...transform, keyframes: upsertKeyframe(keyframes, progressNow(), { [prop]: value }) });
    else commitTransform({ ...transform, [prop]: value });
  };
  const toggleProp = (prop: KfProp) => {
    const at = progressNow();
    commitTransform({ ...transform, keyframes: togglePropKeyframe(keyframes, prop, at, shownProp(prop, at)) });
  };
  const clearKeyframes = () => commitTransform({ scale: transform.scale, x: transform.x, y: transform.y, rotation: transform.rotation, opacity: transform.opacity });
  const seekToKeyframe = (t: number) => setPlayhead(selectedClip.timeline_start + t * clipDuration);
  const anyKeyframes = keyframes.length > 0;
  const animated = hasActiveKeyframes(transform);
  const isIdentityTransform =
    !anyKeyframes && transform.scale === 1 && transform.x === 0 && transform.y === 0 && transform.rotation === 0 && transform.opacity === 1;

  return (
    <section className="min-h-0 editor-pane overflow-hidden bg-workspace-panel grid min-h-0 grid-rows-[auto_minmax(0,1fr)]">
      <div className="editor-pane-header flex items-center justify-between px-4 [&_h2]:m-0 [&_h2]:text-ui-sm [&_h2]:font-semibold [&_h2]:text-muted-foreground">
        {isVisualClip ? (
          /* 用剪辑台自己那套 tab(`.editor-mode-tab`,和左栏的素材/逐字稿/字幕/配音同一个),
             不是通用的 SEGMENTED_LIST。后者会在两个标签外面再包一层 40px 的承托底色 ——
             塞进 44px 的面板头里上下只剩 2px,而同排的图标按钮才 24px,于是这一块又高又重;
             更要紧的是**同一页上出现了两种长相的分段控件**,左栏一种、右栏一种。
             选中态的底色两边本来就是同一个 `--accent`,差的只是那层壳。 */
          <div className="flex min-w-0 items-center gap-1" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "props"}
              className={cn("editor-mode-tab", activeTab === "props" && "is-active")}
              onClick={() => setTab("props")}
            >
              {t("inspectorProps")}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "color"}
              className={cn("editor-mode-tab", activeTab === "color" && "is-active")}
              onClick={() => setTab("color")}
            >
              {t("colorGrade")}
            </button>
          </div>
        ) : (
          <h2>{t("inspector")}</h2>
        )}
        <div className="flex items-center gap-0.5">
          <IconButton
            unstyled
            className="grid h-6 w-6 cursor-pointer place-items-center rounded-md border-0 bg-transparent text-muted-foreground transition-[color,background] duration-100 hover:bg-[color-mix(in_oklab,var(--destructive)_10%,transparent)] hover:text-destructive"
            label={t("deleteClip")}
            onClick={() => onDeleteClip(selectedClip.id)}
          >
            <Trash2 size={13} />
          </IconButton>
          {onClose && (
            <IconButton
              unstyled
              className="grid h-6 w-6 cursor-pointer place-items-center rounded-md border-0 bg-transparent text-muted-foreground transition-[color,background] duration-100 hover:bg-secondary hover:text-foreground"
              label={t("close")}
              onClick={onClose}
            >
              <X size={13} />
            </IconButton>
          )}
        </div>
      </div>
      {activeTab === "color" ? (
        <ColorGradePanel
          clip={selectedClip}
          workspaceId={workspaceId}
          targetName={asset?.name ?? selectedClip.asset_id?.slice(0, 8) ?? ""}
          effects={effects}
          onSetEffects={onSetEffects}
        />
      ) : (
        <div className="grid min-h-0 grid-cols-[minmax(0,1fr)] content-start gap-4 overflow-y-auto overflow-x-hidden p-4 [&_dl]:m-0 [&_dl]:grid [&_dl]:grid-cols-[92px_minmax(0,1fr)] [&_dl]:gap-2 [&_dl]:text-xs [&_dt]:text-muted-foreground [&_dd]:m-0 [&_dd]:min-w-0">
          <dl>
            <dt>{t("asset")}</dt>
            <Truncate as="dd">
              {offlineAsset
                ? offlineAsset.name || t("clipOffline")
                : asset?.name ?? selectedClip.asset_id?.slice(0, 8) ?? (isTitleText ? t("titleText") : t("subtitleText"))}
            </Truncate>
            <dt>{t("timelineRange")}</dt>
            <dd className="timecode">
              {timecode(selectedClip.timeline_start)} – {timecode(clipEnd(selectedClip))}
            </dd>
            <dt>{t("sourceRange")}</dt>
            <dd className="timecode">
              {timecode(selectedClip.src_in)} – {timecode(selectedClip.src_out)}
            </dd>
            <dt>{t("duration")}</dt>
            <dd className="timecode">{timecode(clipDuration)}</dd>
            <dt>{t("speed")}</dt>
            <dd className="timecode">{selectedClip.speed.toFixed(2)}x</dd>
          </dl>
          {isVisualClip && fromStock && onMarkIllustration && (
            <p className="m-0 flex flex-wrap items-center gap-x-1 text-ui-xs text-muted-foreground" data-illustration-mark="">
              <span>{t("illustrationMarkHint")}</span>
              <Button variant="inline" onClick={() => onMarkIllustration(selectedClip.id)}>
                <Tag />
                {t("illustrationMark")}
              </Button>
            </p>
          )}
          {offlineAsset && (
            /* 说清楚**现在怎么办**:这一段还在时间线上占着位置,但导出会被拒。
               只说"素材已删除"的话,用户下一步不知道该做什么。 */
            <p className="m-0 rounded-md border border-destructive/50 bg-[color-mix(in_srgb,var(--destructive)_10%,transparent)] px-2.5 py-2 text-xs leading-[1.5] text-foreground">
              {t("clipOfflineHint")}
            </p>
          )}
          {isTextClip && onSetText && (
            <InspectorSection title={isTitleText ? t("titleText") : t("subtitleText")}>
              <Textarea
                key={`text-${selectedClip.id}`}
                className="w-full resize-y rounded-md border border-border bg-field px-[9px] py-[7px] text-ui-sm leading-normal text-foreground focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-1 focus-visible:outline-ring"
                rows={3}
                defaultValue={selectedClip.text_override ?? ""}
                onBlur={(event) => {
                  const value = event.target.value.trim();
                  if (value && value !== selectedClip.text_override) onSetText(selectedClip.id, value);
                }}
              />
              {/* 字幕的样子整条共用一套(字幕面板里的「字幕样式」);这一条要单独的样子,就把它转成花字。 */}
              {!isTitleText && onSubtitleToTitle && (
                <p className="m-0 flex flex-wrap items-center gap-x-1 text-ui-xs text-muted-foreground" data-subtitle-to-title="">
                  <span>{t("subtitleToTitleHint")}</span>
                  <Button variant="inline" onClick={() => onSubtitleToTitle(selectedClip.id)}>
                    <Type />
                    {t("subtitleToTitle")}
                  </Button>
                </p>
              )}
            </InspectorSection>
          )}
          {isTitleText && (
            <TextStylePanel
              clip={selectedClip}
              onSetEffects={onSetEffects}
              fonts={fonts ?? []}
              onUploadFont={onUploadFont}
              onDeleteFont={onDeleteFont}
              uploadingFont={uploadingFont}
            />
          )}
          {isTitleText && <TextAnimationSection clip={selectedClip} onSetEffects={onSetEffects} />}
          {!isTextClip && onSetSpeed && (
            <InspectorSection title={t("speed")}>
              <div className="flex flex-wrap gap-1">
                {SPEED_OPTIONS.map((option) => (
                  <button
                    key={option}
                    type="button"
                    className={cn("min-w-[34px] cursor-pointer rounded-md border border-border bg-control px-1.5 py-1 text-xs text-muted-foreground transition-[border-color,color,background-color] duration-100 hover:border-border-strong hover:text-foreground", Math.abs(selectedClip.speed - option) < 0.001 && "border-primary bg-accent text-accent-foreground hover:border-primary hover:text-accent-foreground")}
                    onClick={() => onSetSpeed(selectedClip.id, option)}
                  >
                    {option}x
                  </button>
                ))}
              </div>
            </InspectorSection>
          )}
          {/* A clip carries its own audio (video clips too, like PR/DaVinci): mix its level/mute. 音量可打关键帧。 */}
          {hasSound && onSetGain &&
            (() => {
              const gainKfs: GainKeyframe[] = Array.isArray((effects as { gain_keyframes?: unknown }).gain_keyframes)
                ? ((effects as { gain_keyframes?: GainKeyframe[] }).gain_keyframes ?? [])
                : [];
              const gainKeyed = gainKfs.length > 0;
              const shownGain = gainKeyed ? sampleGain(gainKfs, selectedClip.gain, progress) : selectedClip.gain;
              const onGainKf = gainKeyed && gainKeyTimes(gainKfs).some((tt) => Math.abs(tt - progress) < 0.02);
              return (
                <InspectorSection
                  title={t("clipAudio")}
                  action={
                    <button
                      type="button"
                      className={cn("min-w-[34px] cursor-pointer rounded-md border border-border bg-control px-1.5 py-1 text-xs text-muted-foreground transition-[border-color,color,background-color] duration-100 hover:border-border-strong hover:text-foreground", selectedClip.muted && "border-primary bg-accent text-accent-foreground hover:border-primary hover:text-accent-foreground")}
                      onClick={() => onSetGain(selectedClip.id, selectedClip.gain, !selectedClip.muted)}
                    >
                      {selectedClip.muted ? t("clipMuted") : t("clipMute")}
                    </button>
                  }
                >
                  <div className="grid grid-cols-[52px_1fr_40px_20px] items-center gap-2">
                    <span className="text-ui-xs text-muted-foreground">{t("gain")}</span>
                    <Slider
                      key={`gain-${selectedClip.id}-${shownGain.toFixed(3)}-${gainKfs.length}`}
                      min={0}
                      max={2}
                      step={0.05}
                      defaultValue={[shownGain]}
                      disabled={selectedClip.muted}
                      onValueCommit={([value]) => {
                        if (gainKeyed) onSetEffects(selectedClip.id, { ...selectedClip.effects, gain_keyframes: upsertGainKeyframe(gainKfs, progressNow(), value) });
                        else onSetGain(selectedClip.id, value, selectedClip.muted);
                      }}
                    />
                    <span className="timecode text-right text-ui-xs text-muted-foreground">{Math.round(shownGain * 100)}%</span>
                    <IconButton
                      unstyled
                      label={onGainKf ? t("kfRemoveHere") : t("kfAddHere")}
                      disabled={selectedClip.muted}
                      disabledReason={t("clipMuted")}
                      className={cn("grid h-5 w-5 cursor-pointer place-items-center rounded border-0 bg-transparent disabled:cursor-default disabled:opacity-40", onGainKf ? "text-primary" : gainKeyed ? "text-muted-foreground hover:text-primary" : "text-muted-foreground/50 hover:text-primary")}
                      onClick={() => {
                        const at = progressNow();
                        const value = gainKeyed ? sampleGain(gainKfs, selectedClip.gain, at) : selectedClip.gain;
                        onSetEffects(selectedClip.id, { ...selectedClip.effects, gain_keyframes: toggleGainKeyframe(gainKfs, at, value) });
                      }}
                    >
                      <Diamond size={11} fill={onGainKf ? "currentColor" : "none"} />
                    </IconButton>
                  </div>
                </InspectorSection>
              );
            })()}
          {(isVisualClip || hasSound) && (
            <InspectorSection>
              {[
                ...(isVisualClip
                  ? [{ title: t("videoFade"), inKey: "video_fade_in", outKey: "video_fade_out", inV: effects.video_fade_in, outV: effects.video_fade_out } as const]
                  : []),
                ...(hasSound
                  ? [{ title: t("audioFade"), inKey: "fade_in", outKey: "fade_out", inV: effects.fade_in, outV: effects.fade_out } as const]
                  : []),
              ].map((grp) => (
                <div key={grp.title} className="grid gap-1">
                  <span className="text-ui-sm font-semibold text-muted-foreground">{grp.title}</span>
                  <div className="grid grid-cols-2 gap-1.5">
                    {(
                      [
                        { key: grp.inKey, label: t("fadeIn"), value: grp.inV },
                        { key: grp.outKey, label: t("fadeOut"), value: grp.outV },
                      ] as const
                    ).map((f) => (
                      <label key={f.key} className="grid grid-cols-[auto_1fr] items-center gap-1.5">
                        <span className="text-ui-xs text-muted-foreground">{f.label}</span>
                        <div className="relative">
                          <Input
                            key={`${f.key}-${selectedClip.id}`}
                            size="xs"
                            className="w-full rounded-md border border-border bg-field pl-1.5 pr-5 text-xs tabular-nums text-foreground focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-1 focus-visible:outline-ring"
                            type="number"
                            min={0}
                            step={0.1}
                            defaultValue={f.value ?? 0}
                            onBlur={(event) => applyFade(f.key, event.target.value)}
                            aria-label={`${grp.title} · ${f.label}`}
                          />
                          <span className="pointer-events-none absolute right-1.5 top-1/2 -translate-y-1/2 text-ui-2xs text-muted-foreground">s</span>
                        </div>
                      </label>
                    ))}
                  </div>
                </div>
              ))}
            </InspectorSection>
          )}
          {isVisualClip && <ClipWipeSection clip={selectedClip} onSetEffects={onSetEffects} />}
          {isVisualClip && (
            <ClipAppearancePanel clip={selectedClip} thumbnailUrl={asset ? assetThumbnailUrl(asset.id) : null} onSetEffects={onSetEffects} />
          )}
          {(isVisualClip || isTitleText) && onSetTransform && (
            <InspectorSection
              className="gap-1.5"
              title={
                <>
                  {t("transformTitle")}
                  {animated && <Diamond size={10} className="text-primary" fill="currentColor" />}
                </>
              }
              action={
                <div className="flex items-center gap-2">
                  {anyKeyframes && (
                    <button type="button" className="cursor-pointer border-0 bg-transparent text-ui-xs text-muted-foreground hover:text-destructive" onClick={clearKeyframes}>
                      {t("kfClear")}
                    </button>
                  )}
                  {!isIdentityTransform && (
                    <button
                      type="button"
                      className="cursor-pointer border-0 bg-transparent text-ui-xs text-muted-foreground hover:text-foreground"
                      onClick={() => commitTransform({ scale: 1, x: 0, y: 0, rotation: 0, opacity: 1 })}
                    >
                      {t("transformReset")}
                    </button>
                  )}
                </div>
              }
            >
              {(
                [
                  { key: "scale", label: t("transformScale"), min: 0.1, max: 4, step: 0.05, fmt: (v: number) => `${Math.round(v * 100)}%`, kf: true },
                  { key: "rotation", label: t("transformRotation"), min: -180, max: 180, step: 1, fmt: (v: number) => `${Math.round(v)}°`, kf: true },
                  { key: "opacity", label: t("transformOpacity"), min: 0, max: 1, step: 0.05, fmt: (v: number) => `${Math.round(v * 100)}%`, kf: true },
                  { key: "x", label: t("transformPosX"), min: -1, max: 1, step: 0.02, fmt: (v: number) => v.toFixed(2), kf: true },
                  { key: "y", label: t("transformPosY"), min: -1, max: 1, step: 0.02, fmt: (v: number) => v.toFixed(2), kf: true },
                ] as const
              ).map((row) => {
                const keyed = row.kf && propKeyed(row.key as KfProp);
                // 该属性在当前播放头进度处是否已有关键帧点——打下第一个点就点亮,不必等到两个点。
                const onKf = keyed && propTimes(keyframes, row.key as KfProp).some((tt) => Math.abs(tt - progress) < 0.02);
                return (
                  <div key={row.key} className="grid grid-cols-[52px_1fr_40px_20px] items-center gap-2">
                    <span className="text-ui-xs text-muted-foreground">{row.label}</span>
                    <Slider
                      // 值/进度入 key:改画幅、重置、或移动播放头(采样值变)后重挂非受控滑块。
                      key={`${row.key}-${selectedClip.id}-${shown[row.key].toFixed(3)}-${keyframes.length}`}
                      min={row.min}
                      max={row.max}
                      step={row.step}
                      defaultValue={[shown[row.key]]}
                      onValueCommit={([value]) => setProp(row.key as KfProp, value)}
                    />
                    <span className="timecode text-right text-ui-xs text-muted-foreground">{row.fmt(shown[row.key])}</span>
                    {row.kf ? (
                      <IconButton
                        unstyled
                        label={onKf ? t("kfRemoveHere") : t("kfAddHere")}
                        className={cn("grid h-5 w-5 cursor-pointer place-items-center rounded border-0 bg-transparent", onKf ? "text-primary" : keyed ? "text-muted-foreground hover:text-primary" : "text-muted-foreground/50 hover:text-primary")}
                        onClick={() => toggleProp(row.key as KfProp)}
                      >
                        <Diamond size={11} fill={onKf ? "currentColor" : "none"} />
                      </IconButton>
                    ) : (
                      <span />
                    )}
                  </div>
                );
              })}
              {/* 关键帧点总览:合并所有属性的时间点,点击跳转;每属性自己的钻石在上面各行。 */}
              {anyKeyframes && (
                <div className="mt-0.5 flex flex-wrap items-center gap-1">
                  {[...new Set(keyframes.map((k) => k.t))].sort((a, b) => a - b).map((tt) => {
                    const near = Math.abs(tt - progress) < 0.02;
                    return (
                      <button
                        key={tt}
                        type="button"
                        className={cn("timecode cursor-pointer rounded-full border px-1.5 py-0.5 text-ui-2xs", near ? "border-primary bg-accent text-accent-foreground" : "border-border text-muted-foreground hover:border-primary")}
                        onClick={() => seekToKeyframe(tt)}
                      >
                        {Math.round(tt * 100)}%
                      </button>
                    );
                  })}
                </div>
              )}
              <span className="text-ui-2xs leading-[1.4] text-muted-foreground">{anyKeyframes ? t("kfHintActive") : t("kfHintEmpty")}</span>
            </InspectorSection>
          )}
        </div>
      )}
    </section>
  );
}

/**
 * 调色独立面板(沿用前身项目 color-panel 的形态):作用对象标注 +
 * 风格预设 + 分组滑杆 + 重置。只作用于选中的片段。
 */
function ColorGradePanel({
  clip,
  workspaceId,
  targetName,
  effects,
  onSetEffects,
}: {
  clip: Clip;
  workspaceId: string;
  targetName: string;
  effects: { look?: unknown; color?: Partial<Record<GradeKey, number>> };
  onSetEffects: (clipId: string, effects: Record<string, unknown>) => void;
}) {
  const t = useI18n();
  const grade = Object.fromEntries(
    GRADE_KEYS.map((key) => [key, Number((effects.color as Record<string, number> | undefined)?.[key]) || 0]),
  ) as Record<GradeKey, number>;
  const curColor = (effects.color ?? {}) as Record<string, unknown>;
  const hasGrade =
    GRADE_KEYS.some((key) => grade[key]) ||
    Boolean(effects.look) ||
    Boolean(curColor.curves) ||
    Boolean(curColor.lut);

  // 调色不再有自己的撤销栈,统一走时间线的 ⌘Z。
  //
  // 那套栈的 undo 只是"再发一次 setEffects",而每次 setEffects 都会在服务端记一条
  // set_clip_effect —— 于是它撤销的动作本身又往全局栈里压了一条。实测三次试色 + 三次
  // 面板撤销 = 全局栈 6 条,用户想回到调色之前要按 6 次 ⌘Z,其中 3 次是在撤销自己的撤销。
  // 同一份状态上架两套栈就会这样;滑杆本来就是松手提交一次,全局栈的颗粒度已经够用。
  const applyGrade = (key: GradeKey, raw: string) => {
    const value = Math.max(-1, Math.min(1, Number(raw) / 100));
    // 从完整 color 展开,保住 curves 等非滑杆字段。
    onSetEffects(clip.id, { ...clip.effects, color: { ...curColor, [key]: value } });
  };
  const resetAll = () => {
    const next = { ...clip.effects } as Record<string, unknown>;
    delete next.color;
    delete next.look;
    onSetEffects(clip.id, next);
  };
  const setLut = (lutId: string | undefined) => {
    const nextColor = { ...curColor };
    if (lutId) nextColor.lut = lutId;
    else delete nextColor.lut;
    onSetEffects(clip.id, { ...clip.effects, color: nextColor });
  };

  return (
    <div className="grid min-h-0 grid-cols-[minmax(0,1fr)] content-start gap-4 overflow-y-auto overflow-x-hidden p-4">
      <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
        <span>{t("colorTarget")}</span>
        <Truncate as="strong" className="flex-1 font-semibold text-foreground">{targetName}</Truncate>
        <div className="inline-flex items-center gap-1">
          {hasGrade && (
            <Hint label={t("gradeResetAllHint")}>
              <button type="button" className="inline-flex cursor-pointer items-center gap-1 whitespace-nowrap border-0 bg-transparent p-0 text-ui-xs text-muted-foreground hover:text-destructive" onClick={resetAll}>
                <RotateCcw size={11} /> {t("gradeReset")}
              </button>
            </Hint>
          )}
        </div>
      </div>
      <InspectorSection title={t("lookLibrary")}>
        <LookLibrary clip={clip} onSetEffects={onSetEffects} />
      </InspectorSection>
      {GRADE_GROUPS.map((group) => (
        <InspectorSection title={t(group.label as never)} key={group.label}>
          {group.keys.map((key) => (
            <div className="grid grid-cols-[44px_minmax(0,1fr)_30px] items-center gap-1.5 text-ui-xs text-muted-foreground [&_em]:text-right [&_em]:text-ui-2xs [&_em]:not-italic" key={`${key}-${clip.id}`}>
              <span>{t(`grade_${key}` as never)}</span>
              <Slider
                // 值入 key:套预设后重挂,让非受控滑杆的滑块跳到预设值。
                key={`${key}-${clip.id}-${Math.round((grade[key] ?? 0) * 100)}`}
                min={POSITIVE_ONLY.has(key) ? 0 : -100}
                max={100}
                step={5}
                defaultValue={[Math.round((grade[key] ?? 0) * 100)]}
                onValueCommit={([value]) => applyGrade(key, String(value))}
                aria-label={t(`grade_${key}` as never)}
              />
              <em className="timecode">{Math.round((grade[key] ?? 0) * 100)}</em>
            </div>
          ))}
        </InspectorSection>
      ))}
      <InspectorSection title={t("gradeGroupCurves")}>
        <CurveEditor
          key={clip.id}
          curves={curColor.curves as ColorCurves | undefined}
          onChange={(next) =>
            onSetEffects(clip.id, { ...clip.effects, color: { ...curColor, curves: next } })
          }
        />
      </InspectorSection>
      <InspectorSection title={t("gradeGroupLut")}>
        <LutPicker workspaceId={workspaceId} value={curColor.lut as string | undefined} onChange={setLut} />
      </InspectorSection>
      <p className="mb-0 mt-1 text-ui-xs leading-normal text-muted-foreground">{t("colorScopeHint")}</p>
    </div>
  );
}

/** 上传字体与内置字体栈在同一个 Select 里的区分前缀(与字幕同源)。 */
const FONT_UPLOAD_PREFIX = "upload:";

/**
 * 花字文字样式面板:字体(内置栈 + 上传字体,shadcn Select)、字号、颜色/描边、阴影、粗斜、对齐,
 * 以及花字模板(TextPresetGrid)。写入 clip.effects.text_style;预览与导出 PNG 都由 TextLook 画(ADR 0117 §2)。
 * 字体机制复用字幕:内置 SUBTITLE_FONTS + 工作区上传字体(font_id),预览由 FontFaces 注入 @font-face。
 */
function TextStylePanel({
  clip,
  onSetEffects,
  fonts,
  onUploadFont,
  onDeleteFont,
  uploadingFont,
}: {
  clip: Clip;
  onSetEffects: (clipId: string, effects: Record<string, unknown>) => void;
  fonts: Font[];
  onUploadFont?: (file: File) => void;
  onDeleteFont?: (fontId: string) => void;
  uploadingFont?: boolean;
}) {
  const t = useI18n();
  const fileRef = React.useRef<HTMLInputElement | null>(null);
  const style = readTextStyle((clip.effects as { text_style?: unknown } | undefined)?.text_style);
  const set = (patch: Partial<TextStyle>) =>
    onSetEffects(clip.id, { ...clip.effects, text_style: { ...style, ...patch } });
  const iconBtn = (active: boolean) =>
    cn(
      "grid h-6 min-w-[30px] cursor-pointer place-items-center rounded-md border border-border bg-control px-1.5 text-xs text-muted-foreground transition-[border-color,color,background-color] duration-100 hover:border-border-strong hover:text-foreground",
      active && "border-primary bg-accent text-accent-foreground hover:border-primary hover:text-accent-foreground",
    );
  const swatch =
    "h-6 w-9 shrink-0 cursor-pointer rounded-md border border-field-border bg-transparent p-0.5 [&::-webkit-color-swatch]:rounded [&::-webkit-color-swatch]:border-0 [&::-webkit-color-swatch-wrapper]:p-0";
  // 描边的滑杆上限跟着字号走:外圈按字号封顶,再往右拖画面不会变(见 outerStrokePx)。
  // 存储值大于上限(旧工程,或事后把字号调小了)时不改它,只说明「按上限画」。
  const strokeMax = strokeSliderMax(style.font_size);
  const strokeCapped = style.stroke_width > strokeMax;
  const bars: Array<{ key: "stroke_width" | "shadow"; label: string; hint?: string; max: number }> = [
    { key: "stroke_width", label: t("textStroke"), hint: t("textStrokeHint"), max: strokeMax },
    { key: "shadow", label: t("textShadow"), max: 20 },
  ];
  return (
    <InspectorSection className="gap-2" title={t("textStyleTitle")}>
      <TextPresetGrid style={style} onApply={(next) => onSetEffects(clip.id, { ...clip.effects, text_style: next })} />
      <div className="grid grid-cols-[40px_1fr] items-center gap-2">
        <span className="text-ui-xs text-muted-foreground">{t("textFont")}</span>
        <OptionPicker
          value={style.font_id ? `${FONT_UPLOAD_PREFIX}${style.font_id}` : style.font_family}
          onChange={(value) => {
            if (!value.startsWith(FONT_UPLOAD_PREFIX)) {
              set({ font_family: value, font_id: "" });
              return;
            }
            const id = value.slice(FONT_UPLOAD_PREFIX.length);
            const picked = fonts.find((font) => font.id === id);
            if (picked) set({ font_id: id, font_family: uploadedFontStack(picked.family) });
          }}
          options={[
            ...SUBTITLE_FONTS.map((font) => ({
              value: font.value,
              label: t(font.labelKey as Parameters<typeof t>[0]),
              style: { fontFamily: font.value },
            })),
            ...fonts.map((font) => ({
              value: `${FONT_UPLOAD_PREFIX}${font.id}`,
              label: font.family,
              style: { fontFamily: uploadedFontStack(font.family) },
            })),
          ]}
          size="xs"
        />
      </div>
      {onUploadFont && (
        <div className="flex items-center gap-1 pl-[48px]">
          <Button variant="inline" loading={uploadingFont} onClick={() => fileRef.current?.click()}>
            <Upload size={12} /> {t("subFontUpload")}
          </Button>
          {style.font_id && onDeleteFont && (
            <Button
              variant="inline"
              onClick={() => {
                const removing = style.font_id;
                set({ font_id: "", font_family: SUBTITLE_FONTS[0].value });
                onDeleteFont(removing);
              }}
            >
              <Trash2 size={12} /> {t("subFontRemove")}
            </Button>
          )}
          <input
            ref={fileRef}
            type="file"
            accept={FONT_FILE_ACCEPT}
            hidden
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) onUploadFont(file);
              event.target.value = "";
            }}
          />
        </div>
      )}
      <div className="grid grid-cols-[40px_1fr_34px] items-center gap-2">
        <span className="text-ui-xs text-muted-foreground">{t("textSize")}</span>
        <Slider
          key={`fs-${clip.id}-${Math.round(style.font_size)}`}
          min={12}
          max={200}
          step={2}
          defaultValue={[style.font_size]}
          onValueCommit={([value]) => set({ font_size: value })}
        />
        <span className="timecode text-right text-ui-xs text-muted-foreground">{Math.round(style.font_size)}</span>
      </div>
      <div className="grid grid-cols-[40px_1fr_34px] items-center gap-2">
        <span className="text-ui-xs text-muted-foreground">{t("textLetterSpacing")}</span>
        <Slider
          key={`ls-${clip.id}-${Math.round(style.letter_spacing * 100)}`}
          min={-10}
          max={50}
          step={1}
          defaultValue={[Math.round(style.letter_spacing * 100)]}
          onValueCommit={([value]) => set({ letter_spacing: value / 100 })}
        />
        <span className="timecode text-right text-ui-xs text-muted-foreground">{Math.round(style.letter_spacing * 100)}%</span>
      </div>
      <div className="grid grid-cols-[40px_1fr_34px] items-center gap-2">
        <span className="text-ui-xs text-muted-foreground">{t("textLineHeight")}</span>
        <Slider
          key={`lh-${clip.id}-${Math.round((style.line_height ?? 1.2) * 100)}`}
          min={80}
          max={300}
          step={5}
          defaultValue={[Math.round((style.line_height ?? 1.2) * 100)]}
          onValueCommit={([value]) => set({ line_height: value / 100 })}
        />
        <span className="timecode text-right text-ui-xs text-muted-foreground">{(style.line_height ?? 1.2).toFixed(2)}×</span>
      </div>
      <div className="grid grid-cols-[40px_1fr_34px] items-center gap-2">
        <span className="text-ui-xs text-muted-foreground">{t("textMaxWidth")}</span>
        <Slider
          key={`mw-${clip.id}-${Math.round((style.max_width ?? 0) * 100)}`}
          min={0}
          max={100}
          step={1}
          defaultValue={[Math.round((style.max_width ?? 0) * 100)]}
          onValueCommit={([value]) => set({ max_width: value / 100, ...(value === 0 ? { auto_shrink: false } : {}) })}
        />
        <span className="timecode text-right text-ui-xs text-muted-foreground">
          {style.max_width && style.max_width > 0 ? `${Math.round(style.max_width * 100)}%` : t("textMaxWidthUnlimited")}
        </span>
      </div>
      <label className="flex items-center justify-between gap-2 text-ui-xs text-muted-foreground">
        {t("textAutoShrink")}
        <Switch
          checked={Boolean(style.auto_shrink)}
          disabled={!(style.max_width && style.max_width > 0)}
          onCheckedChange={(checked) => set({ auto_shrink: checked })}
        />
      </label>
      <div className="grid grid-cols-2 gap-2">
        <label className="flex items-center justify-between gap-1.5 text-ui-xs text-muted-foreground">
          {t("textColor")}
          {/* 手动挑了颜色就是要纯色:渐变模板的渐变一并去掉(否则改了看不出变化)。 */}
          <ColorSwatchInput className={swatch} value={style.gradient?.from ?? style.color} onCommit={(color) => set({ color, gradient: null })} />
        </label>
        <label className="flex items-center justify-between gap-1.5 text-ui-xs text-muted-foreground">
          {t("textStrokeColor")}
          <ColorSwatchInput className={swatch} value={style.stroke_color} onCommit={(stroke_color) => set({ stroke_color })} />
        </label>
      </div>
      {bars.map((bar) => (
        <div key={bar.key} className="grid grid-cols-[40px_1fr_34px] items-center gap-2">
          <Hint label={bar.hint}>
            <span className="text-ui-xs text-muted-foreground">{bar.label}</span>
          </Hint>
          <Slider
            key={`${bar.key}-${clip.id}-${style[bar.key]}-${bar.max}`}
            min={0}
            max={bar.max}
            step={1}
            defaultValue={[Math.min(style[bar.key], bar.max)]}
            onValueCommit={([value]) => set({ [bar.key]: value } as Partial<TextStyle>)}
          />
          <span className="timecode text-right text-ui-xs text-muted-foreground">{Math.round(Math.min(style[bar.key], bar.max))}</span>
        </div>
      ))}
      {strokeCapped && <p className="m-0 text-ui-xs leading-normal text-muted-foreground">{t("textStrokeCapped")}</p>}
      <div className="flex items-center gap-1">
        <IconButton unstyled className={iconBtn(style.bold)} aria-pressed={style.bold} onClick={() => set({ bold: !style.bold })} label={t("textBold")}>
          <Bold size={13} />
        </IconButton>
        <IconButton unstyled className={iconBtn(style.italic)} aria-pressed={style.italic} onClick={() => set({ italic: !style.italic })} label={t("textItalic")}>
          <Italic size={13} />
        </IconButton>
        <span className="mx-0.5 h-4 w-px bg-border" />
        {([["left", AlignLeft, "textAlignLeft"], ["center", AlignCenter, "textAlignCenter"], ["right", AlignRight, "textAlignRight"]] as const).map(([align, Icon, labelKey]) => (
          <IconButton key={align} unstyled className={iconBtn(style.align === align)} aria-pressed={style.align === align} onClick={() => set({ align })} label={t(labelKey)}>
            <Icon size={13} />
          </IconButton>
        ))}
      </div>
    </InspectorSection>
  );
}
