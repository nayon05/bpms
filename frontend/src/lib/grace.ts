import { LIMITS } from "../contract/generated.ts";

/**
 * U-10 / U-5: the global grace period. The server decides everything (bounds, future-only, ordering); these helpers only tell
 * the Super Admin before the request. Bounds come from the generated contract, never from a literal here.
 */
export const GRACE_MIN = LIMITS.graceMinMinutes;
export const GRACE_MAX = LIMITS.graceMaxMinutes;
export const GRACE_DEFAULT = LIMITS.graceDefaultMinutes;
export const MIN_REASON = 3;
export const MAX_REASON = 500;

/** Bangladesh has no daylight saving: Asia/Dhaka is a fixed UTC+06:00, so a local entry maps to one instant. */
const DHAKA_OFFSET = "+06:00";

/** Null when `text` is a whole number of minutes within the approved bounds. */
export function graceProblem(text: string): string | null {
  const t = text.trim();
  if (t === "") return "Enter the grace period in minutes.";
  if (!/^\d+$/.test(t)) return "Enter a whole number of minutes.";
  const n = Number(t);
  if (n < GRACE_MIN) return `The grace period must be at least ${GRACE_MIN} minutes.`;
  if (n > GRACE_MAX) return `The grace period must be at most ${GRACE_MAX} minutes.`;
  return null;
}

/** "2026-12-10T08:00" (a datetime-local value, Asia/Dhaka) -> an ISO instant with offset, or null when it is not a valid value. */
export function dhakaLocalToIso(local: string): string | null {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(local)) return null;
  const iso = `${local}:00${DHAKA_OFFSET}`;
  return Number.isNaN(Date.parse(iso)) ? null : iso;
}

/** Null when the instant is in the future relative to the SERVER clock (`serverNow`), so a wrong device clock cannot mislead. */
export function effectiveFromProblem(local: string, serverNow: string): string | null {
  const iso = dhakaLocalToIso(local);
  if (iso === null) return "Choose the date and time the change takes effect.";
  if (Date.parse(iso) <= Date.parse(serverNow)) return "The change must take effect in the future; past periods are never recalculated.";
  return null;
}

export function reasonProblem(reason: string): string | null {
  const n = reason.trim().length;
  if (n < MIN_REASON) return `Give a reason (at least ${MIN_REASON} characters).`;
  if (n > MAX_REASON) return `The reason is too long (${n} of ${MAX_REASON} characters).`;
  return null;
}

export interface GraceFormInput { minutes: string; effectiveFrom: string; reason: string }
export interface GraceFormProblems { minutes: string | null; effectiveFrom: string | null; reason: string | null }

export function graceFormProblems(input: GraceFormInput, serverNow: string): GraceFormProblems {
  return { minutes: graceProblem(input.minutes), effectiveFrom: effectiveFromProblem(input.effectiveFrom, serverNow), reason: reasonProblem(input.reason) };
}

export function graceFormValid(p: GraceFormProblems): boolean {
  return p.minutes === null && p.effectiveFrom === null && p.reason === null;
}

/** The request body: exactly the three fields the server accepts (there is no PBS or schedule field). Throws if the form is invalid. */
export function buildGraceBody(input: GraceFormInput, serverNow: string): { grace_minutes: number; effective_from: string; reason: string } {
  const problems = graceFormProblems(input, serverNow);
  if (!graceFormValid(problems)) throw new Error("The grace form is not valid");
  return { grace_minutes: Number(input.minutes.trim()), effective_from: dhakaLocalToIso(input.effectiveFrom) as string, reason: input.reason.trim() };
}

export type GraceState = "HISTORICAL" | "CURRENT" | "SCHEDULED";
export function graceStateLabel(state: string): string {
  return state === "CURRENT" ? "In force" : state === "SCHEDULED" ? "Scheduled" : state === "HISTORICAL" ? "Past" : state;
}
