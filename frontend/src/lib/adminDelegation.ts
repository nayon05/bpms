import type { DelegationGrant } from "../api/types.ts";
import { can, PERM, type CurrentUser } from "./permissions.ts";
import { isSuperAdmin } from "./users.ts";

/**
 * D-05: what PBS admins may do to accounts of their own PBS. A Super Admin edits the whole matrix; each change is a new version
 * with a reason and applies at once. PBS_ADMIN and SUPER_ADMIN accounts are never delegable (the server refuses them), and the
 * fixed limits (own PBS only, no PBS moves, nothing on oneself, last super admin protected) are not part of the matrix.
 */

/** The server requires admin_delegation:manage AND the SUPER_ADMIN role; mirror both. */
export function canManageAdminDelegation(user: CurrentUser | null | undefined): boolean {
  return can(user, PERM.ADMIN_DELEGATION_MANAGE) && isSuperAdmin(user);
}

export const REASON_MIN = 3;
export const REASON_MAX = 500;

export const ACTION_LABEL: Record<string, string> = {
  CREATE: "Create", EDIT: "Edit name or role", DEACTIVATE: "Deactivate / reactivate", RESET_PASSWORD: "Reset password", UNLOCK: "Unlock",
};

export const key = (role: string, action: string): string => `${role}:${action}`;
export const keysOf = (grants: readonly DelegationGrant[]): Set<string> => new Set(grants.map((g) => key(g.role, g.action)));

/** The checked cells as a body, in the server's role-then-action order. */
export function grantsFrom(checked: ReadonlySet<string>, roles: readonly string[], actions: readonly string[]): DelegationGrant[] {
  return roles.flatMap((role) => actions.filter((action) => checked.has(key(role, action))).map((action) => ({ role, action })));
}

/** Added and removed cells relative to the version in force, for the confirmation text and the save button. */
export function diff(current: ReadonlySet<string>, checked: ReadonlySet<string>): { added: string[]; removed: string[] } {
  return { added: [...checked].filter((k) => !current.has(k)).sort(), removed: [...current].filter((k) => !checked.has(k)).sort() };
}

export function changeProblem(current: ReadonlySet<string>, checked: ReadonlySet<string>, reason: string): string | null {
  const d = diff(current, checked);
  if (d.added.length === 0 && d.removed.length === 0) return "Nothing has changed.";
  const n = reason.trim().length;
  if (n < REASON_MIN) return `Give a reason of at least ${REASON_MIN} characters (it is recorded in the audit trail).`;
  if (n > REASON_MAX) return `The reason must be at most ${REASON_MAX} characters.`;
  return null;
}
