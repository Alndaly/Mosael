import { useI18n } from "@/app/preferences";
import { Truncate } from "@/components/ui/truncate";
import { HighlightedCode } from "@/features/agent/HighlightedCode";
import { formatBytes } from "@/lib/bytes";

/**
 * 编码沙箱落回真目录那张卡(`sandbox_apply`,ADR 0126 决定 5):要批的是**整份 diff**。
 *
 * 后端开卡时把每个文件算好放在 `_files` 里(真目录此刻 → 副本里那一份的 unified diff)。这里逐个文件摆:路径、新增 / 修改 / 删除、
 * diff 本身;二进制或太大的文件只写大小。真目录里拷出来之后又被改过的(`conflict`)批了也**不会**覆盖 —— 那一行写明,
 * 人能看见副本里的那一版会被留下、不落。不收起:这张卡是写回用户真文件之前唯一的闸,折起来等于没给人看。
 */
type SandboxFile = {
  path: string;
  status: "added" | "modified" | "deleted";
  diff: string;
  binary: boolean;
  conflict: boolean;
  size: number;
};

const STATUS_LABEL = {
  added: "sandboxApplyAdded",
  modified: "sandboxApplyModified",
  deleted: "sandboxApplyDeleted",
} as const;

function files(value: unknown): SandboxFile[] {
  return Array.isArray(value) ? (value as SandboxFile[]) : [];
}

export function SandboxApplyPreview({ payload }: { payload: Record<string, unknown> }) {
  const listed = files(payload._files);
  return (
    <ol className="m-0 grid min-w-0 list-none gap-2 p-0" data-slot="sandbox-apply-files">
      {listed.map((file) => (
        <SandboxFileDiff key={file.path} file={file} />
      ))}
    </ol>
  );
}

function SandboxFileDiff({ file }: { file: SandboxFile }) {
  const t = useI18n();
  return (
    <li className="grid min-w-0 gap-1" data-sandbox-file={file.path}>
      <span className="flex min-w-0 items-baseline gap-2 text-ui-xs">
        <Truncate className="min-w-0 font-mono text-foreground">{file.path}</Truncate>
        <span className="shrink-0 text-muted-foreground">{t(STATUS_LABEL[file.status])}</span>
      </span>
      {file.conflict ? <span className="text-ui-xs text-warning">{t("sandboxApplyConflict")}</span> : null}
      {file.binary ? (
        <span className="text-ui-xs text-muted-foreground">{t("sandboxApplyBinary").replace("{size}", formatBytes(file.size))}</span>
      ) : file.diff ? (
        <HighlightedCode
          code={file.diff}
          language="diff"
          className="max-h-[320px] rounded-md border border-border bg-panel-inset p-2 text-ui-2xs"
        />
      ) : null}
    </li>
  );
}
