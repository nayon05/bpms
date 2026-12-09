// TOU (time-of-use) administration: pure helpers for the TOU screens. No React, no HTTP.
// The server decides everything (structure, coverage, lifecycle, dates, retroactive rule); these helpers only show the
// Super Admin a problem before the request. The coverage preview mirrors `validate_bands` in backend/app/shared/tou.py.

export const MINUTES_PER_DAY = 1440;
export const MAX_BANDS = 64;
export const MIN_REASON = 3;
export const MAX_REASON = 500;
export const MAX_HOLIDAY_NAME = 200;

export type DayType = "NORMAL" | "HOLIDAY";
export type TouCategory = "PEAK" | "OFF_PEAK" | "SUPER_OFF_PEAK";
export type TouVersionStatus = "DRAFT" | "ACTIVE" | "RETIRED";
export const DAY_TYPES: readonly DayType[] = ["NORMAL", "HOLIDAY"];
export const CATEGORIES: readonly TouCategory[] = ["PEAK", "OFF_PEAK", "SUPER_OFF_PEAK"];

export interface Band { day_type: DayType; category: TouCategory; start_minute: number; duration_minutes: number }
export interface BandProblem { kind: "GAP" | "OVERLAP" | "MISSING_NORMAL"; day_type: DayType; from_minute: number | null; to_minute: number | null }

/** One editable row of the band editor: times as "HH:MM" (Asia/Dhaka local); an end at or before the start crosses midnight. */
export interface BandRow { day_type: DayType; category: TouCategory; start: string; end: string }

// ---- labels ---------------------------------------------------------------------------------------------------------------
export function dayTypeLabel(d: string): string {
  return d === "NORMAL" ? "Normal days (weekends included)" : d === "HOLIDAY" ? "Holidays" : d;
}

export function categoryLabel(c: string): string {
  return c === "PEAK" ? "Peak" : c === "OFF_PEAK" ? "Off-peak" : c === "SUPER_OFF_PEAK" ? "Super off-peak" : c;
}

export function versionStatusLabel(s: string): string {
  return s === "DRAFT" ? "Draft" : s === "ACTIVE" ? "Active" : s === "RETIRED" ? "Retired" : s;
}

const HISTORY_EVENTS: Record<string, string> = {
  CREATED: "Created", ENDED: "Ended", MODIFIED: "Modified", CANCELLED: "Cancelled", SNAPSHOT: "Recorded (existing before history)",
};
export function historyEventLabel(e: string): string {
  return HISTORY_EVENTS[e] ?? e;
}

// ---- times ----------------------------------------------------------------------------------------------------------------
/** 0..1440 -> "HH:MM" ("24:00" for 1440). */
export function minuteToHhmm(m: number): string {
  const h = Math.floor(m / 60);
  const mm = m % 60;
  return `${String(h).padStart(2, "0")}:${String(mm).padStart(2, "0")}`;
}

/** "HH:MM" (00:00..24:00) -> minutes, or null. */
export function hhmmToMinute(text: string): number | null {
  const m = /^(\d{2}):(\d{2})$/.exec(text.trim());
  if (!m) return null;
  const h = Number(m[1]);
  const mm = Number(m[2]);
  if (mm > 59 || h > 24 || (h === 24 && mm !== 0)) return null;
  return h * 60 + mm;
}

/** The end of a band as shown to people: "24:00" at the day end, "HH:MM (next day)" when it crosses midnight. */
export function bandEndLabel(b: Pick<Band, "start_minute" | "duration_minutes">): string {
  const end = b.start_minute + b.duration_minutes;
  if (end <= MINUTES_PER_DAY) return minuteToHhmm(end);
  return `${minuteToHhmm(end - MINUTES_PER_DAY)} (next day)`;
}

export function bandRangeLabel(b: Pick<Band, "start_minute" | "duration_minutes">): string {
  return `${minuteToHhmm(b.start_minute)}–${bandEndLabel(b)}`;
}

