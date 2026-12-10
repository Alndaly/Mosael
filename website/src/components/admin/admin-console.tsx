"use client";

import { useDeferredValue, useState, type ReactNode } from "react";
import { useIsFetching, useQueryClient } from "@tanstack/react-query";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, LabelList, XAxis, YAxis } from "recharts";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogClose, DialogContent as RadixDialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Separator } from "@/components/ui/separator";
import { Select, SelectContent, SelectItem as RadixSelectItem, SelectValue } from "@/components/ui/select";
import { Select as SelectPrimitive } from "radix-ui";
import { Sidebar, SidebarContent, SidebarFooter, SidebarGroup, SidebarGroupLabel, SidebarHeader, SidebarInset, SidebarMenu, SidebarMenuButton, SidebarMenuItem, SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar";
import { Switch } from "@/components/ui/switch";
import { Checkbox } from "@/components/ui/checkbox";
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart";
import { toast } from "sonner";
import { LocaleSwitch } from "@/components/locale-switch";
import { ThemeToggle } from "@/components/theme-toggle";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Activity, Ban, Boxes, Cable, ChevronDown, Copy, CreditCard, LayoutDashboard, LogOut, Menu, Megaphone, Plus, ScrollText, Server, Trash2, Users, UsersRound } from "lucide-react";
import { ComfyWorkflowsEditor, configFromDrafts, draftsFromConfig } from "@/components/admin/comfyui-workflows";
import { BroadcastsPanel, PrivateMessageDialog } from "@/components/admin/broadcasts";
import { UserGroupsPanel } from "@/components/admin/user-groups";
import { AdminCardsSkeleton, AdminOverviewSkeleton, AdminRowsSkeleton, AdminTableSkeleton } from "@/components/admin/skeletons";
import { AButton, AInput, Field } from "@/components/admin/controls";
import { reservationFromRows, rowsFromCapability, type ReservationRow } from "@/components/admin/model-reservation";
import type { Locale } from "@/i18n/config";
import type { Messages } from "@/i18n/messages";
import {
  adminInvalidation,
  useAdminAnalytics,
  useAdminAudit,
  useAdminChannels,
  useAdminGroups,
  useAdminIpBans,
  useAdminModels,
  useAdminOrders,
  useAdminOverview,
  useAdminPlans,
  useAdminPrices,
  useAdminProviderModels,
  useAdminProviders,
  useAdminUsage,
  useAdminUsageCalls,
  useAdminUsers,
} from "@/lib/admin-queries";
import { queryKeys } from "@/lib/queryKeys";
import { invalidateAfterSignOut } from "@/lib/query-invalidation";
import { cn } from "@/lib/utils";
import {
  CloudApiError,
  cloudAccount,
  cloudAdmin,
  type AdminAnalytics,
  type AdminAudit,
  type AdminChannel,
  type AdminIpBan,
  type AdminModel,
  type AdminImportModel,
  type AdminOrder,
  type AdminPlan,
  type AdminProvider,
  type AdminUpstreamModel,
  type AdminUsage,
  type AdminUsageCall,
  type AdminUser,
  type AdminUsersQuery,
  type CloudUser,
} from "@/lib/cloud";

function failureText(error: unknown, copy: Messages["admin"], locale: Locale): string {
  return error instanceof CloudApiError ? error.text(locale) : copy.error;
}

function date(value: string | null, locale: Locale): string {
  return value ? new Date(value).toLocaleDateString(locale === "zh" ? "zh-CN" : "en") : "—";
}

function dateTime(value: string | null | undefined, locale: Locale): string {
  return value ? new Date(value).toLocaleString(locale === "zh" ? "zh-CN" : "en", { dateStyle: "medium", timeStyle: "short" }) : "—";
}

function dateTimeSeconds(value: string | null | undefined, locale: Locale): string {
  return value ? new Date(value).toLocaleString(locale === "zh" ? "zh-CN" : "en", { dateStyle: "medium", timeStyle: "medium" }) : "—";
}

function money(cents: number | null): string {
  return cents === null ? "—" : `¥${(cents / 100).toFixed(2)}`;
}

function roleLabel(role: string, copy: Messages["admin"]): string {
  return role === "admin" ? copy.roleAdmin : copy.roleMember;
}

function modelReasonLabel(reason: string, copy: Messages["admin"]): string {
  if (reason === "disabled") return copy.reasonDisabled;
  if (reason === "missing_price") return copy.reasonMissingPrice;
  if (reason === "missing_channel") return copy.reasonMissingChannel;
  return reason;
}

function orderStatusLabel(status: string, copy: Messages["admin"]): string {
  if (status === "pending") return copy.statusPending;
  if (status === "paid") return copy.statusPaid;
  if (status === "closed") return copy.statusClosed;
  if (status === "under_review") return copy.statusUnderReview;
  return status;
}

function orderChannelLabel(channel: string, copy: Messages["admin"]): string {
  if (channel === "alipay") return copy.channelAlipay;
  if (channel === "wechat") return copy.channelWechat;
  return channel;
}

function protocolLabel(adapter: string, copy: Messages["admin"]): string {
  const labels: Record<string, string> = {
    openai: copy.protocolOpenai,
    openai_images: copy.adapterOpenaiImages,
    kling: copy.adapterKling,
    seedance: copy.adapterSeedance,
    comfyui: copy.adapterComfyui,
    wan: copy.adapterWan,
  };
  return labels[adapter] ?? adapter;
}

function priceText(components: Record<string, number>, copy: Messages["admin"]): string {
  return Object.entries(components)
    .map(([unit, value]) => `${value} ${copy.creditUnit}/${priceUnitLabel(unit, copy)}`)
    .join(" · ");
}

function periodLabel(period: AdminPlan["period"] | null | undefined, copy: Messages["admin"]): string {
  if (period === "quarter") return copy.quarter;
  if (period === "year") return copy.year;
  return copy.month;
}

function planCreditsText(plan: AdminPlan, copy: Messages["admin"]): string {
  const months = plan.period === "month" ? 1 : plan.period === "quarter" ? 3 : 12;
  if (months === 1) return `${plan.monthly_credits} · ${copy.month}`;
  return `${plan.monthly_credits} / ${copy.month} · ${copy.annualTotal.replace("{credits}", (plan.monthly_credits * months).toLocaleString())}`;
}

function channelCooling(channel: AdminChannel): boolean {
  return Boolean(channel.cooldown_until && new Date(channel.cooldown_until).getTime() > Date.now());
}

function modelKindLabel(model: AdminModel, copy: Messages["admin"]): string {
  if (model.interaction === "stream") return copy.interactionStream;
  const kind = model.capability.kind;
  if (kind === "video") return copy.kindVideo;
  if (kind === "audio") return copy.kindAudio;
  return copy.kindImage;
}

function CopyValue({ value, copy, className }: { value: string; copy: Messages["admin"]; className?: string }) {
  const copyValue = async () => {
    try {
      await navigator.clipboard.writeText(value);
      toast.success(copy.copied);
    } catch {
      toast.error(copy.error);
    }
  };
  return (
    <span className={cn("inline-flex min-w-0 items-center gap-1", className)}>
      <span className="truncate" title={value}>{value}</span>
      <button type="button" className="shrink-0 rounded p-0.5 hover:bg-secondary hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring" aria-label={copy.copyId} title={copy.copyId} onClick={() => void copyValue()}>
        <Copy className="size-3" aria-hidden />
      </button>
    </span>
  );
}

function CopyIdIcon({ value, copy }: { value: string; copy: Messages["admin"] }) {
  const copyValue = async () => {
    try {
      await navigator.clipboard.writeText(value);
      toast.success(copy.copied);
    } catch {
      toast.error(copy.error);
    }
  };
  return (
    <button type="button" className="shrink-0 rounded p-0.5 text-muted-foreground hover:bg-secondary hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring" aria-label={copy.copyId} title={value} onClick={() => void copyValue()}>
      <Copy className="size-3" aria-hidden />
    </button>
  );
}

function Identifier({ value, copy, className }: { value: string; copy: Messages["admin"]; className?: string }) {
  const copyValue = async () => {
    try {
      await navigator.clipboard.writeText(value);
      toast.success(copy.copied);
    } catch {
      toast.error(copy.error);
    }
  };
  return (
    <span className={cn("inline-flex min-w-0 items-center gap-1 font-mono text-[10px] text-muted-foreground", className)}>
      <code className="truncate" title={value}>{value.length > 18 ? `${value.slice(0, 8)}…${value.slice(-4)}` : value}</code>
      <button type="button" className="shrink-0 rounded p-0.5 hover:bg-secondary hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring" aria-label={copy.copyId} title={copy.copyId} onClick={() => void copyValue()}>
        <Copy className="size-3" aria-hidden />
      </button>
    </span>
  );
}

function auditTargetLabel(target: string, copy: Messages["admin"]): string {
  const labels: Record<string, string> = {
    user: copy.targetUser,
    model: copy.targetModel,
    provider: copy.targetProvider,
    channel: copy.targetChannel,
    plan: copy.targetPlan,
  };
  return labels[target] ?? target;
}

function auditActionLabel(action: string, copy: Messages["admin"]): string {
  const labels: Record<string, string> = {
    "user.role": copy.auditUserRole,
    "user.account_kind": copy.auditUserAccountKind,
    "user.update": copy.auditUserUpdate,
    "user.delete": copy.auditUserDelete,
    "user.reset_password": copy.auditUserResetPassword,
    "user.credits": copy.auditUserCredits,
    "user.credits_adjust": copy.auditUserCreditsAdjust,
    "user.ban": copy.auditUserBan,
    "user.unban": copy.auditUserUnban,
    "user.subscribe": copy.auditUserSubscribe,
    "user.cancel_subscription": copy.auditUserCancelSubscription,
    "model.create": copy.auditModelCreate,
    "model.update": copy.auditModelUpdate,
    "model.delete": copy.auditModelDelete,
    "model.price": copy.auditModelPrice,
    "provider.create": copy.auditProviderCreate,
    "provider.update": copy.auditProviderUpdate,
    "provider.delete": copy.auditProviderDelete,
    "provider.model_rates": copy.auditProviderModelRates,
    "channel.create": copy.auditChannelCreate,
    "channel.update": copy.auditChannelUpdate,
    "channel.delete": copy.auditChannelDelete,
    "plan.create": copy.auditPlanCreate,
    "plan.update": copy.auditPlanUpdate,
    "plan.delete": copy.auditPlanDelete,
    "ip.ban": copy.auditIpBan,
    "ip.unban": copy.auditIpUnban,
  };
  return labels[action] ?? action;
}

/** 管理台的表单控件从 shadcn 标准形态直接起一份,不继承官网营销页的 h-12 / rounded-xl。 */
const adminControlClass =
  "h-9 w-full min-w-0 rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-xs outline-none transition-[color,box-shadow] placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:pointer-events-none disabled:cursor-not-allowed disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-destructive/20 dark:bg-input/30 dark:aria-invalid:border-destructive/50 dark:aria-invalid:ring-destructive/40";

function ASelectTrigger({ className, children, ...props }: React.ComponentProps<typeof SelectPrimitive.Trigger>) {
  return (
    <SelectPrimitive.Trigger
      data-slot="admin-select-trigger"
      {...props}
      className={cn(adminControlClass, "flex items-center justify-between gap-2 py-2 whitespace-nowrap [&>span]:line-clamp-1", className)}
    >
      {children}
      <SelectPrimitive.Icon asChild>
        <ChevronDown className="pointer-events-none size-4 text-muted-foreground" aria-hidden />
      </SelectPrimitive.Icon>
    </SelectPrimitive.Trigger>
  );
}

function ASelectContent({ className, ...props }: React.ComponentProps<typeof SelectContent>) {
  return <SelectContent {...props} className={cn("rounded-md border-border bg-popover shadow-md", className)} />;
}

function ASelectItem({ className, ...props }: React.ComponentProps<typeof RadixSelectItem>) {
  return <RadixSelectItem {...props} className={cn("rounded-sm py-1.5 pr-8 pl-2 text-sm focus:bg-accent focus:text-accent-foreground", className)} />;
}

function ADialogContent({ className, ...props }: React.ComponentProps<typeof RadixDialogContent>) {
  return <RadixDialogContent {...props} className={cn("gap-4 rounded-lg shadow-lg", className)} />;
}

function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="mt-4 grid min-h-[280px] place-items-center rounded-xl border border-dashed border-border px-6 py-10 text-center">
      <div className="grid max-w-sm gap-2">
        <span className="mx-auto grid size-10 place-items-center rounded-full bg-secondary text-muted-foreground">·</span>
        <p className="m-0 text-sm text-muted-foreground">{children}</p>
      </div>
    </div>
  );
}

