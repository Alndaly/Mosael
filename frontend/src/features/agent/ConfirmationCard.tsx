import React from "react";
import { Ban, Check, CircleAlert, CircleHelp, Loader2, ShieldAlert, TriangleAlert, X } from "lucide-react";

import type { Confirmation } from "@/api/client";
import { useI18n } from "@/app/preferences";
import { InlineMarkdown } from "@/components/markdown/InlineMarkdown";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { IconButton } from "@/components/ui/icon-button";
import { Truncate } from "@/components/ui/truncate";
import { CardChoicesContext, type CardChoices } from "@/features/agent/cardChoices";
import { EXPIRED, expiryLabel } from "@/features/agent/cardExpiry";
import { payloadFields } from "@/features/agent/confirmationPayload";
import { FieldList } from "@/features/agent/StructuredFields";
import { HighlightedCode } from "@/features/agent/HighlightedCode";
import { NoteEditPreview } from "@/features/agent/NoteEditPreview";
import { PermissionBadge, permissionTone, type PermissionTone } from "@/features/agent/PermissionBadge";
import { SKILL_CARD_PREVIEWS } from "@/features/agent/skills/SkillCardPreviews";
import { CanvasEditPreview } from "@/features/agent/CanvasEditPreview";
import { ComputerActPreview } from "@/features/agent/ComputerActPreview";
import { HostCommandPreview } from "@/features/agent/HostCommandPreview";
import { SandboxApplyPreview } from "@/features/agent/SandboxApplyPreview";
import { cn } from "@/lib/utils";
import { FailureCard } from "@/components/failure/FailureCard";

/**
 * 一张确认卡 —— 聊天里的内联卡(InlineConfirmations,摆在发起它的那次工具调用下面)和右上角的全局中心
 * (ConfirmationCenter)共用这一个,两处只各自给「谁在请求」和底部的按钮。
 *
 * 此前两处各画一遍,而内联那份把四样东西塞进一行:图标 + 一整句摘要(连参数一行摘要一起)+
 * 句尾的「⚠️ 会在你的电脑上运行代码」+ 实心粉红的档次胶囊。窄对话栏里标题和警告各被挤成三行,
 * 下面再跟一坨转义过的 JSON。现在自上而下各占一行,每样东西只说一次:
 *
 *   请求方 ·························· 档次徽标     谁在请求、属于哪一档
 *   要做的事(一句人话,自然换行)                  后端的 headline:摘要去掉后果与参数摘要
 *   [!] 后果提示                                   后端的 warning,色调跟徽标同一张表
 *   参数表(短的键值两列,长的成块、还原换行、按语言高亮、默认只露前几行)
 *   按钮 / 终态那一行
 */
export function ConfirmationCard({
  item,
  eyebrow,
  actions,
  onDismiss,
  className,
}: {
  item: Confirmation;
  /** 头部左侧那一小行:谁在请求。 */
  eyebrow: string;
  /** 待决时的底部:按钮,或者只读时的一句话。 */
  actions?: React.ReactNode;
  /** 有结论的卡可以移走。 */
  onDismiss?: () => void;
  className?: string;
}) {
  const settled = item.status !== "pending";
  const tone = permissionTone(item.permission);
  const [values, setValues] = React.useState<Record<string, boolean>>(() => ({ ...(item.choices ?? {}) }));
  const choices = React.useMemo<CardChoices>(
    () => ({ values, set: (name, value) => setValues((current) => ({ ...current, [name]: value })) }),
    [values],
  );
  return (
    <CardChoicesContext.Provider value={choices}>
    <article
      data-confirmation-card=""
      data-status={item.status}
      className={cn(
        "grid min-w-0 grid-cols-[minmax(0,1fr)] gap-2 rounded-lg border border-border bg-panel p-3 text-ui-sm text-foreground",
        className,
      )}
    >
      <header className="flex min-w-0 items-center gap-2">
        <ShieldAlert size={14} className="shrink-0 text-muted-foreground" aria-hidden />
        <Truncate className="flex-1 text-ui-xs text-muted-foreground">{eyebrow}</Truncate>
        <PermissionBadge permission={item.permission} />
      </header>
      <p className="m-0 text-ui-sm font-semibold leading-[1.5] [overflow-wrap:anywhere]">
        <InlineMarkdown text={item.headline || item.summary || item.tool} />
      </p>
      {!settled && item.warning ? <RiskNotice tone={tone} text={item.warning} /> : null}
      {!settled ? <PayloadSection item={item} /> : null}
      {settled ? <SettledLine item={item} onDismiss={onDismiss} /> : actions}
    </article>
    </CardChoicesContext.Provider>
  );
}

