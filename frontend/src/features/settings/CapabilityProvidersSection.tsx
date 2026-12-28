/**
 * 「能力提供方」(ADR 0031 §5、ADR 0032):宿主的几项能力各用哪一家 —— 素材外链(本地素材传到哪一家对象存储换直链)、
 * 文档解析(本地解析还是 MinerU……)、降噪、分离人声(本机引擎还是插件)。一项能力一组,照后端的能力表列
 * (GET /api/settings/capabilities),每组下面收着「用在哪」。
 *
 * **一项能力一张卡片。** 此前组与组之间只有一条发丝线,九组摞在一起像一份长列表 —— 维护者原话:「能力提供方
 * 这个页面 UI 非常差劲,排版很乱让人无从下手」。九项能力是九件互不相干的事,卡片自带的分区比一条线清楚。
 * 卡片外壳用 `SettingsGroup card`(共享的 `SETTINGS_CARD`),不在这里另造一套框。
 *
 * **"现在用谁"写在标题行**(「降噪 · 内置降噪」)。此前要先在组说明下面找到那个灰标签、再看右边的下拉才知道
 * 现在用的是哪一家;标题行一眼就答。
 *
 * **放在设置里,不放在插件页。** 它是一个跨插件的个人选择(几家里用哪一家),和默认模型同类;放在每一家连接上
 * 是几个互相牵制的开关 —— 打开一家会悄悄关掉另一家,想知道现在用的是哪家还得挨个点开看。挑法见
 * backend/app/domain/capabilities。
 */
import React from "react";
import { CircleDashed, Plug, Store, TriangleAlert } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { capabilityKeys, ttsKeys, voiceKeys } from "@/api/queryKeys";
import { listCapabilityChoices, setCapabilityDefault, type CapabilityChoices as Choices } from "@/api/domains/capabilities";
import {
  CLONE_ENGINE,
  isClonedVoice,
  listTtsEngines,
  listTtsVoices,
  setVoiceDefault,
  voiceRefOf,
  type VoiceRef,
} from "@/api/domains/speech";
import { speechEngineChoices } from "@/features/voice/speechEngines";
import { useIsDeploymentAdmin } from "@/app/auth";
import type { MessageKey } from "@/app/messages";
import { useI18n } from "@/app/preferences";
import { toPlainText } from "@/components/markdown/inlineSyntax";
import { OptionPicker } from "@/components/ui/option-picker";
import { CapabilityUseSummary } from "@/components/settings/CapabilityUseList";
import {
  SETTINGS_CARD,
  SETTINGS_FIELD_WIDTH,
  SettingsEmpty,
  SettingsGroup,
  SettingsItemNote,
  SettingsItemRow,
} from "@/components/settings/settings-layout";
import { PageLoadError } from "@/components/layout/EmptyState";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { clearStockKey, setStockKey } from "@/api/domains/stock";
import { CONTROL_HEIGHT } from "@/components/ui/control-size";
import { Disclosure } from "@/components/ui/disclosure";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { findPluginsFor } from "@/lib/deepLink";

const UNSET = "__unset__";
const KEY = capabilityKeys.choices();

/**
 * 一页并列着九项能力:卡片与卡片之间留一个分区间距(不是发丝线)。
 * 装在一个容器里,而不是直接作为 `SettingsSectionStack` 的孩子 —— 那一层会给相邻的
 * `[data-slot=settings-group]` 画线,卡片自己已经有边框了。
 */
const CARD_STACK = "grid gap-4";

/** 一家都没有时怎么说:素材外链要去建一个对象存储连接;别的能力说句通用的。 */
const NONE_HINT: Record<string, MessageKey> = { public_url: "assetLinkNone" };
//: 有几家、可一家都没配好时同理:「填上桶和密钥」只对素材外链成立。此前转写也这么说,把想转写的人指去了对象存储
//: (体检 UM-06);别的能力说句中性的,缺什么由下面一家一行写清。
const NONE_READY_HINT: Record<string, MessageKey> = { public_url: "assetLinkNoneReady" };

/** 控件行左边那个标签:14px 深色,和组说明的灰分得开 —— 它标的是一个要操作的行,不是又一句解释。 */
function ControlLabel({ children }: { children: React.ReactNode }) {
  return (
    <span data-capability-control-label="" className="text-ui-sm font-medium text-foreground">
      {children}
    </span>
  );
}