function DeleteResourceDialog({ copy, title, description, busy, onClose, onConfirm }: {
  copy: Messages["admin"];
  title: string;
  description: string;
  busy: boolean;
  onClose: () => void;
  onConfirm: () => void;
}) {
  return (
    <AlertDialog open onOpenChange={(open) => { if (!open && !busy) onClose(); }}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription>{description}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={busy}>{copy.cancel}</AlertDialogCancel>
          <AlertDialogAction
            variant="destructive"
            disabled={busy}
            onClick={(event) => { event.preventDefault(); onConfirm(); }}
          >
            {busy ? copy.deleting : copy.confirmDelete}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

const ADMIN_TABS = ["overview", "users", "groups", "broadcasts", "providers", "models", "channels", "plans", "ip-bans", "operations", "audit"] as const;
type AdminTab = (typeof ADMIN_TABS)[number];

function readTab(value: string | null): AdminTab {
  return ADMIN_TABS.includes(value as AdminTab) ? (value as AdminTab) : "overview";
}

export function AdminConsole({ locale, copy, viewer }: { locale: Locale; copy: Messages["admin"]; viewer: CloudUser }) {
  const searchParams = useSearchParams();
  const pathname = usePathname();
  const router = useRouter();
  const tab = readTab(searchParams.get("tab"));
  const queryClient = useQueryClient();
  const overviewQuery = useAdminOverview();
  const [usersQueryParams, setUsersQueryParams] = useState<AdminUsersQuery>({
    q: "", page: 1, pageSize: 50, role: "", accountKind: "", official: "", banned: "",
  });
  const usersQuery = useAdminUsers(usersQueryParams);
  const modelsQuery = useAdminModels();
  const providersQuery = useAdminProviders();
  const channelsQuery = useAdminChannels();
  const plansQuery = useAdminPlans();
  const ipBansQuery = useAdminIpBans();
  const ordersQuery = useAdminOrders();
  const [usageDays, setUsageDays] = useState(7);
  const usageQuery = useAdminUsage(usageDays);
  const analyticsQuery = useAdminAnalytics(30);
  const auditQuery = useAdminAudit();
  const queries = [
    overviewQuery,
    usersQuery,
    modelsQuery,
    providersQuery,
    channelsQuery,
    plansQuery,
    ipBansQuery,
    ordersQuery,
    usageQuery,
    analyticsQuery,
    auditQuery,
  ];
  const fetching = useIsFetching({ queryKey: queryKeys.admin() }) > 0;
  const queryFailure = queries.find((query) => query.error)?.error;

  const invalidate = (...keys: readonly (readonly unknown[])[]) => {
    for (const queryKey of keys) void queryClient.invalidateQueries({ queryKey });
  };
  const refresh = () => invalidate(...adminInvalidation.all);
  const selectTab = (next: string) => {
    const target = readTab(next);
    if (target === tab) return;
    const params = new URLSearchParams(searchParams.toString());
    if (target === "overview") params.delete("tab");
    else params.set("tab", target);
    const query = params.toString();
    // 把「当前在哪一页」写进地址:刷新 / 回到这一页 / 分享链接都还停在同一个分区。
    router.replace(query ? `${pathname}?${query}` : pathname, { scroll: false });
  };

  const users = usersQuery.data?.users ?? [];
  const models = modelsQuery.data ?? [];
  const providers = providersQuery.data ?? [];
  const channels = channelsQuery.data ?? [];
  const plans = plansQuery.data ?? [];
  const ipBans = ipBansQuery.data ?? [];
  const orders = ordersQuery.data ?? [];
  const usage = usageQuery.data ?? null;
  const analytics = analyticsQuery.data ?? null;
  const audit = auditQuery.data ?? [];
  const overview = overviewQuery.data ?? null;
  const failure = queryFailure ? failureText(queryFailure, copy, locale) : "";
  const notifyFailure = (failure: unknown) => toast.error(failureText(failure, copy, locale));

  return (
    <SidebarProvider>
      <AdminSidebar tab={tab} onSelect={selectTab} copy={copy} locale={locale} viewer={viewer} />
      <SidebarInset>
        <div className="mx-auto max-w-[100rem] px-4 py-8 sm:px-6 lg:px-10">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div className="flex items-start gap-3">
              <SidebarTrigger aria-label={copy.title} className="mt-1"><Menu className="size-4" /></SidebarTrigger>
              <div>
                <p className="m-0 text-xs font-semibold tracking-[0.18em] text-muted-foreground uppercase">{copy.controlEyebrow}</p>
                <h1 className="mt-2 mb-0 font-display text-4xl font-semibold tracking-[-0.04em]">{copy.title}</h1>
                <p className="mt-2 mb-0 max-w-2xl text-sm leading-6 text-muted-foreground">{copy.lede}</p>
              </div>
            </div>
            <AButton variant="outline" onClick={refresh} loading={fetching}>{fetching ? copy.loading : copy.refresh}</AButton>
          </div>

          {failure && <div className="mt-5 rounded-xl border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">{failure}</div>}

          <div className="mt-8">
            {tab === "overview" && (overview ? (
              <div className="grid gap-3">
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  {[
                    [copy.users, overview.users],
                    [copy.admins, overview.admins],
                    [copy.subscriptions, overview.subscriptions],
                    [copy.models, overview.models],
                    [copy.providers, overview.providers],
                    [copy.channels, overview.channels],
                    [copy.orders, overview.orders],
                  ].map(([label, value]) => (
                    <Card key={String(label)} className="bg-card/60 ring-border">
                      <CardHeader><CardDescription>{label}</CardDescription><CardTitle className="text-3xl">{value}</CardTitle></CardHeader>
                    </Card>
                  ))}
                </div>
                {analytics ? (
                  <div className="grid gap-3 lg:grid-cols-2">
                    <CallsChart copy={copy} locale={locale} data={analytics} />
                    <SignupsChart copy={copy} locale={locale} data={analytics} />
                    <RevenueChart copy={copy} locale={locale} data={analytics} />
                    <ModelShareChart copy={copy} data={analytics} />
                  </div>
                ) : analyticsQuery.isPending ? <AdminCardsSkeleton count={4} /> : null}
              </div>
            ) : overviewQuery.isPending ? <AdminOverviewSkeleton /> : <Empty>{copy.noUsers}</Empty>)}
            {tab === "users" && (usersQuery.isPending ? <AdminTableSkeleton columns={7} /> : <UsersPanel copy={copy} locale={locale} viewerId={viewer.id} users={users} total={usersQuery.data?.total ?? 0} page={usersQueryParams.page} pageSize={usersQueryParams.pageSize} filters={usersQueryParams} onFilters={setUsersQueryParams} loading={usersQuery.isFetching} plans={plans} onChanged={() => invalidate(...adminInvalidation.user)} onFailure={notifyFailure} />)}
            {tab === "groups" && <UserGroupsPanel copy={copy} locale={locale} onFailure={notifyFailure} />}
            {tab === "broadcasts" && <BroadcastsPanel copy={copy} onFailure={notifyFailure} />}
            {tab === "models" && (modelsQuery.isPending ? <AdminTableSkeleton columns={5} /> : <ModelsPanel copy={copy} locale={locale} models={models} onChanged={() => invalidate(...adminInvalidation.model)} onFailure={notifyFailure} />)}
            {tab === "providers" && (providersQuery.isPending ? <AdminTableSkeleton columns={5} /> : <ProvidersPanel copy={copy} locale={locale} providers={providers} onChanged={() => invalidate(...adminInvalidation.provider)} onFailure={notifyFailure} />)}
            {tab === "channels" && (channelsQuery.isPending || modelsQuery.isPending || providersQuery.isPending ? <AdminTableSkeleton columns={5} /> : <ChannelsPanel copy={copy} models={models} providers={providers} channels={channels} onChanged={() => invalidate(...adminInvalidation.channel)} onFailure={notifyFailure} />)}
            {tab === "plans" && (plansQuery.isPending ? <AdminTableSkeleton columns={6} /> : <PlansPanel copy={copy} plans={plans} onChanged={() => invalidate(...adminInvalidation.plan)} onFailure={notifyFailure} />)}
            {tab === "ip-bans" && (ipBansQuery.isPending ? <AdminTableSkeleton columns={3} /> : <IpBansPanel copy={copy} bans={ipBans} onChanged={() => invalidate(...adminInvalidation.ip)} onFailure={notifyFailure} />)}
            {tab === "operations" && (ordersQuery.isPending || usageQuery.isPending ? <div className="grid gap-4"><AdminCardsSkeleton count={4} /><AdminTableSkeleton columns={6} /></div> : <OperationsPanel copy={copy} locale={locale} orders={orders} usage={usage} usageDays={usageDays} onUsageDaysChange={setUsageDays} providers={providers} models={models} />)}
            {tab === "audit" && (auditQuery.isPending ? <AdminTableSkeleton columns={4} /> : <AuditPanel copy={copy} locale={locale} audit={audit} />)}
          </div>
        </div>
      </SidebarInset>
    </SidebarProvider>
  );
}

function AdminSidebar({ tab, onSelect, copy, locale, viewer }: { tab: string; onSelect: (tab: string) => void; copy: Messages["admin"]; locale: Locale; viewer: CloudUser }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [signingOut, setSigningOut] = useState(false);
  const name = viewer.display_name?.trim() || viewer.handle?.trim() || viewer.email?.trim() || viewer.phone || copy.adminFallback;
  const initial = Array.from(name)[0]?.toUpperCase() ?? "A";
  // 管理台不继承公开站头；退出放在侧栏账号块下面，和 dashboard 保持同一个动作。
  const signOut = async () => {
    if (signingOut) return;
    setSigningOut(true);
    try {
      await cloudAccount.logout();
    } catch {
      // 本地没有状态要清，cookie 由服务端撤销。
    }
    await invalidateAfterSignOut(queryClient);
    router.push(`/${locale}/login`);
    router.refresh();
  };
  const items = [
    { id: "overview", label: copy.tabOverview, icon: LayoutDashboard },
    { id: "users", label: copy.tabUsers, icon: Users },
    { id: "groups", label: copy.tabGroups, icon: UsersRound },
    { id: "broadcasts", label: copy.tabBroadcasts, icon: Megaphone },
    { id: "providers", label: copy.tabProviders, icon: Server },
    { id: "models", label: copy.tabModels, icon: Boxes },
    { id: "channels", label: copy.tabChannels, icon: Cable },
    { id: "plans", label: copy.tabPlans, icon: CreditCard },
    { id: "ip-bans", label: copy.tabIpBans, icon: Ban },
    { id: "operations", label: copy.tabOperations, icon: Activity },
    { id: "audit", label: copy.tabAudit, icon: ScrollText },
  ];
  return (
    <Sidebar>
      <SidebarHeader>
        <div className="flex items-center gap-2">
          <span className="grid size-8 place-items-center rounded-lg bg-foreground text-sm font-bold text-background">M</span>
          <div className="grid gap-0.5">
            <strong className="text-sm font-semibold">MosaelCloud</strong>
            <span className="text-[11px] text-muted-foreground">{copy.sidebarSubtitle}</span>
          </div>
        </div>
      </SidebarHeader>
      <SidebarContent>
        <SidebarGroup>
          <SidebarGroupLabel>{copy.sidebarWorkspace}</SidebarGroupLabel>
          <SidebarMenu>
            {items.map(({ id, label, icon: Icon }) => (
              <SidebarMenuItem key={id}>
                <SidebarMenuButton isActive={tab === id} onClick={() => onSelect(id)}>
                  <Icon className="size-4" aria-hidden />
                  {label}
                </SidebarMenuButton>
              </SidebarMenuItem>
            ))}
          </SidebarMenu>
        </SidebarGroup>
      </SidebarContent>
      <SidebarFooter>
        <div className="mb-3 flex items-center gap-2.5">
          <Avatar>
            <AvatarFallback>{initial}</AvatarFallback>
          </Avatar>
          <div className="grid min-w-0 flex-1 gap-0.5">
            <strong className="truncate text-xs font-semibold">{name}</strong>
            <span className="truncate text-[11px] text-muted-foreground">{viewer.email || viewer.phone || viewer.id}</span>
          </div>
          <Badge variant="secondary">{roleLabel(viewer.role || "admin", copy)}</Badge>
        </div>
        <Separator className="mb-3" />
        <SidebarMenuButton
          type="button"
          className="mb-2 w-full justify-between text-muted-foreground hover:text-foreground"
          disabled={signingOut}
          aria-busy={signingOut}
          onClick={() => void signOut()}
        >
          <span className="truncate">{signingOut ? copy.signingOut : copy.signOut}</span>
          <LogOut className="size-4" aria-hidden />
        </SidebarMenuButton>
        <div className="flex items-center justify-between gap-2">
          <LocaleSwitch locale={locale} label={copy.language} />
          <ThemeToggle label={copy.theme} />
        </div>
      </SidebarFooter>
    </Sidebar>
  );
}

function UsersPanel({ copy, locale, viewerId, users, total, page, pageSize, filters, onFilters, loading, plans, onChanged, onFailure }: {
  copy: Messages["admin"];
  locale: Locale;
  viewerId: string;
  users: AdminUser[];
  total: number;
  page: number;
  pageSize: number;
  filters: AdminUsersQuery;
  onFilters: (next: AdminUsersQuery) => void;
  loading: boolean;
  plans: AdminPlan[];
  onChanged: () => void;
  onFailure: (failure: unknown) => void;
}) {
  const [query, setQuery] = useState(filters.q);
  const [selected, setSelected] = useState<AdminUser | null>(null);
  const [opening, setOpening] = useState("");
  const [banning, setBanning] = useState<AdminUser | null>(null);
  const [banReason, setBanReason] = useState("");
  const [deleting, setDeleting] = useState<AdminUser | null>(null);
  const [resetting, setResetting] = useState<AdminUser | null>(null);
  const [messaging, setMessaging] = useState<AdminUser | null>(null);
  const [temporary, setTemporary] = useState("");
  const [busy, setBusy] = useState("");
  const openUser = async (user: AdminUser) => {
    setOpening(user.id);
    try {
      setSelected((await cloudAdmin.user(user.id)).user);
    } catch (failure) {
      onFailure(failure);
    } finally {
      setOpening("");
    }
  };
  const applySearch = () => onFilters({ ...filters, q: query, page: 1 });
  const setFilter = (patch: Partial<AdminUsersQuery>) => onFilters({ ...filters, ...patch, page: 1 });
  const filterValue = (value: string) => value === "all" ? "" : value;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const visible = users;
  const unsuspend = async (user: AdminUser) => {
    setBusy(user.id);
    try { await cloudAdmin.unbanUser(user.id); onChanged(); }
    catch (failure) { onFailure(failure); } finally { setBusy(""); }
  };
  const suspend = async () => {
    if (!banning) return;
    setBusy(banning.id);
    try { await cloudAdmin.banUser(banning.id, banReason); setBanning(null); setBanReason(""); onChanged(); }
    catch (failure) { onFailure(failure); } finally { setBusy(""); }
  };
  const remove = async () => {
    if (!deleting) return;
    setBusy(deleting.id);
    try { await cloudAdmin.deleteUser(deleting.id); setDeleting(null); onChanged(); }
    catch (failure) { onFailure(failure); } finally { setBusy(""); }
  };
  const reset = async () => {
    if (!resetting) return;
    setBusy(resetting.id);
    try { setTemporary((await cloudAdmin.resetPassword(resetting.id)).temporary_password); onChanged(); }
    catch (failure) { onFailure(failure); } finally { setBusy(""); }
  };
  return (
    <>
      <Card className="bg-card/60 ring-border">
        <CardHeader className="flex w-full flex-col gap-3">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:items-center">
            <CardTitle>{copy.users}</CardTitle>
            <div className="flex min-w-0 flex-1 gap-2">
              <AInput value={query} onChange={(event) => setQuery(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") applySearch(); }} placeholder={copy.searchUsers} className="min-w-0 flex-1" />
              <AButton variant="outline" onClick={applySearch} loading={loading}>{copy.search}</AButton>
            </div>
          </div>
          <div className="grid w-full gap-2 sm:grid-cols-2 lg:grid-cols-4">
            <Select value={filters.role || "all"} onValueChange={(value) => setFilter({ role: filterValue(value) })}>
              <ASelectTrigger aria-label={copy.role} className="w-full"><SelectValue /></ASelectTrigger>
              <ASelectContent>
                <ASelectItem value="all">{copy.all}</ASelectItem>
                <ASelectItem value="member">{copy.roleMember}</ASelectItem>
                <ASelectItem value="admin">{copy.roleAdmin}</ASelectItem>
              </ASelectContent>
            </Select>
            <Select value={filters.accountKind || "all"} onValueChange={(value) => setFilter({ accountKind: filterValue(value) })}>
              <ASelectTrigger aria-label={copy.accountKind} className="w-full"><SelectValue /></ASelectTrigger>
              <ASelectContent>
                <ASelectItem value="all">{copy.all}</ASelectItem>
                <ASelectItem value="standard">{copy.standardAccount}</ASelectItem>
                <ASelectItem value="test">{copy.testAccount}</ASelectItem>
              </ASelectContent>
            </Select>
            <Select value={filters.official || "all"} onValueChange={(value) => setFilter({ official: filterValue(value) })}>
              <ASelectTrigger aria-label={copy.official} className="w-full"><SelectValue /></ASelectTrigger>
              <ASelectContent>
                <ASelectItem value="all">{copy.all}</ASelectItem>
                <ASelectItem value="true">{copy.official}</ASelectItem>
                <ASelectItem value="false">{copy.nonOfficial}</ASelectItem>
              </ASelectContent>
            </Select>
            <Select value={filters.banned || "all"} onValueChange={(value) => setFilter({ banned: filterValue(value) })}>
              <ASelectTrigger aria-label={copy.banned} className="w-full"><SelectValue /></ASelectTrigger>
              <ASelectContent>
                <ASelectItem value="all">{copy.all}</ASelectItem>
                <ASelectItem value="true">{copy.banned}</ASelectItem>
                <ASelectItem value="false">{copy.active}</ASelectItem>
              </ASelectContent>
            </Select>
          </div>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader><TableRow><TableHead>{copy.users}</TableHead><TableHead>{copy.role}</TableHead><TableHead>{copy.credits}</TableHead><TableHead>{copy.plan}</TableHead><TableHead>{copy.lastLogin}</TableHead><TableHead>{copy.createdAt}</TableHead><TableHead /></TableRow></TableHeader>
            <TableBody>
              {visible.map((user) => (
                <TableRow key={user.id}>
                  <TableCell><strong className="block font-medium">{user.display_name || user.handle || user.email || user.phone}</strong><span className="text-xs text-muted-foreground">{user.email || user.phone}</span></TableCell>
                  <TableCell><Badge variant={user.role === "admin" ? "default" : "secondary"}>{roleLabel(user.role, copy)}</Badge>{user.official && <Badge variant="outline" className="ml-1">{copy.official}</Badge>}{user.account_kind === "test" && <Badge variant="outline" className="ml-1">{copy.testAccount}</Badge>}{user.banned && <Badge variant="destructive" className="ml-1">{copy.banned}</Badge>}</TableCell>
                  <TableCell>{user.credits}</TableCell>
                  <TableCell>{user.subscription?.name || "—"}</TableCell>
                  <TableCell className="whitespace-nowrap text-xs text-muted-foreground">{user.last_login_at ? dateTime(user.last_login_at, locale) : copy.neverSignedIn}</TableCell>
                  <TableCell className="text-xs text-muted-foreground">{date(user.created_at, locale)}</TableCell>
                  <TableCell><div className="flex justify-end gap-2">
                    <AButton size="sm" variant="outline" onClick={() => void openUser(user)} loading={opening === user.id}>{copy.edit}</AButton>
                    <AButton size="sm" variant="outline" onClick={() => setMessaging(user)} disabled={Boolean(busy)}>{copy.privateMessage}</AButton>
                    {user.id !== viewerId && <AButton size="sm" variant="outline" onClick={() => { setResetting(user); setTemporary(""); }} disabled={Boolean(busy)}>{copy.resetPassword}</AButton>}
                    {!user.official && (
                      user.banned
                        ? <AButton size="sm" variant="outline" onClick={() => void unsuspend(user)} loading={busy === user.id}>{copy.unsuspend}</AButton>
                        : <AButton size="sm" variant="outline" onClick={() => { setBanning(user); setBanReason(user.ban_reason); }} disabled={Boolean(busy)}>{copy.suspend}</AButton>
                    )}
                    {!user.official && <AButton size="sm" variant="outline" className="text-destructive hover:text-destructive" onClick={() => setDeleting(user)} disabled={Boolean(busy)}>{copy.delete}</AButton>}
                  </div></TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {visible.length === 0 && <Empty>{copy.noUsers}</Empty>}
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
            <span className="text-xs text-muted-foreground">{copy.usersTotal.replace("{total}", String(total))} · {copy.pageOf.replace("{page}", String(page)).replace("{pages}", String(totalPages))}</span>
            <div className="flex gap-2">
              <AButton size="sm" variant="outline" disabled={page <= 1 || loading} onClick={() => onFilters({ ...filters, page: page - 1 })}>{copy.previousPage}</AButton>
              <AButton size="sm" variant="outline" disabled={page >= totalPages || loading} onClick={() => onFilters({ ...filters, page: page + 1 })}>{copy.nextPage}</AButton>
            </div>
          </div>
        </CardContent>
      </Card>
      {opening && (
        <Dialog open>
          <ADialogContent>
            <DialogHeader><DialogTitle>{copy.edit}</DialogTitle><DialogDescription>{copy.loading}</DialogDescription></DialogHeader>
            <AdminRowsSkeleton rows={6} />
          </ADialogContent>
        </Dialog>
      )}
      {selected && (
        <UserDialog
          key={selected.id}
          copy={copy}
          locale={locale}
          user={selected}
          plans={plans}
          onClose={() => setSelected(null)}
          onUser={(next) => { setSelected((previous) => previous ? { ...previous, ...next } : next); onChanged(); }}
          onFailure={onFailure}
        />
      )}
      {banning && (
        <Dialog open onOpenChange={(open) => { if (!open && !busy) setBanning(null); }}>
          <ADialogContent>
            <DialogHeader>
              <DialogTitle>{copy.suspend}</DialogTitle>
              <DialogDescription>{banning.email || banning.phone || banning.id}</DialogDescription>
            </DialogHeader>
            <p className="m-0 text-sm leading-6 text-muted-foreground">{copy.banConfirm}</p>
            <Field label={copy.banReason}><AInput value={banReason} onChange={(event) => setBanReason(event.target.value)} /></Field>
            <DialogFooter>
              <DialogClose asChild><AButton variant="ghost" disabled={Boolean(busy)}>{copy.cancel}</AButton></DialogClose>
              <AButton variant="destructive" onClick={() => void suspend()} loading={busy === banning.id} disabled={Boolean(busy)}>{copy.suspend}</AButton>
            </DialogFooter>
          </ADialogContent>
        </Dialog>
      )}
      {deleting && <DeleteResourceDialog copy={copy} title={copy.deleteUser} description={copy.deleteUserConfirm} busy={busy === deleting.id} onClose={() => { if (!busy) setDeleting(null); }} onConfirm={() => void remove()} />}
      {messaging && <PrivateMessageDialog copy={copy} user={messaging} onClose={() => setMessaging(null)} onFailure={onFailure} />}
      {resetting && (
        <Dialog open onOpenChange={(open) => { if (!open && !busy) { setResetting(null); setTemporary(""); } }}>
          <ADialogContent className="w-[min(30rem,calc(100vw-2rem))] gap-3">
            <DialogHeader>
              <DialogTitle>{temporary ? copy.temporaryPassword : copy.resetPassword}</DialogTitle>
              <DialogDescription>{resetting.email || resetting.phone || resetting.id}</DialogDescription>
            </DialogHeader>
            {temporary ? (
              <div className="grid gap-2">
                <div className="flex items-center gap-2 rounded-lg border border-border bg-muted/30 px-3 py-2.5">
                  <code className="min-w-0 flex-1 font-mono text-base tracking-wide [overflow-wrap:anywhere]">{temporary}</code>
                  <AButton size="sm" variant="outline" onClick={() => void navigator.clipboard.writeText(temporary).then(() => toast.success(copy.copied)).catch(() => toast.error(copy.error))}>{copy.copyPassword}</AButton>
                </div>
                <p className="m-0 text-xs leading-5 text-muted-foreground">{copy.temporaryPasswordHint}</p>
              </div>
            ) : <p className="m-0 text-sm leading-6 text-muted-foreground">{copy.resetConfirm}</p>}
            <DialogFooter>
              {temporary ? (
                <AButton onClick={() => { setResetting(null); setTemporary(""); }} disabled={Boolean(busy)}>{copy.close}</AButton>
              ) : (
                <>
                  <AButton variant="ghost" onClick={() => { setResetting(null); setTemporary(""); }} disabled={Boolean(busy)}>{copy.cancel}</AButton>
                  <AButton variant="destructive" onClick={() => void reset()} loading={busy === resetting.id} disabled={Boolean(busy)}>{copy.confirm}</AButton>
                </>
              )}
            </DialogFooter>
          </ADialogContent>
        </Dialog>
      )}
    </>
  );
}

function AccountFact({ label, value, mono = false }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="grid gap-1">
      <span className="text-xs text-muted-foreground">{label}</span>
      <span className={mono ? "font-mono text-xs [overflow-wrap:anywhere] text-foreground" : "text-sm text-foreground"}>{value}</span>
    </div>
  );
}

function UserDialog({ copy, locale, user, plans, onClose, onUser, onFailure }: {
  copy: Messages["admin"];
  locale: Locale;
  user: AdminUser;
  plans: AdminPlan[];
  onClose: () => void;
  onUser: (user: AdminUser) => void;
  onFailure: (failure: unknown) => void;
}) {
  const queryClient = useQueryClient();
  const groupsQuery = useAdminGroups();
  const [current, setCurrent] = useState(user);
  const [groupIds, setGroupIds] = useState<Set<string>>(new Set((user.groups ?? []).map((group) => group.id)));
  const [displayName, setDisplayName] = useState(user.display_name ?? "");
  const [handleValue, setHandleValue] = useState(user.handle ?? "");
  const [credits, setCredits] = useState("100");
  const [days, setDays] = useState("30");
  const [note, setNote] = useState("");
  const [adjustDelta, setAdjustDelta] = useState("");
  const [adjustDays, setAdjustDays] = useState("30");
  const [adjustNote, setAdjustNote] = useState("");
  const [plan, setPlan] = useState(plans[0]?.slug ?? "");
  const [confirmingRole, setConfirmingRole] = useState(false);
  const [confirmingKind, setConfirmingKind] = useState(false);
  const [confirmingCancelPlan, setConfirmingCancelPlan] = useState(false);
  const [busy, setBusy] = useState("");
  const update = (next: AdminUser) => {
    setCurrent((previous) => ({ ...previous, ...next }));
    onUser(next);
  };
  const saveProfile = async () => {
    setBusy("profile");
    try {
      const payload: { display_name?: string; handle?: string } = {};
      if (displayName.trim()) payload.display_name = displayName.trim();
      if (handleValue.trim()) payload.handle = handleValue.trim();
      update((await cloudAdmin.updateUser(current.id, payload)).user);
      toast.success(copy.saved);
    } catch (failure) { onFailure(failure); } finally { setBusy(""); }
  };
  const toggleGroup = (id: string, on: boolean) => {
    setGroupIds((previous) => {
      const next = new Set(previous);
      if (on) next.add(id); else next.delete(id);
      return next;
    });
  };
  const saveGroups = async () => {
    setBusy("groups");
    try {
      update((await cloudAdmin.setUserGroups(current.id, [...groupIds])).user);
      await queryClient.invalidateQueries({ queryKey: queryKeys.adminGroups() });
      toast.success(copy.saved);
    } catch (failure) { onFailure(failure); } finally { setBusy(""); }
  };
  const role = async () => {
    setBusy("role");
    try {
      update((await cloudAdmin.setRole(current.id, current.role === "admin" ? "member" : "admin")).user);
      setConfirmingRole(false);
    } catch (failure) { onFailure(failure); } finally { setBusy(""); }
  };
  const accountKind = async () => {
    setBusy("account-kind");
    try {
      update((await cloudAdmin.setAccountKind(current.id, current.account_kind === "test" ? "standard" : "test")).user);
      setConfirmingKind(false);
    } catch (failure) { onFailure(failure); } finally { setBusy(""); }
  };
  const revokeSessions = async () => {
    setBusy("sessions");
    try {
      await cloudAdmin.revokeSessions(current.id);
      update((await cloudAdmin.user(current.id)).user);
      toast.success(copy.saved);
    } catch (failure) { onFailure(failure); } finally { setBusy(""); }
  };
  const revokeDevices = async () => {
    setBusy("devices");
    try {
      await cloudAdmin.revokeDevices(current.id);
      update((await cloudAdmin.user(current.id)).user);
      toast.success(copy.saved);
    } catch (failure) { onFailure(failure); } finally { setBusy(""); }
  };
  const revokeDevice = async (deviceId: string) => {
    setBusy(`device:${deviceId}`);
    try {
      await cloudAdmin.revokeDevice(current.id, deviceId);
      update((await cloudAdmin.user(current.id)).user);
    } catch (failure) { onFailure(failure); } finally { setBusy(""); }
  };
  const gift = async () => {
    setBusy("gift");
    try { update((await cloudAdmin.gift(current.id, Number(credits), Number(days), note)).user); }
    catch (failure) { onFailure(failure); } finally { setBusy(""); }
  };
  const cancelSubscription = async () => {
    setBusy("cancel-plan");
    try {
      await cloudAdmin.cancelSubscription(current.id);
      const next = await cloudAdmin.user(current.id);
      update(next.user);
      setConfirmingCancelPlan(false);
    } catch (failure) { onFailure(failure); } finally { setBusy(""); }
  };
  const adjustCredits = async () => {
    setBusy("adjust");
    try {
      update((await cloudAdmin.adjustCredits(current.id, Number(adjustDelta), Number(adjustDays), adjustNote)).user);
      setAdjustDelta("");
      setAdjustNote("");
      toast.success(copy.saved);
    } catch (failure) { onFailure(failure); } finally { setBusy(""); }
  };
  const subscribe = async () => {
    if (!plan) return;
    setBusy("subscribe");
    try { update((await cloudAdmin.subscribe(current.id, plan)).user); }
    catch (failure) { onFailure(failure); } finally { setBusy(""); }
  };
  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <ADialogContent className="w-[min(40rem,calc(100vw-2rem))]">
        <DialogHeader>
          <DialogTitle>{current.display_name || current.handle || current.email || current.phone}</DialogTitle>
          <DialogDescription>{current.email || current.phone || current.id} · {roleLabel(current.role, copy)}{current.account_kind === "test" ? ` · ${copy.testAccount}` : ""} · {copy.credits} {current.credits}</DialogDescription>
        </DialogHeader>
        <div className="grid gap-5">
          <div className="grid gap-3 pt-4">
            <strong className="text-sm">{copy.accountInfo}</strong>
            <div className="grid gap-3 sm:grid-cols-2">
              <AccountFact label={copy.createdAt} value={dateTime(current.created_at, locale)} />
              <AccountFact label={copy.lastLogin} value={current.last_login_at ? dateTime(current.last_login_at, locale) : copy.neverSignedIn} />
              <AccountFact label={copy.emailVerified} value={current.email ? (current.email_verified_at ? dateTime(current.email_verified_at, locale) : copy.notVerified) : "—"} />
              <AccountFact label={copy.phoneVerified} value={current.phone ? (current.phone_verified_at ? dateTime(current.phone_verified_at, locale) : copy.notVerified) : "—"} />
              <AccountFact label={copy.security} value={`${current.has_password ? copy.passwordOn : copy.passwordOff} · ${current.mfa_enabled ? copy.mfaOn : copy.mfaOff}`} />
              <AccountFact label={copy.activeSessions} value={`${current.active_sessions ?? 0} · ${copy.devices} ${current.devices ?? 0}`} />
              <AccountFact label={copy.accountKind} value={current.account_kind === "test" ? copy.testAccount : copy.standardAccount} />
              <AccountFact label={copy.official} value={current.official ? copy.official : copy.nonOfficial} />
              <AccountFact label={copy.loginMethods} value={[
                current.email ? `${copy.email}${current.email_verified_at ? " ✓" : ""}` : "",
                current.phone ? `${copy.phone}${current.phone_verified_at ? " ✓" : ""}` : "",
                current.has_password ? copy.passwordOn : copy.passwordOff,
                ...(current.identities ?? []).map((one) => one.provider),
              ].filter(Boolean).join(" · ")} />
              <AccountFact label={copy.paidTotal} value={current.paid_cents === undefined ? "—" : `${money(current.paid_cents)} · ${current.orders_paid ?? 0} ${copy.ordersUnit}`} />
              <AccountFact label={copy.usage30d} value={current.usage_30d ? `${current.usage_30d.calls} ${copy.usageCalls} · ${current.usage_30d.charged} ${copy.usageCharged}` : "—"} />
            </div>
            <AccountFact label={copy.accountId} value={current.id} mono />
          </div>
          <div className="grid gap-3 border-t border-border pt-4">
            <strong className="text-sm">{copy.sessions} / {copy.devices}</strong>
            <div className="flex flex-wrap gap-2">
              <AButton variant="outline" className="flex-1" onClick={() => void revokeSessions()} loading={busy === "sessions"} disabled={Boolean(busy)}>{copy.revokeSessions}</AButton>
              <AButton variant="outline" className="flex-1 text-destructive hover:text-destructive" onClick={() => void revokeDevices()} loading={busy === "devices"} disabled={Boolean(busy)}>{copy.revokeDevices}</AButton>
            </div>
            {current.devices_detail?.length ? <div className="grid gap-1">{current.devices_detail.map((device) => (
              <div key={device.id} className="flex items-center justify-between gap-2 rounded-md bg-muted/40 px-3 py-2">
                <span className="min-w-0 truncate text-xs">{device.name} · {device.last_used_at ? dateTime(device.last_used_at, locale) : copy.neverSignedIn}</span>
                <AButton size="sm" variant="ghost" className="text-destructive hover:text-destructive" onClick={() => void revokeDevice(device.id)} loading={busy === `device:${device.id}`} disabled={Boolean(busy)}>{copy.revokeDevice}</AButton>
              </div>
            ))}</div> : <p className="m-0 text-xs text-muted-foreground">{copy.noDevices}</p>}
          </div>
          <div className="grid gap-3 border-t border-border pt-4">
            <strong className="text-sm">{copy.profileInfo}</strong>
            <Field label={copy.displayName}><AInput value={displayName} onChange={(event) => setDisplayName(event.target.value)} /></Field>
            <Field label={copy.handle}><AInput value={handleValue} onChange={(event) => setHandleValue(event.target.value)} /></Field>
            <p className="m-0 -mt-2 text-xs text-muted-foreground">{copy.handleHint}</p>
            <AButton className="w-full" variant="outline" onClick={() => void saveProfile()} loading={busy === "profile"} disabled={Boolean(busy)}>{copy.save}</AButton>
          </div>
          <div className="grid gap-3 border-t border-border pt-4">
            <div className="grid gap-1">
              <strong className="text-sm">{copy.userGroups}</strong>
              <p className="m-0 text-xs leading-5 text-muted-foreground">{copy.userGroupsHint}</p>
            </div>
            <div className="max-h-48 overflow-y-auto rounded-lg border border-border">
              {(groupsQuery.data ?? []).map((group) => (
                <div key={group.id} className="flex items-center gap-2 border-b border-border px-3 py-2 text-sm last:border-b-0">
                  <Checkbox checked={groupIds.has(group.id)} onCheckedChange={(on) => toggleGroup(group.id, on === true)} aria-label={group.name} />
                  <span className="min-w-0 flex-1 truncate">{group.name}</span>
                  <span className="text-xs text-muted-foreground">{group.member_count}</span>
                </div>
              ))}
              {groupsQuery.isSuccess && (groupsQuery.data ?? []).length === 0 && <p className="m-0 p-3 text-xs text-muted-foreground">{copy.noGroups}</p>}
            </div>
            <AButton variant="outline" onClick={() => void saveGroups()} loading={busy === "groups"} disabled={Boolean(busy)}>{copy.saveUserGroups}</AButton>
          </div>
          <div className="grid gap-2 border-t border-border pt-4">
            <strong className="text-sm">{copy.accountActions}</strong>
            {confirmingRole ? (
              <div className="grid gap-2 rounded-lg bg-warning/10 p-3">
                <p className="m-0 text-xs leading-5 text-muted-foreground">{copy.roleConfirm}</p>
                <div className="flex flex-wrap gap-2">
                  <AButton variant="destructive" className="flex-1" onClick={() => void role()} loading={busy === "role"} disabled={Boolean(busy)}>{copy.confirm}</AButton>
                  <AButton variant="ghost" className="flex-1" onClick={() => setConfirmingRole(false)} disabled={Boolean(busy)}>{copy.cancel}</AButton>
                </div>
              </div>
            ) : (
              <AButton variant="outline" className="w-full" onClick={() => setConfirmingRole(true)} disabled={Boolean(busy)}>{current.role === "admin" ? copy.removeAdmin : copy.makeAdmin}</AButton>
            )}
            {!current.official && (confirmingKind ? (
              <div className="grid gap-2 rounded-lg bg-warning/10 p-3">
                <p className="m-0 text-xs leading-5 text-muted-foreground">{copy.accountKindConfirm}</p>
                <div className="flex flex-wrap gap-2">
                  <AButton variant="destructive" className="flex-1" onClick={() => void accountKind()} loading={busy === "account-kind"} disabled={Boolean(busy)}>{copy.confirm}</AButton>
                  <AButton variant="ghost" className="flex-1" onClick={() => setConfirmingKind(false)} disabled={Boolean(busy)}>{copy.cancel}</AButton>
                </div>
              </div>
            ) : (
              <AButton variant="outline" className="w-full" onClick={() => setConfirmingKind(true)} disabled={Boolean(busy)}>{current.account_kind === "test" ? copy.makeStandardAccount : copy.makeTestAccount}</AButton>
            ))}
          </div>
          <div className="grid gap-2 border-t border-border pt-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <strong className="text-sm">{copy.plan}</strong>
              <span className="text-xs text-muted-foreground">{current.subscription ? `${current.subscription.name} · ${periodLabel(current.subscription.period, copy)} · ${date(current.subscription.ends_at, locale)}` : copy.noPlan}</span>
            </div>
            <div className="flex gap-2">
              <Select value={plan} onValueChange={setPlan} disabled={plans.length === 0}><ASelectTrigger className="min-w-0 flex-1"><SelectValue placeholder={plans.length === 0 ? copy.noPlansYet : copy.choosePlan} /></ASelectTrigger><ASelectContent>{plans.map((one) => <ASelectItem key={one.slug} value={one.slug}>{one.name}</ASelectItem>)}</ASelectContent></Select>
              <AButton variant="outline" onClick={() => void subscribe()} loading={busy === "subscribe"} disabled={!plan || Boolean(busy)}>{copy.subscribe}</AButton>
            </div>
            {current.subscription && (
              confirmingCancelPlan ? (
                <div className="grid gap-2 rounded-lg bg-destructive/5 p-3">
                  <p className="m-0 text-xs leading-5 text-muted-foreground">{copy.cancelPlanConfirm}</p>
                  <div className="flex flex-wrap gap-2">
                    <AButton variant="destructive" onClick={() => void cancelSubscription()} loading={busy === "cancel-plan"} disabled={Boolean(busy)}>{copy.confirmDelete}</AButton>
                    <AButton variant="ghost" onClick={() => setConfirmingCancelPlan(false)} disabled={Boolean(busy)}>{copy.cancel}</AButton>
                  </div>
                </div>
              ) : (
                <AButton variant="outline" className="w-full text-destructive hover:text-destructive" onClick={() => setConfirmingCancelPlan(true)} disabled={Boolean(busy)}>{copy.cancelPlan}</AButton>
              )
            )}
          </div>
          {current.subscriptions?.length ? <div className="grid gap-2 border-t border-border pt-4">
            <strong className="text-sm">{copy.subscriptionHistory}</strong>
            {current.subscriptions.map((one) => <div key={one.id} className="flex flex-wrap justify-between gap-2 text-xs text-muted-foreground"><span>{one.plan || "—"} · {one.status}</span><span>{date(one.started_at, locale)} – {date(one.ends_at, locale)}</span></div>)}
          </div> : null}
          <div className="grid gap-3 border-t border-border pt-4">
            <strong className="text-sm">{copy.giftCredits}</strong>
            <div className="grid gap-3 sm:grid-cols-3">
              <Field label={copy.credits}><AInput value={credits} onChange={(event) => setCredits(event.target.value)} /></Field>
              <Field label={copy.days}><AInput value={days} onChange={(event) => setDays(event.target.value)} /></Field>
              <Field label={copy.note}><AInput value={note} onChange={(event) => setNote(event.target.value)} /></Field>
            </div>
            <AButton className="w-full" variant="outline" onClick={() => void gift()} loading={busy === "gift"} disabled={Boolean(busy)}>{copy.grant}</AButton>
          </div>
          <div className="grid gap-3 border-t border-border pt-4">
            <strong className="text-sm">{copy.adjustCredits}</strong>
            <p className="m-0 text-xs leading-5 text-muted-foreground">{copy.adjustHint}</p>
            <div className="grid gap-3 sm:grid-cols-3">
              <Field label={copy.adjustDelta}><AInput value={adjustDelta} onChange={(event) => setAdjustDelta(event.target.value)} placeholder="-100" /></Field>
              <Field label={copy.days}><AInput value={adjustDays} onChange={(event) => setAdjustDays(event.target.value)} /></Field>
              <Field label={copy.note}><AInput value={adjustNote} onChange={(event) => setAdjustNote(event.target.value)} /></Field>
            </div>
            <AButton variant="outline" className="w-full" onClick={() => void adjustCredits()} loading={busy === "adjust"} disabled={!adjustDelta.trim() || Boolean(busy)}>{copy.adjust}</AButton>
          </div>
          {current.credit_batches?.length ? <div className="grid gap-1 border-t border-border pt-4 text-xs text-muted-foreground">{current.credit_batches.map((batch, index) => <p key={`${batch.expires_at}-${index}`} className="m-0">{batch.remaining} · {batch.source} · {date(batch.expires_at, locale)}</p>)}</div> : null}
          <div className="grid gap-1 border-t border-border pt-4">
            <strong className="text-sm">{copy.orders}</strong>
            {current.orders?.length ? current.orders.map((order) => <p key={order.id} className="m-0 py-1 text-xs text-muted-foreground">{order.plan?.name || "—"} · {orderStatusLabel(order.status, copy)} · {money(order.amount_cents)} · {dateTimeSeconds(order.created_at, locale)}</p>) : <p className="m-0 py-2 text-xs text-muted-foreground">{copy.noOrders}</p>}
          </div>
        </div>
        <DialogFooter><DialogClose asChild><AButton variant="ghost">{copy.close}</AButton></DialogClose></DialogFooter>
      </ADialogContent>
    </Dialog>
  );
}

function ModelsPanel({ copy, locale, models, onChanged, onFailure }: {
  copy: Messages["admin"]; locale: Locale; models: AdminModel[]; onChanged: () => void; onFailure: (failure: unknown) => void;
}) {
  const [dialog, setDialog] = useState<{ model: AdminModel | null } | null>(null);
  const [priceFor, setPriceFor] = useState<AdminModel | null>(null);
  const [deleting, setDeleting] = useState<AdminModel | null>(null);
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const visible = query.trim()
    ? models.filter((model) => `${model.display_label} ${model.label} ${model.id}`.toLowerCase().includes(query.trim().toLowerCase()))
    : models;
  const remove = async () => {
    if (!deleting) return;
    setBusy(true);
    try {
      await cloudAdmin.deleteModel(deleting.id);
      setDeleting(null);
      onChanged();
    } catch (failure) {
      onFailure(failure);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <Card className="bg-card/60 ring-border">
        <CardHeader className="flex flex-row items-center justify-between"><CardTitle>{copy.tabModels}</CardTitle><AButton onClick={() => setDialog({ model: null })}>{copy.addModel}</AButton></CardHeader>
        <CardContent>
          <div className="mb-3">
            <AInput value={query} onChange={(event) => setQuery(event.target.value)} placeholder={copy.searchModels} className="w-full" />
          </div>
          <Table><TableHeader><TableRow><TableHead>{copy.label}</TableHead><TableHead>{copy.currentPrice}</TableHead><TableHead>{copy.channelsActive}</TableHead><TableHead>{copy.listed}</TableHead><TableHead /></TableRow></TableHeader>
            <TableBody>{visible.map((model) => (
              <TableRow key={model.id}>
                <TableCell>
                  <strong className="block">{model.display_label}</strong>
                  <span className="block text-xs text-muted-foreground">{modelKindLabel(model, copy)}{model.interaction === "stream" ? ` · ${model.max_output_tokens} token` : ""}</span>
                  <Identifier value={model.id} copy={copy} className="mt-0.5" />
                </TableCell>
                <TableCell>{model.current_price ? priceText(model.current_price.components, copy) : copy.noPrice}</TableCell>
                <TableCell>{model.active_channel_count}/{model.channel_count}</TableCell>
                <TableCell><Badge variant={model.listed ? "default" : "secondary"}>{model.listed ? copy.listed : model.not_listed_reasons.map((reason) => modelReasonLabel(reason, copy)).join(", ")}</Badge></TableCell>
                <TableCell className="text-right"><div className="flex justify-end gap-2"><AButton size="sm" variant="outline" onClick={() => setDialog({ model })}>{copy.edit}</AButton><AButton size="sm" variant="outline" onClick={() => setPriceFor(model)}>{model.current_price ? copy.priceHistory : copy.addPrice}</AButton><AButton size="sm" variant="outline" className="text-destructive hover:text-destructive" onClick={() => setDeleting(model)}>{copy.delete}</AButton></div></TableCell>
              </TableRow>
            ))}</TableBody>
          </Table>
          {visible.length === 0 && <Empty>{copy.noModels}</Empty>}
        </CardContent>
      </Card>
      {dialog && <ModelDialog copy={copy} model={dialog.model} onClose={() => setDialog(null)} onSaved={() => { setDialog(null); onChanged(); }} onFailure={onFailure} />}
      {priceFor && <PriceDialog copy={copy} locale={locale} model={priceFor} onClose={() => setPriceFor(null)} onSaved={() => { setPriceFor(null); onChanged(); }} onFailure={onFailure} />}
      {deleting && <DeleteResourceDialog copy={copy} title={copy.deleteModel} description={copy.deleteModelConfirm} busy={busy} onClose={() => setDeleting(null)} onConfirm={() => void remove()} />}
    </>
  );
}

function ReservationFields({ copy, rows, onChange }: {
  copy: Messages["admin"];
  rows: ReservationRow[];
  onChange: (rows: ReservationRow[]) => void;
}) {
  const update = (index: number, patch: Partial<ReservationRow>) => {
    onChange(rows.map((row, at) => at === index ? { ...row, ...patch } : row));
  };
  const add = () => {
    const used = new Set(rows.map((row) => row.unit));
    const unit = !used.has("image") ? "image" : !used.has("second") ? "second" : "";
    onChange([...rows, { unit, amount: unit === "second" ? "5" : "1" }]);
  };
  return (
    <div className="grid gap-2">
      <span className="text-sm font-medium text-foreground">{copy.reservation}</span>
      {rows.map((row, index) => {
        const commonUnit = row.unit === "image" || row.unit === "second";
        return (
          <div className="grid gap-2" key={index}>
            <div className="grid grid-cols-[minmax(0,1fr)_6rem_2.25rem] gap-2">
              <Select
                value={commonUnit ? row.unit : "custom"}
                onValueChange={(unit) => update(index, { unit: unit === "custom" ? "" : unit, amount: unit === "second" && row.unit !== "second" ? "5" : row.amount })}
              >
                <ASelectTrigger aria-label={copy.reservationUnit}><SelectValue /></ASelectTrigger>
                <ASelectContent>
                  <ASelectItem value="image">{copy.reservationImage}</ASelectItem>
                  <ASelectItem value="second">{copy.reservationSecond}</ASelectItem>
                  <ASelectItem value="custom">{copy.reservationCustom}</ASelectItem>
                </ASelectContent>
              </Select>
              <AInput
                type="number"
                min={1}
                step={1}
                inputMode="numeric"
                aria-label={copy.reservationAmount}
                value={row.amount}
                onChange={(event) => update(index, { amount: event.target.value })}
              />
              <AButton
                type="button"
                variant="outline"
                className="w-9 px-0 text-muted-foreground hover:text-destructive"
                aria-label={copy.reservationRemove}
                disabled={rows.length === 1}
                onClick={() => onChange(rows.filter((_, at) => at !== index))}
              >
                <Trash2 className="size-4" aria-hidden />
              </AButton>
            </div>
            {!commonUnit && (
              <AInput
                aria-label={copy.reservationCustomUnit}
                placeholder={copy.reservationCustomUnit}
                value={row.unit}
                onChange={(event) => update(index, { unit: event.target.value })}
              />
            )}
          </div>
        );
      })}
      <AButton type="button" variant="outline" className="w-full justify-start" onClick={add}>
        <Plus className="size-4" aria-hidden />
        {copy.reservationAdd}
      </AButton>
      <p className="m-0 text-xs leading-5 text-muted-foreground">{copy.reservationHint}</p>
    </div>
  );
}

function ModelDialog({ copy, model, onClose, onSaved, onFailure }: {
  copy: Messages["admin"]; model: AdminModel | null; onClose: () => void; onSaved: () => void; onFailure: (failure: unknown) => void;
}) {
  const [label, setLabel] = useState(model?.label ?? "");
  const [interaction, setInteraction] = useState<"stream" | "job">(model?.interaction === "job" ? "job" : "stream");
  const declaredKind = model?.capability?.kind;
  const inferredKind = declaredKind === "video" || declaredKind === "audio"
    ? declaredKind
    : declaredKind === "image"
      ? "image"
      : model?.capability?.reservation && typeof model.capability.reservation === "object" && "second" in model.capability.reservation
        ? "video"
        : "image";
  const [kind, setKind] = useState<"image" | "video" | "audio">(inferredKind);
  const [max, setMax] = useState(String(model?.max_output_tokens ?? 32768));
  const [reservation, setReservation] = useState<ReservationRow[]>(() => rowsFromCapability(model?.capability ?? {}));
  const [sort, setSort] = useState(String(model?.sort_order ?? 0));
  const [enabled, setEnabled] = useState(model?.enabled ?? true);
  const [saving, setSaving] = useState(false);
  const submit = async () => {
    setSaving(true);
    try {
      const capability = interaction === "job"
        ? { ...model?.capability, kind, reservation: reservationFromRows(reservation) }
        : {};
      const payload = {
        label, interaction, capability,
        max_output_tokens: interaction === "stream" ? Number(max) : undefined,
        sort_order: Number(sort), enabled,
      };
      if (model) await cloudAdmin.updateModel(model.id, payload);
      else await cloudAdmin.createModel(payload);
      onSaved();
    } catch (failure) { onFailure(failure); } finally { setSaving(false); }
  };
  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <ADialogContent><DialogHeader><DialogTitle>{model ? copy.modelEdit : copy.addModel}</DialogTitle><DialogDescription>{model ? copy.modelEditDesc : copy.modelCreateDesc}</DialogDescription></DialogHeader>
        <div className="grid gap-3">
          <Field label={copy.label}><AInput value={label} onChange={(event) => setLabel(event.target.value)} /></Field>
          <Field label={copy.interaction}><Select value={interaction} onValueChange={(value) => setInteraction(value as "stream" | "job")}><ASelectTrigger><SelectValue /></ASelectTrigger><ASelectContent><ASelectItem value="stream">{copy.interactionStream}</ASelectItem><ASelectItem value="job">{copy.interactionJob}</ASelectItem></ASelectContent></Select></Field>
          {interaction === "job" && (
            <Field label={copy.kind}>
              <Select value={kind} onValueChange={(value) => setKind(value as "image" | "video" | "audio")}>
                <ASelectTrigger><SelectValue /></ASelectTrigger>
                <ASelectContent>
                  <ASelectItem value="image">{copy.kindImage}</ASelectItem>
                  <ASelectItem value="video">{copy.kindVideo}</ASelectItem>
                  <ASelectItem value="audio">{copy.kindAudio}</ASelectItem>
                </ASelectContent>
              </Select>
            </Field>
          )}
          {interaction === "stream" ? (
            <Field label={copy.maxOutput}><AInput value={max} onChange={(event) => setMax(event.target.value)} /></Field>
          ) : (
            <ReservationFields copy={copy} rows={reservation} onChange={setReservation} />
          )}
          <Field label={copy.sort}><AInput value={sort} onChange={(event) => setSort(event.target.value)} /></Field>
          <p className="m-0 -mt-2 text-xs leading-5 text-muted-foreground">{copy.sortHint}</p>
          <div className="flex items-center justify-between gap-4 py-1">
            <span className="text-sm font-medium">{copy.enabled}</span>
            <Switch checked={enabled} onCheckedChange={setEnabled} aria-label={copy.enabled} />
          </div>
        </div>
        <DialogFooter><DialogClose asChild><AButton variant="ghost">{copy.cancel}</AButton></DialogClose><AButton onClick={() => void submit()} loading={saving}>{copy.save}</AButton></DialogFooter>
      </ADialogContent>
    </Dialog>
  );
}

type PriceRow = { unit: string; amount: string };

function priceUnitsOf(model: AdminModel): string[] {
  if (model.interaction !== "job") return ["token_input", "token_output"];
  const reservation = model.capability.reservation;
  if (reservation && typeof reservation === "object") {
    const units = Object.keys(reservation);
    if (units.length) return units;
  }
  const kind = typeof model.capability.kind === "string" ? model.capability.kind : "";
  return kind ? [kind] : [];
}

function priceUnitLabel(unit: string, copy: Messages["admin"]): string {
  if (unit === "image") return copy.reservationImage;
  if (unit === "second") return copy.reservationSecond;
  if (unit === "token_input") return copy.tokenInputUnit;
  if (unit === "token_output") return copy.tokenOutputUnit;
  if (unit === "request") return copy.requestUnit;
  return unit;
}

function PriceDialog({ copy, locale, model, onClose, onSaved, onFailure }: {
  copy: Messages["admin"]; locale: Locale; model: AdminModel; onClose: () => void; onSaved: () => void; onFailure: (failure: unknown) => void;
}) {
  const queryClient = useQueryClient();
  const prices = useAdminPrices(model.id);
  const units = priceUnitsOf(model);
  const [rows, setRows] = useState<PriceRow[]>(() => units.map((unit) => ({
    unit,
    amount: String(model.current_price?.components[unit] ?? (unit === "token_input" ? 1 : unit === "token_output" ? 3 : 1)),
  })));
  const [from, setFrom] = useState("");
  const [saving, setSaving] = useState(false);
  const submit = async () => {
    setSaving(true);
    try {
      const parsed = Object.fromEntries(rows.map((row) => [row.unit, Number(row.amount)]));
      await cloudAdmin.addPrice(model.id, parsed, from || undefined);
      await queryClient.invalidateQueries({ queryKey: queryKeys.adminPrices(model.id) });
      onSaved();
    }
    catch (failure) { onFailure(failure); } finally { setSaving(false); }
  };
  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <ADialogContent className="w-[min(40rem,calc(100vw-2rem))]"><DialogHeader><DialogTitle>{copy.priceHistory}</DialogTitle><DialogDescription>{model.display_label}</DialogDescription></DialogHeader>
        <div className="grid gap-4">
          <div className="grid gap-2">
            {prices.isPending ? (
              <AdminRowsSkeleton rows={3} />
            ) : prices.data?.length ? (
              <Table><TableHeader><TableRow><TableHead>{copy.effectiveAt}</TableHead><TableHead>{copy.components}</TableHead><TableHead>{copy.currentChannel}</TableHead></TableRow></TableHeader>
                <TableBody>{prices.data.map((price, index) => <TableRow key={price.effective_from}><TableCell>{new Date(price.effective_from).toLocaleString(locale === "zh" ? "zh-CN" : "en")}</TableCell><TableCell>{priceText(price.components, copy)}</TableCell><TableCell>{index === 0 ? <Badge>{copy.currentChannel}</Badge> : "—"}</TableCell></TableRow>)}</TableBody>
              </Table>
            ) : (
              <p className="m-0 text-sm text-muted-foreground">{copy.noPriceHistory}</p>
            )}
          </div>
          <div className="grid gap-3 border-t border-border pt-4">
            <strong className="text-sm">{copy.addPrice}</strong>
            {rows.length === 0 ? (
              <p className="m-0 text-sm text-muted-foreground">{copy.priceNoUnits}</p>
            ) : (
              <div className="grid gap-2">
                {rows.map((row, index) => (
                  <div className="grid grid-cols-[minmax(0,1fr)_8rem] items-center gap-3" key={row.unit}>
                    <span className="text-sm">{priceUnitLabel(row.unit, copy)}</span>
                    <AInput
                      type="number"
                      min={0}
                      step={1}
                      inputMode="numeric"
                      aria-label={`${priceUnitLabel(row.unit, copy)} · ${copy.priceUnit}`}
                      value={row.amount}
                      onChange={(event) => setRows(rows.map((one, at) => at === index ? { ...one, amount: event.target.value } : one))}
                    />
                  </div>
                ))}
              </div>
            )}
            <p className="m-0 text-xs leading-5 text-muted-foreground">{copy.priceUnitsHint}</p>
            <Field label={copy.effectiveFrom}><AInput value={from} onChange={(event) => setFrom(event.target.value)} placeholder="2026-12-01T12:00:00Z" /></Field>
            <p className="m-0 -mt-2 text-xs leading-5 text-muted-foreground">{copy.effectiveHint}</p>
          </div>
        </div>
        <DialogFooter><DialogClose asChild><AButton variant="ghost">{copy.cancel}</AButton></DialogClose><AButton onClick={() => void submit()} loading={saving} disabled={rows.length === 0}>{copy.addPrice}</AButton></DialogFooter>
      </ADialogContent>
    </Dialog>
  );
}

function ProvidersPanel({ copy, locale, providers, onChanged, onFailure }: {
  copy: Messages["admin"]; locale: Locale; providers: AdminProvider[]; onChanged: () => void; onFailure: (failure: unknown) => void;
}) {
  const [dialog, setDialog] = useState<{ provider: AdminProvider | null } | null>(null);
  const [deleting, setDeleting] = useState<AdminProvider | null>(null);
  const [modelsFor, setModelsFor] = useState<AdminProvider | null>(null);
  const [testing, setTesting] = useState("");
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const visible = query.trim()
    ? providers.filter((provider) => `${provider.name} ${provider.base_url} ${provider.adapter}`.toLowerCase().includes(query.trim().toLowerCase()))
    : providers;
  const test = async (provider: AdminProvider) => {
    setTesting(provider.id);
    try {
      const result = (await cloudAdmin.testProvider(provider.id)).result;
      if (result.ok) {
        toast.success(copy.testOk, { description: `${provider.name} · ${result.status}${result.models_count != null ? ` · ${result.models_count} models` : ""}` });
      } else {
        toast.error(copy.testFailed, { description: `${result.status}${result.detail ? ` · ${result.detail}` : ""}` });
      }
    } catch (failure) {
      onFailure(failure);
    } finally {
      setTesting("");
    }
  };
  const remove = async () => {
    if (!deleting) return;
    setBusy(true);
    try {
      await cloudAdmin.deleteProvider(deleting.id);
      setDeleting(null);
      onChanged();
    } catch (failure) {
      onFailure(failure);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <Card className="bg-card/60 ring-border">
        <CardHeader className="flex flex-row items-center justify-between"><CardTitle>{copy.tabProviders}</CardTitle><AButton onClick={() => setDialog({ provider: null })}>{copy.addProvider}</AButton></CardHeader>
        <CardContent>
          <div className="mb-3">
            <AInput value={query} onChange={(event) => setQuery(event.target.value)} placeholder={copy.searchProviders} className="w-full" />
          </div>
          <Table><TableHeader><TableRow><TableHead>{copy.providerName}</TableHead><TableHead>{copy.baseUrl}</TableHead><TableHead>{copy.apiKey}</TableHead><TableHead>{copy.enabled}</TableHead><TableHead /></TableRow></TableHeader>
            <TableBody>{visible.map((provider) => (
              <TableRow key={provider.id}>
                <TableCell><strong className="block">{provider.name}</strong><span className="text-xs text-muted-foreground">{protocolLabel(provider.adapter, copy)}</span><Identifier value={provider.id} copy={copy} className="mt-0.5" /></TableCell>
                <TableCell><CopyValue value={provider.base_url} copy={copy} className="max-w-72 text-xs" /></TableCell>
                <TableCell>{provider.has_api_key ? copy.hasKey : "—"}</TableCell>
                <TableCell><ProviderEnabledSwitch copy={copy} provider={provider} onChanged={onChanged} onFailure={onFailure} /></TableCell>
                <TableCell className="text-right"><div className="flex flex-wrap justify-end gap-2">{(provider.adapter === "openai" || provider.adapter === "comfyui") && <AButton size="sm" variant="outline" onClick={() => void test(provider)} loading={testing === provider.id} disabled={Boolean(testing)}>{copy.testChannel}</AButton>}{provider.adapter === "openai" && <AButton size="sm" variant="outline" onClick={() => setModelsFor(provider)}>{copy.upstreamModels}</AButton>}<AButton size="sm" variant="outline" onClick={() => setDialog({ provider })}>{copy.edit}</AButton><AButton size="sm" variant="outline" className="text-destructive hover:text-destructive" onClick={() => setDeleting(provider)}>{copy.delete}</AButton></div></TableCell>
              </TableRow>
            ))}</TableBody>
          </Table>
          {visible.length === 0 && <Empty>{copy.noProviders}</Empty>}
        </CardContent>
      </Card>
      {dialog && <ProviderDialog copy={copy} locale={locale} provider={dialog.provider} onClose={() => setDialog(null)} onSaved={() => { setDialog(null); onChanged(); }} onFailure={onFailure} />}
      {modelsFor && <UpstreamModelsDialog copy={copy} provider={modelsFor} onClose={() => setModelsFor(null)} onChanged={onChanged} onFailure={onFailure} />}
      {deleting && <DeleteResourceDialog copy={copy} title={copy.deleteProvider} description={copy.deleteProviderConfirm} busy={busy} onClose={() => setDeleting(null)} onConfirm={() => void remove()} />}
    </>
  );
}

function UpstreamModelsDialog({ copy, provider, onClose, onChanged, onFailure }: {
  copy: Messages["admin"];
  provider: AdminProvider;
  onClose: () => void;
  onChanged: () => void;
  onFailure: (failure: unknown) => void;
}) {
  const modelsQuery = useAdminProviderModels(provider.id);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<Record<string, boolean>>({});
  const [rates, setRates] = useState<Record<string, { input: string; output: string }>>({});
  const [saving, setSaving] = useState<"import" | "rates" | null>(null);
  const models = modelsQuery.data ?? [];
  const visible = query.trim()
    ? models.filter((model) => `${model.label} ${model.id}`.toLowerCase().includes(query.trim().toLowerCase()))
    : models;
  const chosen = models.filter((model) => selected[model.id] && !model.imported);
  const baseRate = (model: AdminUpstreamModel) => model.imported
    ? { input: String(model.current_input ?? model.suggested_input), output: String(model.current_output ?? model.suggested_output) }
    : { input: String(model.suggested_input), output: String(model.suggested_output) };
  const rate = (model: AdminUpstreamModel) => rates[model.id] ?? baseRate(model);
  const importedChanged = models.filter((model) => {
    if (!model.imported || !model.model_id) return false;
    const current = rate(model);
    const base = baseRate(model);
    return current.input !== base.input || current.output !== base.output;
  });
  const toggle = (model: AdminUpstreamModel, checked: boolean) => {
    setSelected((current) => ({ ...current, [model.id]: checked }));
    if (checked) {
      setRates((current) => current[model.id] ? current : {
        ...current,
        [model.id]: { input: String(model.suggested_input), output: String(model.suggested_output) },
      });
    }
  };
  const setRate = (model: AdminUpstreamModel, key: "input" | "output", value: string) => {
    setRates((current) => ({ ...current, [model.id]: { ...rate(model), [key]: value } }));
  };
  const saveImportedRates = async () => {
    if (importedChanged.length === 0) return;
    setSaving("rates");
    try {
      const result = (await cloudAdmin.updateProviderModelRates(provider.id, importedChanged.map((model) => ({
        model_id: model.model_id as string,
        token_input: Number(rate(model).input),
        token_output: Number(rate(model).output),
      })))).result;
      setRates((current) => {
        const next = { ...current };
        for (const model of importedChanged) next[model.id] = rate(model);
        return next;
      });
      await modelsQuery.refetch();
      onChanged();
      toast.success(copy.ratesSaved
        .replace("{updated}", String(result.updated))
        .replace("{unchanged}", String(result.unchanged))
        .replace("{skipped}", String(result.skipped)));
    } catch (failure) {
      onFailure(failure);
    } finally {
      setSaving(null);
    }
  };
  const importSelected = async () => {
    if (chosen.length === 0) return;
    setSaving("import");
    try {
      const payload: AdminImportModel[] = chosen.map((model) => ({
        id: model.id,
        label: model.label,
        max_output_tokens: model.max_output_tokens,
        token_input: Number(rate(model).input),
        token_output: Number(rate(model).output),
      }));
      const result = (await cloudAdmin.importProviderModels(provider.id, payload)).result;
      toast.success(copy.importResult
        .replace("{created}", String(result.created))
        .replace("{reused}", String(result.reused))
        .replace("{channels}", String(result.channels))
        .replace("{skipped}", String(result.skipped)));
      onChanged();
      onClose();
    } catch (failure) {
      onFailure(failure);
    } finally {
      setSaving(null);
    }
  };
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !saving) onClose(); }}>
      <ADialogContent className="w-[min(64rem,calc(100vw-2rem))]">
        <DialogHeader>
          <DialogTitle>{copy.upstreamModels} · {provider.name}</DialogTitle>
          <DialogDescription>{copy.upstreamModelsHint}</DialogDescription>
        </DialogHeader>
        <div className="grid gap-3">
          <AInput value={query} onChange={(event) => setQuery(event.target.value)} placeholder={copy.searchUpstream} className="w-full" />
          {modelsQuery.isPending ? (
            <AdminRowsSkeleton rows={5} />
          ) : modelsQuery.isError ? (
            <p className="m-0 rounded-md bg-destructive/10 px-3 py-2 text-sm text-destructive">{copy.error}</p>
          ) : (
            <div className="max-h-[55vh] overflow-y-auto rounded-md border border-border">
              <Table>
                <TableHeader><TableRow><TableHead className="w-10" /><TableHead>{copy.label}</TableHead><TableHead>{copy.contextWindow}</TableHead><TableHead>{copy.maxOutput}</TableHead><TableHead>{copy.suggestedInput}</TableHead><TableHead>{copy.suggestedOutput}</TableHead></TableRow></TableHeader>
                <TableBody>{visible.map((model) => {
                  const values = rate(model);
                  return (
                    <TableRow key={model.id}>
                      <TableCell><Checkbox checked={Boolean(selected[model.id])} disabled={model.imported || Boolean(saving)} onCheckedChange={(checked) => toggle(model, checked === true)} aria-label={model.label} /></TableCell>
                      <TableCell><strong className="block">{model.label}</strong><span className="block font-mono text-[10px] text-muted-foreground">{model.id}</span>{model.imported && <Badge variant="secondary" className="mt-1">{copy.alreadyImported}</Badge>}</TableCell>
                      <TableCell className="text-xs text-muted-foreground">{model.context_length ? model.context_length.toLocaleString() : "—"}</TableCell>
                      <TableCell className="text-xs text-muted-foreground">{model.max_output_tokens ? model.max_output_tokens.toLocaleString() : "—"}</TableCell>
                      <TableCell><AInput type="number" min={0} step={1} value={values.input} disabled={Boolean(saving)} onChange={(event) => setRate(model, "input", event.target.value)} aria-label={`${model.label} ${copy.suggestedInput}`} /></TableCell>
                      <TableCell><AInput type="number" min={0} step={1} value={values.output} disabled={Boolean(saving)} onChange={(event) => setRate(model, "output", event.target.value)} aria-label={`${model.label} ${copy.suggestedOutput}`} /></TableCell>
                    </TableRow>
                  );
                })}</TableBody>
              </Table>
              {visible.length === 0 && <p className="m-0 px-4 py-8 text-center text-sm text-muted-foreground">{copy.noUpstreamModels}</p>}
            </div>
          )}
        </div>
        <DialogFooter>
          <DialogClose asChild><AButton variant="ghost" disabled={Boolean(saving)}>{copy.cancel}</AButton></DialogClose>
          <span className="mr-auto text-xs text-muted-foreground">{copy.selectedCount.replace("{count}", String(chosen.length))}</span>
          <AButton variant="outline" onClick={() => void saveImportedRates()} loading={saving === "rates"} disabled={importedChanged.length === 0 || Boolean(saving)}>{copy.saveImportedRates.replace("{count}", String(importedChanged.length))}</AButton>
          <AButton variant="outline" onClick={() => void importSelected()} loading={saving === "import"} disabled={chosen.length === 0 || Boolean(saving)}>{saving === "import" ? copy.importing : copy.importSelected}</AButton>
        </DialogFooter>
      </ADialogContent>
    </Dialog>
  );
}

function ProviderDialog({ copy, locale, provider, onClose, onSaved, onFailure }: {
  copy: Messages["admin"]; locale: Locale; provider: AdminProvider | null; onClose: () => void; onSaved: () => void; onFailure: (failure: unknown) => void;
}) {
  const [name, setName] = useState(provider?.name ?? "");
  const [adapter, setAdapter] = useState(provider?.adapter ?? "openai");
  //: ComfyUI 的工作流在下面的列表里编辑(ADR 0116);别的适配器不读配置,原样带回去。
  const [workflows, setWorkflows] = useState(() => draftsFromConfig(provider?.config ?? {}));
  const [base, setBase] = useState(provider?.base_url ?? "");
  const [key, setKey] = useState("");
  const [note, setNote] = useState(provider?.note ?? "");
  const [enabled, setEnabled] = useState(provider?.enabled ?? true);
  const [saving, setSaving] = useState(false);
  const submit = async () => {
    setSaving(true);
    try {
      let config: Record<string, unknown> = provider?.config ?? {};
      if (adapter === "comfyui") {
        const built = configFromDrafts(workflows, copy);
        if ("problem" in built) {
          toast.error(built.problem);
          return;
        }
        config = built.config;
      }
      if (provider) await cloudAdmin.updateProvider(provider.id, { name, adapter, config, note, enabled, api_key: key });
      else await cloudAdmin.createProvider({ name, adapter, config, base_url: base, api_key: key, note });
      onSaved();
    } catch (failure) { onFailure(failure); } finally { setSaving(false); }
  };
  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <ADialogContent>
        <DialogHeader><DialogTitle>{provider ? copy.providerEdit : copy.addProvider}</DialogTitle><DialogDescription>{provider?.base_url ?? copy.providerCreateDesc}</DialogDescription></DialogHeader>
        <div className="grid gap-3">
          <Field label={copy.providerName}><AInput value={name} onChange={(event) => setName(event.target.value)} /></Field>
          <Field label={copy.adapter}>
            <Select value={adapter} onValueChange={setAdapter}>
              <ASelectTrigger><SelectValue /></ASelectTrigger>
              <ASelectContent>
                <ASelectItem value="openai">{copy.adapterOpenai}</ASelectItem>
                <ASelectItem value="openai_images">{copy.adapterOpenaiImages}</ASelectItem>
                <ASelectItem value="kling">{copy.adapterKling}</ASelectItem>
                <ASelectItem value="seedance">{copy.adapterSeedance}</ASelectItem>
                <ASelectItem value="comfyui">{copy.adapterComfyui}</ASelectItem>
                <ASelectItem value="wan">{copy.adapterWan}</ASelectItem>
              </ASelectContent>
            </Select>
          </Field>
          {!provider && <Field label={copy.baseUrl}><AInput value={base} onChange={(event) => setBase(event.target.value)} /></Field>}
          <Field label={copy.apiKey}><AInput type="password" value={key} onChange={(event) => setKey(event.target.value)} /></Field>
          <p className="m-0 text-xs text-muted-foreground">{adapter === "comfyui" ? copy.comfyuiApiKeyHint : copy.apiKeyHint}</p>
          {adapter === "kling" && <p className="m-0 text-xs text-muted-foreground">{copy.klingKeyHint}</p>}
          {adapter === "wan" && <p className="m-0 text-xs text-muted-foreground">{copy.wanHint}</p>}
          {adapter === "comfyui" && <ComfyWorkflowsEditor copy={copy} locale={locale} drafts={workflows} onChange={setWorkflows} />}
          <Field label={copy.note}><AInput value={note} onChange={(event) => setNote(event.target.value)} /></Field>
          <div className="flex items-center justify-between gap-4 py-1">
            <span className="text-sm font-medium">{copy.enabled}</span>
            <Switch checked={enabled} onCheckedChange={setEnabled} aria-label={copy.enabled} />
          </div>
        </div>
        <DialogFooter><DialogClose asChild><AButton variant="ghost">{copy.cancel}</AButton></DialogClose><AButton onClick={() => void submit()} loading={saving}>{copy.save}</AButton></DialogFooter>
      </ADialogContent>
    </Dialog>
  );
}