const NOTICE_VARIANT: Record<PermissionTone, "destructive" | "warning" | "default"> = {
  danger: "destructive",
  caution: "warning",
  neutral: "default",
};

function RiskNotice({ tone, text }: { tone: PermissionTone; text: string }) {
  // role="note":它是卡的一部分,不是一条突发的告警 —— 卡每 1.5 秒轮询一次,不该一遍遍打断读屏。
  return (
    <Alert role="note" variant={NOTICE_VARIANT[tone]} className="px-2.5 py-2">
      <TriangleAlert size={14} aria-hidden />
      <AlertDescription className="text-ui-xs leading-[1.5]">{text}</AlertDescription>
    </Alert>
  );
}

/** 终态那一行:代替按钮。失败的把原因摆出来 —— 此前批完卡就消失,执行失败只有智能体知道。 */
function SettledLine({ item, onDismiss }: { item: Confirmation; onDismiss?: () => void }) {
  const t = useI18n();
  const { icon: Icon, label, className } = SETTLED[item.status as keyof typeof SETTLED] ?? SETTLED.approved;
  const expired = item.status === EXPIRED;
  if (item.status === "failed" && item.error) {
    //: 批准后执行失败:和别处同一份失败展示(一行档),那一句是后端摘好的,原文在点开的「详情」里
    return (
      <div className="flex min-w-0 items-start gap-2 border-t border-divider pt-2.5" data-confirmation-failed="">
        <FailureCard size="inline" lines={2} title={t(label)} summary={item.error_summary || item.error} detail={item.error_detail}
                     fix={item.error_hint} copyText={item.error} />
        {onDismiss ? (
          <IconButton variant="ghost" size="icon-xs" className="-my-1 shrink-0" label={t("confirmDismiss")} onClick={onDismiss}>
            <X />
          </IconButton>
        ) : null}
      </div>
    );
  }
  return (
    <div className="flex min-w-0 items-start gap-2 border-t border-divider pt-2.5 text-ui-xs" role="status">
      <Icon size={14} className={cn("mt-[2px] shrink-0", className, item.status === "approved" && "animate-spin")} aria-hidden />
      <div className="grid min-w-0 flex-1 gap-0.5">
        <span className={cn("font-medium", className)}>{t(expired ? expiryLabel(item.error) : label)}</span>
      </div>
      {onDismiss ? (
        <IconButton variant="ghost" size="icon-xs" className="-my-1 shrink-0" label={t("confirmDismiss")} onClick={onDismiss}>
          <X />
        </IconButton>
      ) : null}
    </div>
  );
}

const SETTLED = {
  approved: { icon: Loader2, label: "confirmStatusApproved", className: "text-muted-foreground" },
  executed: { icon: Check, label: "confirmStatusExecuted", className: "text-success" },
  rejected: { icon: X, label: "confirmStatusRejected", className: "text-muted-foreground" },
  failed: { icon: CircleAlert, label: "confirmStatusFailed", className: "text-destructive" },
  //: 批准后执行到一半后端重启:可能已经生效,也可能没有。不能写「已执行」或「失败」。
  unknown: { icon: CircleHelp, label: "confirmStatusUnknown", className: "text-warning" },
  //: 作废:这一轮已经结束,没人在等这张卡了(说法按由头,见 cardExpiry)。不是出错,不标红。
  expired: { icon: Ban, label: "confirmExpiredTurnEnded", className: "text-muted-foreground" },
} as const;

//: 计划按 Markdown 排,而 Markdown 引擎(streamdown)不该进首屏 —— 确认中心挂在外壳上(见 app/pageChunks.test.ts)。
const PlanPreview = React.lazy(() => import("@/features/agent/PlanPreview").then((module) => ({ default: module.PlanPreview })));