/** 标题行里的「现在用谁」。样式由 `SettingsGroup` 的 `titleAdornment` 那一格给(安静的灰字)。 */
function CurrentSelection({ children }: { children: React.ReactNode }) {
  return <span data-capability-current="">{children}</span>;
}

export function CapabilityProvidersSection() {
  const state = useQuery({ queryKey: KEY, queryFn: listCapabilityChoices });
  //: 后端要把每一家「装好了没有」问一遍(本机引擎要起子进程探),刚启动时要几秒。此前那几秒整页一片白、
  //: 看不出是在加载还是坏了(用户:「很长时间的白屏,也没有 Skeleton 或者 loading」)。
  if (state.isPending) return <CapabilityGroupsSkeleton />;
  if (state.isError) {
    return <PageLoadError size="section" icon={<Plug size={20} />} error={state.error} onRetry={() => void state.refetch()} />;
  }
  //: 空表 = 后端一项走挑法的能力都没登记(domain/capabilities.registered())。这和**某一项能力还没有
  //: 一家连接**是两回事 —— 后者在那个组里已经有一句 capabilityNone。此前这里只剩页头、底下一片空白,
  //: 看着像这一页坏了;说清是这一版还没登记,并给出下一步。
  const groups = state.data ?? [];
  if (groups.length === 0) return <CapabilityProvidersEmpty />;
  return (
    <div data-capability-cards="" className={CARD_STACK}>
      {groups.map((choices) =>
        //: 默认是一对(引擎 + 音色)的能力(配音):那一行是两个控件,不是一个下拉。
        choices.defaultable && choices.default_shape === "engine_voice"
          ? <VoiceDefaultGroup key={choices.capability} choices={choices} />
          : <CapabilityGroup key={choices.capability} choices={choices} />,
      )}
    </div>
  );
}

/** 后端还没登记任何能力:这一页没有可配的,直接说明白,不是一个空白页。 */
function CapabilityProvidersEmpty() {
  const t = useI18n();
  return (
    <SettingsEmpty
      icon={<Store size={20} />}
      title={t("capabilityEmpty")}
      body={t("capabilityEmptyNote")}
    />
  );
}

/** 骨架里一组的长相:标题行(名字 + 现在用谁)、说明几行、有没有下拉、「用在哪」收着几处。不写名字和文案 —— 那些只有后端一份。 */
type CapabilitySkeletonShape = {
  /** 组标题那一小条 —— 真页的标题是两三个字,一条窄的。 */
  title: string;
  /** 标题行里「现在用谁」那一条的宽度。 */
  current: string;
  /** 组说明占几行、每行多宽。真页有的只有一行,有的两行。 */
  description: readonly string[];
  /** 这一组有没有「用哪一家」的下拉。没有的那两组(分离人声、配音)真页只写一行字 / 只列候选。 */
  picker: boolean;
  /** 「用在哪」收着几处。0 = 这一组没有用法(真页那几组不画摘要行)。 */
  uses: number;
};

/**
 * 骨架**照真实页的分组**铺:后端能力表今天登记的 9 项(`domain/capabilities.registered()`,按名字排)——
 * 降噪、分离人声、文档解析、素材外链、配音、主体定位、转写、翻译、网页搜索。这里只记每组的形状(标题多长、说明几行、
 * 有没有下拉、用在哪几处),不写能力的名字和文案:那些只有后端那一份(见 `api/domains/capabilities`)。
 *
 * **组数必须和能力表一致**:骨架多一组少一组,数据到了页面就会跳一下。后端新登记一项能力时来这里补一行 ——
 * `CapabilityProvidersSection.dom.test.tsx` 拿它和真实数据的 9 组对齐。
 */