function ProviderEnabledSwitch({ copy, provider, onChanged, onFailure }: {
  copy: Messages["admin"]; provider: AdminProvider; onChanged: () => void; onFailure: (failure: unknown) => void;
}) {
  const [busy, setBusy] = useState(false);
  const toggle = async (enabled: boolean) => {
    setBusy(true);
    try {
      await cloudAdmin.updateProvider(provider.id, { name: provider.name, adapter: provider.adapter, config: provider.config, note: provider.note, enabled, api_key: "" });
      onChanged();
    } catch (failure) {
      onFailure(failure);
    } finally {
      setBusy(false);
    }
  };
  return <Switch checked={provider.enabled} disabled={busy} onCheckedChange={(enabled) => void toggle(enabled)} aria-label={`${copy.enabled}: ${provider.name}`} />;
}

function ChannelsPanel({ copy, models, providers, channels, onChanged, onFailure }: {
  copy: Messages["admin"]; models: AdminModel[]; providers: AdminProvider[]; channels: AdminChannel[]; onChanged: () => void; onFailure: (failure: unknown) => void;
}) {
  const [dialog, setDialog] = useState<{ channel: AdminChannel | null } | null>(null);
  const [deleting, setDeleting] = useState<AdminChannel | null>(null);
  const [busy, setBusy] = useState(false);
  const [testing, setTesting] = useState("");
  const [query, setQuery] = useState("");
  const visible = query.trim()
    ? channels.filter((channel) => `${channel.model_label} ${channel.provider_name} ${channel.upstream_model}`.toLowerCase().includes(query.trim().toLowerCase()))
    : channels;
  const ordered = [...visible].sort((left, right) =>
    left.model_label.localeCompare(right.model_label)
    || left.priority - right.priority
    || left.created_at.localeCompare(right.created_at)
  );
  const primary = new Map<string, string>();
  const activeCounts = new Map<string, number>();
  for (const channel of ordered) {
    if (!channel.enabled || !channel.provider_enabled || channelCooling(channel)) continue;
    activeCounts.set(channel.model_id, (activeCounts.get(channel.model_id) ?? 0) + 1);
    if (!primary.has(channel.model_id)) primary.set(channel.model_id, channel.id);
  }
  const test = async (channel: AdminChannel) => {
    setTesting(channel.id);
    try {
      const result = (await cloudAdmin.testChannel(channel.id)).result;
      if (result.ok) {
        toast.success(copy.testOk, { description: `${channel.model_label} · ${result.status}` });
      } else {
        toast.error(copy.testFailed, {
          description: `${result.status}${result.detail ? ` · ${result.detail}` : ""}`,
        });
      }
    } catch (failure) {
      onFailure(failure);
    } finally {
      setTesting("");
    }
  };
  const remove = async () => {
    if (!deleting) return;
    setBusy(true);
    try {
      await cloudAdmin.deleteChannel(deleting.id);
      setDeleting(null);
      onChanged();
    } catch (failure) {
      onFailure(failure);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <Card className="bg-card/60 ring-border">
        <CardHeader className="flex flex-row items-center justify-between"><CardTitle>{copy.tabChannels}</CardTitle><AButton onClick={() => setDialog({ channel: null })}>{copy.addChannel}</AButton></CardHeader>
        <CardContent>
          <p className="mb-3 text-xs leading-5 text-muted-foreground">{copy.channelPriorityHint}</p>
          <div className="mb-3">
            <AInput value={query} onChange={(event) => setQuery(event.target.value)} placeholder={copy.searchChannels} className="w-full" />
          </div>
          <Table><TableHeader><TableRow><TableHead>{copy.label}</TableHead><TableHead>{copy.provider}</TableHead><TableHead>{copy.priority}</TableHead><TableHead>{copy.channelProviderKey}</TableHead><TableHead>{copy.enabled}</TableHead><TableHead /></TableRow></TableHeader>
            <TableBody>{ordered.map((channel) => (
              <TableRow key={channel.id}>
                <TableCell>
                  <div className="flex min-w-0 items-center gap-1">
                    <strong className="truncate">{channel.model_label}</strong>
                    <CopyIdIcon value={channel.id} copy={copy} />
                  </div>
                  <span className="block text-xs text-muted-foreground">{channel.upstream_model}</span>
                </TableCell>
                <TableCell><strong className="block">{channel.provider_name}</strong><CopyValue value={channel.base_url} copy={copy} className="max-w-72 text-xs text-muted-foreground" /></TableCell>
                <TableCell><div className="flex flex-wrap items-center gap-1.5"><span>{channel.priority}</span>{(activeCounts.get(channel.model_id) ?? 0) > 1 && primary.get(channel.model_id) === channel.id && <Badge variant="secondary" className="h-5 px-1.5 text-[10px]">{copy.currentChannel}</Badge>}{channelCooling(channel) && <Badge variant="destructive" className="h-5 px-1.5 text-[10px]">{copy.cooling}</Badge>}</div></TableCell>
                <TableCell>{channel.has_api_key ? copy.hasKey : "—"}</TableCell>
                <TableCell><ChannelEnabledSwitch copy={copy} channel={channel} onChanged={onChanged} onFailure={onFailure} /></TableCell>
                <TableCell className="text-right"><div className="flex justify-end gap-2"><AButton size="sm" variant="outline" onClick={() => void test(channel)} loading={testing === channel.id} disabled={Boolean(testing)}>{testing === channel.id ? copy.testing : copy.testChannel}</AButton><AButton size="sm" variant="outline" onClick={() => setDialog({ channel })}>{copy.edit}</AButton><AButton size="sm" variant="outline" className="text-destructive hover:text-destructive" onClick={() => setDeleting(channel)}>{copy.delete}</AButton></div></TableCell>
              </TableRow>
            ))}</TableBody>
          </Table>
          {visible.length === 0 && <Empty>{copy.noChannels}</Empty>}
        </CardContent>
      </Card>
      {dialog && <ChannelDialog copy={copy} models={models} providers={providers} channel={dialog.channel} onClose={() => setDialog(null)} onSaved={() => { setDialog(null); onChanged(); }} onFailure={onFailure} />}
      {deleting && <DeleteResourceDialog copy={copy} title={copy.deleteChannel} description={copy.deleteChannelConfirm} busy={busy} onClose={() => setDeleting(null)} onConfirm={() => void remove()} />}
    </>
  );
}

function ChannelDialog({ copy, models, providers, channel, onClose, onSaved, onFailure }: {
  copy: Messages["admin"]; models: AdminModel[]; providers: AdminProvider[]; channel: AdminChannel | null; onClose: () => void; onSaved: () => void; onFailure: (failure: unknown) => void;
}) {
  const [model, setModel] = useState(channel?.model_id ?? models[0]?.id ?? "");
  const [provider, setProvider] = useState(channel?.provider_id ?? providers[0]?.id ?? "");
  const [upstream, setUpstream] = useState(channel?.upstream_model ?? "");
  const [priority, setPriority] = useState(String(channel?.priority ?? 0));
  const [note, setNote] = useState(channel?.note ?? "");
  const [enabled, setEnabled] = useState(channel?.enabled ?? true);
  const [saving, setSaving] = useState(false);
  const submit = async () => {
    setSaving(true);
    try {
      if (channel) await cloudAdmin.updateChannel(channel.id, { upstream_model: upstream, priority: Number(priority), note, enabled });
      else await cloudAdmin.createChannel({ model_id: model, provider_id: provider, upstream_model: upstream, priority: Number(priority), note });
      onSaved();
    } catch (failure) { onFailure(failure); } finally { setSaving(false); }
  };
  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <ADialogContent><DialogHeader><DialogTitle>{channel ? copy.channelEdit : copy.addChannel}</DialogTitle><DialogDescription>{copy.channelProviderHint}</DialogDescription></DialogHeader>
        <div className="grid gap-3">
          <Field label={copy.models}><Select value={model} onValueChange={setModel} disabled={Boolean(channel) || models.length === 0}><ASelectTrigger className="w-full"><SelectValue placeholder={models.length === 0 ? copy.noModelsYet : copy.chooseModel} /></ASelectTrigger><ASelectContent>{models.map((one) => <ASelectItem key={one.id} value={one.id}>{one.display_label}</ASelectItem>)}</ASelectContent></Select></Field>
          <Field label={copy.provider}><Select value={provider} onValueChange={setProvider} disabled={Boolean(channel) || providers.length === 0}><ASelectTrigger className="w-full"><SelectValue placeholder={providers.length === 0 ? copy.noProvidersYet : copy.chooseProvider} /></ASelectTrigger><ASelectContent>{providers.map((one) => <ASelectItem key={one.id} value={one.id}>{one.name}</ASelectItem>)}</ASelectContent></Select></Field>
          {!channel && models.length === 0 && <p className="m-0 text-xs text-destructive">{copy.noModelForChannel}</p>}
          {!channel && providers.length === 0 && <p className="m-0 text-xs text-destructive">{copy.noProviderForChannel}</p>}
          <Field label={copy.upstreamModel}><AInput value={upstream} onChange={(event) => setUpstream(event.target.value)} /></Field>
          <Field label={copy.priority}><AInput value={priority} onChange={(event) => setPriority(event.target.value)} /></Field>
          <p className="m-0 -mt-2 text-xs leading-5 text-muted-foreground">{copy.channelPriorityHint}</p>
          <Field label={copy.note}><AInput value={note} onChange={(event) => setNote(event.target.value)} /></Field>
          <div className="flex items-center justify-between gap-4 py-1">
            <span className="text-sm font-medium">{copy.enabled}</span>
            <Switch checked={enabled} onCheckedChange={setEnabled} aria-label={copy.enabled} />
          </div>
        </div>
        <DialogFooter><DialogClose asChild><AButton variant="ghost">{copy.cancel}</AButton></DialogClose><AButton onClick={() => void submit()} loading={saving} disabled={!channel && (providers.length === 0 || models.length === 0)}>{copy.save}</AButton></DialogFooter>
      </ADialogContent>
    </Dialog>
  );
}

