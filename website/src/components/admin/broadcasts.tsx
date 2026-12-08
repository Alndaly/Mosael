"use client";

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Megaphone, Send } from "lucide-react";
import { toast } from "sonner";

import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Separator } from "@/components/ui/separator";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { Checkbox } from "@/components/ui/checkbox";
import { AButton, AInput, Field } from "@/components/admin/controls";
import type { Messages } from "@/i18n/messages";
import {
  adminInvalidation,
  useAdminBroadcast,
  useAdminBroadcasts,
  useAdminGroups,
  useAdminSmsSettings,
  useAdminUsers,
} from "@/lib/admin-queries";
import { cloudAdmin, type AdminBroadcast, type AdminUser, type AdminUsersQuery } from "@/lib/cloud";

const EMPTY: AdminUsersQuery = { q: "", page: 1, pageSize: 100, role: "", accountKind: "", official: "", banned: "" };

export function BroadcastsPanel({ copy, onFailure }: { copy: Messages["admin"]; onFailure: (error: unknown) => void }) {
  const qc = useQueryClient();
  const groups = useAdminGroups();
  const smsSettings = useAdminSmsSettings();
  const history = useAdminBroadcasts();
  const [channel, setChannel] = useState<"email" | "sms">("email");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [groupIds, setGroupIds] = useState<Set<string>>(new Set());
  const [userIds, setUserIds] = useState<Set<string>>(new Set());
  const [query, setQuery] = useState("");
  const [sending, setSending] = useState(false);
  const [detail, setDetail] = useState<string | null>(null);
  const users = useAdminUsers({ ...EMPTY, q: query, pageSize: 100 });
  const groupMemberCount = (groups.data ?? [])
    .filter((group) => groupIds.has(group.id))
    .reduce((total, group) => total + group.member_count, 0);
  const selectedGroups = groupIds.size;
  const selectedUsers = userIds.size;
  const recipientCount = groupMemberCount + selectedUsers;

  const send = async () => {
    if (recipientCount === 0) { toast.error(copy.broadcastNoRecipients); return; }
    setSending(true);
    try {
      await cloudAdmin.createBroadcast({ channel, subject, body, user_ids: [...userIds], group_ids: [...groupIds] });
      toast.success(copy.broadcastCreated);
      setSubject(""); setBody(""); setGroupIds(new Set()); setUserIds(new Set());
      await qc.invalidateQueries({ queryKey: adminInvalidation.broadcast[0] });
    } catch (error) { onFailure(error); } finally { setSending(false); }
  };

  const toggle = (set: Set<string>, id: string, on: boolean) => {
    const next = new Set(set); if (on) next.add(id); else next.delete(id); return next;
  };

  return (
    <div className="grid gap-4">
      <div>
        <h2 className="m-0 text-lg font-semibold">{copy.broadcastsTitle}</h2>
        <p className="m-0 mt-1 max-w-3xl text-sm leading-6 text-muted-foreground">{copy.broadcastsHint}</p>
      </div>
      {smsSettings.data && (
        <SmsTemplateEditor
          key={`${smsSettings.data.notice_template_id}:${smsSettings.data.credentials_configured}`}
          copy={copy}
          initial={smsSettings.data.notice_template_id}
          credentials={smsSettings.data.credentials_configured}
          onFailure={onFailure}
        />
      )}
      <div className="grid gap-5 rounded-xl border border-border bg-card/60 p-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="grid content-start gap-4">
          <Field label={copy.broadcastChannel}>
            <div className="flex gap-2">
              <AButton variant={channel === "email" ? "default" : "outline"} onClick={() => setChannel("email")}>{copy.broadcastEmail}</AButton>
              <AButton variant={channel === "sms" ? "default" : "outline"} onClick={() => setChannel("sms")}>{copy.broadcastSms}</AButton>
            </div>
          </Field>
          {channel === "email" && <Field label={copy.broadcastSubject}><AInput value={subject} onChange={(event) => setSubject(event.target.value)} placeholder={copy.broadcastSubjectPlaceholder} /></Field>}
          <Field label={copy.broadcastBody}>
            <Textarea value={body} onChange={(event) => setBody(event.target.value)} placeholder={channel === "email" ? copy.broadcastBodyPlaceholderEmail : copy.broadcastBodyPlaceholder} rows={9} className="min-h-40 rounded-lg text-sm" />
          </Field>
          {channel === "sms" && <p className="m-0 text-xs leading-5 text-muted-foreground">{copy.broadcastSmsHint}</p>}
        </div>
        <div className="grid content-start gap-3 border-t border-border pt-4 lg:border-t-0 lg:border-l lg:pl-4 lg:pt-0">
          <div className="flex items-center justify-between gap-2"><strong className="text-sm">{copy.broadcastTargets}</strong><span className="text-xs text-muted-foreground">{copy.broadcastTargetsSelected.replace("{groups}", String(selectedGroups)).replace("{users}", String(selectedUsers))}</span></div>
          <div className="grid gap-2">
            <span className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">{copy.broadcastGroups}</span>
            <div className="max-h-32 overflow-y-auto rounded-lg border border-border">
              {(groups.data ?? []).map((group) => (
                <div key={group.id} className="flex items-center gap-2 border-b border-border px-2.5 py-2 text-sm last:border-b-0 hover:bg-secondary/60">
                  <Checkbox checked={groupIds.has(group.id)} onCheckedChange={(on) => setGroupIds((current) => toggle(current, group.id, on === true))} aria-label={group.name} />
                  <span className="min-w-0 flex-1 truncate">{group.name}</span>
                  <span className="text-xs text-muted-foreground">{group.member_count}</span>
                </div>
              ))}
              {groups.isSuccess && (groups.data ?? []).length === 0 && <p className="m-0 p-3 text-xs text-muted-foreground">{copy.noGroups}</p>}
            </div>
          </div>
          <div className="grid gap-2">
            <span className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">{copy.broadcastUsers}</span>
            <AInput value={query} onChange={(event) => setQuery(event.target.value)} placeholder={copy.broadcastUserSearch} />
            <div className="max-h-40 overflow-y-auto rounded-lg border border-border">
              {(users.data?.users ?? []).map((user) => (
                <div key={user.id} className="flex items-center gap-2 border-b border-border px-2.5 py-2 last:border-b-0 hover:bg-secondary/60">
                  <Checkbox checked={userIds.has(user.id)} onCheckedChange={(on) => setUserIds((current) => toggle(current, user.id, on === true))} aria-label={user.display_name || user.handle || user.email || user.id} />
                  <span className="min-w-0 flex-1"><span className="block truncate text-sm">{user.display_name || user.handle || user.email || user.phone || user.id}</span><span className="block truncate text-xs text-muted-foreground">{user.email || user.phone || "—"}</span></span>
                </div>
              ))}
            </div>
          </div>
          <AButton onClick={() => void send()} loading={sending} disabled={!body.trim() || (channel === "email" && !subject.trim()) || recipientCount === 0} className="w-full"><Send className="size-4" aria-hidden />{sending ? copy.broadcastSending : copy.broadcastSend}</AButton>
        </div>
      </div>
      <div className="grid gap-2">
        <div className="flex items-center gap-2"><Megaphone className="size-4 text-muted-foreground" aria-hidden /><h3 className="m-0 text-sm font-semibold">{copy.broadcastHistory}</h3></div>
        <div className="overflow-hidden rounded-xl border border-border bg-card/60">
          <Table>
            <TableHeader><TableRow><TableHead>{copy.createdAt}</TableHead><TableHead>{copy.broadcastChannel}</TableHead><TableHead>{copy.broadcastSubject}</TableHead><TableHead>{copy.status}</TableHead><TableHead>{copy.broadcastTotal}</TableHead><TableHead>{copy.broadcastSent}</TableHead><TableHead>{copy.broadcastFailed}</TableHead></TableRow></TableHeader>
            <TableBody>
              {(history.data ?? []).map((item) => (
                <TableRow key={item.id} className="cursor-pointer" onClick={() => setDetail(item.id)}>
                  <TableCell className="whitespace-nowrap text-xs text-muted-foreground">{new Date(item.created_at).toLocaleString()}</TableCell>
                  <TableCell>{item.channel === "email" ? copy.broadcastEmail : copy.broadcastSms}</TableCell>
                  <TableCell className="max-w-[24rem] truncate">{item.subject || item.body}</TableCell>
                  <TableCell>{statusLabel(item.status, copy)}</TableCell>
                  <TableCell>{item.total}</TableCell><TableCell>{item.sent}</TableCell><TableCell>{item.failed}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {history.isSuccess && (history.data ?? []).length === 0 && <p className="m-0 px-4 py-10 text-center text-sm text-muted-foreground">{copy.noBroadcasts}</p>}
        </div>
      </div>
      {detail && <BroadcastDetail id={detail} copy={copy} onClose={() => setDetail(null)} />}
    </div>
  );
}

function BroadcastDetail({ id, copy, onClose }: { id: string; copy: Messages["admin"]; onClose: () => void }) {
  const detail = useAdminBroadcast(id);
  const item = detail.data;
  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent className="max-w-2xl">
        <DialogHeader><DialogTitle>{copy.broadcastDetail}</DialogTitle><DialogDescription>{item ? `${item.subject || item.body.slice(0, 80)} · ${statusLabel(item.status, copy)}` : copy.loading}</DialogDescription></DialogHeader>
        {item && <div className="grid gap-3">
          <div className="grid grid-cols-4 gap-2 text-sm">
            <Stat label={copy.broadcastTotal} value={item.total} /><Stat label={copy.broadcastSent} value={item.sent} /><Stat label={copy.broadcastFailed} value={item.failed} /><Stat label={copy.broadcastSkipped} value={item.skipped} />
          </div>
          <p className="m-0 whitespace-pre-wrap rounded-lg bg-secondary/40 p-3 text-sm leading-6">{item.body}</p>
          <Separator />
          <div className="max-h-80 overflow-y-auto rounded-lg border border-border">
            {(item.recipients ?? []).map((row) => (
              <div key={row.id} className="flex items-center gap-2 border-b border-border px-3 py-2 text-xs last:border-b-0">
                <span className="min-w-0 flex-1 truncate">{row.target || "—"}</span>
                <span className="text-muted-foreground">{row.status}</span>
                {row.error && <span className="max-w-[12rem] truncate text-destructive" title={row.error}>{copy.broadcastError}: {row.error}</span>}
              </div>
            ))}
          </div>
        </div>}
        <DialogFooter><DialogClose asChild><AButton variant="outline">{copy.close}</AButton></DialogClose></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function Stat({ label, value }: { label: string; value: number }) {
  return <div className="rounded-lg border border-border p-2"><span className="block text-xs text-muted-foreground">{label}</span><strong className="block text-lg">{value}</strong></div>;
}

function statusLabel(status: AdminBroadcast["status"], copy: Messages["admin"]): string {
  return copy[`broadcastStatus_${status}` as const] ?? status;
}


function SmsTemplateEditor({ copy, initial, credentials, onFailure }: {
  copy: Messages["admin"];
  initial: string;
  credentials: boolean;
  onFailure: (error: unknown) => void;
}) {
  const qc = useQueryClient();
  const [value, setValue] = useState(initial);
  const [saving, setSaving] = useState(false);
  const save = async () => {
    setSaving(true);
    try {
      await cloudAdmin.updateSmsSettings(value.trim());
      await qc.invalidateQueries({ queryKey: adminInvalidation.smsSettings[0] });
      toast.success(copy.smsTemplateSaved);
    } catch (error) {
      onFailure(error);
    } finally {
      setSaving(false);
    }
  };
  return (
    <div className="grid gap-3 rounded-xl border border-border bg-card/60 p-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
      <div className="grid gap-1">
        <strong className="text-sm">{copy.smsTemplateTitle}</strong>
        <p className="m-0 text-xs leading-5 text-muted-foreground">{copy.smsTemplateHint}</p>
        {!credentials && <p className="m-0 text-xs leading-5 text-amber-600 dark:text-amber-400">{copy.smsCredentialsMissing}</p>}
      </div>
      <div className="flex min-w-0 items-center gap-2">
        <AInput value={value} onChange={(event) => setValue(event.target.value)} placeholder={copy.smsTemplatePlaceholder} className="min-w-0" />
        <AButton onClick={() => void save()} loading={saving} disabled={saving}>{copy.smsTemplateSave}</AButton>
      </div>
    </div>
  );
}

export function PrivateMessageDialog({ copy, user, onClose, onFailure }: {
  copy: Messages["admin"];
  user: AdminUser;
  onClose: () => void;
  onFailure: (error: unknown) => void;
}) {
  const qc = useQueryClient();
  const [channel, setChannel] = useState<"email" | "sms">(user.email ? "email" : "sms");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [sending, setSending] = useState(false);
  const emailReady = Boolean(user.email);
  const smsReady = Boolean(user.phone);
  const target = user.display_name || user.handle || user.email || user.phone || user.id;
  const send = async () => {
    setSending(true);
    try {
      await cloudAdmin.createBroadcast({
        channel,
        subject: channel === "email" ? subject : "",
        body,
        user_ids: [user.id],
        group_ids: [],
      });
      await qc.invalidateQueries({ queryKey: adminInvalidation.broadcast[0] });
      toast.success(copy.privateMessageSent);
      onClose();
    } catch (error) {
      onFailure(error);
    } finally {
      setSending(false);
    }
  };
  const canSend = Boolean(body.trim()) && (channel === "email" ? emailReady && Boolean(subject.trim()) : smsReady);
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !sending) onClose(); }}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>{copy.privateMessageTitle.replace("{name}", target)}</DialogTitle>
          <DialogDescription>{user.email || user.phone || user.id}</DialogDescription>
        </DialogHeader>
        <div className="grid gap-3">
          <Field label={copy.broadcastChannel}>
            <div className="flex gap-2">
              <AButton variant={channel === "email" ? "default" : "outline"} disabled={!emailReady} onClick={() => setChannel("email")}>{copy.broadcastEmail}</AButton>
              <AButton variant={channel === "sms" ? "default" : "outline"} disabled={!smsReady} onClick={() => setChannel("sms")}>{copy.broadcastSms}</AButton>
            </div>
          </Field>
          {channel === "email" && <Field label={copy.broadcastSubject}><AInput value={subject} onChange={(event) => setSubject(event.target.value)} placeholder={copy.broadcastSubjectPlaceholder} /></Field>}
          <Field label={copy.broadcastBody}><Textarea value={body} onChange={(event) => setBody(event.target.value)} rows={6} className="min-h-32 rounded-lg text-sm" placeholder={channel === "email" ? copy.broadcastBodyPlaceholderEmail : copy.broadcastBodyPlaceholder} /></Field>
          {!emailReady && !smsReady && <p className="m-0 text-xs text-destructive">{copy.privateMessageNoContact}</p>}
        </div>
        <DialogFooter>
          <DialogClose asChild><AButton variant="outline" disabled={sending}>{copy.close}</AButton></DialogClose>
          <AButton onClick={() => void send()} loading={sending} disabled={!canSend}>{copy.broadcastSend}</AButton>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
