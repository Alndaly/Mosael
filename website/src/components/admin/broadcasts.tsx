"use client";

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Megaphone, Send } from "lucide-react";
import { toast } from "sonner";

import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { Checkbox } from "@/components/ui/checkbox";
import { Skeleton } from "@/components/ui/skeleton";
import { AdminRowsSkeleton } from "@/components/admin/skeletons";
import { Switch } from "@/components/ui/switch";
import { AButton, AInput, Field } from "@/components/admin/controls";
import type { Messages } from "@/i18n/messages";
import {
  adminInvalidation,
  useAdminBroadcast,
  useAdminBroadcasts,
  useAdminGroups,
  useAdminSmsTemplates,
  useAdminUsers,
} from "@/lib/admin-queries";
import { cloudAdmin, type AdminBroadcast, type AdminSmsTemplate, type AdminUser, type AdminUsersQuery } from "@/lib/cloud";

const EMPTY: AdminUsersQuery = { q: "", page: 1, pageSize: 100, role: "", accountKind: "", official: "", banned: "" };

export function BroadcastsPanel({ copy, onFailure }: { copy: Messages["admin"]; onFailure: (error: unknown) => void }) {
  const qc = useQueryClient();
  const groups = useAdminGroups();
  const smsTemplates = useAdminSmsTemplates();
  const history = useAdminBroadcasts();
  const [channel, setChannel] = useState<"email" | "sms">("email");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [groupIds, setGroupIds] = useState<Set<string>>(new Set());
  const [userIds, setUserIds] = useState<Set<string>>(new Set());
  const [query, setQuery] = useState("");
  const [sending, setSending] = useState(false);
  const [detail, setDetail] = useState<string | null>(null);
  const [chosenSmsTemplateId, setChosenSmsTemplateId] = useState("");
  const enabledTemplates = (smsTemplates.data?.templates ?? []).filter((one) => one.enabled);
  const smsTemplateId = enabledTemplates.some((one) => one.id === chosenSmsTemplateId)
    ? chosenSmsTemplateId
    : enabledTemplates[0]?.id ?? "";
  const selectedSmsTemplate = enabledTemplates.find((one) => one.id === smsTemplateId);
  const smsParameterCount = selectedSmsTemplate?.parameter_count ?? 0;
  const [smsParameters, setSmsParameters] = useSmsParameterDrafts(smsTemplateId, smsParameterCount);
  const users = useAdminUsers({ ...EMPTY, q: query, pageSize: 100 });
  const groupMemberCount = (groups.data ?? [])
    .filter((group) => groupIds.has(group.id))
    .reduce((total, group) => total + group.member_count, 0);
  const selectedGroups = groupIds.size;
  const selectedUsers = userIds.size;
  const recipientCount = groupMemberCount + selectedUsers;
  const usersLoading = users.isFetching && !users.data;
  let sendBlockedReason = "";
  if (recipientCount === 0) sendBlockedReason = copy.broadcastNoRecipients;
  else if (channel === "email") {
    if (!subject.trim()) sendBlockedReason = copy.broadcastSubjectRequired;
    else if (!body.trim()) sendBlockedReason = copy.broadcastBodyRequired;
  } else if (!smsTemplateId) sendBlockedReason = copy.broadcastTemplateRequired;
  else {
    const empty = smsParameters.findIndex((value) => !value.trim());
    if (empty >= 0) sendBlockedReason = copy.broadcastSmsParameterRequired.replace("{index}", String(empty + 1));
  }

  const send = async () => {
    if (recipientCount === 0) { toast.error(copy.broadcastNoRecipients); return; }
    setSending(true);
    try {
      await cloudAdmin.createBroadcast({
        channel, subject, body: channel === "email" ? body : "",
        user_ids: [...userIds], group_ids: [...groupIds],
        sms_template_id: channel === "sms" ? smsTemplateId : undefined,
        sms_parameters: channel === "sms" ? smsParameters : [],
      });
      toast.success(copy.broadcastCreated);
      setSubject(""); setBody(""); setSmsParameters([]); setGroupIds(new Set()); setUserIds(new Set());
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
      <SmsTemplatesPanel copy={copy} onFailure={onFailure} />
      <div className="grid gap-5 rounded-xl border border-border bg-card/60 p-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="grid content-start gap-4">
          <Field label={copy.broadcastChannel}>
            <div className="flex gap-2">
              <AButton variant={channel === "email" ? "default" : "outline"} onClick={() => setChannel("email")}>{copy.broadcastEmail}</AButton>
              <AButton variant={channel === "sms" ? "default" : "outline"} onClick={() => setChannel("sms")}>{copy.broadcastSms}</AButton>
            </div>
          </Field>
          {channel === "email" && <Field label={copy.broadcastSubject}><AInput value={subject} onChange={(event) => setSubject(event.target.value)} placeholder={copy.broadcastSubjectPlaceholder} /></Field>}
          {channel === "sms" && <Field label={copy.broadcastSmsTemplate}>
            {smsTemplates.isPending ? <Skeleton className="h-9 w-full rounded-md" /> : <Select value={smsTemplateId} onValueChange={setChosenSmsTemplateId} disabled={enabledTemplates.length === 0}>
              <SelectTrigger className="h-9 w-full"><SelectValue placeholder={enabledTemplates.length === 0 ? copy.smsNoTemplates : copy.smsChooseTemplate} /></SelectTrigger>
              <SelectContent>{enabledTemplates.map((one) => <SelectItem key={one.id} value={one.id}>{one.name} · {one.template_id}</SelectItem>)}</SelectContent>
            </Select>}
          </Field>}
          {channel === "email" && <Field label={copy.broadcastBody}><Textarea value={body} onChange={(event) => setBody(event.target.value)} placeholder={copy.broadcastBodyPlaceholderEmail} rows={9} className="min-h-40 rounded-lg text-sm" /></Field>}
          {channel === "sms" && smsTemplateId && <SmsParameterInputs copy={copy} values={smsParameters} onChange={setSmsParameters} />}
          {channel === "sms" && <p className="m-0 text-xs leading-5 text-muted-foreground">{copy.broadcastSmsHint}</p>}
        </div>
        <div className="grid content-start gap-3 border-t border-border pt-4 lg:border-t-0 lg:border-l lg:pl-4 lg:pt-0">
          <div className="flex items-center justify-between gap-2"><strong className="text-sm">{copy.broadcastTargets}</strong><span className="text-xs text-muted-foreground">{copy.broadcastTargetsSelected.replace("{groups}", String(selectedGroups)).replace("{users}", String(selectedUsers))}</span></div>
          <div className="grid gap-2">
            <span className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">{copy.broadcastGroups}</span>
            <div className="max-h-32 overflow-y-auto rounded-lg border border-border">
              {groups.isPending ? <AdminRowsSkeleton rows={3} /> : (groups.data ?? []).map((group) => (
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
            <div className="max-h-40 overflow-y-auto rounded-lg border border-border" aria-busy={usersLoading}>
              {usersLoading
                ? Array.from({ length: 4 }, (_, index) => (
                  <div key={index} className="flex items-center gap-2 border-b border-border px-2.5 py-2.5 last:border-b-0">
                    <Skeleton className="size-4 shrink-0 rounded" />
                    <span className="grid min-w-0 flex-1 gap-1"><Skeleton className="h-3 w-2/3" /><Skeleton className="h-2.5 w-1/2" /></span>
                  </div>
                ))
                : (users.data?.users ?? []).map((user) => (
                  <div key={user.id} className="flex items-center gap-2 border-b border-border px-2.5 py-2 last:border-b-0 hover:bg-secondary/60">
                    <Checkbox checked={userIds.has(user.id)} onCheckedChange={(on) => setUserIds((current) => toggle(current, user.id, on === true))} aria-label={user.display_name || user.handle || user.email || user.id} />
                    <span className="min-w-0 flex-1"><span className="block truncate text-sm">{user.display_name || user.handle || user.email || user.phone || user.id}</span><span className="block truncate text-xs text-muted-foreground">{user.email || user.phone || "—"}</span></span>
                  </div>
                ))}
              {!usersLoading && users.isSuccess && (users.data?.users ?? []).length === 0 && <p className="m-0 p-3 text-xs text-muted-foreground">{copy.broadcastNoUsers}</p>}
            </div>
          </div>
          {sendBlockedReason && <p className="m-0 text-xs leading-5 text-muted-foreground">{sendBlockedReason}</p>}
          <AButton onClick={() => void send()} loading={sending} disabled={Boolean(sendBlockedReason)} className="w-full"><Send className="size-4" aria-hidden />{sending ? copy.broadcastSending : copy.broadcastSend}</AButton>
        </div>
      </div>
      <div className="grid gap-2">
        <div className="flex items-center gap-2"><Megaphone className="size-4 text-muted-foreground" aria-hidden /><h3 className="m-0 text-sm font-semibold">{copy.broadcastHistory}</h3></div>
        <div className="overflow-hidden rounded-xl border border-border bg-card/60">
          {history.isPending ? <AdminRowsSkeleton rows={4} /> : <Table>
            <TableHeader><TableRow><TableHead>{copy.createdAt}</TableHead><TableHead>{copy.broadcastChannel}</TableHead><TableHead>{copy.broadcastSummary}</TableHead><TableHead>{copy.status}</TableHead><TableHead>{copy.broadcastTotal}</TableHead><TableHead>{copy.broadcastSubmitted}</TableHead><TableHead>{copy.broadcastDelivered}</TableHead><TableHead>{copy.broadcastFailed}</TableHead><TableHead>{copy.broadcastSkipped}</TableHead><TableHead>{copy.broadcastPendingReceipt}</TableHead></TableRow></TableHeader>
            <TableBody>
              {(history.data ?? []).map((item) => (
                <TableRow key={item.id} className="cursor-pointer" onClick={() => setDetail(item.id)}>
                  <TableCell className="whitespace-nowrap text-xs text-muted-foreground">{new Date(item.created_at).toLocaleString()}</TableCell>
                  <TableCell>{item.channel === "email" ? copy.broadcastEmail : copy.broadcastSms}</TableCell>
                  <TableCell className="max-w-[24rem] truncate">{broadcastPreview(item)}</TableCell>
                  <TableCell>{statusLabel(item.status, copy)}</TableCell>
                  <TableCell>{item.total}</TableCell>
                  <TableCell>{item.sent}</TableCell>
                  <TableCell>{item.channel === "sms" ? item.delivered : "—"}</TableCell>
                  <TableCell>{item.failed + item.delivery_failed}</TableCell>
                  <TableCell>{item.skipped}</TableCell>
                  <TableCell>{item.channel === "sms" ? Math.max(0, item.sent - item.delivered - item.delivery_failed) : "—"}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>}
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
        <DialogHeader><DialogTitle>{copy.broadcastDetail}</DialogTitle><DialogDescription>{item ? `${broadcastPreview(item).slice(0, 80)} · ${statusLabel(item.status, copy)}` : copy.loading}</DialogDescription></DialogHeader>
        {!item ? <AdminRowsSkeleton rows={4} /> : <div className="grid gap-3">
          <div className={`grid gap-2 text-sm ${item.channel === "sms" ? "grid-cols-5" : "grid-cols-4"}`}>
            <Stat label={copy.broadcastTotal} value={item.total} />
            <Stat label={copy.broadcastSubmitted} value={item.sent} />
            {item.channel === "sms" && <Stat label={copy.broadcastDelivered} value={item.delivered} />}
            <Stat label={copy.broadcastFailed} value={item.failed + item.delivery_failed} />
            <Stat label={copy.broadcastSkipped} value={item.skipped} />
          </div>
          <p className="m-0 whitespace-pre-wrap rounded-lg bg-secondary/40 p-3 text-sm leading-6">{broadcastPreview(item)}</p>
          <Separator />
          <div className="max-h-80 overflow-y-auto rounded-lg border border-border">
            {(item.recipients ?? []).map((row) => (
              <div key={row.id} className="flex items-center gap-2 border-b border-border px-3 py-2 text-xs last:border-b-0">
                <span className="min-w-0 flex-1 truncate">{row.target || "—"}</span>
                <span className="text-muted-foreground">
                  {item.channel === "sms" ? deliveryLabel(row.delivery_status, copy) : row.status}
                </span>
                {(row.delivery_error || row.error) && (
                  <span className="max-w-[12rem] truncate text-destructive" title={row.delivery_error || row.error}>
                    {copy.broadcastError}: {row.delivery_error || row.error}
                  </span>
                )}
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

function deliveryLabel(status: "pending" | "delivered" | "failed" | "unknown", copy: Messages["admin"]): string {
  if (status === "delivered") return copy.broadcastDelivered;
  if (status === "failed") return copy.broadcastDeliveryFailed;
  if (status === "unknown") return copy.broadcastDeliveryUnknown;
  return copy.broadcastPendingReceipt;
}

function statusLabel(status: AdminBroadcast["status"], copy: Messages["admin"]): string {
  return copy[`broadcastStatus_${status}` as const] ?? status;
}

function broadcastPreview(item: AdminBroadcast): string {
  if (item.channel === "sms") return item.sms_parameters?.join(" · ") || item.sms_template_name || item.subject;
  return item.subject || item.body;
}

function useSmsParameterDrafts(templateId: string, count: number): [string[], (next: string[]) => void] {
  const [drafts, setDrafts] = useState<Record<string, string[]>>({});
  const values = Array.from({ length: count }, (_, index) => drafts[templateId]?.[index] ?? "");
  const setValues = (next: string[]) => setDrafts((current) => ({ ...current, [templateId]: next }));
  return [values, setValues];
}

function SmsParameterInputs({ copy, values, onChange }: {
  copy: Messages["admin"];
  values: string[];
  onChange: (next: string[]) => void;
}) {
  if (values.length === 0) return <p className="m-0 rounded-md border border-border px-3 py-2 text-xs leading-5 text-muted-foreground">{copy.smsTemplateNoBodyHint}</p>;
  return (
    <div className="grid gap-3">
      {values.map((value, index) => (
        <Field key={index} label={copy.broadcastSmsParameterLabel.replace("{index}", String(index + 1))}>
          <AInput value={value} onChange={(event) => onChange(values.map((one, at) => (at === index ? event.target.value : one)))} />
        </Field>
      ))}
    </div>
  );
}


function SmsTemplatesPanel({ copy, onFailure }: {
  copy: Messages["admin"];
  onFailure: (error: unknown) => void;
}) {
  const qc = useQueryClient();
  const state = useAdminSmsTemplates();
  const [editing, setEditing] = useState<AdminSmsTemplate | "new" | null>(null);
  const [deleting, setDeleting] = useState<AdminSmsTemplate | null>(null);
  const [removing, setRemoving] = useState(false);
  const templates = state.data?.templates ?? [];
  const remove = async () => {
    if (!deleting) return;
    setRemoving(true);
    try {
      await cloudAdmin.deleteSmsTemplate(deleting.id);
      await qc.invalidateQueries({ queryKey: adminInvalidation.smsTemplates[0] });
      toast.success(copy.smsTemplateDeleted);
      setDeleting(null);
    } catch (error) {
      onFailure(error);
    } finally {
      setRemoving(false);
    }
  };
  return (
    <div className="grid gap-3 rounded-xl border border-border bg-card/60 p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="grid gap-1">
          <strong className="text-sm">{copy.smsTemplatesTitle}</strong>
          <p className="m-0 text-xs leading-5 text-muted-foreground">{copy.smsTemplatesHint}</p>
          {state.data && !state.data.credentials_configured && (
            <p className="m-0 text-xs leading-5 text-amber-600 dark:text-amber-400">{copy.smsCredentialsMissing}</p>
          )}
          {state.data && (state.data.delivery_callback_url ? (
            <div className="grid gap-1 rounded-md border border-border bg-secondary/30 px-3 py-2">
              <span className="text-xs font-semibold">{copy.smsDeliveryCallback}</span>
              <code className="break-all text-[11px] leading-5 text-muted-foreground">{state.data.delivery_callback_url}</code>
              <p className="m-0 text-xs leading-5 text-muted-foreground">{copy.smsDeliveryCallbackHint}</p>
            </div>
          ) : (
            <p className="m-0 text-xs leading-5 text-amber-600 dark:text-amber-400">{copy.smsDeliveryCallbackMissing}</p>
          ))}
        </div>
        <AButton type="button" size="sm" variant="outline" onClick={() => setEditing("new")}>{copy.smsTemplateAdd}</AButton>
      </div>
      {state.isPending ? (
        <AdminRowsSkeleton rows={3} />
      ) : templates.length === 0 ? (
        <p className="m-0 rounded-md border border-dashed border-border px-3 py-6 text-center text-sm text-muted-foreground">{copy.smsTemplateEmpty}</p>
      ) : (
        <div className="grid gap-2">
          {templates.map((template) => (
            <div key={template.id} className="flex min-w-0 items-center gap-3 rounded-md border border-border px-3 py-2">
              <div className="grid min-w-0 flex-1 gap-0.5">
                <div className="flex items-center gap-2">
                  <strong className="truncate text-sm">{template.name}</strong>
                  <span className="shrink-0 rounded bg-secondary px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground">{template.template_id}</span>
                  <span className="shrink-0 rounded bg-secondary px-1.5 py-0.5 text-[11px] text-muted-foreground">
                    {template.parameter_count > 0 ? copy.smsTemplateParameterized.replace("{count}", String(template.parameter_count)) : copy.smsTemplateNoParameter}
                  </span>
                  {!template.enabled && <span className="shrink-0 text-xs text-muted-foreground">{copy.smsTemplateDisabled}</span>}
                </div>
                {template.note && <span className="truncate text-xs text-muted-foreground">{template.note}</span>}
              </div>
              <AButton type="button" size="sm" variant="ghost" onClick={() => setEditing(template)}>{copy.smsTemplateEdit}</AButton>
              <AButton type="button" size="sm" variant="ghost" onClick={() => setDeleting(template)} aria-label={`${copy.smsTemplateDelete}: ${template.name}`}>{copy.smsTemplateDelete}</AButton>
            </div>
          ))}
        </div>
      )}
      {editing && (
        <SmsTemplateDialog
          copy={copy}
          template={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onFailure={onFailure}
        />
      )}
      <AlertDialog open={Boolean(deleting)} onOpenChange={(open) => { if (!open && !removing) setDeleting(null); }}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{copy.smsTemplateDelete}</AlertDialogTitle>
            <AlertDialogDescription>{deleting ? copy.smsTemplateDeleteConfirm.replace("{name}", deleting.name) : ""}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={removing}>{copy.close}</AlertDialogCancel>
            <AlertDialogAction onClick={(event) => { event.preventDefault(); void remove(); }} disabled={removing}>{copy.smsTemplateDelete}</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

function SmsTemplateDialog({ copy, template, onClose, onFailure }: {
  copy: Messages["admin"];
  template: AdminSmsTemplate | null;
  onClose: () => void;
  onFailure: (error: unknown) => void;
}) {
  const qc = useQueryClient();
  const [name, setName] = useState(template?.name ?? "");
  const [externalId, setExternalId] = useState(template?.template_id ?? "");
  const [note, setNote] = useState(template?.note ?? "");
  const [parameterCount, setParameterCount] = useState(String(template?.parameter_count ?? 0));
  const [enabled, setEnabled] = useState(template?.enabled ?? true);
  const [saving, setSaving] = useState(false);
  const save = async () => {
    setSaving(true);
    try {
      const body = { name: name.trim(), template_id: externalId.trim(), note: note.trim(), parameter_count: Math.max(0, Math.min(10, Number(parameterCount) || 0)), enabled };
      if (template) await cloudAdmin.updateSmsTemplate(template.id, body);
      else await cloudAdmin.createSmsTemplate(body);
      await qc.invalidateQueries({ queryKey: adminInvalidation.smsTemplates[0] });
      toast.success(copy.smsTemplateSaved);
      onClose();
    } catch (error) {
      onFailure(error);
    } finally {
      setSaving(false);
    }
  };
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !saving) onClose(); }}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>{template ? copy.smsTemplateEdit : copy.smsTemplateAdd}</DialogTitle>
          <DialogDescription>{copy.smsTemplatesHint}</DialogDescription>
        </DialogHeader>
        <div className="grid gap-3">
          <Field label={copy.smsTemplateName}><AInput value={name} onChange={(event) => setName(event.target.value)} placeholder={copy.smsTemplateNamePlaceholder} /></Field>
          <Field label={copy.smsTemplateExternalId}><AInput value={externalId} onChange={(event) => setExternalId(event.target.value)} placeholder={copy.smsTemplateExternalIdPlaceholder} className="font-mono" /></Field>
          <Field label={copy.smsTemplateNote}><Textarea value={note} onChange={(event) => setNote(event.target.value)} placeholder={copy.smsTemplateNotePlaceholder} rows={3} /></Field>
          <Field label={copy.smsTemplateParameterCount}>
            <AInput value={parameterCount} onChange={(event) => setParameterCount(event.target.value)} inputMode="numeric" />
            <p className="m-0 text-xs leading-5 text-muted-foreground">{copy.smsTemplateHasParameterHint}</p>
          </Field>
          <div className="flex items-center justify-between gap-3 text-sm"><span>{copy.smsTemplateEnabled}</span><Switch checked={enabled} onCheckedChange={setEnabled} aria-label={copy.smsTemplateEnabled} /></div>
        </div>
        <DialogFooter>
          <DialogClose asChild><AButton variant="outline" disabled={saving}>{copy.close}</AButton></DialogClose>
          <AButton onClick={() => void save()} loading={saving} disabled={!name.trim() || !externalId.trim()}>{copy.smsTemplateSave}</AButton>
        </DialogFooter>
      </DialogContent>
    </Dialog>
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
  const smsTemplates = useAdminSmsTemplates();
  const [chosenSmsTemplateId, setChosenSmsTemplateId] = useState("");
  const enabledTemplates = (smsTemplates.data?.templates ?? []).filter((one) => one.enabled);
  const smsTemplateId = enabledTemplates.some((one) => one.id === chosenSmsTemplateId)
    ? chosenSmsTemplateId
    : enabledTemplates[0]?.id ?? "";
  const selectedSmsTemplate = enabledTemplates.find((one) => one.id === smsTemplateId);
  const smsParameterCount = selectedSmsTemplate?.parameter_count ?? 0;
  const [smsParameters, setSmsParameters] = useSmsParameterDrafts(smsTemplateId, smsParameterCount);
  const emailReady = Boolean(user.email);
  const smsReady = Boolean(user.phone);
  const target = user.display_name || user.handle || user.email || user.phone || user.id;
  const send = async () => {
    setSending(true);
    try {
      await cloudAdmin.createBroadcast({
        channel,
        subject: channel === "email" ? subject : "",
        body: channel === "email" ? body : "",
        user_ids: [user.id],
        group_ids: [],
        sms_template_id: channel === "sms" ? smsTemplateId : undefined,
        sms_parameters: channel === "sms" ? smsParameters : [],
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
  const canSend = channel === "email"
    ? emailReady && Boolean(subject.trim()) && Boolean(body.trim())
    : smsReady && Boolean(smsTemplateId) && smsParameters.every((value) => Boolean(value.trim()));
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
          {channel === "sms" && <Field label={copy.broadcastSmsTemplate}>
            {smsTemplates.isPending ? <Skeleton className="h-9 w-full rounded-md" /> : <Select value={smsTemplateId} onValueChange={setChosenSmsTemplateId} disabled={enabledTemplates.length === 0}>
              <SelectTrigger className="h-9 w-full"><SelectValue placeholder={enabledTemplates.length === 0 ? copy.smsNoTemplates : copy.smsChooseTemplate} /></SelectTrigger>
              <SelectContent>{enabledTemplates.map((one) => <SelectItem key={one.id} value={one.id}>{one.name} · {one.template_id}</SelectItem>)}</SelectContent>
            </Select>}
          </Field>}
          {channel === "email" && <Field label={copy.broadcastBody}><Textarea value={body} onChange={(event) => setBody(event.target.value)} rows={6} className="min-h-32 rounded-lg text-sm" placeholder={copy.broadcastBodyPlaceholderEmail} /></Field>}
          {channel === "sms" && smsTemplateId && <SmsParameterInputs copy={copy} values={smsParameters} onChange={setSmsParameters} />}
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