function ChannelEnabledSwitch({ copy, channel, onChanged, onFailure }: {
  copy: Messages["admin"]; channel: AdminChannel; onChanged: () => void; onFailure: (failure: unknown) => void;
}) {
  const [busy, setBusy] = useState(false);
  const toggle = async (enabled: boolean) => {
    setBusy(true);
    try {
      await cloudAdmin.updateChannel(channel.id, {
        upstream_model: channel.upstream_model,
        priority: channel.priority,
        note: channel.note,
        enabled,
      });
      onChanged();
    } catch (failure) {
      onFailure(failure);
    } finally {
      setBusy(false);
    }
  };
  return <Switch checked={channel.enabled} disabled={busy} onCheckedChange={(enabled) => void toggle(enabled)} aria-label={`${copy.enabled}: ${channel.model_label}`} />;
}

function PlansPanel({ copy, plans, onChanged, onFailure }: {
  copy: Messages["admin"]; plans: AdminPlan[]; onChanged: () => void; onFailure: (failure: unknown) => void;
}) {
  const [dialog, setDialog] = useState<{ plan: AdminPlan | null } | null>(null);
  const [deleting, setDeleting] = useState<AdminPlan | null>(null);
  const [busy, setBusy] = useState(false);
  const remove = async () => {
    if (!deleting) return;
    setBusy(true);
    try {
      await cloudAdmin.deletePlan(deleting.slug);
      setDeleting(null);
      onChanged();
    } catch (failure) {
      onFailure(failure);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <Card className="bg-card/60 ring-border">
        <CardHeader className="flex flex-row items-center justify-between"><CardTitle>{copy.tabPlans}</CardTitle><AButton onClick={() => setDialog({ plan: null })}>{copy.addPlan}</AButton></CardHeader>
        <CardContent>
          <Table><TableHeader><TableRow><TableHead>{copy.planCode}</TableHead><TableHead>{copy.period}</TableHead><TableHead>{copy.monthlyCredits}</TableHead><TableHead>{copy.price}</TableHead><TableHead>{copy.onSale}</TableHead><TableHead /></TableRow></TableHeader>
            <TableBody>{plans.map((plan) => <TableRow key={plan.slug}><TableCell><strong className="block">{plan.slug}</strong><span className="block text-xs text-muted-foreground">{plan.name}</span>{plan.active_subscriptions > 0 && <span className="text-xs text-muted-foreground">{copy.activeSubscriptions} {plan.active_subscriptions}</span>}</TableCell><TableCell>{periodLabel(plan.period, copy)}</TableCell><TableCell>{planCreditsText(plan, copy)}</TableCell><TableCell>{money(plan.price_cents)}</TableCell><TableCell><PlanOnSaleSwitch copy={copy} plan={plan} onChanged={onChanged} onFailure={onFailure} /></TableCell><TableCell className="text-right"><div className="flex justify-end gap-2"><AButton size="sm" variant="outline" onClick={() => setDialog({ plan })}>{copy.edit}</AButton><AButton size="sm" variant="outline" className="text-destructive hover:text-destructive" onClick={() => setDeleting(plan)}>{copy.delete}</AButton></div></TableCell></TableRow>)}</TableBody>
          </Table>
          {plans.length === 0 && <Empty>{copy.noPlans}</Empty>}
        </CardContent>
      </Card>
      {dialog && <PlanDialog copy={copy} plan={dialog.plan} onClose={() => setDialog(null)} onSaved={() => { setDialog(null); onChanged(); }} onFailure={onFailure} />}
      {deleting && <DeleteResourceDialog copy={copy} title={copy.deletePlan} description={copy.deletePlanConfirm} busy={busy} onClose={() => setDeleting(null)} onConfirm={() => void remove()} />}
    </>
  );
}

function PlanDialog({ copy, plan, onClose, onSaved, onFailure }: {
  copy: Messages["admin"]; plan: AdminPlan | null; onClose: () => void; onSaved: () => void; onFailure: (failure: unknown) => void;
}) {
  const [slug, setSlug] = useState(plan?.slug ?? "");
  const [name, setName] = useState(plan?.name ?? "");
  const [period, setPeriod] = useState<AdminPlan["period"]>(plan?.period ?? "month");
  const [credits, setCredits] = useState(String(plan?.monthly_credits ?? 1000));
  const [ttl, setTtl] = useState(String(plan?.credit_ttl_days ?? 60));
  const [price, setPrice] = useState(plan?.price_cents ? (plan.price_cents / 100).toFixed(2) : "");
  const [onSale, setOnSale] = useState(plan?.on_sale ?? false);
  const [saving, setSaving] = useState(false);
  const submit = async () => {
    setSaving(true);
    try {
      const payload = { name, period, monthly_credits: Number(credits), credit_ttl_days: Number(ttl), on_sale: onSale, price_cents: price ? Math.round(Number(price) * 100) : null };
      if (plan) await cloudAdmin.updatePlan(plan.slug, payload);
      else await cloudAdmin.createPlan({ ...payload, slug });
      onSaved();
    } catch (failure) { onFailure(failure); } finally { setSaving(false); }
  };
  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <ADialogContent><DialogHeader><DialogTitle>{plan ? copy.planEdit : copy.addPlan}</DialogTitle><DialogDescription>{plan ? plan.slug : copy.planCreateDesc}</DialogDescription></DialogHeader>
        <div className="grid gap-3">
          {!plan && <Field label={copy.planCode}><AInput value={slug} placeholder="pro" onChange={(event) => setSlug(event.target.value)} /></Field>}
          {!plan && <p className="m-0 -mt-2 text-xs text-muted-foreground">{copy.planCodeHint}</p>}
          <Field label={copy.label}><AInput value={name} onChange={(event) => setName(event.target.value)} /></Field>
          <Field label={copy.period}><Select value={period} onValueChange={(value) => setPeriod(value as AdminPlan["period"])}><ASelectTrigger className="w-full"><SelectValue /></ASelectTrigger><ASelectContent><ASelectItem value="month">{copy.month}</ASelectItem><ASelectItem value="quarter">{copy.quarter}</ASelectItem><ASelectItem value="year">{copy.year}</ASelectItem></ASelectContent></Select></Field>
          <Field label={copy.monthlyCredits}><AInput value={credits} onChange={(event) => setCredits(event.target.value)} /></Field>
          <Field label={copy.ttlDays}><AInput value={ttl} onChange={(event) => setTtl(event.target.value)} /></Field>
          <Field label={copy.priceYuan}><AInput type="number" min={0} step="0.01" value={price} onChange={(event) => setPrice(event.target.value)} placeholder="39.90" /></Field>
          <p className="m-0 -mt-2 text-xs leading-5 text-muted-foreground">{copy.priceYuanHint}</p>
          {plan && plan.active_subscriptions > 0 && <p className="m-0 rounded-md bg-warning/10 px-3 py-2 text-xs leading-5 text-muted-foreground">{copy.planImpact.replace("{count}", String(plan.active_subscriptions))}</p>}
          <div className="flex items-center justify-between gap-4 py-1">
            <span className="text-sm font-medium">{copy.onSale}</span>
            <Switch checked={onSale} onCheckedChange={setOnSale} aria-label={copy.onSale} />
          </div>
        </div>
        <DialogFooter><DialogClose asChild><AButton variant="ghost">{copy.cancel}</AButton></DialogClose><AButton onClick={() => void submit()} loading={saving}>{copy.save}</AButton></DialogFooter>
      </ADialogContent>
    </Dialog>
  );
}