/**
 * 有专门画法的工具:通用参数表说不清「批了之后会变成什么样」的那几种。没列的走通用参数表。
 * 原始数据那一折所有工具都留着。
 */
const TOOL_PREVIEWS: Partial<Record<string, (payload: Record<string, unknown>, item: Confirmation) => React.ReactNode>> = {
  edit_note: (payload) => <NoteEditPreview payload={payload} />,
  //: 改 ComfyUI 画布上那张:改动清单(ADR 0042 拍板 3),清单里的节点在工作台的「助手」里能点了定位
  comfy_canvas_edit: (payload) => <CanvasEditPreview payload={payload} />,
  //: Computer Use:每一步已经写在那一句里,这里只放「做完之前允许继续操作这个应用」(ADR 0123 P2)
  computer_act: (payload) => <ComputerActPreview payload={payload} />,
  //: 本机命令:命令和目录已在那一句里,这里只放「本会话允许这个前缀在这个信任目录里运行」(ADR 0125 决定 6)
  host_run_command: (payload) => <HostCommandPreview payload={payload} />,
  //: 编码沙箱落回真目录:要批的是整份 diff,逐个文件摊开(ADR 0126 决定 5)
  sandbox_apply: (payload) => <SandboxApplyPreview payload={payload} />,
  //: 「先计划」档的计划卡:要批的是整份计划,全文摊开(ADR 0125 决定 6)
  propose_plan: (payload) => (
    <React.Suspense fallback={null}>
      <PlanPreview payload={payload} />
    </React.Suspense>
  ),
  ...SKILL_CARD_PREVIEWS,
};

/**
 * 参数表 + 原始数据。
 *
 * 载荷不收起:这张卡是智能体写操作与执行之间唯一的闸,摘要不足以构成知情同意(一个 add_node 可能
 * 藏着一段任意本地 Python)。收起的只是**长文本的后半截**,而且写明还有多少行没显示。
 */
function PayloadSection({ item }: { item: Confirmation }) {
  const t = useI18n();
  const { tool, payload } = item;
  const preview = TOOL_PREVIEWS[tool];
  const fields = preview ? [] : payloadFields(payload);
  const raw = JSON.stringify(payload, null, 2);
  if (!preview && fields.length === 0 && raw === "{}") return null;
  return (
    <section className="grid min-w-0 gap-2" aria-label={t("confirmParams")}>
      {preview ? preview((payload ?? {}) as Record<string, unknown>, item) : null}
      {fields.length > 0 ? <FieldList fields={fields} /> : null}
      <details className="group min-w-0 text-ui-xs">
        <summary className="w-fit cursor-pointer select-none text-muted-foreground hover:text-foreground">{t("confirmPayload")}</summary>
        <HighlightedCode
          code={raw}
          language="json"
          className="mt-1.5 max-h-[220px] rounded-md border border-border bg-panel-inset p-2 text-ui-2xs"
        />
      </details>
    </section>
  );
}

/**
 * 做出了结论的卡:接口回来的那一份。留在原处显示终态,直到用户移走它或换了工作区。
 *
 * 只剩全局确认中心在用,而且只留**外部智能体执行失败**的那种(见 ConfirmationCenter):那张卡没有对话可收,
 * 原因只在这里看得到。对话里的卡不再留成一张「✓ 已执行」—— 结果收进那次工具调用的一行里(见 ToolCalls)。
 *
 * `scope` 换了就当作清空,不用 effect 去追。
 */
export function useSettledCards(scope: string) {
  const [state, setState] = React.useState<{ scope: string; cards: Confirmation[] }>({ scope, cards: [] });
  const cards = state.scope === scope ? state.cards : [];
  const remember = React.useCallback(
    (card: Confirmation) =>
      setState((prev) => ({
        scope,
        cards: [...(prev.scope === scope ? prev.cards : []).filter((one) => one.id !== card.id), card],
      })),
    [scope],
  );
  const dismiss = React.useCallback(
    (id: string) =>
      setState((prev) => ({ scope, cards: (prev.scope === scope ? prev.cards : []).filter((one) => one.id !== id) })),
    [scope],
  );
  return { cards, remember, dismiss };
}
