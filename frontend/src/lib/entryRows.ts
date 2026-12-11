// HE-1: the transposed hourly entry form. One row per feeder x period, grouped PBS -> Grid -> feeder; the four writable measures
// are columns and demand is a read-only preview (the server derives the stored value, DEM-1). Pure: no React and no clock (the
// caller passes the server-corrected "now"). Plan: docs/reports/hourly-entry-redesign-plan.md.
import type { EntrySummaryCounts, EntrySummaryFeeder, EntrySummaryPeriod, MissingRow } from "../api/types.ts";
import { BUSINESS_TZ, isValidDay } from "./dates.ts";
import { sameMw, validateMw, WRITABLE_FIELDS, type BulkEntryItem, type WritableField } from "./entryValidation.ts";

export const FEEDERS_PER_PAGE = 25;
export const MAX_ROWS_DRAWN = 1000;
/** The route of the Hourly entry page (NAV_ITEMS). */
export const ENTRY_PATH = "/entries/enter";

// ---- statuses and the status filter -----------------------------------------------------------------------------------------
/** What a row shows: an entry's workflow status, or why there is no entry yet. */
export type RowStatus = "NOT_OPEN" | "NOT_ENTERED" | "DRAFT" | "SUBMITTED" | "APPROVED" | "CORRECTED" | "LOCKED";

export const STATUS_FILTERS = [
  { value: "ALL", label: "All statuses" },
  { value: "NEEDS", label: "Needs entry" },
  { value: "NOT_ENTERED", label: "Not entered" },
  { value: "DRAFT", label: "Draft" },
  { value: "SUBMITTED", label: "Submitted" },
  { value: "APPROVED", label: "Approved or later" },
  { value: "NOT_OPEN", label: "Not open yet" },
] as const;
export type StatusFilter = (typeof STATUS_FILTERS)[number]["value"];
const FILTER_VALUES = new Set<string>(STATUS_FILTERS.map((f) => f.value));

/** "Needs entry" = an ended period with no entry, or a draft still to be finished and submitted. */
export function matchesStatus(status: RowStatus, filter: StatusFilter): boolean {
  switch (filter) {
    case "ALL": return true;
    case "NEEDS": return status === "NOT_ENTERED" || status === "DRAFT";
    case "APPROVED": return status === "APPROVED" || status === "CORRECTED" || status === "LOCKED";
    default: return status === filter;
  }
}

// ---- values, edits and the demand preview ----------------------------------------------------------------------------------
export type Values = Record<WritableField, string>;
export const emptyValues = (): Values => ({ received_from_grid_mw: "", local_generation_mw: "", loadshed_mw: "", loss_mw: "" });

/** The fields of an API entry the rows read. */
export interface RowEntry {
  id: number;
  feeder_id: number;
  period_start_at?: string | null;
  status: string;
  version: number;
  received_from_grid_mw: string | null;
  local_generation_mw: string | null;
  loadshed_mw: string | null;
  loss_mw: string | null;
  demand_mw: string | null;
  demand_source?: "ENTERED" | "DERIVED";
}

/** One key per feeder and period, independent of how the instant is written ("+06:00" or "Z"). */
export function rowKey(feederId: number, startAt: string): string {
  return `${feederId}@${Date.parse(startAt)}`;
}

/** Unsaved edits of one row: only the fields that differ from the stored values. Kept per row, so they survive collapsing a
 *  section, changing a feeder page or a refetch. `deadlineAt` decides lateness at save time. */
export interface RowEdit { feederId: number; periodStartAt: string; deadlineAt: string; values: Partial<Values> }
export type RowEdits = Readonly<Record<string, RowEdit>>;

export interface EditTarget { key: string; feederId: number; period: Pick<EntrySummaryPeriod, "start_at" | "deadline_at">; base: Values }

