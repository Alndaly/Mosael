import React from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Scissors, SlidersHorizontal, Sparkles, X } from "lucide-react";
import { toast } from "sonner";

import { agentKeys } from "@/api/queryKeys";
import { draftSkillFromSession, removeSessionAllowance, revokeCommandAllowance } from "@/api/client";
import { errorText } from "@/api/errorMessage";
import type { components } from "@/api/generated/schema";
import { useI18n } from "@/app/preferences";
import { ContextMeter, type ContextInfo } from "@/features/agent/ContextMeter";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { IconButton } from "@/components/ui/icon-button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useSessionSettings } from "@/features/agent/currentAgentSession";
import type { AgentPlace } from "@/features/agent/places";
import { ACCENT, PERMISSION_MODE_ICON, PermissionModePicker, permissionModeOf } from "@/features/agent/PermissionModePicker";
import { PermissionBadge } from "@/features/agent/PermissionBadge";
import { AnalysisModePicker } from "@/features/agent/AnalysisModePicker";
import { ThinkingLevelPicker } from "@/features/agent/ThinkingLevelPicker";
import { SkillEditorDialog, type SkillEditorTarget } from "@/features/agent/skills/SkillEditorDialog";
import { Truncate } from "@/components/ui/truncate";
import { Hint } from "@/components/ui/tooltip";

type AgentSession = components["schemas"]["AgentSessionOut"];

/**
 * 输入框上的「会话设置」——分析方式、思考档位、上下文整理收进一个弹出层。
 *
 * **为什么收起来**:此前它们和模式切换、附件、模型、水位、发送一起平铺在一行,八个控件挤在
 * 输入框下方,最常用的(打字、发送)和最少用的(分析方式)权重完全一样。按使用频率分层之后,
 * 主行只留每次都要看的三样,其余进这里 —— 它们是"配好就不再动"的东西。
 *
 * **两个页面共用**:AI Studio 和工作流助手此前各写各的工具行,同一个功能在两边的位置、
 * 顺序、有无都不一致。抽成一个组件,改一次两边同时生效。
 *
 * **草稿上也在**:第一条消息发出之前,正是定权限、思考档位的时候。此前这里没有会话就整块不渲染,于是第一轮只能
 * 按默认值跑。现在照默认值显示,选了记在草稿上,第一句话发出去建会话时一起带上(见 useSessionSettings)—— 不为了
 * 记一个选择先建一段空对话。
 */
