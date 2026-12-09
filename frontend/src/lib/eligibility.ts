import type { ReportMeta } from "../api/types.ts";
import { dhakaLocalToIso, effectiveFromProblem, reasonProblem } from "./grace.ts";
import { can, PERM, type CurrentUser } from "./permissions.ts";
import { isSuperAdmin } from "./users.ts";

/**
 * D-02: the central entry-eligibility policy (which workflow statuses count as evidence in reports and new forecasting targets).
 * The server decides everything (allowed statuses, future-only, ordering); these helpers only tell the Super Admin before the
 * request. DRAFT can never count: entries returned for correction are DRAFT again, and SUBMITTED is the "pending" state.
 */
export const ELIGIBLE_CHOICES = ["SUBMITTED", "APPROVED", "CORRECTED", "LOCKED"] as const;

/** The server requires eligibility:configure AND the SUPER_ADMIN role for reading and changing; mirror both. */
export function canConfigureEligibility(user: CurrentUser | null | undefined): boolean {
  return can(user, PERM.ELIGIBILITY_CONFIGURE) && isSuperAdmin(user);
}

/** The statuses in workflow order (the order the server returns them in). */
export function inWorkflowOrder(statuses: readonly string[]): string[] {
  return ELIGIBLE_CHOICES.filter((s) => statuses.includes(s));
}

/** Null when `chosen` is a non-empty set of allowed statuses that differs from the policy in force. */
export function statusesProblem(chosen: readonly string[], current: readonly string[]): string | null {
  if (chosen.length === 0) return "Choose at least one status.";
  if (chosen.some((s) => !(ELIGIBLE_CHOICES as readonly string[]).includes(s))) return "Only SUBMITTED, APPROVED, CORRECTED and LOCKED can count.";
  const a = new Set(chosen);
  if (a.size === new Set(current).size && current.every((s) => a.has(s))) return "This is already the policy in force.";
  return null;
}

export interface EligibilityFormInput { statuses: readonly string[]; effectiveFrom: string; reason: string }
export interface EligibilityFormProblems { statuses: string | null; effectiveFrom: string | null; reason: string | null }

export function eligibilityFormProblems(input: EligibilityFormInput, current: readonly string[], serverNow: string): EligibilityFormProblems {
  return { statuses: statusesProblem(input.statuses, current), effectiveFrom: effectiveFromProblem(input.effectiveFrom, serverNow), reason: reasonProblem(input.reason) };
}

export function eligibilityFormValid(p: EligibilityFormProblems): boolean {
  return p.statuses === null && p.effectiveFrom === null && p.reason === null;
}

/** The request body: exactly the three fields the server accepts (the policy is global). Throws if invalid. */
export function buildEligibilityBody(input: EligibilityFormInput, current: readonly string[], serverNow: string): { statuses: string[]; effective_from: string; reason: string } {
  if (!eligibilityFormValid(eligibilityFormProblems(input, current, serverNow))) throw new Error("The eligibility form is not valid");
  return { statuses: inWorkflowOrder(input.statuses), effective_from: dhakaLocalToIso(input.effectiveFrom) as string, reason: input.reason.trim() };
}

/** The report caption's policy sentence: which version was in force and whether this report counted other statuses. */
export function policyCaption(meta: Pick<ReportMeta, "eligibility_policy_version" | "statuses_overridden">): string {
  const base = `Eligibility policy v${meta.eligibility_policy_version}`;
  return meta.statuses_overridden ? `${base}; this report counts the statuses you chose instead of the policy.` : `${base}.`;
}
