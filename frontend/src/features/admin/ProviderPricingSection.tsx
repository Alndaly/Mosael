import React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, ReceiptText, SearchX, Sparkles, Trash2 } from "lucide-react";

import {
  createPricingRule,
  deletePricingRule,
  listPricingRules,
  listProviderProfiles,
  listProviderVendors,
  prefillPricingRules,
  updatePricingRule,
  type PricingPrefill,
  type PricingRule,
  type Workspace,
} from "@/api/client";
import { MOSAEL_CLOUD_VENDOR } from "@/api/domains/cloud";
import { providerKeys } from "@/api/queryKeys";
import type { MessageKey } from "@/app/messages";
import { useI18n } from "@/app/preferences";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ConfirmDialog, DIALOG_FIELD, ModalShell } from "@/components/app/modals";
import { BulkActionBar, BulkSelectTrigger } from "@/components/app/bulkSelection";
import { useBatchAction } from "@/lib/batchAction";
import { useMultiSelect } from "@/lib/useMultiSelect";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { OptionPicker } from "@/components/ui/option-picker";
import { Textarea } from "@/components/ui/textarea";
import { Hint } from "@/components/ui/tooltip";
import { Truncate } from "@/components/ui/truncate";
import { SettingsEmpty } from "@/components/settings/settings-layout";
import { usePersistentTab } from "@/lib/usePersistentTab";
import { toast } from "sonner";

import { AdminSection } from "./adminLayout";

import {
  TimePricesEditor,
  amountToMicros,
  draftsFromApi,
  draftsToApi,
  localTimeZone,
  microsToAmount,
  useScheduleSummary,
  type WindowDraft,
} from "./PricingTimePrices";
import {
  EMPTY_FILTERS,
  PricingRuleFilters,
  PricingRuleGroups,
  filterGroups,
  groupRules,
  type RuleFilters,
  type RuleGroup,
} from "./PricingRuleBrowser";

type PrefillOutcome = { profileId: string; result: PricingPrefill; error?: undefined } | { profileId: string; error: string; result?: undefined };

/** 仍未定价的模型最多列这么多个,其余折成「等 N 个」—— 一个中转挂几百个模型时,整串列出来没法读。 */
const UNPRICED_PREVIEW = 8;

type PricingForm = {
  providerProfileId: string;
  capability: string;
  model: string;
  /** 只对这个输出分辨率生效;空 = 不限(基础档)。 */
  resolution: string;
  billingUnit: string;
  unitAmount: string;
  currency: string;
  notes: string;
  /** 分时段价格(空 = 全天按单价计)。 */
  timeWindows: WindowDraft[];
  timeZone: string;
};

const ANY_PROFILE = "__any_profile__";
const DEFAULT_FORM: PricingForm = {
  providerProfileId: ANY_PROFILE,
  capability: "chat",
  model: "",
  resolution: "",
  billingUnit: "token",
  unitAmount: "",
  currency: "USD",
  notes: "",
  timeWindows: [],
  timeZone: "",
};

/** 能力清单**从后端预设取并集**,不在这里手抄第六遍。手抄的代价刚兑现过:模型设置弹窗里那份
 *  漏了 embedding,于是它在列表行上有标签、在弹窗里连格子都没有。 */
