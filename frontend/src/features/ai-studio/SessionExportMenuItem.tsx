import { FileOutput } from "lucide-react";
import { toast } from "sonner";

import { exportAgentSession, type AgentExportFormat } from "@/api/client";
import { errorText } from "@/api/errorMessage";
import { useI18n } from "@/app/preferences";
import { ContextMenuItem, ContextMenuSub, ContextMenuSubContent, ContextMenuSubTrigger } from "@/components/ui/context-menu";
import { MenuItemBody } from "@/components/ui/menu";
import { saveBlobToDisk } from "@/lib/download";

/**
 * 对话那一行右键菜单里的「导出」(ADR 0126 决定 3)。
 *
 * **放在对话的菜单里,不放在「会话设置」里**:设置是「这段对话怎么跑」(权限、思考、分析方式),导出是对这段对话
 * **做一件事** —— 和改名、收进分组、共享、删除同一类,同一个位置。
 *
 * 两种格式各一项,第二行说给谁用:Markdown 给人读,JSONL 给机器读(一行一条记录,也是评测用例的原料)。
 * 文件名由后端按标题与日期定;桌面壳里走系统保存框(`saveBlobToDisk`)。
 */
export function SessionExportMenuItem({ sessionId }: { sessionId: string }) {
  const t = useI18n();
  const formats: { format: AgentExportFormat; label: string; description: string }[] = [
    { format: "markdown", label: t("agentSessionExportMarkdown"), description: t("agentSessionExportMarkdownHint") },
    { format: "jsonl", label: t("agentSessionExportJsonl"), description: t("agentSessionExportJsonlHint") },
  ];
  const run = async (format: AgentExportFormat) => {
    try {
      const { blob, filename } = await exportAgentSession(sessionId, format);
      saveBlobToDisk(blob, filename);
    } catch (error) {
      toast.error(errorText(error));
    }
  };
  return (
    <ContextMenuSub>
      <ContextMenuSubTrigger>
        <MenuItemBody icon={<FileOutput />} label={t("agentSessionExport")} />
      </ContextMenuSubTrigger>
      <ContextMenuSubContent>
        {formats.map(({ format, label, description }) => (
          <ContextMenuItem key={format} onSelect={() => void run(format)}>
            <MenuItemBody inset label={label} description={description} />
          </ContextMenuItem>
        ))}
      </ContextMenuSubContent>
    </ContextMenuSub>
  );
}
