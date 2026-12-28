import { CANVAS_WINDOW_SURFACE_CLASS } from "@/components/app/canvasPanelLayout";
import { cn } from "@/lib/utils";
import React from "react";
import Placeholder from "@tiptap/extension-placeholder";
import {
  EditorContent,
  type JSONContent,
  useEditor,
} from "@tiptap/react";
import { CommentMembers, commentExtensions, COMMENT_TEXT } from "./commentDocument";
import { Send, X } from "lucide-react";

import type { WorkspaceMember } from "@/api/client";
import { useI18n } from "@/app/preferences";
import { ImeComposition } from "@/components/app/imeComposition";
import { RefSuggestion } from "@/components/app/refSuggestion";
import { useSuggestionMenu } from "@/components/app/suggestionMenu";
import { IconButton } from "@/components/ui/icon-button";
import { Truncate } from "@/components/ui/truncate";
import { formatCombo, isImeKeystroke, isSubmitChord } from "@/lib/shortcuts";

export type CommentDocument = JSONContent;

export interface CommentDraft {
  body: string;
  bodyDocument: CommentDocument;
  mentionedUserIds: string[];
}

/** Extract immutable user IDs from the editor document; labels are presentation only. */
export function collectMentionedUserIds(document: CommentDocument | null): string[] {
  const found: string[] = [];
  const walk = (node: Record<string, unknown>) => {
    if (node.type === "userMention") {
      const userId = String((node.attrs as Record<string, unknown> | undefined)?.userId ?? "");
      if (userId && !found.includes(userId)) found.push(userId);
    }
    for (const child of (node.content as Record<string, unknown>[] | undefined) ?? []) walk(child);
  };
  if (document) walk(document as Record<string, unknown>);
  return found;
}

export function CommentComposer({
  members,
  onSubmit,
  onCancel,
  initialContent,
  editing = false,
}: {
  members: WorkspaceMember[];
  initialContent?: CommentDocument;
  editing?: boolean;
  onSubmit: (draft: CommentDraft) => Promise<unknown>;
  onCancel: () => void;
}) {
  const t = useI18n();
  const membersRef = React.useRef(members);
  membersRef.current = members;
  const [submitting, setSubmitting] = React.useState(false);
  const [empty, setEmpty] = React.useState(true);
  const menu = useSuggestionMenu<WorkspaceMember>({ emptyHint: () => t("commentMentionEmpty") });
  const submitRef = React.useRef<() => void>(() => undefined);

  const editor = useEditor({
    content: initialContent,
    onCreate: ({ editor: instance }) => setEmpty(!instance.getText().trim()),
    extensions: [
      ImeComposition,
      ...commentExtensions(),
      Placeholder.configure({ placeholder: t("commentCanvasPlaceholder") }),
      RefSuggestion.configure({
        suggestion: {
          char: "@",
          allowedPrefixes: null,
          items: ({ query }) => {
            const needle = query.trim().toLocaleLowerCase();
            return membersRef.current
              .filter((member) => member.username || member.display_name)
              .filter((member) => {
                if (!needle) return true;
                return `${member.display_name} ${member.username}`.toLocaleLowerCase().includes(needle);
              })
              .slice(0, 10);
          },
          command: ({ editor: instance, range, props }) => {
            const member = props as unknown as WorkspaceMember;
            instance
              .chain()
              .focus()
              .deleteRange(range)
              .insertContent([
                {
                  type: "userMention",
                  attrs: { userId: member.user_id, label: member.display_name || member.username },
                },
                { type: "text", text: " " },
              ])
              .run();
          },
          render: menu.render,
        },
      }),
    ],
    autofocus: "end",
    editorProps: {
      attributes: {
        class: cn(COMMENT_TEXT, "nodrag nopan min-h-20 max-h-64 overflow-y-auto w-full cursor-text px-3 py-3 outline-none"),
        "aria-label": t("commentCanvasPlaceholder"),
      },
      handleKeyDown: (_view, event) => {
        //: 组词中的 Esc 是放弃候选、Enter 是上屏，都不是这里的关闭 / 提交。
        if (isImeKeystroke(event)) return false;
        if (event.key === "Escape") {
          onCancel();
          return true;
        }
        if (isSubmitChord(event)) {
          event.preventDefault();
          submitRef.current();
          return true;
        }
        return false;
      },
    },
    onUpdate: ({ editor: instance }) => {
      //: 组词中的候选不交出去;组词结束由 ImeComposition 补发一次 update。
      if (instance.view.composing) return;
      setEmpty(!instance.getText().trim());
    },
  });

  const submit = React.useCallback(() => {
    if (!editor || !editor.getText().trim() || submitting) return;
    const bodyDocument = editor.getJSON() as CommentDocument;
    setSubmitting(true);
    void onSubmit({
      body: editor.getText({ blockSeparator: "\n" }).trim(),
      bodyDocument,
      mentionedUserIds: collectMentionedUserIds(bodyDocument),
    }).catch(() => undefined).finally(() => setSubmitting(false));
  }, [editor, onSubmit, submitting]);
  submitRef.current = submit;

  return (
    <CommentMembers.Provider value={members}>
    <div
      className={cn(CANVAS_WINDOW_SURFACE_CLASS, "nodrag nopan pointer-events-auto w-72 cursor-default overflow-hidden")}
      onPointerDown={(event) => event.stopPropagation()}
      onMouseDown={(event) => event.stopPropagation()}
      onClick={(event) => event.stopPropagation()}
      onDoubleClick={(event) => event.stopPropagation()}
    >
      <EditorContent editor={editor} />
      <div className="flex items-center justify-between border-t border-divider px-2 py-1.5">
        <span className="text-ui-2xs text-muted-foreground">{t("commentMentionHint")}</span>
        <div className="flex items-center gap-1">
          <IconButton variant="ghost" size="icon-xs" onClick={onCancel} label={t("cancel")}>
            <X size={13} />
          </IconButton>
          <IconButton variant="default" size="icon-xs" disabled={empty} disabledReason={t("commentEmpty")} loading={submitting} onClick={submit}
            label={t(editing ? "save" : "send")} shortcut={formatCombo("Mod+Enter")}>
            <Send size={13} />
          </IconButton>
        </div>
      </div>
      <menu.Portal>
        {(member, index) => (
          <button
            key={member.user_id}
            type="button"
            className={`flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-ui-sm ${menu.menu?.active === index ? "bg-secondary text-foreground" : "text-muted-foreground hover:bg-secondary"}`}
            onMouseDown={(event) => event.preventDefault()}
            onClick={() => menu.choose(member)}
          >
            <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-badge text-ui-2xs font-semibold text-secondary-foreground">
              {(member.display_name || member.username).slice(0, 1).toUpperCase()}
            </span>
            <span className="min-w-0">
              <Truncate>{member.display_name || member.username}</Truncate>
              {member.display_name && <Truncate className="text-ui-2xs text-muted-foreground">@{member.username}</Truncate>}
            </span>
          </button>
        )}
      </menu.Portal>
    </div>
    </CommentMembers.Provider>
  );
}
