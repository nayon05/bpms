import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import type { PasswordResetResult, UserCreatedRecord, UserRecord } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { QueryState } from "../../components/feedback/QueryState";
import { Field } from "../../components/forms/Field";
import { col, DataTable } from "../../components/tables/DataTable";
import { PaginationBar } from "../../components/tables/PaginationBar";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { Input, Select } from "../../components/ui/Input";
import { ROLES } from "../../contract/generated";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { useDebouncedValue } from "../../hooks/useDebouncedValue";
import { labelMap, useAllPbs } from "../../hooks/useLookups";
import { usePaging } from "../../hooks/usePaging";
import { formatDateTime } from "../../lib/format";
import { can, PERM } from "../../lib/permissions";
import { canManageReportAccess } from "../../lib/reportAccess";
import { canManageAdminDelegation } from "../../lib/adminDelegation";
import { affiliationLabel, assignableRoles, canChoosePbs, isLocked, roleLabel, userActions } from "../../lib/users";
import { AdminDelegationCard } from "./AdminDelegationCard";
import { ReportAccessCard } from "./ReportAccessCard";
import { useDelegation } from "./useDelegation";
import { TemporaryPasswordDialog, type RevealedPassword } from "./TemporaryPasswordDialog";
import { UserFormDialog, type UserDialogMode } from "./UserFormDialog";

const DASH = "\u2014";