export function SessionSettingsMenu({
  workspaceId,
  place,
  session,
  context,
  onCompact,
  compacting,
}: {
  workspaceId: string;
  place: AgentPlace;
  session: AgentSession | null;
  context?: ContextInfo | null;
  onCompact?: () => void;
  compacting?: boolean;
}) {
  const t = useI18n();
  const qc = useQueryClient();
  const [open, setOpen] = React.useState(false);
  // 收起状态下也要看得见现在是哪一档:用户不知道自己此刻授权了什么,就等于没有授权。
  // 默认档不显示 —— 一个"一切正常"的常驻标记只会变成背景噪音。
  const mode = permissionModeOf(useSessionSettings(workspaceId, place, session).settings);
  const ModeIcon = PERMISSION_MODE_ICON[mode];
  //: 「存成技能」(ADR 0040 §7):用这次对话的模型起草一份 SKILL.md,填进编辑表单,人改完才保存。
  const [skillDraft, setSkillDraft] = React.useState<SkillEditorTarget | null>(null);
  const draft = useMutation({
    mutationFn: () => draftSkillFromSession(String(session?.id)),
    onSuccess: (drafted) => {
      setOpen(false);
      setSkillDraft({ kind: "create", draft: drafted, fromConversation: true });
    },
    onError: (error) => toast.error(errorText(error)),
  });
  //: 「本会话始终允许」不是一次性的隐藏状态:它一直生效到移除或会话结束。给它一个可见、可撤销的入口,
  //: 否则用户点过之后只能靠新建对话来恢复逐条确认。
  const removeAllowance = useMutation({
    mutationFn: (tool: string) => removeSessionAllowance(String(session?.id), tool),
    onSuccess: () => {
      if (session) void qc.invalidateQueries({ queryKey: agentKeys.session(session.id) });
    },
    onError: (error) => toast.error(errorText(error)),
  });
  //: 命令前缀授权(ADR 0125 决定 6)和「始终允许」同理:一直生效到撤掉或会话结束,所以同样摆出来、一条条能撤。
  const revokeCommand = useMutation({
    mutationFn: (allowanceId: string) => revokeCommandAllowance(String(session?.id), allowanceId),
    onSuccess: () => {
      if (session) void qc.invalidateQueries({ queryKey: agentKeys.session(session.id) });
    },
    onError: (error) => toast.error(errorText(error)),
  });

  return (
    <>
    <SkillEditorDialog workspaceId={workspaceId} target={skillDraft} onClose={() => setSkillDraft(null)} />
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <IconButton
          variant="ghost"
          size="icon-xs"
          className="relative"
          label={t("agentSessionSettings")}
        >
          <SlidersHorizontal size={14} />
          {mode !== "manual" && (
            <span
              className={cn(
                "absolute right-1 top-1 size-1.5 rounded-full",
                mode === "bypass" ? "bg-destructive" : "bg-primary",
              )}
            />
          )}
        </IconButton>
      </PopoverTrigger>
      <PopoverContent align="start" className="grid w-[260px] gap-2 p-2.5">
        {/* 权限模式排在最前:它决定智能体能不问就做什么,是这里分量最重的一项。 */}
        <div className="grid gap-1.5">
          <span className="flex items-center gap-1.5 text-ui-xs font-medium text-muted-foreground">
            <ModeIcon size={12} className={ACCENT[mode]} /> {t("permModeLabel")}
          </span>
          <PermissionModePicker workspaceId={workspaceId} place={place} session={session} />
        </div>
        {session && (session.auto_allow_tools?.length ?? 0) > 0 && (
          <div className="grid gap-1.5 border-t border-border pt-2.5" data-session-allowances="">
            <span className="text-ui-xs font-medium text-muted-foreground">{t("permAllowancesTitle")}</span>
            <p className="m-0 text-ui-2xs leading-snug text-muted-foreground">{t("permAllowancesHint")}</p>
            <div className="grid max-h-32 gap-1 overflow-y-auto">
              {(session.auto_allow_tools ?? []).map((entry) => (
                <div key={entry.tool} className="flex min-w-0 items-center gap-1.5">
                  <Truncate className="min-w-0 flex-1 font-mono text-ui-xs">{entry.tool}</Truncate>
                  <PermissionBadge permission={entry.permission} />
                  <IconButton
                    variant="ghost"
                    size="icon-xs"
                    className="-my-1 shrink-0"
                    label={t("permAllowancesRemove").replace("{tool}", entry.tool)}
                    loading={removeAllowance.isPending}
                    disabled={removeAllowance.isPending}
                    onClick={() => removeAllowance.mutate(entry.tool)}
                  >
                    <X size={12} />
                  </IconButton>
                </div>
              ))}
            </div>
          </div>
        )}
        {session && (session.command_allowances?.length ?? 0) > 0 && (
          <div className="grid gap-1.5 border-t border-border pt-2.5" data-command-allowances="">
            <span className="text-ui-xs font-medium text-muted-foreground">{t("permCommandAllowancesTitle")}</span>
            <p className="m-0 text-ui-2xs leading-snug text-muted-foreground">{t("permCommandAllowancesHint")}</p>
            <div className="grid max-h-32 gap-1 overflow-y-auto">
              {(session.command_allowances ?? []).map((entry) => {
                const command = entry.prefix.join(" ");
                return (
                  <div key={entry.id} className="flex min-w-0 items-center gap-1.5">
                    <div className="grid min-w-0 flex-1">
                      <Truncate className="font-mono text-ui-xs">{command}</Truncate>
                      <Truncate className="text-ui-2xs text-muted-foreground">{entry.root}</Truncate>
                    </div>
                    <IconButton
                      variant="ghost"
                      size="icon-xs"
                      className="-my-1 shrink-0"
                      label={t("permCommandAllowancesRemove").replace("{command}", command)}
                      loading={revokeCommand.isPending}
                      disabled={revokeCommand.isPending}
                      onClick={() => revokeCommand.mutate(entry.id)}
                    >
                      <X size={12} />
                    </IconButton>
                  </div>
                );
              })}
            </div>
          </div>
        )}
        <div className="grid gap-1.5">
          <span className="text-ui-xs font-medium text-muted-foreground">{t("agentThinkingLevel")}</span>
          <ThinkingLevelPicker workspaceId={workspaceId} place={place} session={session} />
        </div>
        {/* 分析方式是**会话**的属性,后端对每个入口都照它注入(domain/agent/prompt.py)。
            此前画布助手这里把它藏了(「工作流助手不做素材分析」),可同一个面板也挂在剪辑、画板、
            3D 场景上,同一个会话在工作台设了「逐帧」,到这里看不见却照样生效。 */}
        <div className="grid gap-1.5">
          <span className="text-ui-xs font-medium text-muted-foreground">{t("analysisModeLabel")}</span>
          <AnalysisModePicker workspaceId={workspaceId} place={place} session={session} />
        </div>
        {/* 水位与「立即整理」放在一起:它们是同一件事的两半 —— 看还剩多少、据此决定要不要整理。
            拆开放会让读数变成一个没有下文的数字,而按钮变成一个不知道该不该按的操作。
            输入框那一行因此不再重复显示它。 */}
        {context && context.window > 0 && (
          <div className="grid gap-2 border-t border-border pt-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-ui-xs font-medium text-muted-foreground">{t("agentContextTitle")}</span>
              <ContextMeter context={context} compacting={compacting} />
            </div>
            {onCompact && (
              <Button
                variant="outline"
                size="sm"
                className="w-full"
                disabled={compacting}
                // **不关弹出层**:水位条就在这个按钮上面,整理的结果(剩余百分比变化)
                // 恰恰在这里显示。关掉它等于把用户刚触发的那件事的结果藏起来。
                onClick={() => onCompact()}
              >
                <Scissors size={12} /> {t("agentCompactNow")}
              </Button>
            )}
          </div>
        )}
        {/* 把这段对话里做成了的事存成一份做法,以后同类的事照它做。要一次模型调用,所以是按钮,不是自动的。 */}
        {session && (
          <div className="border-t border-border pt-2.5">
            <Hint label={t("agentSkillSaveAsHint")}>
              <Button variant="outline" size="sm" className="w-full" loading={draft.isPending} onClick={() => draft.mutate()}>
                <Sparkles size={12} /> {t("agentSkillSaveAs")}
              </Button>
            </Hint>
          </div>
        )}
      </PopoverContent>
    </Popover>
    </>
  );
}