function PlanOnSaleSwitch({ copy, plan, onChanged, onFailure }: {
  copy: Messages["admin"]; plan: AdminPlan; onChanged: () => void; onFailure: (failure: unknown) => void;
}) {
  const [busy, setBusy] = useState(false);
  const toggle = async (onSale: boolean) => {
    setBusy(true);
    try {
      await cloudAdmin.updatePlan(plan.slug, {
        name: plan.name,
        period: plan.period,
        monthly_credits: plan.monthly_credits,
        credit_ttl_days: plan.credit_ttl_days,
        on_sale: onSale,
        price_cents: plan.price_cents,
      });
      onChanged();
    } catch (failure) {
      onFailure(failure);
    } finally {
      setBusy(false);
    }
  };
  return <Switch checked={plan.on_sale} disabled={busy} onCheckedChange={(onSale) => void toggle(onSale)} aria-label={`${copy.onSale}: ${plan.name}`} />;
}

function IpBansPanel({ copy, bans, onChanged, onFailure }: {
  copy: Messages["admin"];
  bans: AdminIpBan[];
  onChanged: () => void;
  onFailure: (failure: unknown) => void;
}) {
  const [ip, setIp] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState("");
  const add = async () => {
    if (!ip.trim()) return;
    setBusy("add");
    try {
      await cloudAdmin.banIp(ip.trim(), reason.trim());
      setIp("");
      setReason("");
      onChanged();
    } catch (failure) { onFailure(failure); } finally { setBusy(""); }
  };
  const remove = async (value: string) => {
    setBusy(value);
    try { await cloudAdmin.unbanIp(value); onChanged(); }
    catch (failure) { onFailure(failure); } finally { setBusy(""); }
  };
  return (
    <Card className="bg-card/60 ring-border">
      <CardHeader><CardTitle>{copy.tabIpBans}</CardTitle><CardDescription>{copy.ipBanHint}</CardDescription></CardHeader>
      <CardContent className="grid gap-4">
        <div className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] sm:items-end">
          <Field label={copy.ipAddress}><AInput value={ip} onChange={(event) => setIp(event.target.value)} placeholder="203.0.113.7" /></Field>
          <Field label={copy.ipReason}><AInput value={reason} onChange={(event) => setReason(event.target.value)} /></Field>
          <AButton className="w-full sm:w-auto" onClick={() => void add()} loading={busy === "add"} disabled={!ip.trim() || Boolean(busy)}>{copy.addIpBan}</AButton>
        </div>
        <Table><TableHeader><TableRow><TableHead>{copy.ipAddress}</TableHead><TableHead>{copy.ipReason}</TableHead><TableHead><span className="sr-only">{copy.delete}</span></TableHead></TableRow></TableHeader>
          <TableBody>{bans.map((ban) => <TableRow key={ban.ip}><TableCell className="font-mono">{ban.ip}</TableCell><TableCell>{ban.reason || "—"}</TableCell><TableCell className="text-right"><AButton size="sm" variant="outline" onClick={() => void remove(ban.ip)} loading={busy === ban.ip} disabled={Boolean(busy)}>{copy.unsuspend}</AButton></TableCell></TableRow>)}</TableBody>
        </Table>
        {bans.length === 0 && <Empty>{copy.noIpBans}</Empty>}
      </CardContent>
    </Card>
  );
}