export function UsersPage() {
  const api = useApi();
  const actor = useCurrentUser();
  const { delegation, loading: delegationLoading, failed: delegationFailed } = useDelegation();
  const canCreate = can(actor, PERM.USERS_MANAGE) && assignableRoles(actor, delegation).length > 0;
  const { limit, offset, setOffset, params, setParams } = usePaging();
  const role = params.get("role") ?? "";
  const status = params.get("status") ?? "";
  const pbsParam = params.get("pbs") ?? "";
  const pbsId = /^\d+$/.test(pbsParam) ? Number(pbsParam) : null;
  const setFilter = (key: "role" | "status" | "pbs", value: string) =>
    setParams((p) => { const next = new URLSearchParams(p); if (value) next.set(key, value); else next.delete(key); next.delete("offset"); return next; }, { replace: true });

  const [search, setSearch] = useState("");
  const q = useDebouncedValue(search.trim(), 300);
  const pbsList = useAllPbs();
  const pbsNames = labelMap(pbsList.data, (p) => `${p.code} ${p.name}`);

  const query = useQuery({
    queryKey: ["users", { limit, offset, role, status, pbsId, q }],
    queryFn: () => api.users.list({
      limit, offset, ...(role ? { role } : {}), ...(status ? { is_active: status === "active" } : {}),
      ...(pbsId !== null ? { pbs_id: pbsId } : {}), ...(q ? { q } : {}),
    }),
    placeholderData: keepPreviousData,
  });

  const [dialog, setDialog] = useState<UserDialogMode | null>(null);
  const [toggling, setToggling] = useState<UserRecord | null>(null);
  const [resetting, setResetting] = useState<UserRecord | null>(null);
  const [revealed, setRevealed] = useState<RevealedPassword | null>(null);

  const toggle = useApiMutation<UserRecord, UserRecord>({
    mutationFn: (u) => api.users.update(u.id, { is_active: !u.is_active }),
    invalidate: [["users"], ["audit-logs"]],
    successMessage: (u) => (u.is_active ? "User reactivated." : "User deactivated and signed out everywhere."),
    onSuccess: () => setToggling(null),
  });
  const reset = useApiMutation<UserRecord, PasswordResetResult>({
    mutationFn: (u) => api.users.resetPassword(u.id),
    invalidate: [["audit-logs"]],
    gcTime: 0,                                                    // the response carries a temporary password
    onSuccess: (data, u) => {
      setRevealed({ email: u.email, password: data.temporary_password, reason: "reset" });
      reset.reset();
      setResetting(null);
    },
  });

  const unlock = useApiMutation<UserRecord, UserRecord>({
    mutationFn: (u) => api.users.unlock(u.id),
    invalidate: [["users"], ["audit-logs"]],
    successMessage: () => "Account unlocked.",
  });

  const onCreated = (created: UserCreatedRecord) =>
    setRevealed({ email: created.email, password: created.temporary_password, reason: "created" });

  const columns = [
    col<UserRecord>("Email", (u) => u.email),
    col<UserRecord>("Name", (u) => u.full_name),
    col<UserRecord>("Role", (u) => <span className="flex flex-wrap gap-1">{u.roles.length === 0 ? DASH : u.roles.map((r) => <Badge key={r} tone="info">{roleLabel(r)}</Badge>)}</span>),
    col<UserRecord>("Organization / PBS", (u) => affiliationLabel(u, (id) => pbsNames.get(id) ?? `PBS ${id}`) || DASH),
    col<UserRecord>("Status", (u) => (
      <span className="flex flex-wrap gap-1">
        <Badge tone={u.is_active ? "good" : "neutral"}>{u.is_active ? "Active" : "Inactive"}</Badge>
        {isLocked(u) && <Badge tone="warn">Locked until {formatDateTime(u.locked_until ?? "")}</Badge>}
        {u.must_change_password === true && <Badge tone="info">Password change pending</Badge>}
      </span>
    )),
    col<UserRecord>("Created", (u) => formatDateTime(u.created_at)),
    col<UserRecord>("Actions", (u) => {
      const actions = userActions(actor, u, delegation);
      return (
        <div className="flex flex-wrap gap-1">
          {actions.includes("EDIT") && <Button variant="ghost" onClick={() => setDialog({ kind: "edit", user: u })} aria-label={`Edit ${u.email}`}>Edit</Button>}
          {(actions.includes("DEACTIVATE") || actions.includes("ACTIVATE")) && (
            <Button variant="ghost" onClick={() => { toggle.clearError(); setToggling(u); }} aria-label={`${u.is_active ? "Deactivate" : "Reactivate"} ${u.email}`}>{u.is_active ? "Deactivate" : "Reactivate"}</Button>
          )}
          {actions.includes("UNLOCK") && <Button variant="ghost" disabled={unlock.isPending} onClick={() => unlock.mutate(u)} aria-label={`Unlock ${u.email}`}>Unlock</Button>}
          {actions.includes("RESET_PASSWORD") && <Button variant="ghost" onClick={() => { reset.clearError(); setResetting(u); }} aria-label={`Reset password of ${u.email}`}>Reset password</Button>}
        </div>
      );
    }),
  ];

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">Users</h1>
        {canCreate && <Button onClick={() => setDialog({ kind: "create" })}>New user</Button>}
      </div>
      <p className="text-sm text-slate-600">
        {canChoosePbs(actor) ? "All accounts." : "Accounts of your own PBS."} An account's role cannot be changed once it exists. Deactivating an account signs it out everywhere and blocks sign-in.
        Passwords are never shown here; a temporary one appears once, when you create an account or reset a password.
      </p>
      {delegationLoading && <p className="text-sm text-slate-600">Loading what you may do to accounts…</p>}
      {delegationFailed && (
        <Alert kind="error">Could not load what PBS admins may do, so no account actions are offered. Reload the page to try again.</Alert>
      )}
      <div className="flex flex-wrap items-end gap-3">
        <Field id="users-search" label="Search email or name"><Input id="users-search" value={search} onChange={(e) => setSearch(e.target.value)} /></Field>
        <Field id="users-role" label="Role">
          <Select id="users-role" value={role} onChange={(e) => setFilter("role", e.target.value)}>
            <option value="">All roles</option>
            {ROLES.map((r) => <option key={r} value={r}>{roleLabel(r)}</option>)}
          </Select>
        </Field>
        <Field id="users-status" label="Status">
          <Select id="users-status" value={status} onChange={(e) => setFilter("status", e.target.value)}>
            <option value="">Active and inactive</option>
            <option value="active">Active</option>
            <option value="inactive">Inactive</option>
          </Select>
        </Field>
        {canChoosePbs(actor) && (
          <Field id="users-pbs" label="PBS">
            <Select id="users-pbs" value={pbsId === null ? "" : String(pbsId)} onChange={(e) => setFilter("pbs", e.target.value)}>
              <option value="">All PBS</option>
              {(pbsList.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.code} {p.name}</option>)}
            </Select>
          </Field>
        )}
      </div>

      <QueryState query={query} isEmpty={(p) => p.total === 0} emptyMessage="No users match these filters.">
        {(p) => (
          <>
            <DataTable data={p.items} columns={columns} caption="Users" />
            <PaginationBar total={p.total} limit={p.limit} offset={p.offset} shown={p.items.length} onChange={setOffset} />
          </>
        )}
      </QueryState>

      <UserFormDialog mode={dialog} pbsOptions={pbsList.data ?? []} onClose={() => setDialog(null)} onCreated={onCreated} />
      <ConfirmDialog
        open={toggling !== null}
        title={toggling?.is_active ? "Deactivate user" : "Reactivate user"}
        message={toggling
          ? (toggling.is_active
            ? `Deactivate ${toggling.email}? They are signed out everywhere immediately and cannot sign in until reactivated.`
            : `Reactivate ${toggling.email}? They can sign in again with their current password.`)
          : ""}
        confirmLabel={toggling?.is_active ? "Deactivate" : "Reactivate"}
        danger={toggling?.is_active === true}
        pending={toggle.isPending}
        error={toggle.formError}
        onCancel={() => setToggling(null)}
        onConfirm={() => toggling && toggle.mutate(toggling)}
      />
      <ConfirmDialog
        open={resetting !== null}
        title="Reset password"
        message={resetting ? `Reset the password of ${resetting.email}? A new temporary password is generated and shown once; the old one stops working and every session of this person ends.` : ""}
        confirmLabel="Reset password"
        danger
        pending={reset.isPending}
        error={reset.formError}
        onCancel={() => setResetting(null)}
        onConfirm={() => resetting && reset.mutate(resetting)}
      />
      <TemporaryPasswordDialog revealed={revealed} onClose={() => setRevealed(null)} />
      {canManageAdminDelegation(actor) && <AdminDelegationCard />}
      {canManageReportAccess(actor) && <ReportAccessCard />}
    </div>
  );
}
