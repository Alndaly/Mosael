import React from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AudioLines, BookPlus, Bold, Clock, Languages, Loader2, Palette, Sparkles, TextCursorInput, Trash2, Type, Upload } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { IconButton } from "@/components/ui/icon-button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { OptionPicker } from "@/components/ui/option-picker";
import { Slider } from "@/components/ui/slider";
import { Switch } from "@/components/ui/switch";
import { Hint } from "@/components/ui/tooltip";
import { Truncate } from "@/components/ui/truncate";
import { Chip } from "@/components/ui/chip";
import { readSubtitleStyle, subtitleLook, SUBTITLE_FONTS, SUBTITLE_DEFAULT_LOOK, SUBTITLE_PLACES, TRANSLATE_LANGS, type SubtitleStyle } from "@/features/editor/subtitleStyle";
import { TextAnimationFields } from "@/features/editor/TextAnimationSection";
import { TextPresetGrid } from "@/features/editor/TextPresetGrid";
import { strokeSliderMax } from "@/features/editor/textStyle";
import { FONT_FILE_ACCEPT, uploadedFontStack } from "@/features/editor/FontFaces";
import type { Font } from "@/api/client";

import {
  ApiOfflineError,
  TranslationCancelled,
  TranslationDeadlineExceeded,
  TranslationTimeout,
  translateTexts,
  type Clip,
  type Sequence,
} from "@/api/client";
import { listCapabilityChoices } from "@/api/domains/capabilities";
import { capabilityKeys } from "@/api/queryKeys";
import { useI18n } from "@/app/preferences";
import { clipEnd } from "@/domain/timeline/geometry";
import { formatTimecode } from "@/lib/time";
import { ACTION_BAR, ACTION_DIVIDER, ACTION_GROUP, ACTION_ICON, ACTION_INFO, ACTION_SCROLL, ACTION_TRACK, ACTION_UNIT } from "@/features/editor/pill";
import { SaveToNote } from "@/features/notes/SaveToNote";
import { useNoteStrings } from "@/features/notes/strings";
import { noteExportVariants, type NoteExportLine } from "@/features/editor/noteExport";
import { translatedCue, translationSource } from "@/features/editor/subtitleTranslate";
import { SubtitleFiles } from "@/features/editor/SubtitleFiles";
import { cueTrim, parseCueTime } from "@/features/editor/cueTiming";
import { useEditorStore } from "@/features/editor/editorStore";
import { useVirtualRows } from "@/lib/useVirtualRows";
import { ColorSwatchInput } from "@/features/editor/ColorSwatchInput";
import { cn } from "@/lib/utils";

//: 下拉里「按默认」那一项的值(OptionPicker 不收空串当值)。发给接口时是空串。
const DEFAULT_ENGINE = "__default__";

/**
 * 翻译设置 = 弹层里那三样(目标语言 / 引擎 / 保留原文)。**只有一份**,放在面板上:
 * 弹层和行内的「翻译这一段」读写的都是它,行内不另建一套默认 —— 在弹层里调好的语言和双语,
 * 点行内那颗按钮时就得照它办。
 */
type TranslateSettings = { lang: string; engine: string; bilingual: boolean };
const DEFAULT_TRANSLATE_SETTINGS: TranslateSettings = { lang: "en", engine: "", bilingual: false };

/** 翻译的输入:只要这两样(字幕 clip 和弹层的 `subtitles` 都满足)。 */
type TranslateTarget = { id: string; text_override?: string | null };

/** 一条执行链对外报的进度:分母是要翻的条数,`applied` 是已经写进轨道的条数。 */
type TranslateProgress = { done: number; total: number; applied: number };

/** 弹层与行内共用的文案查表函数(只用到「键 → 一句」这一件事)。 */
type Translate = ReturnType<typeof useI18n>;

/**
 * 一次翻译的**执行体**。弹层的「翻全部 / 只翻选中」和行内的「只翻这一条」都走这里 ——
 * 它们共用同一条 `translateTexts` 链:每一批有超时、整趟有总预算、`signal` 随时能取消、
 * 每批译完立刻落回轨道并报进度。两者只差 `items` 有几条、进度画在哪儿。
 *
 * 返回已写入的条数(失败时由调用方用 `onProgress` 里最后一次 `applied` 说清「前 N 条已写入」)。
 */
async function translateClips({
  workspaceId,
  items,
  settings,
  signal,
  onApplyTexts,
  onProgress,
}: {
  workspaceId: string;
  items: readonly TranslateTarget[];
  settings: TranslateSettings;
  signal: AbortSignal;
  onApplyTexts: (texts: { clip_id: string; text: string }[]) => Promise<unknown>;
  onProgress?: (progress: TranslateProgress) => void;
}): Promise<number> {
  let applied = 0;
  onProgress?.({ done: 0, total: items.length, applied: 0 });
  await translateTexts(
    workspaceId,
    // 只送原文那一行(双语字幕的第一行),见 subtitleTranslate —— 送整条的话旧译文也被再翻一遍。
    items.map((clip) => translationSource(clip.text_override ?? "")),
    settings.lang,
    settings.engine,
    async (batch, offset) => {
      const texts = batch.flatMap((translated, j) => {
        const clip = items[offset + j];
        if (!clip || !translated) return [];
        // Bilingual keeps the source line above the translation (replacing any older second line).
        // The subtitle renders with white-space: pre-wrap, so the newline is a real second line
        // in the preview and, via the ASS \N we emit at export, in the burned-in output too.
        const text = translatedCue(clip.text_override ?? "", translated, settings.bilingual);
        if (text === (clip.text_override ?? "")) return [];
        return [{ clip_id: clip.id, text }];
      });
      if (texts.length > 0) {
        await onApplyTexts(texts);
        applied += texts.length;
      }
      onProgress?.({ done: Math.min(offset + batch.length, items.length), total: items.length, applied });
    },
    //: 一批有超时、整趟有总预算,而且随时能取消 —— 此前 fetch 没有 signal,后端
    //: 一句句串行翻的时候界面只能一直「翻译中 0/1039」。
    { signal },
  );
  return applied;
}

/** 翻译失败/取消时说清楚。弹层和行内共用这一份,免得同一种失败在两个地方两种说法。 */
function reportTranslationFailure(t: Translate, error: Error, applied: number) {
  //: 已写入的批次留在轨道上(这是"边翻边落地"的另一面),必须说出来 —— 否则用户以为
  //: 一条都没动,而轨道已经是两种语言各一半。
  const partial = applied > 0
    ? t("subtitleTranslatePartial").replace("{n}", String(applied))
    : "";
  if (error instanceof TranslationCancelled) {
    toast.message(t("subtitleTranslateCancelled"), {
      description: partial || t("subtitleTranslateCancelledNone"),
    });
    return;
  }
  if (error instanceof TranslationTimeout) {
    toast.error(t("subtitleTranslateTimedOut"), {
      description: [
        t("subtitleTranslateTimeout").replace("{seconds}", String(Math.round(error.timeoutMs / 1000))),
        partial,
      ].filter(Boolean).join(" "),
    });
    return;
  }
  if (error instanceof TranslationDeadlineExceeded) {
    toast.error(t("subtitleTranslateTimedOut"), {
      description: [
        t("subtitleTranslateDeadline").replace("{minutes}", String(Math.round(error.deadlineMs / 60_000))),
        partial,
      ].filter(Boolean).join(" "),
    });
    return;
  }
  if (error instanceof ApiOfflineError) {
    toast.error(t("subtitleTranslateUnreachable"), {
      description: [error.message, partial].filter(Boolean).join(" "),
    });
    return;
  }
  toast.error(t("subtitleTranslateFailed"), {
    description: [partial, error.message].filter(Boolean).join(" "),
  });
}


