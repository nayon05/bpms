// Pure helpers for operational time on the entry screens (Task 7). The SERVER is the authority: it decides whether a period may be
// written and whether a write is late. This module only turns the server's answer (GET /operational-time/effective) into what the
// screen shows and needs: which hours are closed, which are late, whether a reason is required, and the bulk request body.
import { LIMITS } from "../contract/generated.ts";
import type { BulkEntryItem } from "./entryValidation.ts";

export type PeriodStateName = "NOT_ENDED" | "ENDED_ON_TIME_WINDOW" | "ENDED_LATE";
export interface PeriodLike { period_number: number; label: string; end_at: string; state: PeriodStateName }
export interface ScheduleLike { timezone: string; day_start: string; period_minutes: number; period_convention: string }

/** U-14, matching the server: a late reason has 10 to 200 meaningful characters, counted after trimming whitespace. */
export const MIN_LATE_REASON = LIMITS.lateReasonMinLength;
export const MAX_LATE_REASON = LIMITS.lateReasonMaxLength;

/**
 * The grid shows one column per hour of an Asia/Dhaka day starting at 00:00, so hour h is period h + 1. While the capability gate
 * holds on the server this is the only profile that exists; anything else must freeze the grid rather than be mis-drawn.
 */
export function supportsHourGrid(s: ScheduleLike): boolean {
  return s.timezone === "Asia/Dhaka" && s.day_start === "00:00" && s.period_minutes === 60 && s.period_convention === "BEGINNING";
}

export function periodForHour(periods: readonly PeriodLike[], hour: number): PeriodLike | undefined {
  return periods.find((p) => p.period_number === hour + 1);
}

/** undefined = unknown (no schedule loaded): callers must treat that as closed. */
export function stateOfHour(periods: readonly PeriodLike[], hour: number): PeriodStateName | undefined {
  return periodForHour(periods, hour)?.state;
}

export function isHourOpen(state: PeriodStateName | undefined): boolean {
  return state === "ENDED_ON_TIME_WINDOW" || state === "ENDED_LATE";
}

/** Hours whose entry window has closed: a value entered now needs a reason. */
export function lateHours(periods: readonly PeriodLike[]): number[] {
  return periods.filter((p) => p.state === "ENDED_LATE").map((p) => p.period_number - 1).sort((a, b) => a - b);
}

/** How many of the pending items are for hours that are late right now (the server re-checks every one at save time). */
export function countLateItems(items: readonly Pick<BulkEntryItem, "entry_hour">[], periods: readonly PeriodLike[]): number {
  const late = new Set(lateHours(periods));
  return items.filter((i) => late.has(i.entry_hour)).length;
}

/** Null when acceptable. Mirrors the server (10 to 200 characters after trimming) so the operator is told before the request. */
export function lateReasonProblem(text: string): string | null {
  const t = text.trim();
  if (t.length === 0) return "Give a reason for the late entry. It is kept with the entry and its history.";
  if (t.length < MIN_LATE_REASON) return `The reason is too short (${t.length} of at least ${MIN_LATE_REASON} characters).`;
  if (t.length > MAX_LATE_REASON) return `The reason is too long (${t.length} of ${MAX_LATE_REASON} characters).`;
  return null;
}

/** The request-level reason is sent only when it has content; the server applies it solely to the items that are late. */
export function buildBulkBody(items: readonly BulkEntryItem[], lateReason?: string): { items: readonly BulkEntryItem[]; late_reason?: string } {
  const reason = lateReason?.trim();
  return reason ? { items, late_reason: reason } : { items };
}

/** Wall-clock label of the instant a closed period opens, in the schedule's own timezone (never the browser's). */
export function opensAtLabel(endAtIso: string, timezone: string): string {
  const d = new Date(endAtIso);
  if (Number.isNaN(d.getTime())) return "";
  return new Intl.DateTimeFormat("en-GB", { timeZone: timezone, hour: "2-digit", minute: "2-digit", hour12: false }).format(d);
}

/** Why a cell cannot be edited because of time, for a tooltip; null when time is not the reason. */
export function closedReason(period: PeriodLike | undefined, timezone: string): string | null {
  if (!period) return "No schedule is loaded for this date";
  if (period.state === "NOT_ENDED") return `Opens at ${opensAtLabel(period.end_at, timezone)} when this hour has ended`;
  return null;
}
