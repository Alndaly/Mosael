import React from "react";
import {
  ChevronRight,
  FileCode2,
  FileText,
  FileWarning,
  Folder,
  FolderOpen,
  Sparkles,
  WrapText,
} from "lucide-react";

import type { AgentSkillDetail } from "@/api/client";
import { useI18n } from "@/app/preferences";
import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/ui/icon-button";
import { InlineMarkdown } from "@/components/markdown/InlineMarkdown";
import { Truncate } from "@/components/ui/truncate";
import { cn } from "@/lib/utils";
import { highlightCodeLines, languageFromPath, type CodeToken } from "@/shared/codeHighlight";
import { buildFileTree, type FolderNode, type SkillContentFile } from "@/features/agent/skills/skillFileTree";
import { formatBytes } from "@/features/agent/skills/SkillContent";

function defaultFilePath(files: readonly SkillContentFile[]): string {
  return files.find((file) => file.path === "SKILL.md")?.path ?? files[0]?.path ?? "";
}

/**
 * 只读技能详情:左边是文件导航,右边是当前文件原文。
 *
 * 比把每个文件都摊在正文里更适合带几十个参考文件、脚本和预设的技能 —— 文件树保持在一屏内,
 * 原文只在右侧滚动。文件内容仍然按**纯文本**展示(不渲染 Markdown),审阅看到的就是文件真正写了什么。
 */