// ---- rows <-> bands -------------------------------------------------------------------------------------------------------
export function bandToRow(b: Band): BandRow {
  const end = b.start_minute + b.duration_minutes;
  const endText = end === MINUTES_PER_DAY ? "24:00" : minuteToHhmm(end % MINUTES_PER_DAY);
  return { day_type: b.day_type, category: b.category, start: minuteToHhmm(b.start_minute), end: endText };
}

/** A row's own problem (format, range), or null. An end equal to the start is refused as ambiguous: use 00:00 to 24:00 for a whole day. */
export function rowProblem(row: BandRow): string | null {
  const start = hhmmToMinute(row.start);
  const end = hhmmToMinute(row.end);
  if (start === null) return "Enter the start as HH:MM.";
  if (start >= MINUTES_PER_DAY) return "A band cannot start at 24:00; start it at 00:00.";
  if (end === null) return "Enter the end as HH:MM (24:00 = end of the day).";
  if (end === start) return "The end equals the start. For the whole day use 00:00 to 24:00.";
  return null;
}

/** The band of a valid row (an end at or before the start crosses midnight). Throws for an invalid row. */
export function rowToBand(row: BandRow): Band {
  if (rowProblem(row) !== null) throw new Error("rowToBand: invalid row");
  const start = hhmmToMinute(row.start) as number;
  const end = hhmmToMinute(row.end) as number;
  const duration = end > start ? end - start : end + MINUTES_PER_DAY - start;
  return { day_type: row.day_type, category: row.category, start_minute: start, duration_minutes: duration };
}

export function rowCrossesMidnight(row: BandRow): boolean {
  if (rowProblem(row) !== null) return false;
  const b = rowToBand(row);
  return b.start_minute + b.duration_minutes > MINUTES_PER_DAY;
}

/** Per-row problems (index -> message), including two bands of one day type starting at the same minute (refused by the server). */
export function rowProblems(rows: readonly BandRow[]): Map<number, string> {
  const out = new Map<number, string>();
  const seen = new Map<string, number>();
  rows.forEach((row, i) => {
    const p = rowProblem(row);
    if (p) { out.set(i, p); return; }
    const key = `${row.day_type}@${hhmmToMinute(row.start)}`;
    const first = seen.get(key);
    if (first !== undefined) out.set(i, `Another ${dayTypeLabel(row.day_type).toLowerCase()} band (row ${first + 1}) starts at the same time.`);
    else seen.set(key, i);
  });
  return out;
}

/** The PUT body: bands ordered by day type then start. Throws if any row is invalid or there are too many rows. */
export function bandsBody(rows: readonly BandRow[]): { bands: Band[] } {
  if (rowProblems(rows).size > 0) throw new Error("bandsBody: invalid rows");
  if (rows.length > MAX_BANDS) throw new Error("bandsBody: too many bands");
  const bands = rows.map(rowToBand).sort((a, b) => DAY_TYPES.indexOf(a.day_type) - DAY_TYPES.indexOf(b.day_type) || a.start_minute - b.start_minute);
  return { bands };
}

export function sortBands<T extends Band>(bands: readonly T[]): T[] {
  return [...bands].sort((a, b) => DAY_TYPES.indexOf(a.day_type) - DAY_TYPES.indexOf(b.day_type) || a.start_minute - b.start_minute);
}

// ---- coverage preview (mirror of validate_bands) ------------------------------------------------------------------------
function runs(flags: readonly boolean[]): [number, number][] {
  const out: [number, number][] = [];
  let start: number | null = null;
  for (let m = 0; m <= flags.length; m++) {
    const flag = m < flags.length && flags[m];
    if (flag && start === null) start = m;
    else if (!flag && start !== null) { out.push([start, m]); start = null; }
  }
  return out;
}

