// Pure rules for the user-administration screens. Which roles may be handed out comes from the generated contract
// (MANAGEABLE_ROLES, built from the backend's own rules), so the form cannot offer a role the server would refuse.
// The server enforces everything again; these helpers only decide what to offer and catch mistakes early.
// No React; verified by node:test.
import type { UserCreateBody, UserPatchBody, UserRecord } from "../api/types.ts";
import { LIMITS, MANAGEABLE_ROLES, PBS_SCOPED_ROLES, ROLES } from "../contract/generated.ts";
import { can, PERM, type CurrentUser } from "./permissions.ts";

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
export const SUPER_ADMIN = "SUPER_ADMIN";

export const isSuperAdmin = (user: Pick<CurrentUser, "roles"> | null | undefined): boolean => !!user && user.roles.includes(SUPER_ADMIN);
export const roleNeedsPbs = (role: string): boolean => (PBS_SCOPED_ROLES as readonly string[]).includes(role);

// ---------------------------------------------------------------- D-05 delegation

/** The actions a Super Admin can delegate to PBS admins, per account role (the server's DELEGATION_ACTIONS). */
export const DELEGATED_ACTIONS = ["CREATE", "EDIT", "DEACTIVATE", "RESET_PASSWORD", "UNLOCK"] as const;
export type DelegatedAction = (typeof DELEGATED_ACTIONS)[number];
/** D-05: what PBS admins may do now, as "ROLE:ACTION" strings (GET /admin-delegation/current). */
export type Delegation = ReadonlySet<string>;

const BY_ROLE = MANAGEABLE_ROLES as Record<string, readonly string[]>;
/** The baseline (every action on the roles the contract lets a PBS admin manage); used only when no delegation is passed. */
export const FULL_DELEGATION: Delegation = new Set((BY_ROLE.PBS_ADMIN ?? []).flatMap((r) => DELEGATED_ACTIONS.map((a) => `${r}:${a}`)));

export const delegationFrom = (grants: readonly { role: string; action: string }[]): Delegation =>
  new Set(grants.map((g) => `${g.role}:${g.action}`));

/**
 * Mirrors backend `may`: a super admin may do anything to any role; a PBS admin only what the delegation allows, and never to a
 * role outside the contract's list for PBS_ADMIN (admin roles are never delegable); nobody else anything.
 */
export function mayDo(user: Pick<CurrentUser, "roles"> | null | undefined, role: string, action: DelegatedAction,
  delegation: Delegation = FULL_DELEGATION): boolean {
  if (!user) return false;
  if (isSuperAdmin(user)) return (BY_ROLE.SUPER_ADMIN ?? []).includes(role);
  if (user.roles.includes("PBS_ADMIN")) return (BY_ROLE.PBS_ADMIN ?? []).includes(role) && delegation.has(`${role}:${action}`);
  return false;
}

/** Roles the signed-in user may give an account (create with, or change to), in the canonical order. */
export function assignableRoles(user: Pick<CurrentUser, "roles"> | null | undefined, delegation?: Delegation): string[] {
  return ROLES.filter((r) => mayDo(user, r, "CREATE", delegation));
}

// ---------------------------------------------------------------- forms

export interface UserForm { email: string; full_name: string; role: string; pbs_id: string }
export type UserFormErrors = Partial<Record<keyof UserForm | "form", string>>;
export type Parsed<T> = { ok: true; value: T } | { ok: false; errors: UserFormErrors };

export const EMPTY_USER_FORM: UserForm = { email: "", full_name: "", role: "", pbs_id: "" };

function parsePbs(text: string): number | null | "invalid" {
  const t = text.trim();
  if (t === "") return null;
  return /^\d+$/.test(t) && Number(t) >= 1 ? Number(t) : "invalid";
}

/** Role and PBS must agree: PBS-scoped roles need a PBS; the super admin must not have one. */
function rolePbsError(role: string, pbs: number | null | "invalid"): string | undefined {
  if (pbs === "invalid") return "Choose a PBS from the list";
  if (role === SUPER_ADMIN && pbs !== null) return "A super admin is not tied to a PBS";
  if (roleNeedsPbs(role) && pbs === null) return "This role needs a PBS";
  return undefined;
}

export function parseCreateForm(form: UserForm, actor: CurrentUser | null, delegation?: Delegation): Parsed<UserCreateBody> {
  const errors: UserFormErrors = {};
  const email = form.email.trim();
  const name = form.full_name.trim();
  if (email === "") errors.email = "Required";
  else if (email.length > 255 || !EMAIL.test(email)) errors.email = "Enter a valid email address";
  if (name === "") errors.full_name = "Required";
  else if (name.length > 200) errors.full_name = "At most 200 characters";
  if (form.role === "") errors.role = "Choose a role";
  else if (!assignableRoles(actor, delegation).includes(form.role)) errors.role = "You may not assign this role";
  // A PBS admin always creates in their own PBS: the server ignores any other value, so none is sent.
  const pbs = isSuperAdmin(actor) ? parsePbs(form.pbs_id) : null;
  if (!errors.role && form.role !== "" && isSuperAdmin(actor)) {
    const e = rolePbsError(form.role, pbs);
    if (e) errors.pbs_id = e;
  }
  if (Object.keys(errors).length > 0) return { ok: false, errors };
  const body: UserCreateBody = { email, full_name: name, role: form.role };
  if (isSuperAdmin(actor) && typeof pbs === "number") body.pbs_id = pbs;
  return { ok: true, value: body };
}

