"use client";

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Trash2, UserPlus } from "lucide-react";
import { toast } from "sonner";

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { AdminRowsSkeleton, AdminTableSkeleton } from "@/components/admin/skeletons";
import { AButton, AInput, Field } from "@/components/admin/controls";
import type { Locale } from "@/i18n/config";
import type { Messages } from "@/i18n/messages";
import { adminInvalidation, useAdminGroupMembers, useAdminGroups, useAdminUsers } from "@/lib/admin-queries";
import { cloudAdmin, type AdminGroup, type AdminUsersQuery } from "@/lib/cloud";

const EMPTY: AdminUsersQuery = { q: "", page: 1, pageSize: 100, role: "", accountKind: "", official: "", banned: "" };

export function UserGroupsPanel({ copy, onFailure }: { copy: Messages["admin"]; locale: Locale; onFailure: (error: unknown) => void }) {
  const qc = useQueryClient();
  const groups = useAdminGroups();
  const [editing, setEditing] = useState<AdminGroup | null>(null);
  const [creating, setCreating] = useState(false);
  const [removing, setRemoving] = useState<AdminGroup | null>(null);
  const [managing, setManaging] = useState<AdminGroup | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: adminInvalidation.group[0] });
  if (groups.isPending) return <AdminTableSkeleton columns={4} />;

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="m-0 text-lg font-semibold">{copy.groupsTitle}</h2>
          <p className="m-0 mt-1 max-w-2xl text-sm leading-6 text-muted-foreground">{copy.groupsHint}</p>
        </div>
        <AButton onClick={() => setCreating(true)}><Plus className="size-4" aria-hidden />{copy.addGroup}</AButton>
      </div>
      <div className="rounded-xl border border-border bg-card/60">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>{copy.groupName}</TableHead>
              <TableHead>{copy.groupDescription}</TableHead>
              <TableHead>{copy.members}</TableHead>
              <TableHead className="text-right">{copy.accountActions}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {(groups.data ?? []).map((group) => (
              <TableRow key={group.id}>
                <TableCell className="font-medium">{group.name}</TableCell>
                <TableCell className="max-w-[32rem] truncate text-muted-foreground">{group.description || "—"}</TableCell>
                <TableCell>{copy.memberCount.replace("{count}", String(group.member_count))}</TableCell>
                <TableCell>
                  <div className="flex justify-end gap-1">
                    <AButton variant="outline" size="sm" onClick={() => setManaging(group)}>
                      <UserPlus className="size-3.5" aria-hidden />{copy.manageMembers}
                    </AButton>
                    <AButton variant="outline" size="sm" onClick={() => setEditing(group)}>
                      <Pencil className="size-3.5" aria-hidden />{copy.edit}
                    </AButton>
                    <AButton variant="outline" size="sm" onClick={() => setRemoving(group)}>
                      <Trash2 className="size-3.5" aria-hidden />{copy.delete}
                    </AButton>
                  </div>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {groups.isSuccess && (groups.data ?? []).length === 0 && <p className="m-0 px-4 py-10 text-center text-sm text-muted-foreground">{copy.noGroups}</p>}
      </div>
      {creating && <GroupDialog copy={copy} onClose={() => setCreating(false)} onSaved={() => { setCreating(false); void refresh(); }} onFailure={onFailure} />}
      {editing && <GroupDialog copy={copy} group={editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); void refresh(); }} onFailure={onFailure} />}
      {managing && <MembersDialog copy={copy} group={managing} onClose={() => setManaging(null)} onSaved={() => { setManaging(null); void refresh(); }} onFailure={onFailure} />}
      {removing && (
        <DeleteGroup copy={copy} group={removing} onClose={() => setRemoving(null)} onDone={() => { setRemoving(null); void refresh(); }} onFailure={onFailure} />
      )}
    </div>
  );
}