export const CAPABILITY_SKELETON_GROUPS: readonly CapabilitySkeletonShape[] = [
  //: 降噪:说明两行,有下拉,底下还收着一行「用在 3 处」。
  { title: "w-16", current: "w-14", description: ["w-3/5", "w-2/5"], picker: true, uses: 3 },
  //: 分离人声:只有一行字,没有下拉(「目前只有这一家」),没有用法。
  { title: "w-20", current: "w-24", description: ["w-2/5"], picker: false, uses: 0 },
  //: 文档解析:一行,有下拉,没有用法。
  { title: "w-20", current: "w-16", description: ["w-1/2"], picker: true, uses: 0 },
  //: 素材外链:一行,有下拉(一家都没有时那个位置是「去插件页」按钮,同样是右边一格)。
  { title: "w-16", current: "w-16", description: ["w-2/5"], picker: true, uses: 0 },
  //: 配音:默认是引擎 + 音色一对,右边是两个控件(骨架用同一档占位);底下收着一行「用在 1 处」。
  { title: "w-12", current: "w-20", description: ["w-3/5"], picker: true, uses: 1 },
  //: 主体定位，使用智能体的素材分析入口。
  { title: "w-20", current: "w-16", description: ["w-1/2"], picker: false, uses: 1 },
  //: 转写:说明两行,有下拉,没有用法。
  { title: "w-16", current: "w-16", description: ["w-4/5", "w-1/3"], picker: true, uses: 0 },
  //: 翻译:一行,有下拉,没有用法。
  { title: "w-16", current: "w-16", description: ["w-1/2"], picker: true, uses: 0 },
  { title: "w-20", current: "w-20", description: ["w-3/5", "w-2/5"], picker: true, uses: 1 },
];

/**
 * 加载中的一组:壳用真页 `SettingsGroup card` 的同一套(同一个 `data-slot="settings-group"`、卡片外壳、
 * 抬头/标题/正文那一圈类名),组里那一行也用真的 `SettingsItemRow` —— 卡与卡的间距由 `CARD_STACK` 给,
 * 不另写一套间距。灰条只是把真页的字换成了 <Skeleton>。
 *
 * 读屏那边:第一组里放一句 `role="status"` + `aria-busy` + `aria-live` 的 sr-only 说明,灰条整块 `aria-hidden` ——
 * 一屏占位不该被念成「这里有九组能力」。
 */
function CapabilitySkeletonGroup({ shape, label }: { shape: CapabilitySkeletonShape; label?: string }) {
  return (
    <section
      data-slot="settings-group"
      data-settings-card=""
      data-capability-skeleton-group=""
      aria-hidden={label ? undefined : "true"}
      className={cn("@container/settings grid gap-1", SETTINGS_CARD)}
    >
      {label && (
        <span role="status" aria-live="polite" aria-busy="true" data-capability-loading="" className="sr-only">
          {label}
        </span>
      )}
      <div data-capability-skeleton-content="" aria-hidden="true" className="contents">
        <header
          data-slot="settings-group-header"
          className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-4 pb-1 px-4 pt-4"
        >
          <div className="min-w-0">
            <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-1">
              <h2 data-slot="settings-group-title" className={cn("m-0 font-semibold leading-snug tracking-tight", "text-ui-md")}>
                <Skeleton data-capability-skeleton-title="" className={cn("h-5", shape.title)} />
              </h2>
              {/*: 标题行里「现在用谁」那一格 —— 真页的当前选择就在名字旁边。 */}
              <span data-slot="settings-group-adornment" className="inline-flex min-w-0 items-center gap-1.5 text-ui-sm font-normal leading-snug text-muted-foreground">
                <span aria-hidden>·</span>
                <Skeleton data-capability-skeleton-current="" className={cn("h-3.5", shape.current)} />
              </span>
            </div>
            {/*: 说明那一格和真页的说明同一档字号/颜色/边距,只多一层 `grid gap-1.5` 把几条灰条竖着排。
                真页的说明不再限宽(整页宽的面板里 42rem 会留出右侧一大块空白),骨架也不留 —— 加载前后行宽一致。 */}
            <div
              data-slot="settings-group-description"
              className="mb-0 mt-1.5 grid gap-1.5 text-ui-sm leading-[1.55] text-muted-foreground"
            >
              {shape.description.map((width, index) => (
                <Skeleton key={index} data-capability-skeleton-description="" className={cn("h-3.5", width)} />
              ))}
            </div>
          </div>
          {/*: 组抬头右边是「去插件市场找」—— 真页每一张卡片的右上角都是它,骨架也占住这一格。 */}
          <div data-slot="settings-group-actions" className="flex shrink-0 items-center gap-2">
            <Skeleton className="h-8 w-24 rounded-full" />
          </div>
        </header>
        <Separator />
        <div data-slot="settings-group-content" className="grid [&>*+*]:border-t [&>*+*]:border-divider px-4">
          <SettingsItemRow
            label={<Skeleton data-capability-skeleton-label="" className="h-3.5 w-20" />}
            description={shape.picker ? <Skeleton className="h-3 w-2/5" /> : undefined}
          >
            {shape.picker && (
              //: 和真页的下拉同一格:设置字段那一档高(CONTROL_HEIGHT.md)、同一个宽度。
              <Skeleton
                data-capability-skeleton-control=""
                className={cn(CONTROL_HEIGHT.md, "rounded-md", SETTINGS_FIELD_WIDTH)}
              />
            )}
          </SettingsItemRow>
          {shape.uses > 0 && (
            //: 真页那一行「用在 N 处」:左边一句摘要,右边类别 + 箭头。收起时没有标签。
            <div data-capability-skeleton-uses="" className="flex min-w-0 items-center justify-between gap-2 py-3">
              <Skeleton className="h-3.5 w-24" />
              <Skeleton className="h-3.5 w-16" />
            </div>
          )}
        </div>
      </div>
    </section>
  );
}