export function SkillDetailView({
  skill,
  files,
}: {
  skill: AgentSkillDetail;
  files: readonly SkillContentFile[];
}) {
  const t = useI18n();
  const tree = React.useMemo(() => buildFileTree(files), [files]);
  const [activePath, setActivePath] = React.useState(() => defaultFilePath(files));
  const [openFolders, setOpenFolders] = React.useState<Set<string>>(() => new Set());
  const [dark, setDark] = React.useState(() => document.documentElement.classList.contains("dark"));
  const [wrap, setWrap] = React.useState(true);

  React.useEffect(() => {
    setActivePath(defaultFilePath(files));
    setOpenFolders(new Set());
  }, [skill.ref]);
  React.useEffect(() => {
    const root = document.documentElement;
    const observer = new MutationObserver(() => setDark(root.classList.contains("dark")));
    observer.observe(root, { attributes: true, attributeFilter: ["class"] });
    return () => observer.disconnect();
  }, []);

  const active = files.find((file) => file.path === activePath) ?? files[0] ?? null;
  const totalSize = files.reduce((sum, file) => sum + file.size, 0);
  const tokens = React.useMemo(() => {
    if (!active || active.binary || typeof active.text !== "string") return null;
    return highlightCodeLines(active.text, languageFromPath(active.path), dark ? "dark" : "light");
  }, [active, dark]);

  const toggleFolder = (path: string) => {
    setOpenFolders((current) => {
      const next = new Set(current);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
  };

  return (
    <div
      className="grid h-[min(68vh,620px)] min-h-0 grid-cols-1 grid-rows-[auto_180px_minmax(0,1fr)] overflow-hidden md:grid-cols-[240px_minmax(0,1fr)] md:grid-rows-[auto_minmax(0,1fr)]"
      data-slot="skill-detail"
    >
      <header className="col-span-full flex min-w-0 items-start gap-3 border-b border-border px-6 pb-5 pt-1">
        <div className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-secondary text-primary" aria-hidden>
          <Sparkles size={20} />
        </div>
        <div className="grid min-w-0 flex-1 gap-1.5">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <h2 className="m-0 min-w-0 break-words text-ui-lg font-semibold text-foreground">{skill.title}</h2>
            <span className="shrink-0 rounded-md bg-secondary px-1.5 py-0.5 font-mono text-ui-2xs text-muted-foreground">
              {skill.name}
            </span>
            <span
              className={cn(
                "shrink-0 rounded-md px-1.5 py-0.5 text-ui-2xs",
                skill.enabled ? "bg-secondary text-primary" : "bg-secondary text-muted-foreground",
              )}
            >
              {skill.enabled ? t("agentSkillViewEnabled") : t("agentSkillViewDisabled")}
            </span>
          </div>
          <p className="m-0 w-full whitespace-pre-wrap text-ui-sm leading-[1.6] text-muted-foreground">
            <InlineMarkdown text={skill.description} links={false} />
          </p>
          <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-ui-xs text-muted-foreground">
            <span>{skill.source_label}</span>
            {skill.license ? <span>{t("agentSkillsFieldLicense")}: {skill.license}</span> : null}
            {skill.compatibility ? <span>{t("agentSkillsFieldCompatibility")}: {skill.compatibility}</span> : null}
            {skill.argument_hint ? (
              <span className="font-mono">{t("agentSkillsFieldArgumentHint")}: {skill.argument_hint}</span>
            ) : null}
            {skill.invocation === "user" ? <span data-slot="skill-user-only">{t("agentSkillsUserOnly")}</span> : null}
          </div>
          {skill.allowed_tools ? (
            <p className="m-0 text-ui-xs text-warning" data-slot="skill-allowed-tools">
              {t("agentSkillsAllowedTools").replace("{tools}", skill.allowed_tools)}
            </p>
          ) : null}
          {(skill.unknown_fields?.length ?? 0) > 0 ? (
            <p className="m-0 text-ui-xs text-muted-foreground" data-slot="skill-unknown-fields">
              {t("agentSkillsUnknownFields").replace("{fields}", (skill.unknown_fields ?? []).join("、"))}
            </p>
          ) : null}
        </div>
      </header>

      <aside className="flex min-h-0 min-w-0 flex-col border-b border-border bg-muted md:border-r md:border-b-0">
        <div className="flex items-center justify-between gap-2 px-3 py-2.5">
          <span className="text-ui-xs font-medium text-muted-foreground">{t("agentSkillsFiles")}</span>
          <span className="text-ui-2xs tabular-nums text-muted-foreground">
            {t("agentSkillsFileCount").replace("{count}", String(files.length)).replace("{size}", formatBytes(totalSize))}
          </span>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
          {files.length === 0 ? (
            <p className="m-0 px-1 py-2 text-ui-xs text-muted-foreground">{t("agentSkillViewNoFiles")}</p>
          ) : (
            <DirectoryList
              node={tree}
              depth={0}
              activePath={active?.path ?? ""}
              openFolders={openFolders}
              onSelect={setActivePath}
              onToggle={toggleFolder}
            />
          )}
        </div>
      </aside>

      <section className="flex min-h-0 min-w-0 flex-col bg-panel">
        {active ? (
          <>
            <div className="flex min-w-0 items-center gap-2 border-b border-border px-4 py-2.5">
              {active.binary ? (
                <FileWarning size={14} className="shrink-0 text-muted-foreground" aria-hidden />
              ) : active.script ? (
                <FileCode2 size={14} className="shrink-0 text-muted-foreground" aria-hidden />
              ) : (
                <FileText size={14} className="shrink-0 text-muted-foreground" aria-hidden />
              )}
              <Truncate className="min-w-0 flex-1 font-mono text-ui-xs text-foreground">{active.path}</Truncate>
              {active.script ? (
                <span className="shrink-0 rounded-sm bg-[color-mix(in_srgb,var(--warning)_14%,transparent)] px-1 text-ui-2xs text-warning">
                  {t("agentSkillsScriptBadge")}
                </span>
              ) : null}
              <span className="shrink-0 tabular-nums text-ui-2xs text-muted-foreground">
                {formatBytes(active.size)}
              </span>
              <IconButton
                label={t("agentSkillViewWrapLines")}
                aria-pressed={wrap}
                tooltipSide="bottom"
                onClick={() => setWrap((value) => !value)}
              >
                <WrapText size={14} aria-hidden />
              </IconButton>
            </div>
            <div className="min-h-0 flex-1 overflow-auto" data-skill-file={active.path}>
              {active.binary ? (
                <div className="flex h-full flex-col items-center justify-center gap-2 p-8 text-center">
                  <FileWarning size={22} className="text-muted-foreground" aria-hidden />
                  <p className="m-0 text-ui-sm text-foreground">
                    {t("agentSkillsBinary").replace("{size}", formatBytes(active.size))}
                  </p>
                  <p className="m-0 text-ui-xs text-muted-foreground">{t("agentSkillViewBinaryBody")}</p>
                </div>
              ) : typeof active.text === "string" ? (
                <pre
                  className={cn(
                    "m-0 p-4 font-mono text-ui-xs leading-[1.65] text-foreground",
                    wrap ? "w-full" : "w-max min-w-full",
                  )}
                >
                  <code className="block">
                    {(tokens ?? active.text.split("\n").map((content): CodeToken[] => [{ content }])).map((line, index) => (
                      <span key={index} className="grid grid-cols-[3.5rem_minmax(0,1fr)]">
                        <span className="select-none pr-4 text-right text-muted-foreground">{index + 1}</span>
                        <span className={wrap ? "min-w-0 whitespace-pre-wrap break-words" : "whitespace-pre"}>
                          {line.map((token, tokenIndex) => {
                            const italic = Boolean(token.fontStyle && token.fontStyle & 1);
                            const bold = Boolean(token.fontStyle && token.fontStyle & 2);
                            return (
                              <span
                                key={tokenIndex}
                                style={{
                                  color: token.color,
                                  fontStyle: italic ? "italic" : undefined,
                                  fontWeight: bold ? 700 : undefined,
                                }}
                              >
                                {token.content || " "}
                              </span>
                            );
                          })}
                        </span>
                      </span>
                    ))}
                  </code>
                </pre>
              ) : (
                <p className="m-0 p-6 text-ui-sm text-muted-foreground">{t("agentSkillViewSelectHint")}</p>
              )}
            </div>
          </>
        ) : (
          <div className="flex h-full flex-col items-center justify-center gap-2 p-8 text-center">
            <FileText size={22} className="text-muted-foreground" aria-hidden />
            <p className="m-0 text-ui-sm text-muted-foreground">{t("agentSkillViewSelectHint")}</p>
          </div>
        )}
      </section>
    </div>
  );
}

function DirectoryList({
  node,
  depth,
  activePath,
  openFolders,
  onSelect,
  onToggle,
}: {
  node: FolderNode;
  depth: number;
  activePath: string;
  openFolders: Set<string>;
  onSelect: (path: string) => void;
  onToggle: (path: string) => void;
}) {
  const t = useI18n();
  return (
    <div className={cn("grid min-w-0 gap-1", depth > 0 && "ml-2 pl-1")}>
      {node.files.map((file) => {
        const active = file.path === activePath;
        const basename = file.path.split("/").pop() ?? file.path;
        return (
          <Button
            key={file.path}
            variant="ghost"
            size="xs"
            aria-current={active ? "true" : undefined}
            className={cn(
              "w-full justify-start gap-1.5 font-normal",
              active && "bg-secondary text-foreground hover:bg-secondary",
            )}
            onClick={() => onSelect(file.path)}
          >
            {file.binary ? (
              <FileWarning size={13} className="shrink-0 text-muted-foreground" aria-hidden />
            ) : file.script ? (
              <FileCode2 size={13} className="shrink-0 text-muted-foreground" aria-hidden />
            ) : (
              <FileText size={13} className="shrink-0 text-muted-foreground" aria-hidden />
            )}
            <Truncate text={file.path} className="min-w-0 flex-1 text-left font-mono text-ui-xs">{basename}</Truncate>
            {file.script ? (
              <span
                className="size-1.5 shrink-0 rounded-full bg-warning"
                aria-label={t("agentSkillsScriptBadge")}
              />
            ) : null}
          </Button>
        );
      })}
      {node.folders.map((folder) => {
        const open = openFolders.has(folder.path);
        return (
          <div key={folder.path} className="min-w-0" data-skill-folder={folder.path}>
            <Button
              variant="ghost"
              size="xs"
              aria-expanded={open}
              className="w-full justify-start gap-1.5 font-normal"
              onClick={() => onToggle(folder.path)}
            >
              <ChevronRight
                size={12}
                className={cn("shrink-0 transition-transform", open && "rotate-90")}
                aria-hidden
              />
              {open ? (
                <FolderOpen size={13} className="shrink-0 text-muted-foreground" aria-hidden />
              ) : (
                <Folder size={13} className="shrink-0 text-muted-foreground" aria-hidden />
              )}
              <Truncate className="min-w-0 flex-1 text-left text-ui-xs text-foreground">{folder.name}</Truncate>
              <span className="shrink-0 tabular-nums text-ui-2xs text-muted-foreground">{folder.count}</span>
            </Button>
            {open ? (
              <DirectoryList
                node={folder}
                depth={depth + 1}
                activePath={activePath}
                openFolders={openFolders}
                onSelect={onSelect}
                onToggle={onToggle}
              />
            ) : null}
          </div>
        );
      })}
    </div>
  );
}
