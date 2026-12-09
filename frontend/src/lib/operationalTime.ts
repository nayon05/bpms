// Pure helpers for operational time on the entry screens (Task 7). The SERVER is the authority: it decides whether a period may be
// written and whether a write is late. This module only turns the server's answer (GET /operational-time/effective) into what the
// screen shows and needs: which periods are closed, which are late, whether a reason is required, and the bulk request body.
import { LIMITS, OPERATIONAL_PROFILE } from "../contract/generated.ts";
import type { BulkEntryItem, BulkWireItem } from "./entryValidation.ts";

export type PeriodStateName = "NOT_ENDED" | "ENDED_ON_TIME_WINDOW" | "ENDED_LATE" | "SUPERSEDED";
export interface PeriodLike { period_number: number; label: string; start_at: string; end_at: string; state: PeriodStateName }
export interface ScheduleLike { timezone: string; day_start: string; period_minutes: number; period_convention: string }

/** U-14, matching the server: a late reason has 10 to 200 meaningful characters, counted after trimming whitespace. */
export const MIN_LATE_REASON = LIMITS.lateReasonMinLength;
export const MAX_LATE_REASON = LIMITS.lateReasonMaxLength;

/** Task 10 (GATE-1): the period lengths a schedule may use; the grid has one column per period of the operational day. */
export const ALLOWED_PERIOD_MINUTES = OPERATIONAL_PROFILE.periodMinutes;

/**
 * The grid shows one column per period, in the order the server lists them: column c is period c + 1. It is drawn only when the
 * server's answer is a complete, consistent day for an allowed profile; anything else freezes the grid rather than mis-drawing it.
 */
export function supportsGrid(s: ScheduleLike, periods: readonly PeriodLike[]): boolean {
  if (s.timezone !== "Asia/Dhaka" || !(ALLOWED_PERIOD_MINUTES as readonly number[]).includes(s.period_minutes)) return false;
  if (s.period_convention !== "BEGINNING" && s.period_convention !== "ENDING") return false;
  return periods.length === 1440 / s.period_minutes && periods.every((p, i) => p.period_number === i + 1);
}

/** The 00:00 / 60-minute grid: the only one where a period is also named by the legacy hour (entry_hour = column). */
export function isStandardGrid(s: ScheduleLike): boolean {
  return s.timezone === "Asia/Dhaka" && s.day_start === "00:00" && s.period_minutes === 60;
}

export function periodForColumn(periods: readonly PeriodLike[], col: number): PeriodLike | undefined {
  return periods.find((p) => p.period_number === col + 1);
}

/** undefined = unknown (no schedule loaded): callers must treat that as closed. */
export function stateOfColumn(periods: readonly PeriodLike[], col: number): PeriodStateName | undefined {
  return periodForColumn(periods, col)?.state;
}

export function isPeriodOpen(state: PeriodStateName | undefined): boolean {
  return state === "ENDED_ON_TIME_WINDOW" || state === "ENDED_LATE";
}

/** Columns whose entry window has closed: a value entered now needs a reason. */
export function lateColumns(periods: readonly PeriodLike[]): number[] {
  return periods.filter((p) => p.state === "ENDED_LATE").map((p) => p.period_number - 1).sort((a, b) => a - b);
}

/** How many of the pending grid items (entry_hour = column) are late right now (the server re-checks every one at save time). */
export function countLateItems(items: readonly Pick<BulkEntryItem, "entry_hour">[], periods: readonly PeriodLike[]): number {
  const late = new Set(lateColumns(periods));
  return items.filter((i) => late.has(i.entry_hour)).length;
}

/**
 * The request items for grid items, whose entry_hour is the COLUMN. On the standard grid the column is the legacy hour and is sent
 * as is; on any other grid the period is named by its start instant (the server refuses an hour there). A column with no period
 * is a programming error, never silently re-targeted.
 */
export function toWireItems(items: readonly BulkEntryItem[], periods: readonly PeriodLike[], standard: boolean): BulkWireItem[] {
  if (standard) return [...items];
  return items.map(({ entry_hour: col, ...rest }) => {
    const p = periodForColumn(periods, col);
    if (!p) throw new Error(`No period for column ${col}`);
    return { ...rest, period_start_at: p.start_at };
  });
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
export function buildBulkBody(items: readonly BulkWireItem[], lateReason?: string): { items: readonly BulkWireItem[]; late_reason?: string } {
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
  if (period.state === "NOT_ENDED") return `Opens at ${opensAtLabel(period.end_at, timezone)} when this period has ended`;
  if (period.state === "SUPERSEDED") return "Replaced by the next operational schedule, which has started; enter this time on the next day";
  return null;
}

/** "11:00–12:00" in the schedule's own timezone: unambiguous whatever the label convention. */
export function periodRangeLabel(startIso: string, endIso: string, timezone: string): string {
  const a = opensAtLabel(startIso, timezone);
  const b = opensAtLabel(endIso, timezone);
  return a && b ? `${a}–${b === "00:00" ? "24:00" : b}` : "";
}

/** How an existing entry's period is shown on lists and dialogs: its time range when known (any grid), else the legacy hour. */
export function entryPeriodLabel(
  e: { entry_hour: number | null; period_start_at?: string | null; period_end_at?: string | null }, timezone = "Asia/Dhaka",
): string {
  if (e.period_start_at && e.period_end_at) {
    const r = periodRangeLabel(e.period_start_at, e.period_end_at, timezone);
    if (r) return r;
  }
  return e.entry_hour === null ? "?" : `${String(e.entry_hour).padStart(2, "0")}:00`;
}

// ---- schedule administration (Task 10 stage 10f, GATE-1) ----------------------------------------------------------------------
const hhmm = (minute: number): string => `${String(Math.floor(minute / 60) % 24).padStart(2, "0")}:${String(minute % 60).padStart(2, "0")}`;

/** The day starts a schedule with `periodMinutes` periods may use: every multiple of the period length after midnight. */
export function dayStartOptions(periodMinutes: number): string[] {
  if (!(OPERATIONAL_PROFILE.periodMinutes as readonly number[]).includes(periodMinutes)) return [];
  return Array.from({ length: 1440 / periodMinutes }, (_, i) => hhmm(i * periodMinutes));
}

/**
 * A plain-language description of a profile for the admin form (the server validates it again): how many periods, the first and
 * the last one, and how they are labelled. Null when the values do not form an allowed profile.
 */
export function describeProfile(dayStart: string, periodMinutes: number, convention: string): string | null {
  const m = /^(\d{2}):(\d{2})$/.exec(dayStart);
  if (!m || !dayStartOptions(periodMinutes).includes(dayStart) || (convention !== "BEGINNING" && convention !== "ENDING")) return null;
  const start = Number(m[1]) * 60 + Number(m[2]);
  const n = 1440 / periodMinutes;
  const lastStart = start + 1440 - periodMinutes;
  const end = (s: number) => (hhmm(s + periodMinutes) === "00:00" ? "24:00" : hhmm(s + periodMinutes));
  const label = (s: number) => (convention === "ENDING" ? end(s) : hhmm(s));
  const nextDay = lastStart >= 1440 ? " the next day" : "";
  return `${n} periods of ${periodMinutes} minutes a day. The first is ${hhmm(start)}–${end(start)} (labelled ${label(start)}), `
    + `the last ${hhmm(lastStart)}–${end(lastStart)}${nextDay} (labelled ${label(lastStart)}). `
    + `Periods are ${convention === "ENDING" ? "labelled by their end time" : "labelled by their start time"}; storage, reports and forecasting use the actual times.`;
}