/** 加载中:照**真实页的分组**一组一组铺(不是一排一样长的条),组数见 `CAPABILITY_SKELETON_GROUPS`。 */
function CapabilityGroupsSkeleton() {
  const t = useI18n();
  return (
    <div data-capability-cards="" className={CARD_STACK}>
      {CAPABILITY_SKELETON_GROUPS.map((shape, index) => (
        <CapabilitySkeletonGroup key={index} shape={shape} label={index === 0 ? t("pageLoading") : undefined} />
      ))}
    </div>
  );
}

/**
 * 默认是一对的能力(配音):引擎 + 音色两个控件。
 *
 * 为什么不是一个下拉:引擎和音色是成对选的(克隆音色的 id 换到 Edge 上就是错的),只存引擎的"默认"
 * 在真正念的时候仍然得让人再点一次音色。所以这一行两块:引擎、它的音色,保存时一起写、后端一起校验
 * (不属于这个引擎的音色回 409,理由写在这一行下面)。
 *
 * 当前默认**不另取一份**:引擎下拉读 `/tts/engines` 每行上的 `is_default`,音色下拉读
 * `/tts/voices` 每行上的 `is_default` —— 和后端解析用的是同一份存储。
 */
function VoiceDefaultGroup({ choices }: { choices: Choices }) {
  const t = useI18n();
  const qc = useQueryClient();
  const isAdmin = useIsDeploymentAdmin();
  //: 和配音面板 / 设置页别处同一个键:装完引擎、别处改了默认,这一行跟着刷新。
  const enginesQuery = useQuery({ queryKey: ttsKeys.engines(), queryFn: listTtsEngines, staleTime: 30_000 });
  const engines = speechEngineChoices(enginesQuery.data);
  // 机器默认不能依赖个人凭据、插件连接或工作区音色。播客单独配置。
  const isPersonal = (item: (typeof engines)[number]) => item.needs_key || item.plugin || item.id === CLONE_ENGINE;
  const ready = engines.filter((item) => item.ready && !isPersonal(item));
  const unready = engines.filter((item) => !item.ready);
  const personalOnly = engines.filter((item) => item.ready && isPersonal(item));
  const serverEngine = engines.find((engine) => engine.is_default)?.id ?? "";
  //: `null` = 跟着服务端那份;空串 = 用户选了「不指定」(清掉默认)。两者不是一回事。
  const [pickedEngine, setPickedEngine] = React.useState<string | null>(null);
  const [pickedVoice, setPickedVoice] = React.useState<string | null>(null);
  const engine = pickedEngine ?? serverEngine;
  const voicesQuery = useQuery({
    queryKey: voiceKeys.engineVoices(engine),
    queryFn: () => listTtsVoices(engine),
    enabled: Boolean(engine),
    staleTime: 30_000,
  });
  const voices = voicesQuery.data ?? [];
  const serverVoice = voices.find((voice) => voice.is_default)?.id ?? "";
  const voice = pickedVoice ?? serverVoice;
  const readyVoices = voices.filter((item) => !isClonedVoice(item));
  //: **选中即存,没有保存按钮** —— 和这一页 ASR / 降噪的默认行同一条规矩(维护者原话:「不需要这个保存默认的
  //: 按钮的」)。存的永远是完整的一对:引擎 + 音色都齐了才写;只换了引擎、音色还没挑,什么都不发 ——
  //: 半对存下去是念不出来的默认。选回「未指定」= 清掉默认(空对),和别处「选回自动」是同一件事。
  const save = useMutation({
    mutationFn: (chosen: VoiceRef | null) => setVoiceDefault(chosen),
    onSuccess: () => {
      //: 写后 invalidate:引擎/音色候选上的 `is_default` 是当前默认的唯一来源,不自己改缓存。
      void qc.invalidateQueries({ queryKey: ttsKeys.engines() });
      void qc.invalidateQueries({ queryKey: voiceKeys.engineVoices(engine) });
      void qc.invalidateQueries({ queryKey: KEY });
    },
  });
  const uses = choices.used_by ?? [];
  //: **「这台机器上有哪几个配音引擎能用」写在这一行,不再在设置页单开一组。** 此前它是一组只读的
  //: 「内置配音引擎」(克隆 / Qwen3-TTS / Edge 各一行「即开即用」)—— 那正是**挑引擎的地方**该回答的事,
  //: 而挑引擎的地方就是这一行:默认用哪个引擎。数字与名字都从能力表的 `options` 数出来(`missing`
  //: 为空的就是跑得起来的),不写死:换一台机器、装上一个引擎,这句话自己跟着变。
  const usableEngines = (choices.options ?? []).filter((option) => (option.missing ?? []).length === 0);
  //: **两件事,两行。** 它们看起来像一回事,实际不是:
  //:   · **还没配好**(`unready`):这家**跑不了** —— 引擎没装 / 权重没下 / 凭据没填。配好就能选;
  //:   · **不能设为默认**(`personalOnly`):这家**能用**,但它属于某个人或某个工作区
  //:     (插件连接、本机克隆音色),写成"全机默认"对别人不成立 —— 只能在具体入口单次点名。
  //: 此前把它们并成一行「{n} 家不能设为默认」,于是"没装"被读成了"权限限制"(维护者 2026-10-24 问的
  //: 正是这两个词的区别)。数量都从数据数出来,一家都没有时整行不画。
  const [unreadyOpen, setUnreadyOpen] = React.useState(false);
  const [restrictedOpen, setRestrictedOpen] = React.useState(false);
  //: 标题行照别组一样写「现在用谁」:默认那一对(引擎 · 音色);没设过就是「未指定」。
  const engineLabel = engines.find((item) => item.id === serverEngine)?.label ?? "";
  const voiceLabel = voices.find((item) => item.id === serverVoice)?.label ?? "";
  const current = serverEngine
    ? [engineLabel || serverEngine, voiceLabel].filter(Boolean).join(" · ")
    : t("capabilityUnset");

  return (
    <SettingsGroup
      card
      title={choices.label}
      titleAdornment={<CurrentSelection>{current}</CurrentSelection>}
      //: 组说明只留两行以内:这一节是什么 + 默认是一对。后端那句是三句长文(「本机克隆、Edge、
      //: 各家云端之外……也在这里」),在卡片里比控件还显眼 —— 主次反了。这一句住文案表,
      //: 和后端那份说明互不相干。
      description={t("capabilityVoiceGroupDescription")}
      actions={<FindPlugins capability={choices.capability} />}
    >
      <SettingsItemRow
        label={<ControlLabel>{t("capabilityVoiceDefault")}</ControlLabel>}
        //: 「先选一个引擎。」删掉了:那是**控件的注释**,不是内容 —— 第一个下拉里就写着「未指定」。
        //: 「再选一个音色」也不在行下重复,它是音色下拉自己的占位文字。行下只留真正的状态:
        //: 不是管理员(改不了),以及写失败 / 已保存。
        description={!isAdmin ? t("capabilityVoiceDefaultAdminOnly") : undefined}
        notes={
          <>
            {/* 这台机器上有几个引擎能用(见上面 `usableEngines`):数字与名字都是数出来的。
                一个都没有时说的是现状 + 去哪装 —— 管理员指向管理页「引擎」里那一节,成员说的是
                「由部署管理员安装」:给他一个打不开的入口等于死路(和删掉的「内置配音引擎」那一组同一条规矩)。 */}
            <SettingsItemNote>
              <span data-capability-voice-engines="">
                {usableEngines.length > 0
                  ? t("capabilityVoiceEnginesReady")
                      .replace("{n}", String(usableEngines.length))
                      .replace("{names}", usableEngines.map((option) => option.name).join(" / "))
                  : t(isAdmin ? "capabilityVoiceEnginesNone" : "capabilityVoiceEnginesNoneMember")}
              </span>
            </SettingsItemNote>
            {save.isError && (
              <SettingsItemNote tone="destructive" icon={<CircleDashed size={13} aria-hidden />}>
                {save.error instanceof Error ? save.error.message : String(save.error)}
              </SettingsItemNote>
            )}
            {save.isSuccess && !save.isPending && (
              <SettingsItemNote>{t("capabilityVoiceDefaultSaved")}</SettingsItemNote>
            )}
          </>
        }
      >
        <OptionPicker
          ariaLabel={t("capabilityVoiceDefault")}
          value={engine || UNSET}
          disabled={!isAdmin || save.isPending}
          onChange={(value) => {
            const next = value === UNSET ? "" : value;
            setPickedEngine(next);
            //: 换引擎就换了一整套音色 id(旧音色在新引擎下不存在),音色那一格清空等重挑。
            setPickedVoice(null);
            //: 只换了引擎 = 一对还不齐,不写;选回「未指定」= 清掉默认(空对)。
            if (next === "") save.mutate(null);
          }}
          options={[
            { value: UNSET, label: t("capabilityUnset") },
            ...ready.map((item) => ({ value: item.id, label: item.label, description: item.note || undefined })),
          ]}
          className={SETTINGS_FIELD_WIDTH}
        />
        <OptionPicker
          ariaLabel={t("voiceEngineVoice")}
          value={voice}
          disabled={!isAdmin || !engine || save.isPending}
          placeholder={t("capabilityVoiceDefaultNeedVoice")}
          onChange={(value) => {
            setPickedVoice(value);
            //: 引擎 + 音色都齐了:立刻写这一把(目录那一项原样带上,见 voiceRefOf),一次请求。
            const option = readyVoices.find((item) => item.id === value);
            if (engine && option) save.mutate(voiceRefOf(engine, option));
          }}
          options={readyVoices.map((item) => ({ value: item.id, label: item.label }))}
          className={SETTINGS_FIELD_WIDTH}
        />
      </SettingsItemRow>
      {unready.length > 0 && (
        //: ① **还没配好**:这家现在跑不了(引擎没装 / 权重没下 / 凭据没填)。收起一行,点开逐条说缺什么。
        <div data-capability-voice-unready="" className="min-w-0 py-3">
          <Disclosure
            wide
            label={
              <span className="inline-flex min-w-0 items-center gap-1.5">
                <TriangleAlert size={13} aria-hidden className="shrink-0" />
                {t("capabilityUnready").replace("{n}", String(unready.length))}
              </span>
            }
            hint={t("capabilityUnreadyWhy")}
            open={unreadyOpen}
            onOpenChange={setUnreadyOpen}
            contentClassName="grid gap-1.5 pt-2"
          >
            {unready.map((item) => (
              <SettingsItemNote key={item.id} icon={<CircleDashed size={13} aria-hidden />}>
                {t("capabilityVoiceDefaultUnready")
                  .replace("{name}", item.label)
                  .replace("{reason}", item.note || "—")}
              </SettingsItemNote>
            ))}
          </Disclosure>
        </div>
      )}
      {personalOnly.length > 0 && (
        //: ② **能用、但不能设为默认**:插件连接属于某个人、本机克隆音色属于某个工作区 ——
        //: 写成全机默认对别人不成立,只能在具体入口单次点名。
        <div data-capability-voice-restricted="" className="min-w-0 py-3">
          <Disclosure
            wide
            label={
              <span className="inline-flex min-w-0 items-center gap-1.5">
                <TriangleAlert size={13} aria-hidden className="shrink-0" />
                {t("capabilityVoiceRestricted").replace("{n}", String(personalOnly.length))}
              </span>
            }
            hint={t("capabilityVoiceRestrictedWhy")}
            open={restrictedOpen}
            onOpenChange={setRestrictedOpen}
            contentClassName="grid gap-1.5 pt-2"
          >
            {personalOnly.map((item) => (
              <SettingsItemNote key={item.id} icon={<CircleDashed size={13} aria-hidden />}>
                {t("capabilityVoiceDefaultPersonalOnly").replace("{name}", item.label)}
              </SettingsItemNote>
            ))}
          </Disclosure>
        </div>
      )}
      {uses.length > 0 && <CapabilityUseSummary uses={uses} />}
    </SettingsGroup>
  );
}