/** Record a typed value; a value equal to the stored one removes the edit (retyping "13" over "13.000" is no change). */
export function withRowEdit(edits: RowEdits, target: EditTarget, field: WritableField, text: string): RowEdits {
  const values: Partial<Values> = { ...edits[target.key]?.values, [field]: text };
  if (sameMw(text, target.base[field])) delete values[field];
  const next: Record<string, RowEdit> = { ...edits };
  if (Object.keys(values).length === 0) delete next[target.key];
  else next[target.key] = { feederId: target.feederId, periodStartAt: target.period.start_at, deadlineAt: target.period.deadline_at, values };
  return next;
}

export const hasRowEdits = (edits: RowEdits): boolean => Object.keys(edits).length > 0;
export const rowEditCount = (edits: RowEdits): number => Object.keys(edits).length;

function toMilli(text: string): number {
  const [whole = "0", frac = ""] = text.split(".");
  return Number(whole) * 1000 + Number(frac.padEnd(3, "0"));
}

/**
 * The demand the server will derive: local generation + received from grid + load shed + loss (DEM-1), exact to 3 decimals.
 * Null when a value is missing or invalid (never counted as zero), except loss on a NEW row: the server stores 0 when it is
 * not sent, so a blank loss there previews as 0.
 */
export function demandPreview(values: Values, isNew: boolean): string | null {
  let total = 0;
  for (const f of WRITABLE_FIELDS) {
    const text = f === "loss_mw" && isNew && values[f].trim() === "" ? "0" : values[f];
    const r = validateMw(text);
    if (!r.ok || r.value === null) return null;
    total += toMilli(r.value);
  }
  return `${Math.floor(total / 1000)}.${String(total % 1000).padStart(3, "0")}`;
}

// ---- rows ------------------------------------------------------------------------------------------------------------------
export interface EntryRow {
  key: string;
  feederId: number;
  feederCode: string;
  /** First row of its feeder in the list: the feeder's name is shown once. */
  firstOfFeeder: boolean;
  period: EntrySummaryPeriod;
  status: RowStatus;
  entryId: number | null;
  version: number | null;
  /** A missing entry or a DRAFT, in a period that has ended and is not superseded. */
  editable: boolean;
  /** Editable, and the period's grace deadline had passed when the summary was read: a write needs a reason. */
  late: boolean;
  base: Values;
  values: Values;
  changed: boolean;
  errors: Partial<Record<WritableField, string>>;
  demand: string | null;
  /** The stored demand is historical, typed by an operator (DEM-1 ENTERED). */
  demandEntered: boolean;
}

const ENTRY_STATUSES = new Set<string>(["DRAFT", "SUBMITTED", "APPROVED", "CORRECTED", "LOCKED"]);

function entryValues(e: RowEntry): Values {
  return {
    received_from_grid_mw: e.received_from_grid_mw ?? "", local_generation_mw: e.local_generation_mw ?? "",
    loadshed_mw: e.loadshed_mw ?? "", loss_mw: e.loss_mw ?? "",
  };
}

/**
 * The rows of one Grid section (or one page of it): feeders in the given order, each with the given periods in day order.
 * A SUPERSEDED period (U-5) gets a row only when it holds an entry. Unknown statuses are a server change, never guessed.
 */
