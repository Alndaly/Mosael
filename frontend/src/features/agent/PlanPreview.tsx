import { AgentMarkdown } from "@/components/markdown/Markdown";

/**
 * 「先计划」档里那张计划卡(`propose_plan`,ADR 0125 决定 6)的正文:模型写的计划,按 Markdown 排。
 *
 * 卡上那一句只有标题;要批的是整份计划,所以全文摊开,不收进「原始数据」。批了就回到进计划档之前的那一档。
 */
export function PlanPreview({ payload }: { payload: Record<string, unknown> }) {
  const plan = typeof payload.plan === "string" ? payload.plan : "";
  if (!plan) return null;
  return (
    //: 计划里常有很长的文件路径(行内代码,中间没有空格)。确认浮层很窄:正文在放不下时任意处断行(不被截掉);
    //: 行内代码直接 break-all —— 否则整段路径先被挪到下一行,列表点孤零零留在上一行。
    <div
      className="max-h-[360px] min-w-0 overflow-y-auto border-l-2 border-border-strong pl-3 text-ui-sm [overflow-wrap:anywhere] [&_code]:break-all"
      data-slot="plan-preview"
    >
      <AgentMarkdown>{plan}</AgentMarkdown>
    </div>
  );
}
