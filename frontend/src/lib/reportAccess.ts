import { can, PERM, type CurrentUser } from "./permissions.ts";
import { isSuperAdmin } from "./users.ts";

/**
 * D-04 as amended by R1 (0039): PBS grants for REB report viewers (BREB accounts without a home PBS; a PBS_REPORT_VIEWER never
 * receives one). The server decides everything (who may receive, end date not in the past,
 * one active grant per viewer and PBS, read-only only); these helpers only tell the Super Admin before the request.
 * A grant takes effect on the viewer's next request, and so does a revocation.
 */

/** The server requires report_access:manage AND the role SUPER_ADMIN or REB_ADMIN (R1) for every route; mirror both. */
export function canManageReportAccess(user: CurrentUser | null | undefined): boolean {
  return can(user, PERM.REPORT_ACCESS_MANAGE) && (isSuperAdmin(user) || (user?.roles ?? []).includes("REB_ADMIN"));
}

export const REASON_MIN = 3;
export const REASON_MAX = 500;

export function grantReasonProblem(reason: string): string | null {
  const n = reason.trim().length;
  if (n < REASON_MIN) return `Give a reason of at least ${REASON_MIN} characters (it is recorded in the audit trail).`;
  if (n > REASON_MAX) return `The reason must be at most ${REASON_MAX} characters.`;
  return null;
}

/** `validTo` is "" (no end date) or YYYY-MM-DD; inclusive, and not before `today` (Asia/Dhaka, from the caller). */
export function validToProblem(validTo: string, today: string): string | null {
  if (validTo === "") return null;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(validTo)) return "Enter the end date as a date.";
  return validTo < today ? "The end date must be today or later." : null;
}

export interface GrantFormInput { userId: number | null; pbsId: number | null; validTo: string; reason: string }
export interface GrantFormProblems { userId: string | null; pbsId: string | null; validTo: string | null; reason: string | null }

/** `homePbsId` is the chosen viewer's own PBS, if any (a REB report viewer has none since R1): it can never be granted. */
export function grantFormProblems(input: GrantFormInput, homePbsId: number | null, today: string): GrantFormProblems {
  return {
    userId: input.userId === null ? "Choose a report viewer." : null,
    pbsId: input.pbsId === null ? "Choose a PBS." : input.pbsId === homePbsId ? "This is the viewer's own PBS, which they can always read." : null,
    validTo: validToProblem(input.validTo, today),
    reason: grantReasonProblem(input.reason),
  };
}

export function grantFormValid(p: GrantFormProblems): boolean {
  return p.userId === null && p.pbsId === null && p.validTo === null && p.reason === null;
}

/** The request body: exactly the fields the server accepts. Throws if the form is invalid. */
export function buildGrantBody(input: GrantFormInput, homePbsId: number | null, today: string):
  { user_id: number; pbs_id: number; valid_to: string | null; reason: string } {
  if (!grantFormValid(grantFormProblems(input, homePbsId, today))) throw new Error("The grant form is not valid");
  return { user_id: input.userId as number, pbs_id: input.pbsId as number, valid_to: input.validTo === "" ? null : input.validTo, reason: input.reason.trim() };
}

export function grantStateLabel(state: string): string {
  return state === "ACTIVE" ? "Active" : state === "ENDED" ? "Ended" : state === "REVOKED" ? "Revoked" : state;
}

/** Who revoked: a person, or the system when the account's role, home PBS or active flag changed. */
export function revokedByLabel(revokedAt: string | null, revokedBy: number | null, userLabel: (id: number) => string): string {
  if (revokedAt === null) return "";
  return revokedBy === null ? "Automatic" : userLabel(revokedBy);
}

/** The profile line for the signed-in user's data scope. */
export function scopeDescription(user: Pick<CurrentUser, "scope" | "scope_pbs_id" | "extra_pbs_ids">, pbsLabel: (id: number) => string): string {
  if (user.scope === "ALL") return "All PBS organizations";
  if (user.scope === "GRANTED") {
    const granted = user.extra_pbs_ids ?? [];
    return granted.length === 0 ? "No PBS granted yet" : `Read-only access to ${granted.map(pbsLabel).join(", ")} (granted)`;
  }
  if (user.scope !== "PBS" || user.scope_pbs_id === null) return "None";
  const extra = user.extra_pbs_ids ?? [];
  const home = `${pbsLabel(user.scope_pbs_id)} (own PBS)`;
  return extra.length === 0 ? `${home} only` : `${home}, plus read-only access to ${extra.map(pbsLabel).join(", ")}`;
}