export function formFromUser(u: UserRecord): UserForm {
  return { email: u.email, full_name: u.full_name, role: u.roles[0] ?? "", pbs_id: u.pbs_id === null ? "" : String(u.pbs_id) };
}

/** Only what changed. An empty change is an error, so the dialog never sends a no-op request. */
export function buildUserPatch(original: UserRecord, form: UserForm, actor: CurrentUser | null, delegation?: Delegation): Parsed<UserPatchBody> {
  const errors: UserFormErrors = {};
  const patch: UserPatchBody = {};
  const name = form.full_name.trim();
  if (name === "") errors.full_name = "Required";
  else if (name.length > 200) errors.full_name = "At most 200 characters";
  else if (name !== original.full_name) patch.full_name = name;

  const originalRole = original.roles[0] ?? "";
  const roleChanged = form.role !== originalRole && form.role !== "";
  const pbs = parsePbs(form.pbs_id);
  const pbsChanged = pbs !== "invalid" && pbs !== original.pbs_id;
  if (roleChanged) {
    if (!assignableRoles(actor, delegation).includes(form.role)) errors.role = "You may not assign this role";
    else patch.role = form.role;
  }
  if (pbsChanged) {
    if (!isSuperAdmin(actor)) errors.pbs_id = "Only a super admin can move a user to another PBS";
    else patch.pbs_id = pbs;
  }
  if ((roleChanged || pbsChanged) && !errors.role && !errors.pbs_id) {
    const e = rolePbsError(patch.role ?? originalRole, pbsChanged ? pbs : original.pbs_id);
    if (e) errors.pbs_id = e;
  }
  if (pbs === "invalid") errors.pbs_id = "Choose a PBS from the list";
  if (Object.keys(errors).length === 0 && Object.keys(patch).length === 0) errors.form = "Nothing was changed";
  return Object.keys(errors).length > 0 ? { ok: false, errors } : { ok: true, value: patch };
}

// ---------------------------------------------------------------- what to offer per row

export type UserAction = "EDIT" | "DEACTIVATE" | "ACTIVATE" | "RESET_PASSWORD" | "UNLOCK";

/** The server sends locked_until only while a lock is in force. */
export function isLocked(user: Pick<UserRecord, "locked_until">): boolean {
  return !!user.locked_until;
}

/**
 * Mirrors backend `manage_problem` / `reset_problem` / self-protection (the server decides for real):
 * you may rename yourself, but not change your own role or PBS, deactivate yourself, or reset your own password here.
 * D-05: each other action is offered only if the delegation allows it on every role of the target (reactivating = DEACTIVATE).
 */
export function userActions(actor: CurrentUser | null, target: UserRecord, delegation?: Delegation): UserAction[] {
  if (!actor || !can(actor, PERM.USERS_MANAGE)) return [];
  if (actor.id === target.id) return ["EDIT"];
  const allows = (a: DelegatedAction) =>
    target.roles.length === 0 ? isSuperAdmin(actor) : target.roles.every((r) => mayDo(actor, r, a, delegation));
  const actions: UserAction[] = [];
  if (allows("EDIT")) actions.push("EDIT");
  if (allows("DEACTIVATE")) actions.push(target.is_active ? "DEACTIVATE" : "ACTIVATE");
  if (allows("RESET_PASSWORD")) actions.push("RESET_PASSWORD");
  if (isLocked(target) && allows("UNLOCK")) actions.push("UNLOCK");
  return actions;
}

// ---------------------------------------------------------------- change own password

export interface PasswordForm { current: string; next: string; confirm: string }
export type PasswordErrors = Partial<Record<keyof PasswordForm, string>>;

/** Length and sameness only; the server applies the rest of the policy and its message is shown as-is. */
export function validatePasswordChange(f: PasswordForm): PasswordErrors {
  const e: PasswordErrors = {};
  if (f.current === "") e.current = "Required";
  if (f.next.length < LIMITS.passwordMinLength) e.next = `Use at least ${LIMITS.passwordMinLength} characters`;
  else if (f.next.length > LIMITS.passwordMaxLength) e.next = `Use at most ${LIMITS.passwordMaxLength} characters`;
  else if (f.next === f.current) e.next = "The new password must differ from the current one";
  if (f.confirm !== f.next) e.confirm = "The two entries do not match";
  return e;
}