export function buildRows(args: {
  feeders: readonly EntrySummaryFeeder[];
  periods: readonly EntrySummaryPeriod[];
  entries: readonly RowEntry[];
  edits: RowEdits;
  filter: StatusFilter;
}): EntryRow[] {
  const byKey = new Map<string, RowEntry>();
  for (const e of args.entries) if (e.period_start_at) byKey.set(rowKey(e.feeder_id, e.period_start_at), e);
  const out: EntryRow[] = [];
  for (const f of args.feeders) {
    let first = true;
    for (const p of args.periods) {
      const key = rowKey(f.feeder_id, p.start_at);
      const e = byKey.get(key);
      if (!e && p.state === "SUPERSEDED") continue;
      if (e && !ENTRY_STATUSES.has(e.status)) throw new Error(`Unknown entry status ${e.status}`);
      const status: RowStatus = e ? (e.status as RowStatus) : p.state === "NOT_ENDED" ? "NOT_OPEN" : "NOT_ENTERED";
      if (!matchesStatus(status, args.filter)) continue;
      const editable = (status === "NOT_ENTERED" || status === "DRAFT") && p.state !== "NOT_ENDED" && p.state !== "SUPERSEDED";
      const base = e ? entryValues(e) : emptyValues();
      const edit = editable ? args.edits[key] : undefined;
      const values: Values = { ...base, ...edit?.values };
      const errors: Partial<Record<WritableField, string>> = {};
      for (const field of WRITABLE_FIELDS) {
        const r = validateMw(values[field]);
        if (!r.ok) errors[field] = r.error;
      }
      out.push({
        key, feederId: f.feeder_id, feederCode: f.feeder_code, firstOfFeeder: first, period: p, status,
        entryId: e?.id ?? null, version: e?.version ?? null, editable, late: editable && p.state === "ENDED_LATE",
        base, values, changed: edit !== undefined, errors,
        demand: edit === undefined && e ? e.demand_mw : demandPreview(values, e === undefined),
        demandEntered: edit === undefined && e?.demand_source === "ENTERED",
      });
      first = false;
    }
  }
  return out;
}

// ---- saving ------------------------------------------------------------------------------------------------------------------
/** A bulk item naming its period by start instant: valid on every schedule grid (15, 30 or 60 minutes). */
export type RowSaveItem = Omit<BulkEntryItem, "entry_hour"> & { period_start_at: string };
export interface RowSaveError { key: string; field: WritableField; message: string }

/** Every edited row, drawn or not, as bulk items with only the changed fields (an emptied field is sent as null). */
export function buildRowItems(edits: RowEdits, operationalDate: string): { items: RowSaveItem[]; errors: RowSaveError[] } {
  const items: RowSaveItem[] = [];
  const errors: RowSaveError[] = [];
  for (const [key, edit] of Object.entries(edits)) {
    const item: RowSaveItem = { feeder_id: edit.feederId, entry_date: operationalDate, period_start_at: edit.periodStartAt };
    let any = false;
    for (const field of WRITABLE_FIELDS) {
      const text = edit.values[field];
      if (text === undefined) continue;
      const r = validateMw(text);
      if (!r.ok) { errors.push({ key, field, message: r.error }); continue; }
      item[field] = r.value;
      any = true;
    }
    if (any) items.push(item);
  }
  return { items, errors };
}

/** Edits whose period's grace deadline has passed at `nowMs` (strictly after, as on the server): they need the late reason. */
export function lateEditCount(edits: RowEdits, nowMs: number): number {
  return Object.values(edits).filter((e) => nowMs > Date.parse(e.deadlineAt)).length;
}

/** After a save keep only the edits the server rejected, so they can be fixed and sent again. */
export function rowEditsAfterSave(edits: RowEdits, rejected: readonly { item: RowSaveItem }[]): RowEdits {
  const keep = new Set(rejected.map((r) => rowKey(r.item.feeder_id, r.item.period_start_at)));
  return Object.fromEntries(Object.entries(edits).filter(([key]) => keep.has(key)));
}

/** The server's clock now, from its last `server_time` and how long ago (local clock) that answer arrived. */
export function serverNowMs(serverTime: string, receivedAtMs: number, localNowMs: number): number {
  return Date.parse(serverTime) + (localNowMs - receivedAtMs);
}

// ---- section headers, paging and the row ceiling --------------------------------------------------------------------------------
const plural = (n: number, one: string, many: string): string => `${n} ${n === 1 ? one : many}`;

/** The one-line summary of a PBS or Grid section; zero counts are left out. */
export function countsLabels(c: EntrySummaryCounts | null): string[] {
  if (c === null) return ["No operational schedule on this date"];
  const done = c.approved + c.corrected + c.locked;
  return [
    plural(c.feeders, "feeder", "feeders"),
    c.not_entered ? `${c.not_entered} not entered` : "",
    c.late ? `${c.late} late` : "",
    c.draft ? plural(c.draft, "draft", "drafts") : "",
    c.submitted ? `${c.submitted} submitted` : "",
    done ? `${done} approved` : "",
    c.not_open ? `${c.not_open} not open yet` : "",
  ].filter((s) => s !== "");
}

