import type { HolidayCoverageVersion } from "../api/types.ts";
import { can, PERM, type CurrentUser } from "./permissions.ts";
import { isSuperAdmin } from "./users.ts";

/**
 * D-07: forecasting uses the central holiday calendar only for dates a Super Admin has declared it complete for. A date outside
 * that range is unknown, never "no holiday": new training and forecasts of holiday-aware models are refused until it is covered.
 */

export const canSeeHolidayCoverage = (user: CurrentUser | null | undefined): boolean => can(user, PERM.SCHEDULES_READ);
/** The server requires schedules:manage AND the SUPER_ADMIN role; mirror both. */
export const canManageHolidayCoverage = (user: CurrentUser | null | undefined): boolean =>
  can(user, PERM.SCHEDULES_MANAGE) && isSuperAdmin(user);

export const REASON_MIN = 3;
export const REASON_MAX = 500;

export function coverageLabel(v: Pick<HolidayCoverageVersion, "covered_from" | "covered_to"> | null): string {
  if (!v || v.covered_from === null || v.covered_to === null) return "Nothing declared";
  return `${v.covered_from} to ${v.covered_to}`;
}

export interface CoverageForm { from: string; to: string; withdraw: boolean; reason: string }
export interface CoverageProblems { from: string | null; to: string | null; reason: string | null }

const DATE = /^\d{4}-\d{2}-\d{2}$/;

export function coverageProblems(f: CoverageForm, current: HolidayCoverageVersion | null): CoverageProblems {
  const p: CoverageProblems = { from: null, to: null, reason: null };
  if (!f.withdraw) {
    if (!DATE.test(f.from)) p.from = "Enter the first covered date.";
    if (!DATE.test(f.to)) p.to = "Enter the last covered date.";
    else if (DATE.test(f.from) && f.to < f.from) p.to = "The last date must not be before the first.";
  }
  const n = f.reason.trim().length;
  if (n < REASON_MIN) p.reason = `Give a reason of at least ${REASON_MIN} characters (it is recorded in the audit trail).`;
  else if (n > REASON_MAX) p.reason = `The reason must be at most ${REASON_MAX} characters.`;
  const same = f.withdraw ? (current === null || current.covered_from === null)
    : current !== null && current.covered_from === f.from && current.covered_to === f.to;
  if (!p.from && !p.to && same) p.from = f.withdraw ? "Nothing is declared, so there is nothing to withdraw." : "This is already the declared coverage.";
  return p;
}

export const coverageValid = (p: CoverageProblems): boolean => !p.from && !p.to && !p.reason;

export function coverageBody(f: CoverageForm): { covered_from: string | null; covered_to: string | null; reason: string } {
  return f.withdraw ? { covered_from: null, covered_to: null, reason: f.reason.trim() }
    : { covered_from: f.from, covered_to: f.to, reason: f.reason.trim() };
}