/** 密钥与搜索选择分开保存。注册密钥不会改变用户发出查询的目的地。 */
function SearchKeyRow({ provider, name, configured }: { provider: string; name: string; configured: boolean }) {
  const t = useI18n();
  const qc = useQueryClient();
  const [draft, setDraft] = React.useState("");
  const save = useMutation({
    mutationFn: async (action: "save" | "clear") => {
      if (action === "clear") await clearStockKey(provider);
      else await setStockKey(provider, draft.trim());
    },
    onSuccess: async () => {
      setDraft("");
      await qc.invalidateQueries({ queryKey: KEY });
    },
  });
  return (
    <SettingsItemRow label={<ControlLabel>{name}</ControlLabel>}
      notes={save.isError ? <SettingsItemNote tone="destructive">{String(save.error)}</SettingsItemNote> : undefined}>
      <div className="flex min-w-0 flex-wrap items-center justify-end gap-2">
        <Input type="password" autoComplete="off" size="sm" className="w-52" aria-label={`${name} API Key`}
          disabled={save.isPending} value={draft} onChange={(event) => setDraft(event.target.value)}
          placeholder={configured ? t("stockKeyKeepPlaceholder") : t("stockKeyPlaceholder").replace("{provider}", name)} />
        <Button size="sm" disabled={save.isPending || !draft.trim()}
          loading={save.isPending && save.variables === "save"} onClick={() => save.mutate("save")}>
          {t("stockKeySave")}
        </Button>
        {configured && <Button size="sm" variant="outline" disabled={save.isPending}
          loading={save.isPending && save.variables === "clear"} onClick={() => save.mutate("clear")}>
          {t("stockKeyClear")}
        </Button>}
      </div>
    </SettingsItemRow>
  );
}