function OperationsPanel({ copy, locale, orders, usage, usageDays, onUsageDaysChange, providers, models }: {
  copy: Messages["admin"];
  locale: Locale;
  orders: AdminOrder[];
  usage: AdminUsage | null;
  usageDays: number;
  onUsageDaysChange: (days: number) => void;
  providers: AdminProvider[];
  models: AdminModel[];
}) {
  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <CardTitle>{copy.usageDetails}</CardTitle>
        <div className="flex flex-wrap items-center gap-1">
          {[7, 30, 90].map((days) => (
            <AButton key={days} size="sm" variant={usageDays === days ? "default" : "outline"} onClick={() => onUsageDaysChange(days)}>
              {copy.usageDays.replace("{count}", String(days))}
            </AButton>
          ))}
        </div>
      </div>
      {usage && <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">{[[copy.usageCalls, usage.totals.calls], [copy.usageCharged, usage.totals.charged], [copy.usageInput, usage.totals.input_tokens], [copy.usageOutput, usage.totals.output_tokens]].map(([label, value]) => <Card key={String(label)} className="bg-card/60 ring-border"><CardHeader><CardDescription>{label}</CardDescription><CardTitle className="text-2xl">{value}</CardTitle></CardHeader></Card>)}</div>}
      {usage && <div className="grid gap-4 lg:grid-cols-2"><UsageTable copy={copy} title={copy.usageByDay} rows={usage.by_day.map((r) => ({ key: r.date, label: r.date, calls: r.calls, charged: r.charged }))} /><UsageTable copy={copy} title={copy.usageByModel} rows={usage.by_model.map((r) => ({ key: r.model_id, label: r.label, calls: r.calls, charged: r.charged }))} /></div>}
      {usage && <UsageByUserTable copy={copy} rows={usage.by_user} />}
      {usage && <RecentUsageTable key={usageDays} copy={copy} locale={locale} days={usageDays} providers={providers} models={models} />}
      <Card className="bg-card/60 ring-border"><CardHeader><CardTitle>{copy.orders}</CardTitle></CardHeader><CardContent><Table><TableHeader><TableRow><TableHead>{copy.orderUser}</TableHead><TableHead>{copy.plan}</TableHead><TableHead>{copy.amount}</TableHead><TableHead>{copy.status}</TableHead><TableHead>{copy.channel}</TableHead><TableHead>{copy.createdAt}</TableHead></TableRow></TableHeader><TableBody>{orders.map((order) => <TableRow key={order.id}><TableCell>{order.user?.email || order.user?.handle || "—"}</TableCell><TableCell>{order.plan?.name || "—"}</TableCell><TableCell>{money(order.amount_cents)}</TableCell><TableCell>{orderStatusLabel(order.status, copy)}</TableCell><TableCell>{orderChannelLabel(order.channel, copy)}</TableCell><TableCell>{dateTimeSeconds(order.paid_at || order.created_at, locale)}</TableCell></TableRow>)}</TableBody></Table>{orders.length === 0 && <Empty>{copy.noOrders}</Empty>}</CardContent></Card>
    </div>
  );
}

