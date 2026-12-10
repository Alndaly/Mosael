"use client";

/**
 * 管理台唯一的取数入口。**同一份表只读这一份缓存**:
 * 概览卡片、账号、模型、供应商、通道、套餐、订单、用量、审计各一个键(见 `lib/queryKeys.ts`)。
 *
 * 写操作不在这里包 mutation:管理动作完成后由调用点按影响面点名
 * `invalidateQueries` —— 例如改供应商会同时刷供应商、通道、模型(可用通道路由变了)和概览。
 * 管理员退出登录时整组 `removeQueries`,不从缓存里留给下一个登录的人。
 */
import { useQuery } from "@tanstack/react-query";

import { cloudAdmin, type AdminUsersQuery } from "@/lib/cloud";

import { queryKeys } from "./queryKeys";

/**
 * 写操作后的缓存失效表。**新增 / 删除 / 编辑一律从这里选一行**:
 * - 账号(角色 / 积分 / 订阅 / 重置密码)→ 账号、概览、审计
 * - 模型 → 模型、概览、审计
 * - 供应商 → 供应商、通道(名字 / 地址)、模型(可用路由)、概览、审计
 * - 通道 → 通道、模型、概览、审计
 * - 套餐 → 套餐、概览、审计
 *
 * 用整组前缀而不是在组件里各写各的,删掉一条路由或改一个名字时不会漏刷另一张表。
 */
export const adminInvalidation = {
  all: [queryKeys.admin()],
  user: [queryKeys.adminUsers(), queryKeys.adminOverview(), queryKeys.adminAnalytics(), queryKeys.adminAudit()],
  model: [queryKeys.adminModels(), queryKeys.adminOverview(), queryKeys.adminAudit()],
  provider: [
    queryKeys.adminProviders(),
    queryKeys.adminChannels(),
    queryKeys.adminModels(),
    queryKeys.adminOverview(),
    queryKeys.adminAudit(),
  ],
  channel: [queryKeys.adminChannels(), queryKeys.adminModels(), queryKeys.adminOverview(), queryKeys.adminAudit()],
  plan: [queryKeys.adminPlans(), queryKeys.adminOverview(), queryKeys.adminAudit()],
  group: [queryKeys.adminGroups(), queryKeys.adminAudit()],
  broadcast: [queryKeys.adminBroadcasts(), queryKeys.adminSmsTemplates()],
  smsTemplates: [queryKeys.adminSmsTemplates(), queryKeys.adminBroadcasts()],
  ip: [queryKeys.adminIpBans(), queryKeys.adminAudit()],
} as const satisfies Record<string, readonly (readonly unknown[])[]>;

export function useAdminOverview() {
  return useQuery({ queryKey: queryKeys.adminOverview(), queryFn: cloudAdmin.overview });
}

export function useAdminUsers(params: AdminUsersQuery) {
  return useQuery({ queryKey: queryKeys.adminUsers(params), queryFn: () => cloudAdmin.users(params) });
}

export function useAdminModels() {
  return useQuery({ queryKey: queryKeys.adminModels(), queryFn: async () => (await cloudAdmin.models()).models });
}

export function useAdminPrices(modelId: string) {
  return useQuery({
    queryKey: queryKeys.adminPrices(modelId),
    queryFn: async () => (await cloudAdmin.prices(modelId)).prices,
  });
}

export function useAdminProviderModels(providerId: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.adminProviderModels(providerId),
    queryFn: async () => (await cloudAdmin.providerModels(providerId)).models,
    enabled,
    retry: false,
  });
}

export function useAdminProviders() {
  return useQuery({
    queryKey: queryKeys.adminProviders(),
    queryFn: async () => (await cloudAdmin.providers()).providers,
  });
}

export function useAdminChannels() {
  return useQuery({
    queryKey: queryKeys.adminChannels(),
    queryFn: async () => (await cloudAdmin.channels()).channels,
  });
}

export function useAdminPlans() {
  return useQuery({ queryKey: queryKeys.adminPlans(), queryFn: async () => (await cloudAdmin.plans()).plans });
}

export function useAdminGroups() {
  return useQuery({ queryKey: queryKeys.adminGroups(), queryFn: async () => (await cloudAdmin.groups()).groups });
}

export function useAdminGroupMembers(id: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.adminGroupMembers(id),
    queryFn: () => cloudAdmin.groupMembers(id),
    enabled,
  });
}

export function useAdminSmsTemplates() {
  return useQuery({
    queryKey: queryKeys.adminSmsTemplates(),
    queryFn: cloudAdmin.smsTemplates,
  });
}

export function useAdminBroadcasts(enabled = true) {
  return useQuery({
    queryKey: queryKeys.adminBroadcasts(),
    queryFn: async () => (await cloudAdmin.broadcasts(50)).broadcasts,
    enabled,
    refetchInterval: (query) =>
      (query.state.data ?? []).some((one) => one.status === "queued" || one.status === "running") ? 2000 : false,
  });
}

export function useAdminBroadcast(id: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.adminBroadcast(id),
    queryFn: async () => (await cloudAdmin.broadcast(id)).broadcast,
    enabled,
    refetchInterval: (query) =>
      query.state.data?.status === "queued" || query.state.data?.status === "running" ? 2000 : false,
  });
}

export function useAdminIpBans() {
  return useQuery({ queryKey: queryKeys.adminIpBans(), queryFn: async () => (await cloudAdmin.ipBans()).bans });
}

export function useAdminOrders() {
  return useQuery({ queryKey: queryKeys.adminOrders(), queryFn: async () => (await cloudAdmin.orders()).orders });
}

export function useAdminAnalytics(days = 30) {
  return useQuery({ queryKey: queryKeys.adminAnalytics(days), queryFn: () => cloudAdmin.analytics(days) });
}

export function useAdminUsage(days = 7) {
  return useQuery({ queryKey: queryKeys.adminUsage(days), queryFn: () => cloudAdmin.usage(days) });
}

export function useAdminUsageCalls(params: {
  days: number;
  page: number;
  pageSize: number;
  query: string;
  status: string;
  providerId: string;
  modelId: string;
}) {
  return useQuery({
    queryKey: queryKeys.adminUsageCalls(params),
    queryFn: () => cloudAdmin.usageCalls(params),
  });
}

export function useAdminAudit() {
  return useQuery({ queryKey: queryKeys.adminAudit(), queryFn: async () => (await cloudAdmin.audit()).events });
}
