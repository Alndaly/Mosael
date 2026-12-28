import React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { ChevronDown, ExternalLink, KeyRound, ListChecks, LogIn, LogOut, MoreHorizontal, Pencil, Plug, Plus, Power, RotateCw, Trash2 } from "lucide-react";

import {
  createProviderProfile,
  deleteProviderProfile,
  listProviderProfiles,
  listProviderVendors,
  setProviderCredential,
  unlinkProviderOAuth,
  updateProviderProfile,
  type ProviderProfile,
  type VendorPreset,
} from "@/api/client";
import { providerKeys } from "@/api/queryKeys";
import { toast } from "sonner";
import { useI18n } from "@/app/preferences";
import { FailureCard } from "@/components/failure/FailureCard";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/ui/icon-button";
import { MenuContent, MenuItem } from "@/components/ui/menu";
import { Truncate } from "@/components/ui/truncate";
import { Form, FormControl, FormDescription, FormField, FormItem, FormLabel, FormMessage } from "@/components/ui/form";
import { OptionPicker } from "@/components/ui/option-picker";
import { Input } from "@/components/ui/input";
import { ConfirmDialog, ModalShell } from "@/components/app/modals";
import { ProviderOAuthDialog } from "@/features/settings/ProviderOAuthDialog";
import { Popover, PopoverClose, PopoverTrigger } from "@/components/ui/popover";
import { MOSAEL_CLOUD_VENDOR } from "@/api/domains/cloud";
import { MosaelCloudConnection } from "@/features/settings/MosaelCloudConnection";
import { ProviderModelList } from "@/features/settings/ProviderModelList";
import { ProviderHealth } from "@/features/settings/ProviderHealth";
import { providerKeyLink } from "@/features/settings/providerKeyLinks";
import { PROVIDER_FIX_ATTR, providerProblem, providerRowId } from "@/features/settings/providerProblem";
import { ProviderQuota } from "@/features/settings/ProviderQuota";
import { invalidateProviderDependents } from "@/features/settings/providerCaches";
import { SettingsBlock, SettingsGroup, SettingsListBlock, SettingsListItem } from "@/components/settings/settings-layout";
import { useBatchAction } from "@/lib/batchAction";
import { cn } from "@/lib/utils";
import { gotoRecord, OPEN_PLUGIN_IN_MARKET } from "@/lib/deepLink";
import { BulkActionBar, BulkCheckbox, BulkSelectTrigger } from "@/components/app/bulkSelection";
import { useMultiSelect } from "@/lib/useMultiSelect";

type ProfileForm = {
  vendor: string;
  name: string;
  /** Adapter-specific settings, keyed by the backend preset's field spec. */
  config: Record<string, string>;
};

const EMPTY: ProfileForm = { vendor: "", name: "", config: {} };

/** `default_model` 已不再是连接属性，只是创建时顺手加入的第一条模型记录。
 *  编辑连接时模型归下方 ProviderModelList 管，继续显示这个字段会让人以为它仍是默认模型。 */
function fieldsForMode(fields: VendorPreset["fields"], editing: boolean) {
  return (fields ?? []).filter((field) => !editing || field.storage !== "default_model");
}

/** 新建时留空沿用预设，编辑时清空必填项仍要报错。已保存的密钥留空表示不变。 */
function requiresInput(spec: NonNullable<VendorPreset["fields"]>[number], editing: boolean) {
  if (!spec.required) return false;
  return spec.secret ? !editing : editing || !spec.default?.trim();
}

/** 只提交所选供应商声明的字段。新建时空值使用服务端默认值，编辑时允许清空非密钥字段。 */
function cleanConfig(config: ProfileForm["config"], fields: VendorPreset["fields"], editing: boolean) {
  const cleaned: ProfileForm["config"] = {};
  for (const field of fieldsForMode(fields, editing)) {
    const value = config[field.key]?.trim() ?? "";
    if (value || (editing && !field.secret)) cleaned[field.key] = value;
  }
  return cleaned;
}

/** 溢出菜单里的一行。用 Popover 而不是 DropdownMenu:这个项目没有装后者,
 *  而 Popover 已经处理好了「Dialog 内外的 modal 差异」(见 components/ui/popover)。
 *  点完要关菜单:此前菜单一直挂着 —— 「选择」这种不开对话框的动作,菜单就明晃晃地挡在
 *  进入了选择模式的列表前面。 */