function useAllCapabilities(): string[] {
  const presets = useQuery({
    queryKey: providerKeys.vendors(),
    queryFn: listProviderVendors,
    staleTime: 300_000,
  });
  return React.useMemo(() => {
    const union: string[] = [];
    for (const preset of presets.data ?? []) {
      for (const id of preset.capability_ids ?? []) if (!union.includes(id)) union.push(id);
    }
    return union;
  }, [presets.data]);
}
const BILLING_UNITS = [
  "request",
  "image",
  "video",
  "video_second",
  "audio",
  "audio_second",
  "character",
  "token",
  "input_token",
  "output_token",
  // 缓存读/写是独立的桶(供应商的 prompt_tokens 含缓存,而适配器上报前已减掉),单价也完全
  // 不同 —— 缓存读约为输入价一成,缓存写约 1.25 倍。不给它们单独的单位就只能少算。
  "cache_read_token",
  "cache_write_token",
  // 图像输入(GPT Image 的参考图)和文字输入是两个价,也是两个桶 —— 适配器把服务商回报的输入拆成两格。
  "image_input_token",
  "million_token",
  "million_input_token",
  "million_output_token",
  "million_cache_read_token",
  "million_cache_write_token",
  "million_image_input_token",
] as const;
const CAPABILITY_LABELS: Record<string, MessageKey> = {
  chat: "capChat",
  image: "capImage",
  video: "capVideo",
  audio: "capAudio",
  tts: "capTts",
  podcast: "capPodcast",
  embedding: "capEmbedding",
};
const UNIT_LABELS: Record<string, MessageKey> = {
  request: "pricingUnit_request",
  image: "pricingUnit_image",
  video: "pricingUnit_video",
  video_second: "pricingUnit_video_second",
  audio: "pricingUnit_audio",
  audio_second: "pricingUnit_audio_second",
  character: "pricingUnit_character",
  token: "pricingUnit_token",
  input_token: "pricingUnit_input_token",
  output_token: "pricingUnit_output_token",
  million_token: "pricingUnit_million_token",
  million_input_token: "pricingUnit_million_input_token",
  million_output_token: "pricingUnit_million_output_token",
  cache_read_token: "pricingUnit_cache_read_token",
  cache_write_token: "pricingUnit_cache_write_token",
  million_cache_read_token: "pricingUnit_million_cache_read_token",
  million_cache_write_token: "pricingUnit_million_cache_write_token",
  image_input_token: "pricingUnit_image_input_token",
  million_image_input_token: "pricingUnit_million_image_input_token",
};

function formatRuleAmount(rule: PricingRule, unitLabel: string): string {
  return `${microsToAmount(rule.unit_amount_micros)} ${rule.currency} / ${unitLabel}`;
}

/** 规则上的分辨率存小写(1080p、2k);显示照厂商价目页的写法大写。 */
function resolutionLabel(resolution: string | null | undefined): string {
  return (resolution ?? "").toUpperCase();
}

function formFromRule(rule: PricingRule): PricingForm {
  return {
    providerProfileId: rule.provider_profile_id || ANY_PROFILE,
    capability: rule.capability,
    model: rule.model || "",
    resolution: rule.resolution || "",
    billingUnit: rule.billing_unit,
    unitAmount: microsToAmount(rule.unit_amount_micros),
    currency: rule.currency || "USD",
    notes: rule.notes || "",
    timeWindows: draftsFromApi(rule.time_prices),
    timeZone: rule.time_zone || "",
  };
}

/** 一家的预填结果:建了几条、各从哪来,以及**还剩哪些模型没价** —— 那才是用户接下来要做的事。 */
function PrefillSummary({ result }: { result: PricingPrefill }) {
  const t = useI18n();
  const unpriced = result.unpriced_models;
  const shown = unpriced.slice(0, UNPRICED_PREVIEW).join(", ") + (unpriced.length > UNPRICED_PREVIEW ? " …" : "");
  return (
    <>
      {(result.created > 0 ? t("pricingPrefillDone") : t("pricingPrefillNone"))
        .replace("{created}", String(result.created))
        .replace("{catalog}", String(result.created_from_catalog))
        .replace("{reference}", String(result.created_from_reference))
        .replace("{priced}", String(result.models_with_price))
        .replace("{seen}", String(result.models_seen))}
      {result.created_with_time_prices > 0 && (
        <span className="block">{t("pricingPrefillTimed").replace("{n}", String(result.created_with_time_prices))}</span>
      )}
      {unpriced.length > 0 ? (
        <span className="block text-muted-foreground">
          {t("pricingPrefillUnpriced").replace("{count}", String(unpriced.length)).replace("{models}", shown)}
        </span>
      ) : result.models_seen > 0 ? (
        <span className="block text-muted-foreground">{t("pricingPrefillAllPriced")}</span>
      ) : null}
    </>
  );
}

/**
 * 成本规则 —— 用量按什么价入账。
 *
 * **在管理页,不在设置页。** 连接归个人,但价格是这台部署记账的口径:写入只给部署管理员
 * (routes/settings/provider_pricing.py)。放在设置页时每个成员都看得到这张表、一保存就 403。
 * 普通成员读到的只是结果 —— 统计页里的花费和「N 次未定价」,那里告诉他价格归管理员维护。
 *
 * 规则仍按工作区列(当前工作区的 + 对所有工作区生效的),新建的挂在当前工作区;「预填」只列
 * **管理员自己的**连接,因为要拿他的钥匙去取目录(require_own_profile)。
 */