function CapabilityGroup({ choices }: { choices: Choices }) {
  const t = useI18n();
  const qc = useQueryClient();
  const save = useMutation({
    mutationFn: (providerId: string | null) => setCapabilityDefault(choices.capability, providerId),
    onSuccess: (next) => qc.setQueryData<Choices[]>(KEY, (list) => (list ?? []).map((one) => (one.capability === next.capability ? next : one))),
  });

  const options = choices.options ?? [];
  // 支持部署默认的能力要把“跟随”和“锁定当前这家”分开，即使今天的结果相同。
  const inherits = choices.default_shape === "inherited_provider";
  const automatic = options.find((option) => option.id === choices.automatic);
  const automaticBuiltin = automatic?.builtin ? automatic : undefined;
  const ready = options.filter((option) =>
    (option.missing ?? []).length === 0 && (inherits || option.id !== automaticBuiltin?.id)
  );
  const unready = options.filter((option) => (option.missing ?? []).length > 0);
  const unsetLabel = automaticBuiltin
    ? inherits ? t("capabilityInherit").replace("{name}", automaticBuiltin.name) : automaticBuiltin.name
    : options.length === 0
      ? t(NONE_HINT[choices.capability] ?? "capabilityNone")
      : ready.length === 0
        ? t(NONE_READY_HINT[choices.capability] ?? "capabilityNoneReady")
        : automatic
          ? t("assetLinkAuto").replace("{name}", automatic.name)
          : t(choices.capability === "public_url" ? "assetLinkAsk" : "capabilityUnset");
  const uses = choices.used_by ?? [];
  //: 「没配好的那几家」收着还是展开 —— 和配音那一项同一个控件(`Disclosure`),默认收起。
  const [unreadyOpen, setUnreadyOpen] = React.useState(false);
  //: 除了「不指定」没有别的可选:不摆一个灰掉的下拉(像坏了),直接写出现在用的是哪一家、为什么只有它。
  const nothingElse = ready.length === 0 && !choices.current;
  //: 标题行里「现在用谁」:点名了就是点名那一家;没点名但有一个自动的内置实现,用的就是它;
  //: 两者都没有就照实说「未指定」,不写成一句要读半行的解释。
  const currentName = choices.current
    ? options.find((option) => option.id === choices.current)?.name ?? choices.current
    : automaticBuiltin?.name ?? t("capabilityUnset");
  // 未明确选择插件时保留“未指定”，即使只有一个已就绪的插件。
  const implicitPlugin = automatic && !automatic.builtin && ready.length === 1 && ready[0].id === automatic.id;
  const pickerValue = choices.current ?? (implicitPlugin ? automatic.id : UNSET);

  return (
    <SettingsGroup
      card
      title={choices.label}
      titleAdornment={<CurrentSelection>{currentName}</CurrentSelection>}
      description={toPlainText(choices.description)}
      actions={<FindPlugins capability={choices.capability} />}
    >
      <SettingsItemRow
        label={<ControlLabel>{t("capabilityProvider")}</ControlLabel>}
        description={
          options.length === 0
            ? t(NONE_HINT[choices.capability] ?? "capabilityNone")
            : nothingElse
              ? automaticBuiltin ? t("capabilityOnlyOne") : unsetLabel
              : undefined
        }
      >
        {options.length === 0 ? (
          <Button asChild size="sm" variant="outline">
            <a href="#/plugins">{t("capabilityGoPlugins")}</a>
          </Button>
        ) : nothingElse ? null : (
          <OptionPicker
            key={pickerValue}
            value={pickerValue}
            disabled={save.isPending}
            onChange={(value) => save.mutate(value === UNSET ? null : value)}
            options={[
              ...(implicitPlugin ? [] : [{ value: UNSET, label: unsetLabel }]),
              ...ready.map((option) => ({ value: option.id, label: option.name })),
            ]}
            className={SETTINGS_FIELD_WIDTH}
          />
        )}
      </SettingsItemRow>
      {choices.capability === "web_search" && options.filter((item) => item.builtin && item.id !== "builtin:duckduckgo").map((item) => (
        <SearchKeyRow key={item.id} provider={item.id.slice("builtin:".length)} name={item.name} configured={!item.missing?.length} />
      ))}
      {unready.length > 0 && (
        //: **没配好的那几家收成一行**:一家一条铺满卡片时,这一页看起来像"到处都坏着",而真正能用的
        //: 那一家反而被埋掉了(维护者按「配音」那一项的收法点的这个)。收起时只有一句数量 + 看原因,
        //: 点开才是每一家缺什么 —— 内容一条不丢。
        <div data-capability-unready="" className="min-w-0 py-3">
          <Disclosure
            wide
            label={
              <span className="inline-flex min-w-0 items-center gap-1.5">
                <TriangleAlert size={13} aria-hidden className="shrink-0" />
                {t("capabilityUnready").replace("{n}", String(unready.length))}
              </span>
            }
            hint={t("capabilityUnreadyWhy")}
            open={unreadyOpen}
            onOpenChange={setUnreadyOpen}
            contentClassName="grid gap-1.5 pt-2"
          >
            {unready.map((option) => (
              <SettingsItemNote key={option.id} icon={<CircleDashed size={13} aria-hidden />}>
                {t(option.builtin ? "capabilityBuiltinUnready" : "assetLinkMissing")
                  .replace("{name}", option.name)
                  .replace("{fields}", (option.missing ?? []).join(t("listSeparator")))}
              </SettingsItemNote>
            ))}
          </Disclosure>
        </div>
      )}
      {uses.length > 0 && <CapabilityUseSummary uses={uses} />}
    </SettingsGroup>
  );
}

/** 「谁还能做这件事」:去插件市场,只看能做这一项的插件(ADR 0032 §5)。 */
function FindPlugins({ capability }: { capability: string }) {
  const t = useI18n();
  return (
    <Button size="sm" variant="ghost" onClick={() => findPluginsFor(capability)}>
      <Store aria-hidden />
      {t("capabilityFindPlugins")}
    </Button>
  );
}