function ClosingMenuItem(props: React.ComponentProps<typeof MenuItem>) {
  return (
    <PopoverClose asChild>
      <MenuItem {...props} />
    </PopoverClose>
  );
}

export function ProviderProfilesSection({
  capability,
  title,
  description,
}: {
  capability?: string | null;
  title?: string;
  description?: string;
}) {
  const t = useI18n();
  const profileFormId = React.useId();
  const qc = useQueryClient();
  const [adding, setAdding] = React.useState(false);
  const [editing, setEditing] = React.useState<ProviderProfile | null>(null);
  const [removing, setRemoving] = React.useState<ProviderProfile | null>(null);
  // 连接归建它的那个人(见后端 db.models.ProviderProfile),而列表里只会出现自己的 ——
  // 所以这里**没有**按角色分档的必要了:能看到它就说明它是我的,我就改得动。
  // 此前这里按 is_deployment_admin 把连接字段设成只读,那是"连接属于部署"年代的写法,
  // 它让一个普通成员看得见自己的连接却改不了任何一个字段。

  const profiles = useQuery({
    queryKey: providerKeys.profiles(),
    queryFn: listProviderProfiles,
  });
  const vendors = useQuery({
    queryKey: providerKeys.vendors(),
    queryFn: listProviderVendors,
  });
  // 档案启停/新增/删除都会改变"某能力有哪些模型可选":默认模型的下拉、生成选择器都要跟着变。
  const refresh = () => invalidateProviderDependents(qc);

  const schema = React.useMemo(() => {
    return z
      .object({
        vendor: z.string().min(1, t("fieldRequired")),
        name: z.string().trim().min(1, t("fieldRequired")),
        // 可选字段留空时值是 undefined,z.string() 会在 superRefine 之前就报「expected string」;
        // .catch("") 把缺失/非串值归一成空串,可选字段才真能留空(必填仍由下方 superRefine 校验)。
        config: z.record(z.string(), z.string().catch("")),
      })
      .superRefine((data, ctx) => {
        const preset = (vendors.data ?? []).find((item) => item.vendor === data.vendor);
        for (const spec of fieldsForMode(preset?.fields, Boolean(editing))) {
          if (!requiresInput(spec, Boolean(editing))) continue;
          if ((data.config?.[spec.key] ?? "").trim()) continue;
          ctx.addIssue({ code: z.ZodIssueCode.custom, message: t("fieldRequired"), path: ["config", spec.key] });
        }
      });
  }, [editing, t, vendors.data]);
  const form = useForm<ProfileForm>({ resolver: zodResolver(schema), defaultValues: EMPTY });
  const vendor = form.watch("vendor");

  const vendorOptions = React.useMemo(() => {
    const items = vendors.data ?? [];
    return capability ? items.filter((item) => (item.capability_ids ?? []).includes(capability)) : items;
  }, [capability, vendors.data]);
  const inCapability = React.useMemo(() => {
    const items = profiles.data ?? [];
    return capability ? items.filter((profile) => (profile.capability_ids ?? []).includes(capability)) : items;
  }, [capability, profiles.data]);
  //: **插件提供的连接**(ComfyUI 这类,见 ADR 0020)不在这张可编辑的列表里:它的名字、地址、模型都跟着
  //: 插件实例走,在这里改了下次对齐就被冲掉(后端也拒)。单独列在下面,点过去是插件页。
  //: **「Mosael Cloud」那条**(ADR 0088)同样不在这张可编辑的列表里:登录 MosaelCloud 时建出来,名字、地址、钥匙都没有
  //: 可改的;它在列表顶上单独画(见 MosaelCloudConnection)。
  const cloudProfile = (profiles.data ?? []).find((profile) => profile.vendor === MOSAEL_CLOUD_VENDOR) ?? null;
  const cloudOffersCapability = Boolean(cloudProfile && inCapability.some((profile) => profile.id === cloudProfile.id));
  const visibleProfiles = React.useMemo(
    () => inCapability.filter((profile) => !profile.plugin_instance_id && profile.vendor !== MOSAEL_CLOUD_VENDOR),
    [inCapability],
  );
  const pluginProfiles = React.useMemo(() => inCapability.filter((profile) => profile.plugin_instance_id), [inCapability]);
  const initialVendor = vendorOptions[0]?.vendor ?? "";

  // 供应商常常共用 api_key 和 base_url 字段名。切换时保留连接名称，清除全部端点和凭据。
  const selectVendor = React.useCallback((next: string) => {
    if (next !== form.getValues("vendor")) {
      form.reset({ vendor: next, name: form.getValues("name"), config: {} });
    }
  }, [form]);

  React.useEffect(() => {
    if (!adding || editing || vendorOptions.some((item) => item.vendor === vendor)) return;
    selectVendor(initialVendor);
  }, [adding, editing, selectVendor, initialVendor, vendor, vendorOptions]);

  const closeModal = () => {
    setAdding(false);
    setEditing(null);
    form.reset({ ...EMPTY, vendor: initialVendor });
  };
  const openCreate = () => {
    setEditing(null);
    form.reset({ ...EMPTY, vendor: initialVendor });
    setAdding(true);
  };
  const openEdit = (profile: ProviderProfile) => {
    setAdding(false);
    setEditing(profile);
    // 密钥只存掩码,留空表示保持不变
    form.reset({
      vendor: profile.vendor,
      name: profile.name,
      // Secret fields come back only as "…abcd", so prefilling one would submit the mask as
      // the new value. Blank means "keep".
      config: Object.fromEntries(
        fieldsForMode(vendors.data?.find((item) => item.vendor === profile.vendor)?.fields, true).map((spec) => [
          spec.key,
          spec.secret ? "" : (profile.config ?? {})[spec.key] ?? "",
        ]),
      ),
    });
  };

  const create = useMutation({
    mutationFn: (values: ProfileForm) =>
      createProviderProfile({
        name: values.name.trim(),
        vendor: values.vendor,
        config: cleanConfig(values.config, vendorOptions.find((item) => item.vendor === values.vendor)?.fields, false),
      }),
    onSuccess: () => {
      closeModal();
      void refresh();
    },
  });
  /* 一个弹窗,两件事:**连接**(端点、名字 —— 部署的配置)和**我的密钥**(我自己的)。
     它们走不同的接口、要不同的权限,但对用户是同一件事「配好这个供应商」,所以不该是两个入口。
     密钥字段在这里被拆出来单独 PUT:普通成员改不了连接,但永远配得了自己的密钥。 */
  const update = useMutation({
    mutationFn: async ({ id, values }: { id: string; values: ProfileForm }) => {
      const specs = (vendors.data ?? []).find((v) => v.vendor === values.vendor)?.fields ?? [];
      const secretKeys = new Set(specs.filter((f) => f.secret).map((f) => f.key));
      const config = cleanConfig(values.config, specs, true);
      const secrets: Record<string, string> = {};
      for (const key of Object.keys(config)) {
        if (secretKeys.has(key)) {
          secrets[key] = config[key];
          delete config[key];
        }
      }
      const apiKeyField = specs.find((f) => f.secret && f.storage === "api_key")?.key;
      const apiKey = apiKeyField ? secrets[apiKeyField] : undefined;
      if (apiKeyField) delete secrets[apiKeyField];
      if (apiKey || Object.keys(secrets).length) {
        await setProviderCredential(id, { api_key: apiKey ?? null, secrets });
      }
      await updateProviderProfile(id, { name: values.name.trim(), config });
    },
    onSuccess: () => {
      closeModal();
      void refresh();
    },
    onError: (error: Error) => toast.error(error.message),
  });
  const submit = form.handleSubmit((values) => {
    if (editing) update.mutate({ id: editing.id, values });
    else if (vendorOptions.some((item) => item.vendor === values.vendor)) create.mutate(values);
  });
  const toggle = useMutation({
    mutationFn: (profile: ProviderProfile) =>
      updateProviderProfile(profile.id, { enabled: !profile.enabled }),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: deleteProviderProfile,
    onSuccess: () => {
      refresh();
      setRemoving(null);
    },
  });

  /* 批量:同一批临时试的端点、或换供应商后要整体停掉的一组,逐个点开关会点很久。
     **删除仍然要过确认**——删连接会连带它的模型行和指向它的能力默认,不是可以顺手做的事。 */
  const bulk = useMultiSelect(visibleProfiles, (profile) => profile.id);
  const [bulkDeleting, setBulkDeleting] = React.useState(false);
  //: 此前这两个把失败吞了(勾选照样清掉,像是全成了);现在失败的留在勾选里并说出来(见 lib/batchAction)。
  const bulkPatch = useBatchAction<boolean>({
    run: (id, enabled) => updateProviderProfile(id, { enabled }),
    selection: bulk,
    onSettled: () => void refresh(),
  });
  const bulkRemove = useBatchAction({
    run: deleteProviderProfile,
    selection: bulk,
    onSettled: () => {
      setBulkDeleting(false);
      void refresh();
    },
  });
  const bulkBusy = bulkPatch.isPending || bulkRemove.isPending;

  /** 正在授权的档案。订阅计划没有可填的 Key,授权是它唯一的"配置"动作。 */
  const [authing, setAuthing] = React.useState<ProviderProfile | null>(null);
  const [expanded, setExpanded] = React.useState<Set<string>>(new Set());
  /** 溢出菜单发给模型列表的动作(添加模型 / 进入选择)。
      数据与弹窗都在列表那层,菜单只发信号;`at` 让连点两次同一个动作也能再来一遍。 */
  const [listAction, setListAction] = React.useState<{ kind: "add" | "bulk"; profileId: string; at: number } | null>(null);
  const fireListAction = (profile: ProviderProfile, kind: "add" | "bulk") => {
    /* 动作落在展开区里 —— 列表没展开时先展开,弹窗/选择模式才有处可去。 */
    setExpanded((prev) => new Set(prev).add(profile.id));
    setListAction({ kind, profileId: profile.id, at: Date.now() });
  };
  const logout = useMutation({
    mutationFn: unlinkProviderOAuth,
    onSuccess: refresh,
  });
  const isOauth = (profile: ProviderProfile) => profile.auth_type === "oauth";

  const vendorLabel = (value: string) => (vendors.data ?? []).find((item) => item.vendor === value)?.label ?? value;
  const preset = (vendors.data ?? []).find((item) => item.vendor === vendor) ?? null;
  // 仅在对话设置中解释原生模型在智能体、画板和工作流之外的可用性限制。
  const showNativeChatHint = preset?.native_chat && (!capability || capability === "chat");
  const keyLink = providerKeyLink(vendor);

  return (
    <SettingsGroup
      title={title ?? t("providerAccountsTitle")}
      description={description ?? t("providerAccountsDesc")}
      actions={
        <div className="flex items-center gap-1.5">
          <BulkSelectTrigger size="sm" active={bulk.selectMode} onEnter={bulk.enter} disabled={visibleProfiles.length === 0} />
          <Button variant="outline" size="sm" onClick={openCreate}>
            <Plus size={13} /> {t("providerAdd")}
          </Button>
        </div>
      }
    >
      <ModalShell
        open={adding || editing !== null}
        onOpenChange={(next) => !next && closeModal()}
        title={editing ? t("providerEdit") : t("providerAdd")}
        footer={
          <>
            <Button variant="outline" size="sm" onClick={closeModal}>{t("cancel")}</Button>
            <Button type="submit" form={profileFormId} size="sm" disabled={!editing && !preset} loading={editing ? update.isPending : create.isPending}>
              {editing ? t("save") : <><Plus size={13} /> {t("providerAdd")}</>}
            </Button>
          </>
        }
      >
        <Form {...form}>
          <form id={profileFormId} className="grid gap-3" onSubmit={submit} noValidate>
            <FormField
              control={form.control}
              name="vendor"
              render={({ field }) => (
                <FormItem className="gap-1">
                  <FormLabel className="leading-[1.4]">{t("providerVendorLabel")}</FormLabel>
                  {editing ? (
                    // 供应商类型是解析主键、编辑时不可改;只读显示,避免非预设 vendor 的空下拉
                    <FormControl>
                      <Input value={vendorLabel(field.value)} disabled readOnly />
                    </FormControl>
                  ) : (
                    <FormControl>
                      <OptionPicker
                        value={field.value}
                        onChange={selectVendor}
                        disabled={!vendorOptions.length}
                        placeholder={vendors.isPending ? t("connecting") : t("providerVendorLabel")}
                        searchPlaceholder={t("providerVendorSearch")}
                        options={vendorOptions.map((item) => ({
                          value: item.vendor,
                          label: item.label,
                          keywords: [item.vendor, item.base_url, item.default_model].filter(Boolean),
                        }))}
                      />
                    </FormControl>
                  )}
                  {!editing && vendors.isError && (
                    <div role="alert">
                      <FailureCard
                        title={t("providerVendorsLoadFailed")}
                        summary={vendors.error instanceof Error ? vendors.error.message : undefined}
                        actions={
                          <Button size="sm" variant="outline" onClick={() => void vendors.refetch()}>
                            <RotateCw size={12} /> {t("retry")}
                          </Button>
                        }
                      />
                    </div>
                  )}
                  {!editing && vendors.isSuccess && !vendorOptions.length && (
                    <FormDescription>{t("providerVendorsEmpty")}</FormDescription>
                  )}
                  {(preset?.capabilities || showNativeChatHint) && (
                    <FormDescription className="grid gap-1 leading-[1.4]">
                      {preset?.capabilities && <span>{preset.capabilities}</span>}
                      {showNativeChatHint && <span>{t("providerNativeChatHint")}</span>}
                    </FormDescription>
                  )}
                </FormItem>
              )}
            />
            <FormField
              control={form.control}
              name="name"
              render={({ field }) => (
                <FormItem className="gap-1">
                  <FormLabel className="leading-[1.4]">{t("providerNameLabel")}</FormLabel>
                  <FormControl>
                    <Input placeholder={t("providerName")} {...field} />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
            {preset?.auth?.includes("oauth") && (preset?.fields ?? []).length === 0 && (
              <p className="m-0 rounded-md border border-border bg-panel p-2 text-ui-xs leading-[1.5] text-muted-foreground">
                {t("providerOauthHint")}
                {!editing && ` ${t("providerOauthSaveFirst")}`}
              </p>
            )}
            {fieldsForMode(preset?.fields, Boolean(editing)).map((spec) => (
              <FormField
                key={`${vendor}:${spec.key}`}
                control={form.control}
                name={`config.${spec.key}` as const}
                render={({ field }) => (
                  <FormItem className="gap-1">
                    <div className="flex items-center gap-2">
                      <FormLabel className="leading-[1.4]">
                        {spec.storage === "api_key" && !spec.required ? t("providerOptionalApiKey") : spec.label}
                      </FormLabel>
                      {spec.storage === "api_key" && keyLink && (
                        <a className="ml-auto inline-flex shrink-0 items-center gap-1 text-ui-xs font-medium text-primary no-underline hover:underline" href={keyLink.url} target="_blank" rel="noreferrer noopener">
                          {t(keyLink.label)}
                          <ExternalLink size={11} />
                        </a>
                      )}
                    </div>
                    <FormControl>
                      <Input
                        type={spec.secret ? "password" : "text"}
                        aria-required={requiresInput(spec, Boolean(editing))}
                        placeholder={spec.secret && editing ? t("providerKeyKeepPlaceholder") : spec.default || ""}
                        {...field}
                        value={field.value ?? ""}
                      />
                    </FormControl>
                    {(spec.hint || spec.default) && (
                      <FormDescription>
                        {spec.hint || t("providerFieldDefault").replace("{value}", spec.default)}
                      </FormDescription>
                    )}
                    <FormMessage />
                  </FormItem>
                )}
              />
            ))}
            {/* 「支持能力」这一栏已经删掉。它编辑的是 ProviderProfile.capability_ids —— 那个字段在
                供应商⇄模型重构里就没了(能力挂在模型行上:同一个端点既可能有对话模型也可能有生图
                模型,挂在连接上就只能二选一)。更新路由一直显式忽略它,于是这一栏勾了、存了、
                什么都没发生。能力现在在每个模型/工作流自己的设置弹窗里改。 */}
          </form>
        </Form>
      </ModalShell>

      <ConfirmDialog
        open={removing !== null}
        title={t("providerDeleteConnection")}
        body={t("providerDeleteConnectionBody")
          .replace("{name}", removing?.name ?? "")
          .replace("{caps}", (removing?.capability_ids ?? []).map((id) => t(`capability_${id}` as never)).join(t("listSeparator")) || "—")}
        onCancel={() => setRemoving(null)}
        pending={remove.isPending}
        onConfirm={() => {
          if (removing) remove.mutate(removing.id);
        }}
      />
      <ConfirmDialog
        open={bulkDeleting}
        title={t("bulkDeleteConfirm").replace("{n}", String(bulk.count))}
        body={t("bulkDeleteConfirmBody").replace("{n}", String(bulk.count))}
        onCancel={() => setBulkDeleting(false)}
        pending={bulkRemove.isPending}
        onConfirm={() => bulkRemove.mutate({ ids: [...bulk.selectedIds] })}
      />

      {/* 官方中转排在最前:它不用填密钥,登录 MosaelCloud 就有(ADR 0088)。 */}
      <MosaelCloudConnection profile={cloudProfile} offersCapability={cloudOffersCapability} />

      {profiles.isSuccess && visibleProfiles.length > 0 ? (
        <SettingsListBlock
          toolbar={bulk.selectMode ? (
            <BulkActionBar active={bulk.selectMode} count={bulk.count} allSelected={bulk.allSelected()} onToggleAll={() => bulk.selectAll()} onExit={bulk.exit}>
              <Button variant="outline" size="sm" disabled={bulkBusy} loading={bulkPatch.isPending && bulkPatch.variables.extra === true} onClick={() => bulkPatch.mutate({ ids: [...bulk.selectedIds], extra: true })}>
                {t("bulkEnable")}
              </Button>
              <Button variant="outline" size="sm" disabled={bulkBusy} loading={bulkPatch.isPending && bulkPatch.variables.extra === false} onClick={() => bulkPatch.mutate({ ids: [...bulk.selectedIds], extra: false })}>
                {t("bulkDisable")}
              </Button>
              <Button variant="outline" size="sm" disabled={bulkBusy} onClick={() => setBulkDeleting(true)}>
                <Trash2 size={12} /> {t("bulkDelete")}
              </Button>
            </BulkActionBar>
          ) : undefined}
        >
          {visibleProfiles.map((profile) => (
            <SettingsListItem
                className={cn(
                  //: 连接表用紧凑密度:这里是在扫一排连接,不是读一段表单。
                  "grid items-center gap-2",
                  /* 右端只有**一列**。此前「已停用」徽标自己占一列,而它只在停用时渲染 ——
                     启用的行少一个子元素,末列空着,gap 却照算,于是那些行的图标比停用的行
                     往左错开一格。条件出现的东西不能自己占一条网格轨道。 */
                  bulk.selectMode ? "grid-cols-[auto_28px_minmax(0,1fr)_auto]" : "grid-cols-[28px_minmax(0,1fr)_auto]",
                  !profile.enabled && "opacity-55",
                  bulk.isSelected(profile.id) && "rounded-md bg-[color-mix(in_srgb,var(--primary)_7%,transparent)] opacity-100",
                )}
                key={profile.id}
                id={providerRowId(profile.id)}
                compact
              >
              {bulk.selectMode && (
                <BulkCheckbox
                  checked={bulk.isSelected(profile.id)}
                  onToggle={(event) => bulk.toggle(profile.id, event)}
                  label={t("bulkSelectRow")}
                />
              )}
              <span className="grid h-7 w-7 place-items-center rounded-md bg-accent text-accent-foreground">
                <KeyRound size={13} />
              </span>
              <div className="min-w-0">
                <Truncate as="strong" className="text-ui-md font-semibold">{profile.name}</Truncate>
                <Truncate as="small" className="text-ui-xs text-muted-foreground">
                  {vendorLabel(profile.vendor)}
                  {isOauth(profile) ? (
                    <>
                      {" · "}
                      {profile.oauth_linked ? (
                        profile.oauth_expired ? (
                          // 走到这里说明后端已经替它刷过且没刷动(见 _auto_refresh_expired)——
                          // 单纯的"过期"不会到用户面前,所以这一行现在确实需要人来处理,
                          // 用警告色说出来。点它就是重新授权。
                          <FixLink onClick={() => setAuthing(profile)}>{t("providerOauthExpired")}</FixLink>
                        ) : (
                          t("providerOauthLinked")
                        )
                      ) : (
                        //: 「未授权」「未配置你的密钥」此前是纯文字,授权登录要点「更多」才找得到(体检 UM-23):直接点它。
                        <FixLink onClick={() => setAuthing(profile)}>{t("providerOauthUnlinked")}</FixLink>
                      )}
                    </>
                  ) : providerProblem(profile) !== "noKey" ? (
                    profile.key_hint ? ` · ${profile.key_hint}` : ""
                  ) : (
                    <> · <FixLink onClick={() => openEdit(profile)}>{t("providerNoKeyOfMine")}</FixLink></>
                  )}
                  {/*: 钥匙还在但解不开(主密钥换了/丢了):必须说出来 —— 否则用户只会看到密钥是空的,
                      以为是自己的密钥丢了,然后一遍遍重填。 */}
                  {profile.config_unreadable && (
                    <> · <FixLink onClick={() => openEdit(profile)}>{t("providerConfigUnreadable")}</FixLink></>
                  )}
                  {profile.base_url ? ` · ${profile.base_url}` : ""}
                  {/* 在线状态贴在地址后面:它说的正是"这个地址通不通"。 */}
                  <ProviderHealth profileId={profile.id} className="ml-1.5 align-middle" usable={providerProblem(profile) === null} />
                </Truncate>
              </div>
              <div className="flex items-center gap-2">
              {!profile.enabled && <Badge variant="outline">{t("providerDisabled")}</Badge>}
              <div className="flex items-center gap-1">
                {/* 常用的三个留在行内:展开模型、查额度、启停。授权/编辑/删除进溢出菜单 ——
                    订阅档案原本七个图标挤成一排,每个都同等分量,反而哪个都不显眼。 */}
                <IconButton
                  size="icon-sm"
                  label={t("modelListTitle")}
                  aria-expanded={expanded.has(profile.id)}
                  onClick={() =>
                    setExpanded((prev) => {
                      const next = new Set(prev);
                      if (next.has(profile.id)) next.delete(profile.id);
                      else next.add(profile.id);
                      return next;
                    })
                  }
                >
                  <ChevronDown size={13} className={cn("transition-transform", expanded.has(profile.id) && "rotate-180")} />
                </IconButton>
                {/* 只对真有额度接口的供应商出现。没有端点的不摆这个钮 —— 亮着却只能回一句
                    "不支持",等于摆了个做不到的操作。 */}
                {profile.oauth_linked && profile.quota_supported && <ProviderQuota profileId={profile.id} />}
                <IconButton
                  size="icon-sm"
                  loading={toggle.isPending && toggle.variables?.id === profile.id}
                  onClick={() => toggle.mutate(profile)}
                  label={profile.enabled ? t("providerDisable") : t("providerEnable")}
                >
                  <Power size={13} />
                </IconButton>
                <Popover>
                  <PopoverTrigger asChild>
                    <IconButton size="icon-sm" label={t("more")}>
                      <MoreHorizontal size={13} />
                    </IconButton>
                  </PopoverTrigger>
                  <MenuContent label={t("more")} align="end">
                    {/* 模型列表的动作收口在这里:行内不再各摆入口(列表底下的输入框、
                        右上角浮着的「选择」,都已撤掉)。参数组不在这里 —— 它的入口在
                        「参数按什么来」选择器里,绑定的地方才是需要它的地方。 */}
                    <ClosingMenuItem icon={<Plus />} label={t("modelAddEntry")} onClick={() => fireListAction(profile, "add")} />
                    <ClosingMenuItem icon={<ListChecks />} label={t("bulkSelect")} onClick={() => fireListAction(profile, "bulk")} />
                    {isOauth(profile) && (
                      <ClosingMenuItem
                        icon={<LogIn />}
                        label={profile.oauth_linked ? t("providerOauthRelogin") : t("providerOauthLogin")}
                        onClick={() => setAuthing(profile)}
                      />
                    )}
                    {isOauth(profile) && profile.oauth_linked && (
                      <ClosingMenuItem
                        icon={<LogOut />}
                        label={t("providerOauthLogout")}
                        onClick={() => logout.mutate(profile.id)}
                      />
                    )}
                    <ClosingMenuItem icon={<Pencil />} label={t("providerEdit")} onClick={() => openEdit(profile)} />
                    {/* 删的是**整条连接**,不是"从这个能力里移除" —— 一条连接可以同时供
                        对话与生图(能力在模型行上)。在能力分区里点「删除」很容易被读成后者,
                        所以这里点名它会连带什么消失,并且要过一次确认。 */}
                    <ClosingMenuItem
                      icon={<Trash2 />}
                      label={t("providerDeleteConnection")}
                      destructive
                      onClick={() => setRemoving(profile)}
                    />
                  </MenuContent>
                </Popover>
              </div>
              </div>
              {/* 展开区整行独占:模型行本身就是"名字 + 能力 + 开关 + 两个按钮",
                  挤进那一列会窄到读不出任何东西。 */}
              {expanded.has(profile.id) && (
                <div className="col-span-full border-t border-border pt-2">
                  <ProviderModelList
                    profileId={profile.id}
                    vendor={profile.vendor}
                    action={listAction?.profileId === profile.id ? listAction : null}
                    onActionDone={() => setListAction(null)}
                  />
                </div>
              )}
            </SettingsListItem>
          ))}
        </SettingsListBlock>
      ) : null}

      {/* 「没有」和「没问出来」是两回事:失败/在问/真的空,才占一块说明。
          **插件连接不算「没有」** —— 视频页只有 ComfyUI 时,这里曾经仍画一个空的
          SettingsBlock,它自己的 py-5 在两条连接之间留出一大块空白,看起来像上面那行
          展开了却没内容。插件存在或 Cloud 已提供该能力时,不画这一块。 */}
      {(profiles.isError ||
        profiles.isPending ||
        (profiles.isSuccess &&
          visibleProfiles.length === 0 &&
          pluginProfiles.length === 0 &&
          !cloudOffersCapability)) && (
        <SettingsBlock>
          {/* **「没有」和「没问出来」是两回事。** 空状态此前挂在 `profiles.data && …` 后面:
              请求失败(401、后端没起、网络断)时 data 是 undefined,那一行被短路掉,而外层容器
              照画 —— 于是失败长得和"空"一模一样,而"空"又长得像什么都没发生。用户看到的就是
              一条什么都没有的灰条,而他知道自己明明配过连接。 */}
          {profiles.isError && (
            <div role="alert">
              <FailureCard
                title={t("providerLoadFailed")}
                summary={profiles.error instanceof Error ? profiles.error.message : undefined}
                actions={
                  <Button size="sm" variant="outline" onClick={() => void profiles.refetch()}>
                    <RotateCw size={12} /> {t("retry")}
                  </Button>
                }
              />
            </div>
          )}
          {profiles.isPending && <p className="m-0 text-xs text-muted-foreground">{t("connecting")}</p>}
          {profiles.isSuccess && visibleProfiles.length === 0 && pluginProfiles.length === 0 && (
            <p className="m-0 text-xs text-muted-foreground">{capability ? t("providerNoCapabilityProfiles") : t("providerNoProfiles")}</p>
          )}
        </SettingsBlock>
      )}

      {pluginProfiles.length > 0 && (
        <SettingsListBlock>
          {pluginProfiles.map((profile) => (
            <SettingsListItem
              key={profile.id}
              compact
              className={cn("grid grid-cols-[28px_minmax(0,1fr)_auto] items-center gap-2", !profile.enabled && "opacity-55")}
            >
              <span className="grid h-7 w-7 place-items-center rounded-md bg-accent text-accent-foreground">
                <Plug size={13} />
              </span>
              <div className="min-w-0">
                <Truncate as="strong" className="text-ui-md font-semibold">{profile.name}</Truncate>
                <Truncate as="small" className="text-ui-xs text-muted-foreground">{t("providerManagedByPlugin")}</Truncate>
              </div>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => gotoRecord("/plugins", OPEN_PLUGIN_IN_MARKET, profile.plugin_package_id ?? "")}
              >
                {t("providerOpenPlugin")}
              </Button>
            </SettingsListItem>
          ))}
        </SettingsListBlock>
      )}

      {authing && (
        <ProviderOAuthDialog
          profileId={authing.id}
          profileName={authing.name}
          open
          onOpenChange={(next) => !next && setAuthing(null)}
        />
      )}
    </SettingsGroup>
  );
}

/** 连接那一行上「未授权」「未配置你的密钥」这类状态:用警告色写出来,点它就去修(授权 / 填密钥)。 */
function FixLink({ onClick, children }: { onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      {...{ [PROVIDER_FIX_ATTR]: "" }}
      className="cursor-pointer border-0 bg-transparent p-0 text-[length:inherit] text-destructive underline decoration-dotted underline-offset-2 hover:decoration-solid focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      onClick={(event) => {
        event.stopPropagation();
        onClick();
      }}
    >
      {children}
    </button>
  );
}
