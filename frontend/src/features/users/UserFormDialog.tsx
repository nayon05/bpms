import { useEffect, useState } from "react";
import type { Pbs, UserCreatedRecord, UserRecord } from "../../api/types";
import { FormDialog } from "../../components/forms/FormDialog";
import { Field } from "../../components/forms/Field";
import { Input, Select } from "../../components/ui/Input";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { useDelegation } from "./useDelegation";
import { useApiMutation } from "../../hooks/useApiMutation";
import {
  assignableRoles, buildUserPatch, canChoosePbs, EMPTY_USER_FORM, formFromUser, isRebAdmin, isRebRole, isSuperAdmin, mayChangeRoleTo,
  parseCreateForm, roleLabel, roleNeedsPbs, type UserForm, type UserFormErrors,
} from "../../lib/users";

export type UserDialogMode = { kind: "create" } | { kind: "edit"; user: UserRecord };

interface Props {
  mode: UserDialogMode | null;
  pbsOptions: readonly Pbs[];
  onClose: () => void;
  /** Called once with the new account; the page shows the temporary password and then drops it. */
  onCreated: (created: UserCreatedRecord) => void;
}

export function UserFormDialog({ mode, pbsOptions, onClose, onCreated }: Props) {
  const api = useApi();
  const actor = useCurrentUser();
  const [form, setForm] = useState<UserForm>(EMPTY_USER_FORM);
  const [errors, setErrors] = useState<UserFormErrors>({});
  const { delegation } = useDelegation();
  // Create: every role the user may assign. Edit: the current role plus the roles it may change to (R2: a REB admin none, never
  // across BREB and a PBS); with no alternative the role is shown read-only.
  const editUser = mode?.kind === "edit" ? mode.user : undefined;
  const current = editUser?.roles[0];
  const roles = editUser
    ? assignableRoles(actor, delegation).filter((r) => r === current || mayChangeRoleTo(actor, editUser, r, delegation))
    : assignableRoles(actor, delegation);
  const roleOptions = current && !roles.includes(current) ? [current, ...roles] : roles;
  const roleReadOnly = !!editUser && (isRebAdmin(actor) || roleOptions.length <= 1);
  const superAdmin = isSuperAdmin(actor);

  const create = useApiMutation<Parameters<typeof api.users.create>[0], UserCreatedRecord>({
    mutationFn: (body) => api.users.create(body),
    invalidate: [["users"]],
    gcTime: 0,                                        // the response carries a temporary password
    onSuccess: (data) => { onCreated(data); create.reset(); onClose(); },
  });
  const update = useApiMutation<{ id: number; body: Parameters<typeof api.users.update>[1] }, UserRecord>({
    mutationFn: ({ id, body }) => api.users.update(id, body),
    invalidate: [["users"], ["audit-logs"]],
    successMessage: "User updated.",
    onSuccess: onClose,
  });
  const mutation = mode?.kind === "edit" ? update : create;
  const { reset: resetCreate, clearError: clearCreate } = create;
  const { reset: resetUpdate, clearError: clearUpdate } = update;

  useEffect(() => {
    if (!mode) return;
    setForm(mode.kind === "edit" ? formFromUser(mode.user) : EMPTY_USER_FORM);
    setErrors({});
    resetCreate(); resetUpdate(); clearCreate(); clearUpdate();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset only when the dialog opens for a (different) target
  }, [mode?.kind, mode?.kind === "edit" ? mode.user.id : null]);

  // A role that takes no PBS (super admin, REB roles) drops any PBS chosen before.
  const set = (key: keyof UserForm, value: string) =>
    setForm((p) => ({ ...p, [key]: value, ...(key === "role" && !roleNeedsPbs(value) && value !== "" ? { pbs_id: "" } : {}) }));
  const submit = () => {
    if (!mode) return;
    if (mode.kind === "create") {
      const parsed = parseCreateForm(form, actor, delegation);
      if (!parsed.ok) { setErrors(parsed.errors); return; }
      setErrors({});
      create.mutate(parsed.value);
    } else {
      const parsed = buildUserPatch(mode.user, form, actor, delegation);
      if (!parsed.ok) { setErrors(parsed.errors); return; }
      setErrors({});
      update.mutate({ id: mode.user.id, body: parsed.value });
    }
  };
  const editing = mode?.kind === "edit";
  const rebAccount = isRebRole(form.role);
  // Create: a super admin or REB admin chooses the PBS of a PBS account. Edit: only a super admin moves a PBS account.
  const showPbs = editing ? superAdmin && !rebAccount : canChoosePbs(actor) && !rebAccount;
  const pbsDisabled = form.role === "SUPER_ADMIN";
  return (
    <FormDialog
      open={mode !== null}
      title={editing ? "Edit user" : "New user"}
      onClose={onClose}
      onSubmit={submit}
      submitLabel={editing ? "Save changes" : "Create user"}
      pending={mutation.isPending}
      error={errors.form ?? mutation.formError}
      requestId={mutation.requestId}
    >
      {!editing && (
        <p className="mb-3 text-sm text-slate-700">
          No password is chosen here: the system generates a temporary one and shows it once after the account is created.
        </p>
      )}
      <Field id="user-email" label="Email" error={errors.email} hint={editing ? "The email cannot be changed." : undefined}>
        <Input
          id="user-email" type="email" autoComplete="off" value={form.email} readOnly={editing}
          onChange={(e) => set("email", e.target.value)} aria-invalid={errors.email ? true : undefined}
        />
      </Field>
      <Field id="user-name" label="Full name" error={errors.full_name}>
        <Input id="user-name" value={form.full_name} onChange={(e) => set("full_name", e.target.value)} aria-invalid={errors.full_name ? true : undefined} />
      </Field>
      {roleReadOnly ? (
        <Field id="user-role" label="Role" error={errors.role} hint={isRebAdmin(actor) ? "A REB admin cannot change the role of an account." : "You may not change this account's role."}>
          <Input id="user-role" value={roleLabel(form.role)} readOnly />
        </Field>
      ) : (
        <Field id="user-role" label="Role" error={errors.role} hint={roleOptions.length === 0 ? "You may not assign roles." : undefined}>
          <Select id="user-role" value={form.role} disabled={roleOptions.length === 0} onChange={(e) => set("role", e.target.value)} aria-invalid={errors.role ? true : undefined}>
            {!editing && <option value="">Choose a role…</option>}
            {roleOptions.map((r) => <option key={r} value={r}>{roleLabel(r)}</option>)}
          </Select>
        </Field>
      )}
      {rebAccount ? (
        <p className="mb-2 text-xs text-slate-600">Organization: BREB (assigned automatically). A REB account has no PBS.</p>
      ) : showPbs ? (
        <Field id="user-pbs" label="PBS" error={errors.pbs_id} hint={pbsDisabled ? "A super admin is not tied to a PBS." : roleNeedsPbs(form.role) ? "Required for this role." : undefined}>
          <Select id="user-pbs" value={pbsDisabled ? "" : form.pbs_id} disabled={pbsDisabled} onChange={(e) => set("pbs_id", e.target.value)} aria-invalid={errors.pbs_id ? true : undefined}>
            <option value="">{pbsDisabled ? "None" : "Choose a PBS…"}</option>
            {pbsOptions.map((p) => <option key={p.id} value={p.id}>{p.code} {p.name}</option>)}
          </Select>
        </Field>
      ) : (
        form.role !== "SUPER_ADMIN" && (
          <p className="mb-2 text-xs text-slate-600">{editing ? "Only a super admin can move a user to another PBS." : "The user is created in your own PBS."}</p>
        )
      )}
    </FormDialog>
  );
}