/**
 * Subtitle list editor (沿用前身项目的字幕可见入口): every text clip on
 * every subtitle track, in timeline order — click the timecode to seek, edit
 * the text inline, delete, or add a new one at the playhead.
 */
export function SubtitlePanel({
  sequence,
  onSetText,
  onAddSubtitle,
  onGenerate,
  generating,
  style,
  onApplyTexts,
  fonts,
  onUploadFont,
  onDeleteFont,
  uploadingFont,
  onPreviewStyle,
  onSetStyle,
  onDeleteClip,
  onDub,
  onImportFile,
  importingFile,
  onSetTiming,
}: {
  sequence: Sequence;
  onSetText: (clipId: string, text: string) => void;
  onAddSubtitle: () => void;
  onGenerate?: () => void;
  generating?: boolean;
  style?: Record<string, unknown>;
  onApplyTexts?: (texts: { clip_id: string; text: string }[]) => Promise<unknown>;
  fonts?: Font[];
  onUploadFont?: (file: File) => void;
  onDeleteFont?: (fontId: string) => void;
  uploadingFont?: boolean;
  /** Fires continuously while a control is being dragged — preview only, never persisted. */
  onPreviewStyle?: (style: Record<string, unknown>) => void;
  onSetStyle?: (style: Record<string, unknown>) => void;
  onDeleteClip: (clipId: string) => void;
  /** 切到「配音」页。配音在那里做,这里只给入口。带 clipId = 只配这一条(不改时间线上的选中)。 */
  onDub?: (clipId?: string) => void;
  /** 导入 .srt / .vtt(见 SubtitleFiles)。 */
  onImportFile?: (file: File, options: { trackId?: string; replace?: boolean }) => void;
  importingFile?: boolean;
  /** 改一条字幕的起止(一次 trim、一步撤销)。 */
  onSetTiming?: (clipId: string, timing: { timeline_start: number; src_in: number; src_out: number }) => void;
}) {
  const t = useI18n();
  const noteStrings = useNoteStrings();
  const playing = useEditorStore((state) => state.playing);
  const selectClip = useEditorStore((state) => state.selectClip);
  //: 「字幕样式」弹窗开着没有。样式是设一次的东西,不该常驻在面板顶上。
  const [styleOpen, setStyleOpen] = React.useState(false);

  const subtitles = React.useMemo(
    () =>
      (sequence.tracks ?? [])
        .filter((track) => track.kind === "subtitle")
        .flatMap((track) => track.clips ?? [])
        .sort((a, b) => a.timeline_start - b.timeline_start),
    [sequence],
  );
  // 播放头下是哪几条(双语双轨时可能两条)。**只订阅这个派生值,不订阅播放头本身**:播放时播放头一秒
  // 动二十几次,而「当前是哪一条」几秒才变一次 —— 此前每一帧都把整列 textarea 重渲一遍。
  const activeKey = useEditorStore((state) => activeSubtitleKey(subtitles, state.playhead));
  const activeIds = React.useMemo(() => new Set(activeKey ? activeKey.split("\n") : []), [activeKey]);

  //: 翻译设置只有这一份:弹层里改的就是它,行内「翻译这一段」读的也是它(见 TranslateSettings)。
  const [translateSettings, setTranslateSettings] = React.useState<TranslateSettings>(DEFAULT_TRANSLATE_SETTINGS);
  const updateTranslateSettings = React.useCallback((patch: Partial<TranslateSettings>) => {
    setTranslateSettings((prev) => ({ ...prev, ...patch }));
  }, []);
  const translateSettingsRef = React.useRef(translateSettings);
  React.useLayoutEffect(() => {
    translateSettingsRef.current = translateSettings;
  });

  //: 哪几条正在翻(行内那颗按钮据此转圈)。按 clip.id 记,几个并行也不互相盖掉。
  const [translatingIds, setTranslatingIds] = React.useState<ReadonlySet<string>>(() => new Set<string>());
  //: 每一条的取消开关。行内那颗按钮在跑的时候**还是可点的**,点它就是停这一条(见 translateCue)。
  const translateRuns = React.useRef(new Map<string, AbortController>());

  // 行的回调身份要稳定,memo 过的行才跳得过去;调用时读最新的 props。
  const latest = React.useRef({
    onSetText, onDeleteClip, onDub, onSetTiming, onApplyTexts,
    workspaceId: sequence.workspace_id, t,
  });
  React.useLayoutEffect(() => {
    latest.current = {
      onSetText, onDeleteClip, onDub, onSetTiming, onApplyTexts,
      workspaceId: sequence.workspace_id, t,
    };
  });

  /**
   * 行内「翻译这一段」。**只送这一条**,设置读的是弹层那一份;执行链是 `translateClips`
   * (也就是顶部的 `translateTexts`),不另写一套。跑着的时候再点一下 = 取消这一条 ——
   * 此前弹层那颗按钮被 loading 焊死过,这里不能再犯。
   */
  const translateCue = React.useCallback((clip: SubtitleClip) => {
    const running = translateRuns.current.get(clip.id);
    if (running) {
      running.abort();
      return;
    }
    const apply = latest.current.onApplyTexts;
    const source = translationSource(clip.text_override ?? "");
    if (!apply || !source) return;
    const controller = new AbortController();
    translateRuns.current.set(clip.id, controller);
    setTranslatingIds((prev) => new Set(prev).add(clip.id));
    void translateClips({
      workspaceId: latest.current.workspaceId,
      items: [clip],
      settings: translateSettingsRef.current,
      signal: controller.signal,
      onApplyTexts: apply,
    })
      .then((applied) => {
        //: 最后一批落回之后才按的取消:不算「已取消」,但也别报成功 —— 用户已经喊停了。
        if (controller.signal.aborted) return;
        toast.success(latest.current.t("subtitleTranslateDone").replace("{n}", String(applied)));
      })
      .catch((error: Error) => reportTranslationFailure(latest.current.t, error, 0))
      .finally(() => {
        translateRuns.current.delete(clip.id);
        setTranslatingIds((prev) => {
          if (!prev.has(clip.id)) return prev;
          const next = new Set(prev);
          next.delete(clip.id);
          return next;
        });
      });
  }, []);

  const rowActions = React.useMemo<SubtitleRowActions>(
    () => ({
      seek: (clip) => {
        useEditorStore.getState().setPlayhead(clip.timeline_start);
        selectClip(clip.id);
      },
      // 只配这一条:把是哪一条交给配音页,**不去改时间线上的选中** —— 选中是全局的,此前借它传
      // 「配哪一条」,顺手把用户在时间线上框好的一批冲掉了。
      dub: (clipId) => latest.current.onDub?.(clipId),
      remove: (clipId) => latest.current.onDeleteClip(clipId),
      setText: (clipId, text) => latest.current.onSetText(clipId, text),
      setTiming: (clipId, timing) => latest.current.onSetTiming?.(clipId, timing),
      translate: (clip) => translateCue(clip),
    }),
    [selectClip, translateCue],
  );

  // 长列表只渲染视口里的几十行(一小时的字幕是上千个 textarea)。
  const scrollRef = React.useRef<HTMLDivElement | null>(null);
  const listRef = React.useRef<HTMLDivElement | null>(null);
  const rowKeys = React.useMemo(() => subtitles.map((clip) => clip.id), [subtitles]);
  const rows = useVirtualRows({ keys: rowKeys, scrollRef, listRef, estimate: 72 });

  // 双语字幕存成一条 `原文\n译文`(见下面的 SubtitleTranslate),导出时拆回两行 ——
  // 揉成一行会让笔记里中英黏在一起,而那正是双语最该分开的地方。
  const noteLines: NoteExportLine[] = React.useMemo(
    () => subtitles.map((clip) => {
      const [primary, ...rest] = (clip.text_override ?? "").split("\n");
      return {
        text: primary ?? "", secondary: rest.join("\n") || undefined,
        start: clip.timeline_start, end: clipEnd(clip),
        // 字幕是文本片段,没有来源素材;不编一个出处出来(见 buildNoteExport)。
        assetId: undefined,
      };
    }),
    [subtitles],
  );
  const noteVariants = React.useMemo(
    () => noteExportVariants(noteLines, sequence.name, noteStrings),
    [noteLines, noteStrings, sequence.name],
  );

  //: **播放时跟着当前字幕滚动**:一长串字幕里,正在念的那条滚出视野之后,列表就和画面对不上了。只在播放时跟,
  //: 停下来编辑时不去拽用户正在看的位置。没渲染的行没有 DOM,按算出来的偏移滚(useVirtualRows.reveal)。
  const revealRow = rows.reveal;
  React.useEffect(() => {
    const first = activeKey ? activeKey.split("\n")[0] : "";
    if (playing && first) revealRow(rowKeys.indexOf(first));
    // 只在「当前是哪一条」或播放状态变了时滚;行列表换了不该把视图拽走。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeKey, playing]);

  // 列轴要和行轴一起锁:不声明 grid-cols 的话隐式列按 max-content 定尺,动作条 / 列表里任何一段
  // nowrap 文案(按钮字、时间码)都会把整栏撑过左侧面板的固定宽度。
  return (
    <div className="grid min-h-0 grid-cols-[minmax(0,1fr)] grid-rows-[auto_minmax(0,1fr)]">
      {/* 动作在**列表上方**:此前它们在列表底部,一屏字幕看完才找得到「生成」。
          原先的两排合成一条工具行。换成 icon-only 之后一排方钮看着都一样,分组只能靠布局说:
          生成(往这条轨上加内容)| 加工(翻译 / 配音)| 文件(进出与存笔记)| 设置(字幕样式)——
          组内 4px,组间一条发丝线 + 两侧各 6px。
          **左右两栏**:前三个动作是可横滚的左栏,「字幕样式」是钉在右缘的右栏 —— 它也不该滚走。
          左边放不下时由 ACTION_SCROLL 横滚(滚动条走全局策略,平时不占位),轨道 ACTION_TRACK 不折行;
          右边按内容定宽、不折行。左右之间那条 border-l 就是「设置」组前面那条发丝线。 */}
      <div
        data-subtitle-actions=""
        className={cn(ACTION_BAR, "border-b border-border px-3 py-2")}
      >
        <div data-actions-scroll="" className={ACTION_SCROLL}>
          <div data-actions-track="" className={ACTION_TRACK}>
            <div data-actions-unit="" className={ACTION_UNIT}>
              <div data-actions-group="generate" className={ACTION_GROUP}>
                {onGenerate && (
                  <IconButton
                    className={ACTION_ICON}
                    label={t("subtitleGenerate")}
                    hint={t("subtitleGenerateHint")}
                    loading={generating}
                    onClick={onGenerate}
                  >
                    <Sparkles />
                  </IconButton>
                )}
                {/* 「在播放头加字幕」:读作**把文字插到播放头这个点**。此前是 `Plus` ——
                    一个泛化的「加」,和左边「从逐字稿生成」的 `Sparkles` 像同一类动作,
                    看不出插在哪儿。`TextCursorInput` 是文字 + 输入光标,正好是「插入点」。 */}
                <IconButton
                  className={ACTION_ICON}
                  label={t("addSubtitleAtPlayhead")}
                  hint={t("addSubtitleAtPlayheadHint")}
                  onClick={onAddSubtitle}
                >
                  <TextCursorInput />
                </IconButton>
              </div>
            </div>
            {subtitles.length > 0 && (onApplyTexts || onDub) && (
              <div data-actions-unit="" className={ACTION_UNIT}>
                <span data-actions-divider="" aria-hidden className={ACTION_DIVIDER} />
                <div data-actions-group="process" className={ACTION_GROUP}>
                  {onApplyTexts && (
                    <SubtitleTranslate
                      workspaceId={sequence.workspace_id}
                      subtitles={subtitles}
                      onApplyTexts={onApplyTexts}
                      settings={translateSettings}
                      onSettingsChange={updateTranslateSettings}
                    />
                  )}
                  {onDub && (
                    <IconButton
                      className={ACTION_ICON}
                      label={t("subtitleDub")}
                      hint={t("subtitleDubHint")}
                      onClick={() => onDub()}
                    >
                      <AudioLines />
                    </IconButton>
                  )}
                </div>
              </div>
            )}
            {(onImportFile || subtitles.length > 0) && (
              <div data-actions-unit="" className={ACTION_UNIT}>
                <span data-actions-divider="" aria-hidden className={ACTION_DIVIDER} />
                <div data-actions-group="files" className={ACTION_GROUP}>
                  {onImportFile && <SubtitleFiles sequence={sequence} onImport={onImportFile} importing={importingFile} />}
                  {subtitles.length > 0 && (
                    <SaveToNote workspaceId={sequence.workspace_id} variants={noteVariants}
                      label={noteStrings.saveAll}
                      trigger={({ open, disabled, label }) => (
                        <IconButton
                          className={ACTION_ICON}
                          label={label}
                          hint={noteStrings.saveAllSubtitles}
                          disabled={disabled}
                          disabledReason={disabled ? noteStrings.nothingToSave : undefined}
                          onClick={open}
                        >
                          <BookPlus />
                        </IconButton>
                      )} />
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
        {onSetStyle && (
          <div data-actions-info="" className={ACTION_INFO}>
            <div data-actions-group="style" className={ACTION_GROUP}>
              <Dialog open={styleOpen} onOpenChange={setStyleOpen}>
                <DialogTrigger asChild>
                  {/* 位置:右栏。设置是对这一整列字幕的样式,不是对某条内容的加工 ——
                      放在钉住的右栏,左边动作滚走时它一直在。和其它动作一样做成图标钮:同一排动作,一款按钮。 */}
                  <IconButton className={ACTION_ICON} label={t("subtitleStyle")} hint={t("subtitleStyleHint")}>
                    <Palette />
                  </IconButton>
                </DialogTrigger>
                <DialogContent aria-describedby={undefined} className="w-[min(26rem,calc(100vw-2rem))]">
                  <DialogHeader>
                    <DialogTitle>{t("subtitleStyle")}</DialogTitle>
                  </DialogHeader>
                  {/* 设置项原样搬进来:改一项立刻写回(和原来一样),不是等「完成」才应用。 */}
                  <SubtitleStyleSettings
                    style={style}
                    fonts={fonts ?? []}
                    onUploadFont={onUploadFont}
                    onDeleteFont={onDeleteFont}
                    uploadingFont={uploadingFont}
                    onPreviewStyle={onPreviewStyle}
                    onSetStyle={onSetStyle}
                  />
                  <DialogFooter>
                    <Button size="sm" onClick={() => setStyleOpen(false)}>{t("close")}</Button>
                  </DialogFooter>
                </DialogContent>
              </Dialog>
            </div>
          </div>
        )}
      </div>
      <div
        ref={scrollRef}
        className={cn(
          "grid overflow-y-auto overflow-x-hidden px-3 py-2",
          // 空态整块居中,有内容时才贴顶 —— `content-start` 恒定的话,空状态会钉在顶上,
          // 下面留一屏空白(会话列表、轨迹视图都是这个处理)。
          subtitles.length === 0 ? "content-center justify-items-center" : "content-start",
        )}
      >
        {subtitles.length === 0 && (
          <div className="empty-inline m-auto grid max-w-60 place-items-center px-3 py-5 text-center text-ui-sm leading-[1.6] text-muted-foreground">
            <Type size={16} />
            {t("subtitleEmptyBody")}
          </div>
        )}
        {/* 一条字幕是一行,不是一张卡片:此前每条都是「卡片边框套输入框边框」的双层框,
            三十条字幕就是六十个框。改成分隔线列表 + 点进去才像输入框的正文 ——
            绝大多数时候用户在**读**这一列,编辑是偶发的。
            行与行之间用细分隔线,不用逐行边框(行自己是无框的)。**行不带圆角**:
            圆角 + 横贯的分隔线拼在一起,看上去就是一摞缺了口的卡片(试过,被打回)。
            视口外的行不渲染,上下留白按(量过的 / 估计的)行高占位。 */}
        {subtitles.length > 0 && (
          <div
            ref={listRef}
            className="grid content-start divide-y divide-border"
            style={{ paddingTop: rows.padTop, paddingBottom: rows.padBottom }}
          >
            {subtitles.slice(rows.start, rows.end).map((clip) => (
              <SubtitleRow
                key={clip.id}
                rowRef={rows.measure(clip.id)}
                clip={clip}
                active={activeIds.has(clip.id)}
                canDub={Boolean(onDub)}
                canEditTiming={Boolean(onSetTiming)}
                canTranslate={Boolean(onApplyTexts)}
                translating={translatingIds.has(clip.id)}
                actions={rowActions}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

type SubtitleClip = Clip;

interface SubtitleRowActions {
  seek: (clip: SubtitleClip) => void;
  dub: (clipId: string) => void;
  remove: (clipId: string) => void;
  setText: (clipId: string, text: string) => void;
  setTiming: (clipId: string, timing: { timeline_start: number; src_in: number; src_out: number }) => void;
  /** 只翻这一条;它正在翻的时候再调一次 = 取消那一次。 */
  translate: (clip: SubtitleClip) => void;
}

/**
 * 行内小图标(时间码右边那几颗)的共同外观:12px 图标、无边框、悬停垫一层浅底。
 * 写成常量是因为行里现在有四颗同一款 —— `controlOverrides` 棘轮数的是控件 className 里的
 * 字面量,再抄一遍存量就涨一处(见 design/controlOverrides.test.ts)。
 */
const ROW_ACTION_ICON = "cursor-pointer rounded-sm border-0 bg-transparent p-0.5 text-muted-foreground hover:bg-secondary hover:text-foreground";

/** 播放头下的字幕 id(多条以换行连接,没有则空串)。字符串可以直接拿 === 比,选择器据此判断要不要重渲。 */
export function activeSubtitleKey(subtitles: readonly SubtitleClip[], playhead: number): string {
  let key = "";
  for (const clip of subtitles) {
    if (clip.timeline_start > playhead) break; // 按起点排过序,后面的都还没开始
    if (playhead < clipEnd(clip)) key = key ? `${key}\n${clip.id}` : clip.id;
  }
  return key;
}

/** 一条字幕。memo:只有这一条自己的数据或「是不是当前句」变了才重渲。 */
const SubtitleRow = React.memo(function SubtitleRow({
  rowRef,
  clip,
  active,
  canDub,
  canEditTiming,
  canTranslate,
  translating,
  actions,
}: {
  rowRef: (element: HTMLElement | null) => void;
  clip: SubtitleClip;
  active: boolean;
  canDub: boolean;
  canEditTiming: boolean;
  /** 有翻译入口时才有这一颗(见 SubtitleTranslate)。 */
  canTranslate: boolean;
  /** 这一条正在翻:图标换成转圈,再点一下就是取消。 */
  translating: boolean;
  actions: SubtitleRowActions;
}) {
  const t = useI18n();
  //: 这一行正在改起止时间。
  const [editingTiming, setEditingTiming] = React.useState(false);
  //: 没有文字的条目没什么可翻的 —— 与其点了没反应,不如说清为什么点不了。
  const hasText = Boolean(translationSource(clip.text_override ?? ""));
  return (
    <div ref={rowRef} className={cn(
      // **不在行上留 border-l**:父容器的 divide-border 选择器特异性更高,会把子项的
      // 整圈 border-color 一起改掉 —— "透明的左边框"于是显形成一条实线(实测计算样式
      // 里 border-l-transparent 被覆盖成了主题边框色)。选中态的色条用绝对定位画,
      // 不占边框,谁也覆盖不了它。
      "relative grid gap-2 py-3 pl-2 pr-1",
      active && "bg-[color-mix(in_oklab,var(--primary)_5%,transparent)] before:absolute before:inset-y-1.5 before:left-0 before:w-0.5 before:rounded-full before:bg-primary",
    )}>
      <div className="flex items-center justify-between gap-2">
        <Hint label={t("seekToSubtitle")}>
          <button
            type="button"
            className="timecode cursor-pointer border-0 bg-transparent p-0 pl-1 text-ui-2xs text-muted-foreground hover:text-foreground"
            onClick={() => actions.seek(clip)}
          >
            {formatTimecode(clip.timeline_start)} – {formatTimecode(clipEnd(clip))}
          </button>
        </Hint>
        <span className="flex shrink-0 items-center gap-1">
          {canEditTiming && (
            <IconButton
              unstyled
              className="cursor-pointer rounded-sm border-0 bg-transparent p-0.5 text-muted-foreground hover:bg-secondary hover:text-foreground"
              label={t("subtitleEditTiming")}
              aria-pressed={editingTiming}
              onClick={() => setEditingTiming((on) => !on)}
            >
              <Clock size={12} />
            </IconButton>
          )}
          {/* 给这一条配音 = 切到「配音」页、只配这一条(不改时间线上的选中)。 */}
          {canDub && (
            <IconButton
              unstyled
              className="cursor-pointer rounded-sm border-0 bg-transparent p-0.5 text-muted-foreground hover:bg-secondary hover:text-foreground"
              label={t("subtitleDubThis")}
              onClick={() => actions.dub(clip.id)}
            >
              <AudioLines size={12} />
            </IconButton>
          )}
          {/* 「翻译这一段」:只翻这一条,设置沿用顶部「翻译」弹层那一份(lang / engine / 双语)。
              排在删除之前、配音之后 —— 它和配音一样是「加工这一条」,删除是破坏性的,始终在最右。
              进行中还是这一颗按钮:图标转圈,**点它就是取消这一条**(不设 disabled —— `loading`
              会顺手把按钮禁掉,那就成了此前「翻译中按不动」的那个坑)。 */}
          {canTranslate && (
            <IconButton
              unstyled
              className={ROW_ACTION_ICON}
              label={translating ? t("subtitleTranslateThisCancel") : t("subtitleTranslateThis")}
              hint={translating ? t("subtitleTranslateThisCancelHint") : t("subtitleTranslateThisHint")}
              aria-busy={translating}
              disabled={!hasText}
              disabledReason={!hasText ? t("subtitleTranslateThisEmpty") : undefined}
              onClick={() => actions.translate(clip)}
            >
              {translating ? <Loader2 size={12} className="animate-mosael-spin" /> : <Languages size={12} />}
            </IconButton>
          )}
          <IconButton
            unstyled
            className="cursor-pointer rounded-sm border-0 bg-transparent p-0.5 text-muted-foreground hover:bg-[color-mix(in_oklab,var(--destructive)_10%,transparent)] hover:text-destructive"
            label={t("deleteClip")}
            onClick={() => actions.remove(clip.id)}
          >
            <Trash2 size={12} />
          </IconButton>
        </span>
      </div>
      {/* 原生 textarea,不走 <Textarea>:基础组件的 border-field-border 在 twMerge 里赢过
          border-transparent(实测计算样式里边框还在),而这里要的是**零装饰** ——
          静止时它就是一行正文,聚焦才垫一块浅底 + ring 说明"正在编辑"。
          `field-sizing:content` 让高度贴内容走(实测生效,单行字幕一行高);
          padding 恒定,聚焦时不会发生文字跳位。 */}
      {editingTiming && (
        <CueTimingEditor
          start={clip.timeline_start}
          end={clipEnd(clip)}
          onCommit={(start, end) => {
            const timing = cueTrim(start, end, clip.speed ?? 1);
            if (timing && (start !== clip.timeline_start || end !== clipEnd(clip))) actions.setTiming(clip.id, timing);
            setEditingTiming(false);
          }}
          onCancel={() => setEditingTiming(false)}
        />
      )}
      <Hint label={t("subtitleClearToDelete")}>
        <textarea
          key={`sub-${clip.id}-${clip.text_override}`}
          className="w-full resize-none rounded-sm border-0 bg-transparent px-1 py-0.5 text-ui-sm leading-[1.55] text-foreground transition-colors duration-100 [field-sizing:content] hover:bg-[color-mix(in_oklab,var(--foreground)_4%,transparent)] focus-visible:bg-field focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
          rows={1}
          defaultValue={clip.text_override ?? ""}
          onBlur={(event) => {
            const value = event.target.value.trim();
            // **清空 = 删掉这条字幕。** 此前清空之后什么都不发生(后端也不收空文本),失焦后文字原样回来,
            // 看着像没生效。一条没有字的字幕没有意义;删掉也是一步撤销就回来。
            if (!value) actions.remove(clip.id);
            else if (value !== clip.text_override) actions.setText(clip.id, value);
          }}
        />
      </Hint>
    </div>
  );
});

/** 改一条字幕的起止。回车或失焦提交,Esc 放弃;读不出来的写法还原成原值(见 cueTiming.parseCueTime)。 */
function CueTimingEditor({
  start,
  end,
  onCommit,
  onCancel,
}: {
  start: number;
  end: number;
  onCommit: (start: number, end: number) => void;
  onCancel: () => void;
}) {
  const t = useI18n();
  const [startText, setStartText] = React.useState(start.toFixed(2));
  const [endText, setEndText] = React.useState(end.toFixed(2));
  //: 回车提交之后输入框随即卸载,浏览器还会补一个失焦 —— 只认第一次。
  const settled = React.useRef(false);
  const commit = () => {
    if (settled.current) return;
    settled.current = true;
    onCommit(parseCueTime(startText) ?? start, parseCueTime(endText) ?? end);
  };
  const keys = (event: React.KeyboardEvent) => {
    if (event.key === "Enter") commit();
    if (event.key === "Escape") {
      settled.current = true;
      onCancel();
    }
  };
  const field = "w-20 rounded-sm border border-border bg-field px-1 py-0.5 text-ui-2xs tabular-nums text-foreground";
  return (
    <div
      className="flex items-center gap-1.5 pl-1 text-ui-2xs text-muted-foreground"
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) commit();
      }}
    >
      <input aria-label={t("subtitleStart")} className={field} value={startText} autoFocus
        onChange={(event) => setStartText(event.target.value)} onKeyDown={keys} />
      –
      <input aria-label={t("subtitleEnd")} className={field} value={endText}
        onChange={(event) => setEndText(event.target.value)} onKeyDown={keys} />
    </div>
  );
}

/** 一键翻译:把整轨字幕批量译成目标语言,一次提交、一步撤销。 */
function SubtitleTranslate({
  workspaceId,
  subtitles,
  onApplyTexts,
  settings,
  onSettingsChange,
}: {
  workspaceId: string;
  subtitles: { id: string; text_override?: string | null }[];
  onApplyTexts: (texts: { clip_id: string; text: string }[]) => Promise<unknown>;
  /** 面板上那一份翻译设置(行内「翻译这一段」读的也是它)。 */
  settings: TranslateSettings;
  onSettingsChange: (patch: Partial<TranslateSettings>) => void;
}) {
  const t = useI18n();
  const [open, setOpen] = React.useState(false);
  const { lang, engine, bilingual } = settings;
  // 用哪一家翻:照能力表列(ADR 0032)—— Google 免费、对话模型、装了的翻译插件并列,空 = 按「设置 → 能力提供方」
  // 里的默认(没定就是 Google:它不花钱也不要配置)。此前这里写死 google / ai 两项,插件插不进来。
  const providers = useQuery({ queryKey: capabilityKeys.choices(), queryFn: listCapabilityChoices, enabled: open });
  const translation = (providers.data ?? []).find((one) => one.capability === "translation");
  const readyProviders = (translation?.options ?? []).filter((option) => (option.missing ?? []).length === 0);
  const defaultName = (translation?.options ?? []).find((option) => option.id === (translation?.current ?? translation?.automatic))?.name;
  const selectedClipIds = useEditorStore((state) => state.selectedClipIds);
  // Only cues that are actually selected count — selecting a video clip should not silently
  // narrow a translation down to nothing.
  const selectedSubtitles = React.useMemo(
    () => subtitles.filter((clip) => selectedClipIds.includes(clip.id)),
    [subtitles, selectedClipIds],
  );
  const [selectedOnly, setSelectedOnly] = React.useState(true);
  const scoped = selectedOnly && selectedSubtitles.length > 0;
  const targets = scoped ? selectedSubtitles : subtitles;

  //: 进行到哪了。null = 没在翻。分母是**要翻的条数**,不是批次数 —— 用户数的是字幕。
  const [progress, setProgress] = React.useState<{ done: number; total: number } | null>(null);
  //: 已经写进轨道的条数。中途失败时靠它把话说全:「前 N 条已写入」—— 只报"失败"的话,
  //: 用户不知道轨道此刻是半翻译状态,更不知道该从哪续。
  const appliedRef = React.useRef(0);
  //: 这一趟的取消开关。翻译中那颗「取消」按的就是它 —— abort 之后在途的一批当场断,
  //: 后面的批次不再发(见 translateTexts 的 options.signal)。
  const abortRef = React.useRef<AbortController | null>(null);

  const run = useMutation({
    mutationFn: async () => {
      const items = targets.filter((clip) => (clip.text_override ?? "").trim());
      appliedRef.current = 0;
      const controller = new AbortController();
      abortRef.current = controller;
      try {
        // **边翻边落地**:每一批译完立即写进轨道,而不是攒到全部翻完。上千条字幕走 LLM
        // 引擎是分钟级的 —— 攒到最后意味着这几分钟里界面毫无动静,而中途一个失败会把
        // 已经译好的几百条一起扔掉。代价是撤销从"一步"变成"一批一步",以及中途失败时
        // 轨道处于部分翻译状态 —— 所以失败提示必须说清写到了第几条。
        // 执行体和行内「翻译这一段」是同一个(translateClips),只是条数不同。
        return await translateClips({
          workspaceId,
          items,
          settings,
          signal: controller.signal,
          onApplyTexts,
          onProgress: (next) => {
            appliedRef.current = next.applied;
            setProgress({ done: next.done, total: next.total });
          },
        });
      } finally {
        if (abortRef.current === controller) abortRef.current = null;
        setProgress(null);
      }
    },
    onSuccess: (applied) => {
      setOpen(false);
      toast.success(t("subtitleTranslateDone").replace("{n}", String(applied)));
    },
    onError: (error: Error) => {
      //: 失败/取消的说法和行内那颗按钮共用一份(见 reportTranslationFailure)。
      reportTranslationFailure(t, error, appliedRef.current);
    },
  });

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        //: 翻译中不收起弹层:收起了「取消」也跟着没了,后台却还在翻 —— 那正是"无法取消"。
        if (!next && run.isPending) return;
        setOpen(next);
      }}
    >
      <PopoverTrigger asChild>
        <IconButton className={ACTION_ICON} label={t("subtitleTranslate")} hint={t("subtitleTranslateHint")}>
          <Languages />
        </IconButton>
      </PopoverTrigger>
      <PopoverContent className="flex w-[220px] flex-col gap-2 p-2.5 [&>strong]:text-ui-sm" align="end">
        <strong>{t("subtitleTranslate")}</strong>
        <label className="grid gap-1 text-xs text-muted-foreground">
          <span>{t("subtitleTranslateTo")}</span>
          <Select value={lang} onValueChange={(next) => onSettingsChange({ lang: next })}>
            <SelectTrigger>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {TRANSLATE_LANGS.map((code) => (
                <SelectItem key={code} value={code}>
                  {t(("lang_" + code.replace("-", "_")) as never)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </label>
        <label className="grid gap-1 [&>span]:text-xs [&>span]:font-semibold [&>span]:text-foreground">
          <span>{t("subtitleTranslateEngine")}</span>
          <OptionPicker
            value={engine || DEFAULT_ENGINE}
            onChange={(next) => onSettingsChange({ engine: next === DEFAULT_ENGINE ? "" : next })}
            options={[
              {
                value: DEFAULT_ENGINE,
                label: defaultName ? t("subtitleTranslateEngineDefaultNamed").replace("{name}", defaultName) : t("subtitleTranslateEngineDefault"),
              },
              ...readyProviders.map((option) => ({ value: option.id, label: option.name })),
            ]}
          />
        </label>
        {selectedSubtitles.length > 0 && (
          <label className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
            <span>{t("subtitleTranslateSelectedOnly").replace("{n}", String(selectedSubtitles.length))}</span>
            <Switch checked={selectedOnly} onCheckedChange={setSelectedOnly} />
          </label>
        )}
        <label className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
          <span>{t("subtitleTranslateBilingual")}</span>
          <Switch checked={bilingual} onCheckedChange={(next) => onSettingsChange({ bilingual: next })} />
        </label>
        {/* 弹层里这一颗是**唯一的动作**:它得铺满这一列、和上面两个 Select 左右对齐。宽度走
            **容器** —— 这个弹层本来就是一列 `flex-col`,让按钮当列里的直接一项,列的 stretch 就把它
            拉满;不往控件自己身上写 `w-full`(宽度是排版,见 design/controlOverrides 的注)。
            翻译中会多出一颗「取消」:那时改回一行、两颗各自按内容宽 —— 一排并列的小按钮铺满,
            会被读成两个主按钮。 */}
        <div className={cn("flex gap-1.5", run.isPending ? "items-center" : "flex-col items-stretch")}>
          <Button size="sm" loading={run.isPending} onClick={() => run.mutate()}>
            <Languages size={13} />
            {progress
              ? t("subtitleTranslateProgress")
                  .replace("{done}", String(progress.done))
                  .replace("{total}", String(progress.total))
              : (scoped ? t("subtitleTranslateApplySelected") : t("subtitleTranslateApply")).replace(
                  "{n}",
                  String(targets.length),
                )}
          </Button>
          {run.isPending && (
            //: 翻译中一直有这一颗:此前按钮被 loading 焊死,一千条字幕翻到一半想停都停不下来。
            <Button size="sm" variant="secondary" onClick={() => abortRef.current?.abort()}>
              {t("cancel")}
            </Button>
          )}
        </div>
        <small className="text-ui-xs leading-[1.4] text-muted-foreground">
          {bilingual ? t("subtitleTranslateNoteBilingual") : t("subtitleTranslateNote")}
        </small>
      </PopoverContent>
    </Popover>
  );
}

/** Distinguishes an uploaded font from a built-in stack in the one Select. */
const UPLOAD_PREFIX = "upload:";

/** 「字幕样式」弹窗里的设置:**字段、默认值、写回时机都原样搬自**面板顶上那个折叠区。 */
function SubtitleStyleSettings({
  style,
  fonts,
  onUploadFont,
  onDeleteFont,
  uploadingFont,
  onPreviewStyle,
  onSetStyle,
}: {
  style?: Record<string, unknown>;
  fonts: Font[];
  onUploadFont?: (file: File) => void;
  onDeleteFont?: (fontId: string) => void;
  uploadingFont?: boolean;
  onPreviewStyle?: (style: Record<string, unknown>) => void;
  onSetStyle: (style: Record<string, unknown>) => void;
}) {
  const t = useI18n();
  const s = readSubtitleStyle(style);
  const patch = (next: Partial<SubtitleStyle>) => onSetStyle({ ...s, ...next });
  // Sliders are controlled off `s` (which is the draft while one is in flight) so the value
  // readout and the monitor both track the drag; only the release writes to the server.
  const preview = (next: Partial<SubtitleStyle>) => onPreviewStyle?.({ ...s, ...next });
  const fileRef = React.useRef<HTMLInputElement | null>(null);
  //: 衬底的颜色 / 不透明度在没有框时也要有个起点(拉起不透明度就从它长出来)。
  const box = s.box ?? { ...SUBTITLE_DEFAULT_LOOK.box!, opacity: 0 };

  return (
    // 每一行都是同一副骨架(见 StyleRow):标签列、控件列、读数列三列定宽,
    // 于是所有控件的左缘、右缘都落在同一条竖线上 —— 此前下拉、滑杆、色块各自决定
    // 自己在哪儿结束,一栏里有三条参差的右边线。
    <div className="grid gap-3">
      {/* 模板:和花字同一份(ADR 0117 §3),只换外观,字体、字号留着。 */}
      <StyleGroup label={t("textPresets")}>
        <TextPresetGrid style={subtitleLook(s)} onApply={(look) => patch(look)} />
      </StyleGroup>
      <StyleGroup label={t("subGroupText")}>
        <StyleRow label={t("subFont")}>
          <span className="col-span-2 flex min-w-0 items-center gap-1">
            {/* 每一项按自己的字体渲染 —— 字体是用**样子**挑的,名字帮不上忙。装了几十个字体
                之后名字就帮得上了,所以超过阈值 OptionPicker 会换成可搜索的那一版。 */}
            <OptionPicker
              ariaLabel={t("subFont")}
              value={s.font_id ? `${UPLOAD_PREFIX}${s.font_id}` : s.font_family}
              onChange={(v) => {
                if (!v.startsWith(UPLOAD_PREFIX)) {
                  patch({ font_family: v, font_id: "" });
                  return;
                }
                const id = v.slice(UPLOAD_PREFIX.length);
                const picked = fonts.find((font) => font.id === id);
                if (picked) patch({ font_id: id, font_family: uploadedFontStack(picked.family) });
              }}
              options={[
                ...SUBTITLE_FONTS.map((font) => ({
                  value: font.value,
                  label: t(font.labelKey as Parameters<typeof t>[0]),
                  style: { fontFamily: font.value },
                })),
                ...fonts.map((font) => ({
                  value: `${UPLOAD_PREFIX}${font.id}`,
                  label: font.family,
                  style: { fontFamily: uploadedFontStack(font.family) },
                })),
              ]}
              className={STYLE_FIELD}
            />
            {/* 上传/移除跟在字体选择器旁边,而不是独占一行 —— 它们就是对这个选择器的操作。 */}
            {onUploadFont && (
              <IconButton
                variant="ghost"
                size="icon-xs"
                className="shrink-0 text-muted-foreground hover:text-foreground"
                disabled={uploadingFont}
                label={t("subFontUpload")}
                onClick={() => fileRef.current?.click()}
              >
                {uploadingFont ? <Loader2 size={12} className="animate-mosael-spin" /> : <Upload size={12} />}
              </IconButton>
            )}
            {s.font_id && onDeleteFont && (
              <IconButton
                variant="ghost"
                size="icon-xs"
                className="shrink-0 text-muted-foreground hover:text-destructive"
                label={t("subFontRemove")}
                onClick={() => {
                  // Point the style back at a built-in BEFORE the font goes away, so the
                  // sequence never references a font id that no longer resolves.
                  const removing = s.font_id;
                  patch({ font_id: "", font_family: SUBTITLE_FONTS[0].value });
                  onDeleteFont(removing);
                }}
              >
                <Trash2 size={12} />
              </IconButton>
            )}
            {onUploadFont && (
              <input
                ref={fileRef}
                type="file"
                accept={FONT_FILE_ACCEPT}
                hidden
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (file) onUploadFont(file);
                  event.target.value = ""; // re-selecting the same file must fire change again
                }}
              />
            )}
          </span>
        </StyleRow>
        <StyleSlider
          label={t("subFontSize")}
          min={10}
          max={120}
          step={1}
          value={s.font_size}
          format={(v) => String(Math.round(v))}
          onPreview={(v) => preview({ font_size: v })}
          onCommit={(v) => patch({ font_size: v })}
        />
        <StyleRow label={t("subColor")}>
          {/* 手动挑了颜色就是要纯色:模板带的渐变一并去掉(否则改了看不出变化)。 */}
          <StyleColor
            label={t("subColor")}
            value={s.gradient?.from ?? s.color}
            onPreview={(v) => preview({ color: v, gradient: null })}
            onCommit={(v) => patch({ color: v, gradient: null })}
          />
        </StyleRow>
        <StyleSlider
          label={t("textStroke")}
          min={0}
          max={strokeSliderMax(s.font_size)}
          step={1}
          value={Math.min(s.stroke_width, strokeSliderMax(s.font_size))}
          format={(v) => String(Math.round(v))}
          onPreview={(v) => preview({ stroke_width: v })}
          onCommit={(v) => patch({ stroke_width: v })}
        />
        {s.stroke_width > 0 && (
          <StyleRow label={t("textStrokeColor")}>
            <StyleColor label={t("textStrokeColor")} value={s.stroke_color} onPreview={(v) => preview({ stroke_color: v })} onCommit={(v) => patch({ stroke_color: v })} />
          </StyleRow>
        )}
        <StyleSlider
          label={t("textShadow")}
          min={0}
          max={20}
          step={1}
          value={s.shadow}
          format={(v) => String(Math.round(v))}
          onPreview={(v) => preview({ shadow: v })}
          onCommit={(v) => patch({ shadow: v })}
        />
        {/* 加粗自成一行,用和花字面板同一种「按下 / 抬起」的切换键。 */}
        <StyleRow label={t("subFontWeight")}>
          <span className="col-span-2 flex items-center">
            <button
              type="button"
              aria-pressed={s.bold}
              className={cn(
                "inline-flex h-7 cursor-pointer items-center gap-1.5 rounded-md border border-border bg-control px-2.5 text-ui-xs text-muted-foreground transition-[border-color,color,background-color] duration-100 hover:border-border-strong hover:text-foreground",
                s.bold && "border-primary bg-accent text-accent-foreground hover:border-primary hover:text-accent-foreground",
              )}
              onClick={() => patch({ bold: !s.bold })}
            >
              <Bold size={13} /> {t("subBold")}
            </button>
          </span>
        </StyleRow>
      </StyleGroup>

      {/* 衬底:TextLook 的底框。不透明度拉到 0 就是没有框(存成 box: null)。 */}
      <StyleGroup label={t("subGroupBackplate")}>
        <StyleRow label={t("subBg")}>
          <StyleColor
            label={t("subBg")}
            value={box.color}
            onPreview={(v) => preview({ box: { ...box, color: v, opacity: Math.max(box.opacity, 0.05) } })}
            onCommit={(v) => patch({ box: { ...box, color: v, opacity: Math.max(box.opacity, 0.05) } })}
            note={!s.box ? t("subBgNone") : undefined}
          />
        </StyleRow>
        <StyleSlider
          label={t("subBgOpacity")}
          min={0}
          max={1}
          step={0.05}
          value={s.box?.opacity ?? 0}
          format={(v) => `${Math.round(v * 100)}%`}
          onPreview={(v) => preview({ box: v > 0 ? { ...box, opacity: v } : null })}
          onCommit={(v) => patch({ box: v > 0 ? { ...box, opacity: v } : null })}
        />
      </StyleGroup>

      {/* 位置:三个常用位置一键摆好;要别的位置就在画面上直接拖(只改 x / y,锚点跟着最近的那个常用位置)。 */}
      <StyleGroup label={t("subGroupPlacement")}>
        <StyleRow label={t("subPosition")}>
          <span className="col-span-2 flex min-w-0 gap-1">
            {(["bottom", "center", "top"] as const).map((place) => {
              const preset = SUBTITLE_PLACES[place];
              const selected = s.anchor === preset.anchor && Math.abs(s.x - preset.x) < 0.01 && Math.abs(s.y - preset.y) < 0.01;
              return (
                <Chip key={place} selected={selected} onClick={() => patch(preset)}>
                  {t(PLACE_LABEL[place])}
                </Chip>
              );
            })}
          </span>
        </StyleRow>
        <p className="m-0 pl-[64px] text-ui-xs leading-normal text-muted-foreground">{t("subDragHint")}</p>
        {/* 安全区:同一张画面在手机上的右侧按钮、底部说明栏会压住字幕;开着的拖放会吸回避让区内(ADR 0117 §6)。 */}
        <StyleRow label={t("subSafeArea")}>
          <span className="col-span-2 flex justify-end">
            <Switch aria-label={t("subSafeArea")} checked={s.safe_area} onCheckedChange={(next) => patch({ safe_area: next })} />
          </span>
        </StyleRow>
        <p className="m-0 pl-[64px] text-ui-xs leading-normal text-muted-foreground">{t("subSafeAreaHint")}</p>
      </StyleGroup>

      {/* 动画:每一框字幕出现 / 消失时都这样动(和花字同一份目录;字幕没有循环)。 */}
      <StyleGroup label={t("textAnimation")}>
        <TextAnimationFields
          value={s.animation}
          slots={["in", "out"]}
          resetKey="subtitle"
          columns="dialog"
          onChange={(animation) => patch({ animation })}
        />
      </StyleGroup>
    </div>
  );
}

const PLACE_LABEL = { bottom: "subPosBottom", center: "subPosCenter", top: "subPosTop" } as const;

//: 样式面板里下拉 / 字体选择器的尺寸:和同一栏的图标键、色块、切换键一样是 28px(工具栏那一档),
//: 字号跟着高度降到 ui-xs。写一处,两个触发器不会一个 h-7 一个 h-8。
const STYLE_FIELD = "h-7 min-w-0 flex-1 px-2.5 text-ui-xs";

/** 一组的小标题 + 这一组的行。**分组不是装饰** —— 七个控件分属三件事(字长什么样、衬底、摆在
    哪儿);混在一起时,用户读到「颜色」和「边距」之间没有任何提示说这是两码事。 */
function StyleGroup({ label, children }: { label: string; children: React.ReactNode }) {
  const id = React.useId();
  return (
    <div role="group" aria-labelledby={id} className="grid gap-1.5">
      <span id={id} className="text-ui-2xs font-medium text-muted-foreground/70">{label}</span>
      {children}
    </div>
  );
}

/**
 * 样式面板的一行,**三列定宽**:56px 标签 | 控件 | 36px 读数。
 *
 * 滑杆占中间一列、读数落在第三列;下拉、色块、切换键跨过后两列(`col-span-2`)。于是不论这一行
 * 放的是什么,控件的左缘都对齐在标签列之后,右缘都对齐在整栏的右边线上。行高下限 28px ——
 * 滑杆本身只有 16px 高,不垫这一下的话滑杆行比下拉行矮一截,整栏的行距忽松忽紧。
 */
function StyleRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid min-h-7 grid-cols-[56px_minmax(0,1fr)_36px] items-center gap-x-2" data-style-row="">
      <Truncate className="text-ui-xs text-muted-foreground">{label}</Truncate>
      {children}
    </div>
  );
}

/** 滑杆行:拖动只预览,松手才写入。读数定宽 + 等宽数字(timecode),数字变长不挤动滑杆。 */
function StyleSlider({
  label,
  min,
  max,
  step,
  value,
  format,
  onPreview,
  onCommit,
}: {
  label: string;
  min: number;
  max: number;
  step: number;
  value: number;
  format: (value: number) => string;
  onPreview: (value: number) => void;
  onCommit: (value: number) => void;
}) {
  return (
    <StyleRow label={label}>
      <Slider
        aria-label={label}
        min={min}
        max={max}
        step={step}
        value={[value]}
        onValueChange={([v]) => onPreview(v)}
        onValueCommit={([v]) => onCommit(v)}
      />
      <output className="timecode text-right text-ui-xs text-muted-foreground">{format(value)}</output>
    </StyleRow>
  );
}

/**
 * 颜色:一枚紧凑色块 + 十六进制读数,和花字面板(Inspector 的 TextStylePanel)同一种色块。
 * 此前色块铺满整行 —— 一条白色 / 黑色的长条,看着像一个进度条或者一块没加载出来的图。
 * 和滑杆一样:拖动只预览(onPreview),松手才写入(onCommit),见 ColorSwatchInput。
 */
function StyleColor({
  label,
  value,
  onPreview,
  onCommit,
  note,
}: {
  label: string;
  value: string;
  onPreview: (v: string) => void;
  onCommit: (v: string) => void;
  note?: string;
}) {
  return (
    <span className="col-span-2 flex min-w-0 items-center gap-2">
      <ColorSwatchInput
        aria-label={label}
        className="h-7 w-9 shrink-0 cursor-pointer rounded-md border border-field-border bg-transparent p-0.5 [&::-webkit-color-swatch]:rounded [&::-webkit-color-swatch]:border-0 [&::-webkit-color-swatch-wrapper]:p-0"
        value={value}
        onPreview={onPreview}
        onCommit={onCommit}
      />
      <span className="timecode text-ui-xs uppercase text-muted-foreground">{value}</span>
      {note && <Truncate className="ml-auto text-ui-xs text-muted-foreground">{note}</Truncate>}
    </span>
  );
}