export interface FeederPage<T> { items: T[]; page: number; pages: number; label: string }

/** One page of a Grid's feeders (0-based page, clamped to a real page). */
export function feederPage<T>(feeders: readonly T[], page: number, perPage: number = FEEDERS_PER_PAGE): FeederPage<T> {
  if (!Number.isInteger(perPage) || perPage < 1) throw new Error("perPage must be a positive integer");
  const pages = Math.max(1, Math.ceil(feeders.length / perPage));
  const p = Math.min(Math.max(0, Math.floor(page)), pages - 1);
  const items = feeders.slice(p * perPage, (p + 1) * perPage);
  const label = feeders.length === 0 ? "No feeders"
    : pages === 1 ? plural(feeders.length, "feeder", "feeders")
    : `Feeders ${p * perPage + 1}–${p * perPage + items.length} of ${feeders.length}`;
  return { items, page: p, pages, label };
}

/**
 * Which open sections are drawn, in page order, without passing `cap` rows on screen. A section that would pass it is held
 * (shown as "not drawn" with what to do); a later, smaller section may still fit.
 */
export function planDrawing(sections: readonly { key: string; rows: number }[], cap: number = MAX_ROWS_DRAWN): {
  drawn: Set<string>; held: Set<string>; total: number;
} {
  const drawn = new Set<string>();
  const held = new Set<string>();
  let total = 0;
  for (const s of sections) {
    if (total + s.rows > cap) { held.add(s.key); continue; }
    drawn.add(s.key);
    total += s.rows;
  }
  return { drawn, held, total };
}

// ---- the hour choice ------------------------------------------------------------------------------------------------------------
export const hourLabel = (h: number): string => `${String(h).padStart(2, "0")}:00`;
export const HOUR_OPTIONS: readonly { value: number; label: string }[] = Array.from({ length: 24 }, (_, h) => ({ value: h, label: hourLabel(h) }));

/** The clock hour that ended most recently at `nowMs`, and its date, in the business timezone (11:10 -> 10:00 today;
 *  00:10 -> 23:00 yesterday). The page's default; on a day that does not start at 00:00 the server still decides the periods. */
export function latestEndedHour(nowMs: number, tz: string = BUSINESS_TZ): { day: string; hour: number } {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", hourCycle: "h23",
  }).formatToParts(new Date(nowMs - 3_600_000));
  const get = (t: string): string => parts.find((p) => p.type === t)?.value ?? "";
  return { day: `${get("year")}-${get("month")}-${get("day")}`, hour: Number(get("hour")) };
}

// ---- filters in the URL (Missing data "Enter" links, reloads) ------------------------------------------------------------------
export interface EntryFilters {
  zone: number | null; pbs: number | null; grid: number | null; feeder: number | null;
  date: string | null; hourFrom: number | null; hourTo: number | null; status: StatusFilter | null;
}

const id = (v: string | null): number | null => (v !== null && /^[1-9]\d{0,17}$/.test(v) ? Number(v) : null);
const hour = (v: string | null): number | null => (v !== null && /^\d{1,2}$/.test(v) && Number(v) <= 23 ? Number(v) : null);

/** Initial filters from the URL. Anything malformed is dropped, never guessed; the page still checks every id against the lists
 *  it loads (and the server against the account's scope), so a link can only narrow what the user may already see. */
export function readEntryFilters(params: URLSearchParams): EntryFilters {
  const date = params.get("date");
  const status = params.get("status");
  return {
    zone: id(params.get("zone")), pbs: id(params.get("pbs")), grid: id(params.get("grid")), feeder: id(params.get("feeder")),
    date: date !== null && isValidDay(date) ? date : null,
    hourFrom: hour(params.get("from")), hourTo: hour(params.get("to")),
    status: status !== null && FILTER_VALUES.has(status) ? (status as StatusFilter) : null,
  };
}