function callDuration(seconds: number | null, status: AdminUsageCall["status"], copy: Messages["admin"], locale: Locale): string {
  if (seconds == null) return status === "reserved" ? copy.usageReserved : "—";
  if (seconds < 1) return locale === "zh" ? "<1 秒" : "<1s";
  if (seconds < 60) return locale === "zh" ? `${seconds.toFixed(1)} 秒` : `${seconds.toFixed(1)}s`;
  const minutes = Math.floor(seconds / 60);
  const rest = Math.round(seconds % 60);
  if (minutes < 60) return locale === "zh" ? `${minutes} 分 ${rest} 秒` : `${minutes}m ${rest}s`;
  const hours = Math.floor(minutes / 60);
  return locale === "zh" ? `${hours} 时 ${minutes % 60} 分` : `${hours}h ${minutes % 60}m`;
}

function queueLabel(queue: AdminUsageCall["queue"], copy: Messages["admin"]): string {
  if (!queue || !queue.state) return "—";
  if (queue.state === "pending") {
    const ahead = Math.max(0, (queue.position ?? 1) - 1);
    return ahead > 0 ? `${copy.usageQueuePending} · ${copy.usageQueueAhead.replace("{count}", String(ahead))}` : copy.usageQueuePending;
  }
  return queue.length ? `${copy.usageQueueRunning} · ${copy.usageQueueBehind.replace("{count}", String(queue.length))}` : copy.usageQueueRunning;
}