function GroupDialog({ copy, group, onClose, onSaved, onFailure }: {
  copy: Messages["admin"]; group?: AdminGroup; onClose: () => void; onSaved: () => void; onFailure: (error: unknown) => void;
}) {
  const [name, setName] = useState(group?.name ?? "");
  const [description, setDescription] = useState(group?.description ?? "");
  const [saving, setSaving] = useState(false);
  const save = async () => {
    setSaving(true);
    try {
      if (group) await cloudAdmin.updateGroup(group.id, { name, description });
      else await cloudAdmin.createGroup({ name, description });
      toast.success(copy.saved);
      onSaved();
    } catch (error) { onFailure(error); } finally { setSaving(false); }
  };
  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent>
        <DialogHeader><DialogTitle>{group ? copy.edit : copy.addGroup}</DialogTitle><DialogDescription>{copy.groupsHint}</DialogDescription></DialogHeader>
        <div className="grid gap-3">
          <Field label={copy.groupName}><AInput value={name} onChange={(event) => setName(event.target.value)} /></Field>
          <Field label={copy.groupDescription}><AInput value={description} onChange={(event) => setDescription(event.target.value)} /></Field>
        </div>
        <DialogFooter><DialogClose asChild><AButton variant="ghost">{copy.cancel}</AButton></DialogClose><AButton onClick={() => void save()} loading={saving}>{copy.save}</AButton></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function MembersDialog({ copy, group, onClose, onSaved, onFailure }: {
  copy: Messages["admin"]; group: AdminGroup; onClose: () => void; onSaved: () => void; onFailure: (error: unknown) => void;
}) {
  const detail = useAdminGroupMembers(group.id);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<Set<string> | null>(null);
  const [saving, setSaving] = useState(false);
  const users = useAdminUsers({ ...EMPTY, q: query, pageSize: 100 });
  const chosen = selected ?? new Set((detail.data?.users ?? []).map((one) => one.id));
  const toggle = (id: string, on: boolean) => setSelected((current) => {
    const next = new Set(current ?? chosen);
    if (on) next.add(id); else next.delete(id);
    return next;
  });
  const save = async () => {
    setSaving(true);
    try {
      await cloudAdmin.setGroupMembers(group.id, [...chosen]);
      toast.success(copy.saved);
      onSaved();
    } catch (error) { onFailure(error); } finally { setSaving(false); }
  };
  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent className="max-w-2xl">
        <DialogHeader><DialogTitle>{group.name}</DialogTitle><DialogDescription>{copy.manageMembers} · {copy.membersSelected.replace("{count}", String(chosen.size))}</DialogDescription></DialogHeader>
        <div className="grid gap-3">
          <AInput value={query} onChange={(event) => setQuery(event.target.value)} placeholder={copy.searchMembers} />
          <div className="max-h-[22rem] overflow-y-auto rounded-lg border border-border">
            {users.isPending || detail.isPending ? <AdminRowsSkeleton rows={4} /> : (users.data?.users ?? []).map((user) => (
              <div key={user.id} className="flex items-center gap-3 border-b border-border px-3 py-2 last:border-b-0 hover:bg-secondary/60">
                <Checkbox checked={chosen.has(user.id)} onCheckedChange={(on) => toggle(user.id, on === true)} />
                <span className="min-w-0 flex-1"><strong className="block truncate text-sm">{user.display_name || user.handle || user.email || user.phone || user.id}</strong><span className="block truncate text-xs text-muted-foreground">{user.email || user.phone || "—"}</span></span>
              </div>
            ))}
            {users.isSuccess && (users.data?.users ?? []).length === 0 && <p className="m-0 px-3 py-8 text-center text-sm text-muted-foreground">{copy.noUsers}</p>}
          </div>
        </div>
        <DialogFooter><DialogClose asChild><AButton variant="ghost">{copy.cancel}</AButton></DialogClose><AButton onClick={() => void save()} loading={saving}>{copy.saveMembers}</AButton></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function DeleteGroup({ copy, group, onClose, onDone, onFailure }: {
  copy: Messages["admin"]; group: AdminGroup; onClose: () => void; onDone: () => void; onFailure: (error: unknown) => void;
}) {
  const [busy, setBusy] = useState(false);
  const remove = async () => {
    setBusy(true);
    try { await cloudAdmin.deleteGroup(group.id); onDone(); } catch (error) { onFailure(error); } finally { setBusy(false); }
  };
  return (
    <AlertDialog open onOpenChange={(open) => { if (!open && !busy) onClose(); }}>
      <AlertDialogContent>
        <AlertDialogHeader><AlertDialogTitle>{copy.delete}</AlertDialogTitle><AlertDialogDescription>{copy.groupDeleteConfirm}</AlertDialogDescription></AlertDialogHeader>
        <AlertDialogFooter><AlertDialogCancel disabled={busy}>{copy.cancel}</AlertDialogCancel><AlertDialogAction variant="destructive" disabled={busy} onClick={(event) => { event.preventDefault(); void remove(); }}>{copy.confirmDelete}</AlertDialogAction></AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
