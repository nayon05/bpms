import { LIMITS } from "../contract/generated.ts";
import { dhakaLocalToIso, effectiveFromProblem, reasonProblem } from "./grace.ts";
import { can, PERM, type CurrentUser } from "./permissions.ts";
import { isSuperAdmin } from "./users.ts";

/**
 * U-8: the global flat-run threshold (elapsed time a value may stay unchanged before it is flagged). The server decides
 * everything (bounds, future-only, ordering); these helpers only tell the Super Admin before the request. Bounds come from the
 * generated contract. The future-time and reason checks are the grace period's (same versioning rule, U-5), not a copy.
 */
export const FLAT_RUN_MIN = LIMITS.flatRunMinMinutes;
export const FLAT_RUN_MAX = LIMITS.flatRunMaxMinutes;
export const FLAT_RUN_DEFAULT = LIMITS.flatRunDefaultMinutes;

/** The server requires anomalies:configure AND the SUPER_ADMIN role for reading and changing; mirror both. */
export function canConfigureFlatRun(user: CurrentUser | null | undefined): boolean {
  return can(user, PERM.ANOMALIES_CONFIGURE) && isSuperAdmin(user);
}

/** 1440 -> "24 h", 90 -> "1 h 30 min", 10080 -> "168 h" (hours, because that is how a run is described elsewhere). */
export function formatThreshold(minutes: number): string {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  if (h === 0) return `${m} min`;
  return m === 0 ? `${h} h` : `${h} h ${m} min`;
}

/** Null when `text` is a whole number of minutes within the approved bounds. */
export function thresholdProblem(text: string): string | null {
  const t = text.trim();
  if (t === "") return "Enter the threshold in minutes.";
  if (!/^\d+$/.test(t)) return "Enter a whole number of minutes.";
  const n = Number(t);
  if (n < FLAT_RUN_MIN) return `The threshold must be at least ${FLAT_RUN_MIN} minutes (${formatThreshold(FLAT_RUN_MIN)}).`;
  if (n > FLAT_RUN_MAX) return `The threshold must be at most ${FLAT_RUN_MAX} minutes (${formatThreshold(FLAT_RUN_MAX)}).`;
  return null;
}

export interface FlatRunFormInput { minutes: string; effectiveFrom: string; reason: string }
export interface FlatRunFormProblems { minutes: string | null; effectiveFrom: string | null; reason: string | null }

export function flatRunFormProblems(input: FlatRunFormInput, serverNow: string): FlatRunFormProblems {
  return { minutes: thresholdProblem(input.minutes), effectiveFrom: effectiveFromProblem(input.effectiveFrom, serverNow), reason: reasonProblem(input.reason) };
}

export function flatRunFormValid(p: FlatRunFormProblems): boolean {
  return p.minutes === null && p.effectiveFrom === null && p.reason === null;
}

/** The request body: exactly the three fields the server accepts (it is global: no PBS, feeder or measure). Throws if invalid. */
export function buildFlatRunBody(input: FlatRunFormInput, serverNow: string): { threshold_minutes: number; effective_from: string; reason: string } {
  if (!flatRunFormValid(flatRunFormProblems(input, serverNow))) throw new Error("The flat-run form is not valid");
  return { threshold_minutes: Number(input.minutes.trim()), effective_from: dhakaLocalToIso(input.effectiveFrom) as string, reason: input.reason.trim() };
}