function userDisplay(email: string | null, handle: string | null, id = ""): string {
  return email || handle || id || "—";
}

function UsageByUserTable({ copy, rows }: { copy: Messages["admin"]; rows: AdminUsage["by_user"] }) {
  return (
    <Card className="bg-card/60 ring-border">
      <CardHeader><CardTitle>{copy.usageByUser}</CardTitle></CardHeader>
      <CardContent>
        <Table>
          <TableHeader><TableRow><TableHead>{copy.orderUser}</TableHead><TableHead>{copy.usageCalls}</TableHead><TableHead>{copy.usageInput}</TableHead><TableHead>{copy.usageOutput}</TableHead><TableHead>{copy.usageCharged}</TableHead></TableRow></TableHeader>
          <TableBody>{rows.map((row) => (
            <TableRow key={row.user_id}>
              <TableCell><strong className="block">{userDisplay(row.email, row.handle, row.user_id)}</strong>{row.handle && row.email && <span className="text-xs text-muted-foreground">{row.handle}</span>}</TableCell>
              <TableCell>{row.calls}</TableCell>
              <TableCell>{row.input_tokens}</TableCell>
              <TableCell>{row.output_tokens}</TableCell>
              <TableCell>{row.charged}</TableCell>
            </TableRow>
          ))}</TableBody>
        </Table>
        {rows.length === 0 && <Empty>{copy.usageNoRecent}</Empty>}
      </CardContent>
    </Card>
  );
}

function RecentUsageTable({ copy, locale, days, providers, models }: {
  copy: Messages["admin"];
  locale: Locale;
  days: number;
  providers: AdminProvider[];
  models: AdminModel[];
}) {
  const [query, setQuery] = useState("");
  const deferredQuery = useDeferredValue(query);
  const [status, setStatus] = useState("all");
  const [providerId, setProviderId] = useState("all");
  const [modelId, setModelId] = useState("all");
  const [page, setPage] = useState(1);
  const pageSize = 20;
  const callsQuery = useAdminUsageCalls({
    days,
    page,
    pageSize,
    query: deferredQuery,
    status: status === "all" ? "" : status,
    providerId: providerId === "all" ? "" : providerId,
    modelId: modelId === "all" ? "" : modelId,
  });
  const data = callsQuery.data;
  const rows = data?.items ?? [];
  const pages = Math.max(1, Math.ceil((data?.total ?? 0) / pageSize));
  const reset = <T,>(setter: (value: T) => void) => (value: T) => { setter(value); setPage(1); };
  return (
    <Card className="bg-card/60 ring-border">
      <CardHeader><CardTitle>{copy.usageRecent}</CardTitle><CardDescription>{copy.usageRecentHint}</CardDescription></CardHeader>
      <CardContent className="grid gap-3">
        <div className="grid gap-2 lg:grid-cols-[minmax(0,1fr)_12rem_14rem_16rem]">
          <AInput value={query} onChange={(event) => reset(setQuery)(event.target.value)} placeholder={copy.usageSearch} className="w-full" />
          <Select value={status} onValueChange={reset(setStatus)}>
            <ASelectTrigger aria-label={copy.status}><SelectValue /></ASelectTrigger>
            <ASelectContent>
              <ASelectItem value="all">{copy.usageAll}</ASelectItem>
              <ASelectItem value="settled">{copy.usageSettled}</ASelectItem>
              <ASelectItem value="reserved">{copy.usageReserved}</ASelectItem>
              <ASelectItem value="released">{copy.usageReleased}</ASelectItem>
            </ASelectContent>
          </Select>
          <Select value={providerId} onValueChange={reset(setProviderId)}>
            <ASelectTrigger aria-label={copy.provider}><SelectValue /></ASelectTrigger>
            <ASelectContent>
              <ASelectItem value="all">{copy.usageAll}</ASelectItem>
              {providers.map((provider) => <ASelectItem key={provider.id} value={provider.id}>{provider.name}</ASelectItem>)}
            </ASelectContent>
          </Select>
          <Select value={modelId} onValueChange={reset(setModelId)}>
            <ASelectTrigger aria-label={copy.usageByModel}><SelectValue /></ASelectTrigger>
            <ASelectContent>
              <ASelectItem value="all">{copy.usageAll}</ASelectItem>
              {models.map((model) => <ASelectItem key={model.id} value={model.id}>{model.display_label}</ASelectItem>)}
            </ASelectContent>
          </Select>
        </div>
        <div className="overflow-x-auto">
          <Table>
            <TableHeader><TableRow><TableHead>{copy.createdAt}</TableHead><TableHead>{copy.orderUser}</TableHead><TableHead>{copy.usageByModel}</TableHead><TableHead>{copy.provider}</TableHead><TableHead>{copy.status}</TableHead><TableHead>{copy.usageQueue}</TableHead><TableHead>{copy.usageDuration}</TableHead><TableHead>{copy.usageInput}</TableHead><TableHead>{copy.usageOutput}</TableHead><TableHead>{copy.usageCharged}</TableHead></TableRow></TableHeader>
            <TableBody>{rows.map((row) => (
              <TableRow key={row.id}>
                <TableCell className="whitespace-nowrap text-xs text-muted-foreground">{dateTime(row.created_at, locale)}</TableCell>
                <TableCell><strong className="block">{userDisplay(row.user_email, row.user_handle, row.user_id)}</strong>{row.user_handle && row.user_email && <span className="text-xs text-muted-foreground">{row.user_handle}</span>}</TableCell>
                <TableCell>{row.model_label}</TableCell>
                <TableCell>{row.provider_name || "—"}</TableCell>
                <TableCell><Badge variant={row.status === "settled" ? "default" : row.status === "released" ? "secondary" : "outline"}>{usageStatusLabel(row.status, copy)}</Badge></TableCell>
                <TableCell className="whitespace-nowrap text-xs text-muted-foreground">{queueLabel(row.queue, copy)}</TableCell>
                <TableCell className="whitespace-nowrap text-xs text-muted-foreground">{callDuration(row.duration_seconds, row.status, copy, locale)}</TableCell>
                <TableCell>{row.input_tokens}</TableCell>
                <TableCell>{row.output_tokens}{!row.usage_reported && <span className="ml-1 text-xs text-muted-foreground">({copy.usageEstimated})</span>}</TableCell>
                <TableCell>{row.charged}</TableCell>
              </TableRow>
            ))}</TableBody>
          </Table>
        </div>
        {callsQuery.isPending ? <AdminRowsSkeleton rows={5} /> : rows.length === 0 && <Empty>{copy.usageNoRecent}</Empty>}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
          <span className="text-xs text-muted-foreground">
            {copy.usageTotal.replace("{total}", String(data?.total ?? 0))} · {copy.usagePage.replace("{page}", String(page)).replace("{pages}", String(pages))}
          </span>
          <div className="flex items-center gap-2">
            <AButton size="sm" variant="outline" onClick={() => setPage((value) => Math.max(1, value - 1))} disabled={page <= 1 || callsQuery.isFetching}>{copy.usagePrevious}</AButton>
            <AButton size="sm" variant="outline" onClick={() => setPage((value) => Math.min(pages, value + 1))} disabled={page >= pages || callsQuery.isFetching}>{copy.usageNext}</AButton>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

function usageStatusLabel(status: AdminUsageCall["status"], copy: Messages["admin"]): string {
  if (status === "reserved") return copy.usageReserved;
  if (status === "settled") return copy.usageSettled;
  return copy.usageReleased;
}

function dayLabel(value: string, locale: Locale): string {
  return new Date(`${value}T00:00:00`).toLocaleDateString(locale === "zh" ? "zh-CN" : "en", { month: "short", day: "numeric" });
}

function dayTitle(value: string, locale: Locale): string {
  return new Date(`${value}T00:00:00`).toLocaleDateString(locale === "zh" ? "zh-CN" : "en", { month: "long", day: "numeric", weekday: "short" });
}

function ChartCard({ title, description, children }: { title: string; description: string; children: ReactNode }) {
  return (
    <Card className="bg-card/60 ring-border">
      <CardHeader><CardTitle>{title}</CardTitle><CardDescription>{description}</CardDescription></CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  );
}

function CallsChart({ copy, locale, data }: { copy: Messages["admin"]; locale: Locale; data: AdminAnalytics }) {
  const config = { calls: { label: copy.usageCalls, color: "var(--tile-1)" } } satisfies ChartConfig;
  return (
    <ChartCard title={copy.usageTrend} description={`${data.from} – ${data.to}`}>
      <ChartContainer config={config} className="h-56 w-full">
        <BarChart data={data.calls} margin={{ top: 8, right: 8, left: -20, bottom: 0 }}>
          <CartesianGrid vertical={false} />
          <XAxis dataKey="date" tickLine={false} axisLine={false} tickMargin={8} minTickGap={24} tickFormatter={(value) => dayLabel(String(value), locale)} />
          <YAxis width={36} tickLine={false} axisLine={false} allowDecimals={false} />
          <ChartTooltip cursor={false} content={<ChartTooltipContent labelFormatter={(value) => dayTitle(String(value), locale)} />} />
          <Bar dataKey="calls" fill="var(--color-calls)" radius={[4, 4, 0, 0]} maxBarSize={28} />
        </BarChart>
      </ChartContainer>
    </ChartCard>
  );
}

function SignupsChart({ copy, locale, data }: { copy: Messages["admin"]; locale: Locale; data: AdminAnalytics }) {
  const config = { count: { label: copy.users, color: "var(--tile-3)" } } satisfies ChartConfig;
  return (
    <ChartCard title={copy.signupsTrend} description={`${data.totals.signups} · ${data.from} – ${data.to}`}>
      <ChartContainer config={config} className="h-56 w-full">
        <AreaChart data={data.signups} margin={{ top: 8, right: 8, left: -20, bottom: 0 }}>
          <defs>
            <linearGradient id="fill-signups" x1="0" y1="0" x2="0" y2="1">
              <stop offset="5%" stopColor="var(--color-count)" stopOpacity={0.32} />
              <stop offset="95%" stopColor="var(--color-count)" stopOpacity={0.02} />
            </linearGradient>
          </defs>
          <CartesianGrid vertical={false} />
          <XAxis dataKey="date" tickLine={false} axisLine={false} tickMargin={8} minTickGap={24} tickFormatter={(value) => dayLabel(String(value), locale)} />
          <YAxis width={36} tickLine={false} axisLine={false} allowDecimals={false} />
          <ChartTooltip cursor={false} content={<ChartTooltipContent labelFormatter={(value) => dayTitle(String(value), locale)} />} />
          <Area dataKey="count" type="monotone" stroke="var(--color-count)" strokeWidth={2} fill="url(#fill-signups)" />
        </AreaChart>
      </ChartContainer>
    </ChartCard>
  );
}

function RevenueChart({ copy, locale, data }: { copy: Messages["admin"]; locale: Locale; data: AdminAnalytics }) {
  const config = { amount_cents: { label: copy.revenue, color: "var(--tile-2)" } } satisfies ChartConfig;
  const description = `${money(data.totals.revenue_cents)} · ${data.totals.orders} ${copy.orders}`;
  if (data.totals.orders === 0) {
    return <ChartCard title={copy.revenueTrend} description={description}><p className="m-0 flex h-56 items-center justify-center text-sm text-muted-foreground">{copy.noRevenue}</p></ChartCard>;
  }
  return (
    <ChartCard title={copy.revenueTrend} description={description}>
      <ChartContainer config={config} className="h-56 w-full">
        <BarChart data={data.revenue} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
          <CartesianGrid vertical={false} />
          <XAxis dataKey="date" tickLine={false} axisLine={false} tickMargin={8} minTickGap={24} tickFormatter={(value) => dayLabel(String(value), locale)} />
          <YAxis width={56} tickLine={false} axisLine={false} tickFormatter={(value) => {
            const cents = Number(value);
            return `¥${(cents / 100).toFixed(cents % 100 === 0 ? 0 : 2)}`;
          }} />
          <ChartTooltip cursor={false} content={<ChartTooltipContent labelFormatter={(value) => dayTitle(String(value), locale)} formatter={(value) => money(Number(value))} />} />
          <Bar dataKey="amount_cents" fill="var(--color-amount_cents)" radius={[4, 4, 0, 0]} maxBarSize={28} />
        </BarChart>
      </ChartContainer>
    </ChartCard>
  );
}

function ModelShareChart({ copy, data }: { copy: Messages["admin"]; data: AdminAnalytics }) {
  const rows = data.models.slice(0, 8).map((row) => ({
    ...row,
    // 条形长度仍是调用次数;标签把同一行的积分一起写出来,否则标题说「消耗积分」图上却只有次数。
    summary: `${row.calls} · ${row.charged}`,
  }));
  const config = { calls: { label: copy.usageCalls, color: "var(--tile-4)" } } satisfies ChartConfig;
  if (rows.length === 0) return <ChartCard title={copy.usageModelShare} description={copy.noUsage}><p className="m-0 py-10 text-center text-sm text-muted-foreground">{copy.noUsage}</p></ChartCard>;
  return (
    <ChartCard title={copy.usageModelShare} description={`${copy.usageCalls} · ${copy.usageCharged}`}>
      <ChartContainer config={config} className="w-full" style={{ height: Math.max(160, rows.length * 40) }}>
        <BarChart data={rows} layout="vertical" margin={{ top: 4, right: 108, left: 4, bottom: 4 }}>
          <CartesianGrid horizontal={false} />
          <XAxis type="number" dataKey="calls" hide />
          <YAxis type="category" dataKey="label" width={128} tickLine={false} axisLine={false} />
          <ChartTooltip cursor={false} content={<ChartTooltipContent nameKey="calls" />} />
          <Bar dataKey="calls" fill="var(--color-calls)" radius={[0, 4, 4, 0]} maxBarSize={18}>
            <LabelList dataKey="summary" position="right" className="fill-muted-foreground text-[10px] tabular-nums" />
          </Bar>
        </BarChart>
      </ChartContainer>
    </ChartCard>
  );
}

function UsageTable({ copy, title, rows }: { copy: Messages["admin"]; title: string; rows: { key: string; label: string; calls: number; charged: number }[] }) {
  return <Card className="bg-card/60 ring-border"><CardHeader><CardTitle>{title}</CardTitle></CardHeader><CardContent><Table><TableHeader><TableRow><TableHead>{copy.models}</TableHead><TableHead>{copy.usageCalls}</TableHead><TableHead>{copy.usageCharged}</TableHead></TableRow></TableHeader><TableBody>{rows.map((row) => <TableRow key={row.key}><TableCell>{row.label}</TableCell><TableCell>{row.calls}</TableCell><TableCell>{row.charged}</TableCell></TableRow>)}</TableBody></Table>{rows.length === 0 && <Empty>{copy.noUsage}</Empty>}</CardContent></Card>;
}

function AuditPanel({ copy, locale, audit }: { copy: Messages["admin"]; locale: Locale; audit: AdminAudit[] }) {
  return <Card className="bg-card/60 ring-border"><CardHeader><CardTitle>{copy.tabAudit}</CardTitle></CardHeader><CardContent><Table><TableHeader><TableRow><TableHead>{copy.auditTime}</TableHead><TableHead>{copy.auditActor}</TableHead><TableHead>{copy.auditAction}</TableHead><TableHead>{copy.auditTarget}</TableHead></TableRow></TableHeader><TableBody>{audit.map((event) => <TableRow key={event.id}><TableCell>{date(event.created_at, locale)}</TableCell><TableCell>{event.actor_email}</TableCell><TableCell>{auditActionLabel(event.action, copy)}</TableCell><TableCell>{auditTargetLabel(event.target_type, copy)}:{event.target_id}</TableCell></TableRow>)}</TableBody></Table>{audit.length === 0 && <Empty>{copy.noAudit}</Empty>}</CardContent></Card>;
}