/** The query string for filters (unset ones left out). */
export function entryFilterQuery(f: Partial<EntryFilters>): string {
  const q = new URLSearchParams();
  const put = (k: string, v: number | string | null | undefined): void => { if (v !== null && v !== undefined) q.set(k, String(v)); };
  put("zone", f.zone); put("pbs", f.pbs); put("grid", f.grid); put("feeder", f.feeder); put("date", f.date);
  put("from", f.hourFrom); put("to", f.hourTo); put("status", f.status);
  return q.toString();
}

/**
 * The Hourly entry link of a Missing data row: its PBS (the page derives the Zone), Grid, feeder and date, the clock hours from
 * the first missing period to the last (ranges are [start, end), "24:00" = midnight; a range may wrap past midnight), and the
 * "Needs entry" filter.
 */
export function enterLinkFor(row: Pick<MissingRow, "entry_date" | "pbs_id" | "grid_id" | "feeder_id" | "missing_periods_compact">): string {
  const ranges = row.missing_periods_compact.split(",").map((r) => /^(\d{2}):(\d{2})-(\d{2}):(\d{2})$/.exec(r.trim())).filter((m) => m !== null);
  const first = ranges[0];
  const last = ranges[ranges.length - 1];
  const hourFrom = first ? Number(first[1]) : null;
  const hourTo = last ? Math.floor((((Number(last[3]) * 60 + Number(last[4]) - 1) % 1440) + 1440) % 1440 / 60) : null;
  return `${ENTRY_PATH}?${entryFilterQuery({
    pbs: row.pbs_id, grid: row.grid_id, feeder: row.feeder_id, date: row.entry_date, hourFrom, hourTo, status: "NEEDS",
  })}`;
}

// ---- remembered choices (per user, on this device) ----------------------------------------------------------------------------
export const rememberKey = (userId: number, what: "zone" | "grid"): string => `bpms.entry.${what}.${userId}`;

/** A remembered id, only while it is still one of the options; else the only option when there is exactly one; else none. */
export function initialChoice(saved: string | number | null, options: readonly number[]): number | null {
  const s = typeof saved === "number" ? saved : id(saved);
  if (s !== null && options.includes(s)) return s;
  return options.length === 1 ? (options[0] ?? null) : null;
}

// ---- row labels and spreadsheet paste --------------------------------------------------------------------------------------------
export const ROW_STATUS_LABEL: Readonly<Record<RowStatus, string>> = {
  NOT_OPEN: "Not open yet", NOT_ENTERED: "Not entered", DRAFT: "Draft", SUBMITTED: "Submitted", APPROVED: "Approved",
  CORRECTED: "Corrected", LOCKED: "Locked",
};

export const MEASURE_COLUMN_LABEL: Readonly<Record<WritableField, string>> = {
  received_from_grid_mw: "Received from grid", local_generation_mw: "Local generation", loadshed_mw: "Load shed", loss_mw: "Loss",
};

export interface RowPasteResult { edits: RowEdits; applied: number; skipped: number }

/** A block copied from a spreadsheet (rows down, the measures across in table order) pasted at (row, field). Read-only rows and
 *  cells past the last measure or the last row are skipped and counted, never moved elsewhere. */
export function pasteIntoRows(
  rows: readonly EntryRow[], edits: RowEdits, start: { row: number; field: WritableField }, text: string,
): RowPasteResult {
  const lines = text.replace(/\r\n?/g, "\n").replace(/\n+$/, "").split("\n");
  const first = WRITABLE_FIELDS.indexOf(start.field);
  let next = edits;
  let applied = 0;
  let skipped = 0;
  lines.forEach((line, r) => {
    line.split("\t").forEach((cell, c) => {
      const row = rows[start.row + r];
      const field = WRITABLE_FIELDS[first + c];
      if (!row || !field || !row.editable) { skipped++; return; }
      next = withRowEdit(next, { key: row.key, feederId: row.feederId, period: row.period, base: row.base }, field, cell.trim());
      applied++;
    });
  });
  return { edits: next, applied, skipped };
}