export function ProviderPricingSection({ workspace }: { workspace: Workspace }) {
  const t = useI18n();
  const pricingFormId = React.useId();
  const qc = useQueryClient();
  const [editing, setEditing] = React.useState<PricingRule | null>(null);
  const allCapabilities = useAllCapabilities();
  const [adding, setAdding] = React.useState(false);
  const [form, setForm] = React.useState<PricingForm>(DEFAULT_FORM);

  const profiles = useQuery({
    queryKey: providerKeys.profiles(),
    queryFn: listProviderProfiles,
  });
  const rules = useQuery({
    queryKey: providerKeys.pricingRules(workspace.id),
    queryFn: () => listPricingRules(workspace.id),
  });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: providerKeys.pricingRules(workspace.id) });
    void qc.invalidateQueries({ queryKey: ["workspace-summary", workspace.id] });
  };

  const closeModal = () => {
    setAdding(false);
    setEditing(null);
    setForm(DEFAULT_FORM);
  };

  const openCreate = () => {
    setEditing(null);
    setForm(DEFAULT_FORM);
    setAdding(true);
  };

  const openEdit = (rule: PricingRule) => {
    //: 官方积分单价的写入口由后端拒绝;界面不再给一颗点了只会 403 的按钮。
    if (rule.locked) return;
    setAdding(false);
    setEditing(rule);
    setForm(formFromRule(rule));
  };

  const selectedProfile = (profiles.data ?? []).find((profile) => profile.id === form.providerProfileId);
  const visibleProfiles = React.useMemo(() => {
    return (profiles.data ?? []).filter(
      (profile) => profile.vendor !== MOSAEL_CLOUD_VENDOR && (profile.capability_ids ?? []).includes(form.capability),
    );
  }, [form.capability, profiles.data]);
  /** 官方连接的价随网关目录同步,不走「预填」这条手填入口。 */
  const prefillableProfiles = React.useMemo(
    () => (profiles.data ?? []).filter((profile) => profile.vendor !== MOSAEL_CLOUD_VENDOR),
    [profiles.data],
  );

  React.useEffect(() => {
    if (form.providerProfileId === ANY_PROFILE) return;
    if (visibleProfiles.some((profile) => profile.id === form.providerProfileId)) return;
    setForm((current) => ({ ...current, providerProfileId: ANY_PROFILE }));
  }, [form.providerProfileId, visibleProfiles]);

  const payload = () => ({
    workspace_id: workspace.id,
    provider_profile_id: form.providerProfileId === ANY_PROFILE ? null : form.providerProfileId,
    provider: selectedProfile?.vendor ?? "",
    capability: form.capability,
    model: form.model.trim(),
    resolution: form.resolution.trim(),
    billing_unit: form.billingUnit,
    unit_amount_micros: amountToMicros(form.unitAmount),
    currency: form.currency.trim().toUpperCase() || "USD",
    source: "manual",
    notes: form.notes.trim(),
    time_prices: draftsToApi(form.timeWindows),
    time_zone: form.timeWindows.length > 0 ? form.timeZone : "",
  });

  const create = useMutation({
    mutationFn: () => createPricingRule(payload()),
    onSuccess: () => {
      closeModal();
      refresh();
    },
  });

  const update = useMutation({
    mutationFn: () => updatePricingRule(editing!.id, payload()),
    onSuccess: () => {
      closeModal();
      refresh();
    },
  });

  // 删一条也要确认:批量删有确认框,单条却一点就没,而且没有撤销。
  const [deleting, setDeleting] = React.useState<PricingRule | null>(null);
  const remove = useMutation({
    mutationFn: deletePricingRule,
    onSuccess: () => {
      setDeleting(null);
      refresh();
    },
    onError: (e: Error) => toast.error(e.message),
  });

  /* 批量选择:「按目录预填」一次能生成几十条规则,发现填错了逐条删要点几十次。
     用户的动作本来就是"把这一批去掉",界面得给得出这个动作。 */
  const profileLabel = (profileId: string | null | undefined, provider: string) => {
    const profile = (profiles.data ?? []).find((item) => item.id === profileId);
    if (profile) return profile.name;
    return provider || t("pricingAnyProvider");
  };
  const ruleList = rules.data ?? [];
  // 按模型成组来看、来选(见 PricingRuleBrowser):批量选的是「这个模型的全部价格」,删的时候展开成各条规则。
  const [display, setDisplay] = usePersistentTab<"grid" | "list">("pricing-display", "grid", ["grid", "list"]);
  const [filters, setFilters] = React.useState<RuleFilters>(EMPTY_FILTERS);
  const allGroups = React.useMemo(() => groupRules(ruleList, BILLING_UNITS), [ruleList]);
  const groupProfileName = (group: RuleGroup) => profileLabel(group.profileId, group.provider);
  const groups = filterGroups(allGroups, filters, groupProfileName);
  //: 官方价不计入批量选择:勾上也只能换来一次 403。
  const selectableGroups = groups.filter((group) => !group.locked);
  const bulk = useMultiSelect(selectableGroups, (group) => group.key);
  const selectedRuleIds = () => selectableGroups.filter((group) => bulk.isSelected(group.key)).flatMap((group) => group.rules.map((rule) => rule.id));
  const [deletingGroup, setDeletingGroup] = React.useState<RuleGroup | null>(null);
  const [bulkDeleting, setBulkDeleting] = React.useState(false);
  //: 勾的是**组**,删的是组里的规则:失败的规则留下所在的那几组(见 lib/batchAction)。
  const removeMany = useBatchAction({
    run: deletePricingRule,
    selection: {
      clear: bulk.clear,
      exit: bulk.exit,
      keepOnly: (ruleIds) => {
        const failed = new Set(ruleIds);
        bulk.keepOnly(groups.filter((group) => group.rules.some((rule) => failed.has(rule.id))).map((group) => group.key));
      },
    },
    doneMessage: (n) => t("bulkDeleteDone").replace("{n}", String(n)),
    onSettled: () => {
      setBulkDeleting(false);
      setDeletingGroup(null);
      refresh();
    },
  });

  /** 预填价格:省掉几十上百个模型的手抄。目录报价优先,官方价目表补缺;只补缺失的,已填的一律不动(后端保证)。 */
  const [prefillOpen, setPrefillOpen] = React.useState(false);
  // 结果按连接各记一份、按跑的先后排:几个供应商挨个点下来(或「全部预填」一口气跑完),
  // 一句不带名字的「没有新建规则」说不清在说谁,后一家的结果也不该把前一家的冲掉。
  const [prefillResults, setPrefillResults] = React.useState<PrefillOutcome[]>([]);
  const [prefillingAll, setPrefillingAll] = React.useState(false);
  const recordPrefill = (outcome: PrefillOutcome) =>
    setPrefillResults((current) => [...current.filter((item) => item.profileId !== outcome.profileId), outcome]);
  const prefill = useMutation({
    mutationFn: prefillPricingRules,
    onSuccess: (result, profileId) => {
      recordPrefill({ profileId, result });
      refresh();
    },
    // 失败也记在那一家名下,不弹 toast:「全部预填」时一家没配密钥不该打断其余几家,
    // 也不该连弹一串提示。
    onError: (e: Error, profileId) => recordPrefill({ profileId, error: e.message }),
  });
  /** 一键全部:**挨个跑**,不并发 —— 每家都要现取一次目录,并发只会让慢的那家拖住所有人的超时;
   *  挨个跑还能让「正在跑哪一家」始终只有一行在转。 */
  const prefillAll = async () => {
    setPrefillingAll(true);
    setPrefillResults([]);
    try {
      for (const profile of prefillableProfiles) {
        await prefill.mutateAsync(profile.id).catch(() => undefined);
      }
    } finally {
      setPrefillingAll(false);
    }
  };
  const prefillBusy = prefill.isPending || prefillingAll;

  const scheduleSummary = useScheduleSummary();
  /** 加第一个时段时预选的时区:这家已有规则里用的那个(预填的 DeepSeek 规则是北京时间),否则本机时区。
   *  不在前端再抄一份「哪家用哪个时区」—— 价目表在后端,规则里已经带着。 */
  const vendorTimeZone = React.useMemo(() => {
    const vendor = selectedProfile?.vendor;
    const known = vendor ? ruleList.find((rule) => rule.provider === vendor && rule.time_zone) : undefined;
    return known?.time_zone || localTimeZone();
  }, [ruleList, selectedProfile?.vendor]);
  const capabilityLabel = (capability: string) => t(CAPABILITY_LABELS[capability] ?? "capChat");
  const unitLabel = (unit: string) => t(UNIT_LABELS[unit] ?? "pricingUnit_request");
  const browserLabels = {
    profileName: groupProfileName,
    modelName: (group: RuleGroup) => group.rules.find((rule) => rule.model_display_name)?.model_display_name || group.model,
    capabilityLabel,
    unitLabel,
    priceLabel: (rule: PricingRule) =>
      rule.resolution ? `${unitLabel(rule.billing_unit)} · ${resolutionLabel(rule.resolution)}` : unitLabel(rule.billing_unit),
    amount: (rule: PricingRule) => `${microsToAmount(rule.unit_amount_micros)} ${rule.currency}`,
    schedule: (rule: PricingRule) => scheduleSummary(rule.time_prices ?? [], rule.time_zone ?? ""),
  };
  const canSubmit = amountToMicros(form.unitAmount) >= 0 && form.capability && form.billingUnit && form.currency.trim();

  return (
    <AdminSection
      id="pricing"
      title={t("pricingRulesTitle")}
      description={
        <>
          {t("pricingRulesDesc")} {t("pricingRulesScope").replace("{workspace}", workspace.name)}
        </>
      }
      actions={
        <div className="flex items-center gap-1.5">
          <BulkSelectTrigger size="default" active={bulk.selectMode} onEnter={bulk.enter} disabled={selectableGroups.length === 0} />
          <Hint label={t("pricingPrefillHint")}>
            <Button
              variant="outline"
              onClick={() => {
                setPrefillResults([]);
                setPrefillOpen(true);
              }}
            >
              <Sparkles size={13} /> {t("pricingPrefill")}
            </Button>
          </Hint>
          <Button variant="outline" onClick={openCreate}>
            <Plus size={13} /> {t("pricingRuleAdd")}
          </Button>
        </div>
      }
    >
      <ModalShell
        open={prefillOpen}
        onOpenChange={setPrefillOpen}
        title={t("pricingPrefill")}
        className="w-[560px] max-w-[calc(100vw-24px)]"
        footer={
          <>
            <Button variant="outline" size="sm" onClick={() => setPrefillOpen(false)}>{t("close")}</Button>
            <Button
              size="sm"
              loading={prefillingAll}
              disabled={prefillBusy || prefillableProfiles.length === 0}
              onClick={() => void prefillAll()}
            >
              <Sparkles size={13} /> {t("pricingPrefillAll")}
            </Button>
          </>
        }
      >
        {/* 一家一行:名字在左、这一家自己的「预填」在右、结果就写在这一行底下。此前是一列通栏的
            按钮、结果另起一块堆在最下面 —— 点完要自己对着名字去找是哪一行的结果。 */}
        <div className="grid gap-3">
          <p className="m-0 text-ui-sm leading-[1.5] text-muted-foreground">{t("pricingPrefillHint")}</p>
          <ul className="m-0 grid list-none divide-y divide-divider rounded-lg border border-border p-0">
            {prefillableProfiles.map((profile) => {
              const outcome = prefillResults.find((one) => one.profileId === profile.id);
              const running = prefill.isPending && prefill.variables === profile.id;
              return (
                <li key={profile.id} className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-3 gap-y-1 px-3 py-2.5">
                  <div className="grid min-w-0 gap-0.5">
                    <Truncate className="text-ui-sm font-medium">{profile.name}</Truncate>
                    <Truncate as="small" className="text-ui-xs text-muted-foreground">{profile.vendor}</Truncate>
                  </div>
                  <Button
                    variant="outline"
                    size="sm"
                    // **只转点的那一行。** 此前所有行共用一个 isPending,点一家,整列一起转圈变灰。
                    loading={running}
                    disabled={prefillBusy && !running}
                    aria-label={`${outcome ? t("pricingPrefillAgain") : t("pricingPrefillOne")}: ${profile.name}`}
                    onClick={() => prefill.mutate(profile.id)}
                  >
                    {outcome ? t("pricingPrefillAgain") : t("pricingPrefillOne")}
                  </Button>
                  {outcome && (
                    <div className="col-span-2 text-ui-xs leading-[1.5] text-foreground">
                      {outcome.error !== undefined ? (
                        <span className="text-destructive">{outcome.error}</span>
                      ) : (
                        <PrefillSummary result={outcome.result} />
                      )}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      </ModalShell>
      <ModalShell
        open={adding || editing !== null}
        onOpenChange={(next) => !next && closeModal()}
        title={editing ? t("pricingRuleEdit") : t("pricingRuleAdd")}
        // 表单里有「计费单位 / 单价 / 币种」一排和分时段价格的时段卡片,默认 360px 装不下:
        // 钟点被截成「09…」、单位被截成「CNY / 百万输入…」。宽度写法和插件市场那一类弹窗一致。
        className="w-[600px] max-w-[calc(100vw-24px)]"
        footer={
          <>
            {editing && (
              <Button
                variant="ghost"
                size="sm"
                className="mr-auto text-destructive hover:text-destructive"
                onClick={() => {
                  const rule = editing;
                  closeModal();
                  setDeleting(rule);
                }}
              >
                <Trash2 size={13} /> {t("pricingRuleDeleteOne")}
              </Button>
            )}
            <Button variant="outline" size="sm" onClick={closeModal}>{t("cancel")}</Button>
            <Button type="submit" form={pricingFormId} size="sm" disabled={!canSubmit} loading={create.isPending || update.isPending}>
              {editing ? t("save") : t("pricingRuleAdd")}
            </Button>
          </>
        }
      >
        <form
          id={pricingFormId}
          // 字段一律用 DIALOG_FIELD:此前是整个 <label> 带 font-semibold,里面的下拉、输入框、备注
          // 全都继承成粗体 —— 该加粗的只有字段标题那一行。
          // 按**弹窗自己的宽度**排(容器查询),不按窗口:宽时并排两列、单位单价币种一行;窄了逐个叠起来。
          className="@container/pricing-form grid gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            if (!canSubmit) return;
            if (editing) update.mutate();
            else create.mutate();
          }}
        >
          <div className="grid gap-3 @min-[480px]/pricing-form:grid-cols-2">
          <label className={DIALOG_FIELD}>
            <span>{t("pricingCapability")}</span>
            <Select value={form.capability} onValueChange={(value) => setForm((current) => ({ ...current, capability: value }))}>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {allCapabilities.map((capability) => (
                  <SelectItem key={capability} value={capability}>
                    {capabilityLabel(capability)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </label>
          <label className={DIALOG_FIELD}>
            <span>{t("pricingProviderProfile")}</span>
            <OptionPicker
              value={form.providerProfileId}
              onChange={(value) =>
                setForm((current) => ({ ...current, providerProfileId: value, model: current.model }))
              }
              options={[
                { value: ANY_PROFILE, label: t("pricingAnyProvider") },
                ...visibleProfiles.map((profile) => ({
                  value: profile.id,
                  label: `${profile.name} · ${profile.vendor}`,
                  keywords: [profile.vendor],
                })),
              ]}
            />
          </label>
          </div>
          <div className="grid gap-3 @min-[480px]/pricing-form:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
            <label className={DIALOG_FIELD}>
              <span>{t("pricingModel")}</span>
              <Input
                value={form.model}
                placeholder={t("pricingModelPlaceholder")}
                onChange={(event) => setForm((current) => ({ ...current, model: event.target.value }))}
              />
            </label>
            <label className={DIALOG_FIELD}>
              <span>{t("pricingResolution")}</span>
              <Input
                value={form.resolution}
                maxLength={16}
                placeholder={t("pricingResolutionPlaceholder")}
                onChange={(event) => setForm((current) => ({ ...current, resolution: event.target.value }))}
              />
            </label>
            {/* 分辨率分档只在生视频上常见:别的能力不摆这句说明,填了分辨率的照样摆出来。 */}
            {(form.capability === "video" || form.resolution.trim()) && (
              <p className="m-0 text-ui-xs leading-[1.4] text-muted-foreground @min-[480px]/pricing-form:col-span-2">{t("pricingResolutionHint")}</p>
            )}
          </div>
          <div className="grid gap-3 @min-[480px]/pricing-form:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_7rem]">
            <label className={DIALOG_FIELD}>
              <span>{t("pricingBillingUnit")}</span>
              <Select value={form.billingUnit} onValueChange={(value) => setForm((current) => ({ ...current, billingUnit: value }))}>
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {BILLING_UNITS.map((unit) => (
                    <SelectItem key={unit} value={unit}>
                      {unitLabel(unit)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </label>
            <label className={DIALOG_FIELD}>
              <span>{t("pricingUnitAmount")}</span>
              <Input
                type="number"
                min="0"
                step="0.000001"
                value={form.unitAmount}
                placeholder="0.000000"
                onChange={(event) => setForm((current) => ({ ...current, unitAmount: event.target.value }))}
              />
            </label>
            <label className={DIALOG_FIELD}>
              <span>{t("pricingCurrency")}</span>
              <Input
                value={form.currency}
                maxLength={8}
                onChange={(event) => setForm((current) => ({ ...current, currency: event.target.value.toUpperCase() }))}
              />
            </label>
          </div>
          <TimePricesEditor
            windows={form.timeWindows}
            timeZone={form.timeZone}
            defaultTimeZone={vendorTimeZone}
            baseAmount={form.unitAmount}
            unitHint={`${form.currency.trim().toUpperCase() || "USD"} / ${unitLabel(form.billingUnit)}`}
            onChange={({ windows, timeZone }) => setForm((current) => ({ ...current, timeWindows: windows, timeZone }))}
          />
          <label className={DIALOG_FIELD}>
            <span>{t("pricingNotes")}</span>
            <Textarea
              rows={3}
              value={form.notes}
              placeholder={t("pricingNotesPlaceholder")}
              onChange={(event) => setForm((current) => ({ ...current, notes: event.target.value }))}
            />
          </label>
        </form>
      </ModalShell>

      <ConfirmDialog
        open={deleting !== null}
        title={t("pricingRuleDeleteTitle")}
        body={deleting ? `${capabilityLabel(deleting.capability)} · ${profileLabel(deleting.provider_profile_id, deleting.provider)} · ${deleting.model_display_name || deleting.model || t("pricingAnyModel")} · ${formatRuleAmount(deleting, browserLabels.priceLabel(deleting))}` : undefined}
        confirmLabel={t("delete")}
        onCancel={() => setDeleting(null)}
        pending={remove.isPending}
        onConfirm={() => deleting && remove.mutate(deleting.id)}
      />
      <ConfirmDialog
        open={bulkDeleting}
        title={t("bulkDeleteConfirm").replace("{n}", String(bulk.count))}
        body={t("pricingBulkDeleteBody").replace("{n}", String(bulk.count)).replace("{rules}", String(selectedRuleIds().length))}
        onCancel={() => setBulkDeleting(false)}
        pending={removeMany.isPending}
        onConfirm={() => removeMany.mutate({ ids: selectedRuleIds() })}
      />
      <ConfirmDialog
        open={deletingGroup !== null}
        title={t("pricingDeleteGroupTitle")
          .replace("{model}", deletingGroup ? browserLabels.modelName(deletingGroup) : t("pricingAnyModel"))
          .replace("{n}", String(deletingGroup?.rules.length ?? 0))}
        body={deletingGroup ? `${capabilityLabel(deletingGroup.capability)} · ${groupProfileName(deletingGroup)}` : undefined}
        confirmLabel={t("delete")}
        onCancel={() => setDeletingGroup(null)}
        pending={removeMany.isPending}
        onConfirm={() => deletingGroup && removeMany.mutate({ ids: deletingGroup.rules.map((rule) => rule.id) })}
      />

      {rules.data && ruleList.length === 0 ? (
        <SettingsEmpty icon={<ReceiptText size={20} />} title={t("pricingRulesEmpty")} />
      ) : (
        <div className="grid min-w-0 gap-4">
          {bulk.selectMode && (
            <BulkActionBar active={bulk.selectMode} count={bulk.count} allSelected={bulk.allSelected()} onToggleAll={() => bulk.selectAll()} onExit={bulk.exit}>
              <Button variant="outline" size="sm" loading={removeMany.isPending} onClick={() => setBulkDeleting(true)}>
                <Trash2 size={12} /> {t("bulkDelete")}
              </Button>
            </BulkActionBar>
          )}
          <PricingRuleFilters
            groups={allGroups}
            filters={filters}
            onChange={setFilters}
            display={display}
            onDisplay={setDisplay}
            shown={groups.length}
            labels={browserLabels}
          />
          {groups.length === 0 ? (
            <SettingsEmpty icon={<SearchX size={20} />} title={t("pricingNoMatch")} />
          ) : (
            <PricingRuleGroups
              groups={groups}
              display={display}
              bulk={bulk}
              labels={browserLabels}
              onEdit={openEdit}
              onDelete={setDeleting}
              onDeleteGroup={setDeletingGroup}
            />
          )}
        </div>
      )}
    </AdminSection>
  );
}