/** NORMAL must exist; every day type that has bands must cover the 24 hours exactly once. Same order as the server. */
export function coverageProblems(bands: readonly Band[]): BandProblem[] {
  const problems: BandProblem[] = [];
  if (!bands.some((b) => b.day_type === "NORMAL")) problems.push({ kind: "MISSING_NORMAL", day_type: "NORMAL", from_minute: null, to_minute: null });
  for (const dt of DAY_TYPES) {
    const mine = bands.filter((b) => b.day_type === dt);
    if (mine.length === 0) continue;
    const cover = new Array<number>(MINUTES_PER_DAY).fill(0);
    for (const b of mine) {
      for (let k = 0; k < b.duration_minutes; k++) cover[(b.start_minute + k) % MINUTES_PER_DAY]! += 1;
    }
    for (const [a, z] of runs(cover.map((c) => c === 0))) problems.push({ kind: "GAP", day_type: dt, from_minute: a, to_minute: z });
    for (const [a, z] of runs(cover.map((c) => c > 1))) problems.push({ kind: "OVERLAP", day_type: dt, from_minute: a, to_minute: z });
  }
  return problems;
}

/** The coverage problems of the editor's rows; rows with their own problem are left out (they are shown on the row). */
export function rowsCoverageProblems(rows: readonly BandRow[]): BandProblem[] {
  const bad = rowProblems(rows);
  return coverageProblems(rows.filter((_, i) => !bad.has(i)).map(rowToBand));
}

export function describeProblem(p: BandProblem): string {
  const day = dayTypeLabel(p.day_type).toLowerCase();
  if (p.kind === "MISSING_NORMAL") return "There are no bands for normal days. Normal days must be covered; holiday bands are optional.";
  const range = `${minuteToHhmm(p.from_minute ?? 0)}–${minuteToHhmm(p.to_minute ?? 0)}`;
  return p.kind === "GAP" ? `Not covered on ${day}: ${range}.` : `Covered more than once on ${day}: ${range}.`;
}

// ---- lifecycle ------------------------------------------------------------------------------------------------------------
export interface VersionActions { editBands: boolean; activate: boolean; retire: boolean; assignable: boolean }

/** What the screen may offer for a version. DRAFT: edit, activate. ACTIVE: retire, assign. RETIRED: nothing. */
export function versionActions(status: string, canManage: boolean): VersionActions {
  return {
    editBands: canManage && status === "DRAFT",
    activate: canManage && status === "DRAFT",
    retire: canManage && status === "ACTIVE",
    assignable: status === "ACTIVE",
  };
}

// ---- holiday calendar -----------------------------------------------------------------------------------------------------
/** U-9: a change to today or a past date (Asia/Dhaka) is retroactive and needs an explicit reason. `today` is the server-side business day. */
export function isRetroactive(holidayDate: string, today: string): boolean {
  return holidayDate <= today;
}

export interface HolidayInput { holiday_date: string; name: string; reason: string }

export function holidayProblems(input: HolidayInput, today: string): { holiday_date: string | null; name: string | null; reason: string | null } {
  const dateOk = /^\d{4}-\d{2}-\d{2}$/.test(input.holiday_date) && !Number.isNaN(Date.parse(`${input.holiday_date}T00:00:00Z`));
  const name = input.name.trim();
  const reason = input.reason.trim();
  return {
    holiday_date: dateOk ? null : "Choose the date.",
    name: name === "" ? "Enter the holiday's name." : name.length > MAX_HOLIDAY_NAME ? `The name is too long (at most ${MAX_HOLIDAY_NAME} characters).` : null,
    reason: reason.length > MAX_REASON ? `The reason is too long (${reason.length} of ${MAX_REASON} characters).`
      : dateOk && isRetroactive(input.holiday_date, today) && reason === "" ? "This date is today or in the past: give a reason (the change is retroactive)." : null,
  };
}

/** The POST body; an empty reason is sent as null (the server stores no reason for a future date without one). */
export function holidayBody(input: HolidayInput): { holiday_date: string; name: string; reason: string | null } {
  const reason = input.reason.trim();
  return { holiday_date: input.holiday_date, name: input.name.trim(), reason: reason === "" ? null : reason };
}

/** An optional reason: empty is allowed, otherwise 3..500 characters (the server's rule for TOU assignment reasons). */
export function optionalReasonProblem(reason: string): string | null {
  const n = reason.trim().length;
  if (n === 0) return null;
  if (n < MIN_REASON) return `A reason must have at least ${MIN_REASON} characters (or leave it empty).`;
  if (n > MAX_REASON) return `The reason is too long (${n} of ${MAX_REASON} characters).`;
  return null;
}
