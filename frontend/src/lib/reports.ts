// Pure helpers for the reports screen: query building, column definitions shared by the table AND the CSV export,
// and a CSV writer that is safe to open in a spreadsheet (RFC 4180 quoting + formula-injection guard).
import type { CompletenessRow, DailyRow, DataQualityRow, HourlyRow, LateRow, MissingRow, MonthlyRow, PeriodRow, TouRow } from "../api/types.ts";
import { LIMITS } from "../contract/generated.ts";
import { placeQuery, type Place } from "./place.ts";
import type { QueryValue } from "./query.ts";

/** An hour filter (Asia/Dhaka clock hours of the period start; from > to wraps past midnight). Same shape as HourRangeFields. */
export interface HourWindow { from: number | null; to: number | null }

function hourParams(h: HourWindow | undefined): Record<string, QueryValue> {
  return h && h.from !== null ? { hour_from: h.from, hour_to: h.to ?? h.from } : { hour_from: null, hour_to: null };
}

/** PERIOD = one row per entity for the whole range (REP-2). */
export type Grain = "HOURLY" | "DAILY" | "MONTHLY" | "PERIOD";
export type TouGrain = "SUMMARY" | "DAILY" | "MONTHLY" | "HOUR_OF_DAY";
export type Entity = "pbs" | "grids" | "zones" | "feeders";

/** The export endpoint names entities in the singular; the report endpoints (and this screen) use the plural path names. */
export function exportEntity(entity: Entity): "pbs" | "grid" | "zone" | "feeder" {
  return entity === "grids" ? "grid" : entity === "zones" ? "zone" : entity === "feeders" ? "feeder" : "pbs";
}
export type Cell = string | number | null | undefined;

export function maxDaysFor(kind: Grain | "SUMMARY" | "TOU"): number {
  switch (kind) {
    case "HOURLY": return LIMITS.hourlyReportMaxDays;
    case "DAILY": return LIMITS.dailyReportMaxDays;
    case "MONTHLY": return LIMITS.monthlyReportMaxDays;
    case "PERIOD": return LIMITS.periodReportMaxDays;
    case "TOU": return LIMITS.touReportMaxDays;
    default: return LIMITS.summaryReportMaxDays;
  }
}

export interface ReportFilters {
  from: string;
  to: string;
  /** Empty = let the server use its default eligible statuses. */
  statuses: readonly string[];
  grain?: Grain;
  groupBy?: "pbs" | "grid" | "zone";
  pbsId?: number | null;
  /** REP-2: Zone / PBS / Grid / Feeder filters (they only narrow; the server checks each id against the account's scope). */
  place?: Place;
  hours?: HourWindow;
}

export function reportQuery(f: ReportFilters): Record<string, QueryValue> {
  return {
    date_from: f.from, date_to: f.to, status: f.statuses.length > 0 ? [...f.statuses] : null, grain: f.grain, group_by: f.groupBy,
    pbs_id: f.pbsId ?? null, ...(f.place ? placeQuery(f.place) : {}), ...hourParams(f.hours),
  };
}

/** The TOU report query: the entity in the singular (as the endpoint names it), the grain, and the usual date/status filters. */
export function touQuery(f: { from: string; to: string; statuses: readonly string[]; entity: Entity; grain: TouGrain; place?: Place; hours?: HourWindow }): Record<string, QueryValue> {
  return {
    date_from: f.from, date_to: f.to, status: f.statuses.length > 0 ? [...f.statuses] : null, entity: exportEntity(f.entity), grain: f.grain,
    ...(f.place ? placeQuery(f.place) : {}), ...hourParams(f.hours),
  };
}

/** REP-2 R-4: which report a full download is for (GET /reports/export?kind=...). */
export type ExportKind = "entity" | "tou" | "completeness" | "missing" | "quality" | "late";
export type ExportFormat = "xlsx" | "pdf" | "csv";

/** The export query for a report kind and the screen's filters: the same filters as the report itself, plus what names the
 *  report (entity and detail, TOU breakdown, completeness grouping). The server applies the same scope and validation. */
export function exportQuery(kind: ExportKind, f: ReportFilters & { entity?: Entity; touGrain?: TouGrain }): Record<string, QueryValue> {
  return {
    ...reportQuery({ ...f, grain: kind === "entity" ? f.grain : undefined, groupBy: kind === "completeness" ? f.groupBy : undefined }),
    kind,
    entity: kind === "entity" || kind === "tou" ? exportEntity(f.entity ?? "pbs") : undefined,
    tou_grain: kind === "tou" ? f.touGrain : undefined,
  };
}

/** REP-2-Q4 row limits per format, from the server's contract. */
export function exportLimitNote(): string {
  const n = (v: number) => v.toLocaleString("en-US");
  return `Up to ${n(LIMITS.csvExportMaxRows)} rows in CSV, ${n(LIMITS.xlsxExportMaxRows)} in Excel and ${n(LIMITS.pdfExportMaxRows)} in PDF.`;
}

/** True when the server computed these rows for an hour filter (meta.filters, REP-2; absent on older servers). */
export function rowsHaveHourWindow(meta: { filters?: { hour_from: number | null; hour_to: number | null } }): boolean {
  return meta.filters !== undefined && (meta.filters.hour_from !== null || meta.filters.hour_to !== null);
}

/** REP-2-Q1: inside an hour filter the highest official demand is the highest hour of the selection, not the U-13 day peak, so
 *  it is never called "Peak demand" then. Applied to the column specs, so the table and the CSV say the same. */
const WINDOW_HEADERS: Record<string, string> = {
  "Peak demand (MW, official)": "Highest in selected hours (MW, official)",
  "Peak date": "Date of highest",
  "Peak hour": "Hour of highest",
};
export function forHourWindow<T>(specs: readonly ColumnSpec<T>[], windowed: boolean): readonly ColumnSpec<T>[] {
  return windowed ? specs.map((s) => (WINDOW_HEADERS[s.header] ? { ...s, header: WINDOW_HEADERS[s.header] as string } : s)) : specs;
}

const BUCKET_LABELS: Record<string, string> = {
  PEAK: "Peak", OFF_PEAK: "Off-peak", SUPER_OFF_PEAK: "Super off-peak", MIXED: "Mixed (not allocated)", UNCLASSIFIED: "No TOU schedule",
};
export function bucketLabel(b: string): string {
  return BUCKET_LABELS[b] ?? b;
}
export function dayTypeLabel(d: string): string {
  return d === "HOLIDAY" ? "Holiday" : d === "NORMAL" ? "Normal" : d;
}

// ---- CSV ---------------------------------------------------------------------------------------------------------
const PLAIN_NUMBER = /^-?\d+(\.\d+)?$/;
const FORMULA_START = /^[=+\-@\t\r]/;

/** Neutralise spreadsheet formulas in text cells (a leading ' makes Excel/Sheets treat it as text). Plain numbers are left alone. */
export function csvSafe(value: Cell): string {
  if (value === null || value === undefined) return "";
  const text = String(value);
  if (typeof value === "number" || PLAIN_NUMBER.test(text)) return text;
  return FORMULA_START.test(text) ? `'${text}` : text;
}

export function csvField(value: Cell): string {
  const text = csvSafe(value);
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

export function toCsv(headers: readonly string[], rows: readonly (readonly Cell[])[]): string {
  const lines = [headers.map(csvField).join(","), ...rows.map((r) => r.map(csvField).join(","))];
  return lines.join("\r\n") + "\r\n";
}

export function csvFilename(kind: string, from: string, to: string): string {
  const safe = kind.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  return `report-${safe}-${from}_${to}.csv`;
}

// ---- columns (single source for table and CSV) ------------------------------------------------------------
export interface ColumnSpec<T> { header: string; value: (row: T) => Cell; numeric?: boolean }

const hh = (h: number) => `${String(h).padStart(2, "0")}:00`;

export const HOURLY_COLUMNS: readonly ColumnSpec<HourlyRow>[] = [
  { header: "Code", value: (r) => r.entity_code }, { header: "Name", value: (r) => r.entity_name },
  { header: "Date", value: (r) => r.entry_date }, { header: "Hour", value: (r) => hh(r.entry_hour) },
  { header: "Received from grid (MW)", value: (r) => r.received_from_grid_mw, numeric: true },
  { header: "Local generation (MW)", value: (r) => r.local_generation_mw, numeric: true },
  { header: "Load-shedding (MW)", value: (r) => r.loadshed_mw, numeric: true },
  { header: "System loss (MW)", value: (r) => r.loss_mw, numeric: true },
  { header: "Official demand (MW)", value: (r) => r.official_demand_mw, numeric: true },
  { header: "Entered demand (MW, operator)", value: (r) => r.entered_demand_mw, numeric: true },
  { header: "Feeders reporting", value: (r) => r.feeders_reporting, numeric: true }, { header: "Entries", value: (r) => r.entries_count, numeric: true },
  { header: "Entries missing a demand component", value: (r) => r.official_demand_incomplete_entries, numeric: true },
  { header: "Partial feeder-hours (excluded)", value: (r) => r.partial_feeder_hours, numeric: true },
];

/** U-13: only the highest hourly OFFICIAL demand is called "peak demand"; per-measure maxima are labelled "max". */
interface DemandFields {
  official_demand_avg_mw: string | null; peak_demand_mw: string | null; peak_demand_hour: number | null;
  demand_hours_complete: number; demand_hours_incomplete: number;
}
function demandColumns<T extends DemandFields>(withDate: ((r: T) => Cell) | null): ColumnSpec<T>[] {
  return [
    { header: "Official demand avg (MW)", value: (r) => r.official_demand_avg_mw, numeric: true },
    { header: "Peak demand (MW, official)", value: (r) => r.peak_demand_mw, numeric: true },
    ...(withDate ? [{ header: "Peak date", value: withDate }] : []),
    { header: "Peak hour", value: (r) => (r.peak_demand_hour === null ? null : hh(r.peak_demand_hour)) },
    { header: "Hours with official demand", value: (r) => r.demand_hours_complete, numeric: true },
    { header: "Hours missing a component", value: (r) => r.demand_hours_incomplete, numeric: true },
  ];
}

export const DAILY_COLUMNS: readonly ColumnSpec<DailyRow>[] = [
  { header: "Code", value: (r) => r.entity_code }, { header: "Name", value: (r) => r.entity_name }, { header: "Date", value: (r) => r.entry_date },
  { header: "Hours reporting", value: (r) => r.hours_reporting, numeric: true },
  ...demandColumns<DailyRow>(null),
  { header: "Received avg (MW)", value: (r) => r.received_from_grid_avg_mw, numeric: true }, { header: "Received max (MW)", value: (r) => r.received_from_grid_peak_mw, numeric: true },
  { header: "Local generation avg (MW)", value: (r) => r.local_generation_avg_mw, numeric: true }, { header: "Local generation max (MW)", value: (r) => r.local_generation_peak_mw, numeric: true },
  { header: "Load-shedding avg (MW)", value: (r) => r.loadshed_avg_mw, numeric: true }, { header: "Load-shedding max (MW)", value: (r) => r.loadshed_peak_mw, numeric: true },
  { header: "System loss avg (MW)", value: (r) => r.loss_avg_mw, numeric: true }, { header: "System loss max (MW)", value: (r) => r.loss_peak_mw, numeric: true },
  { header: "Entered demand avg (MW, operator)", value: (r) => r.entered_demand_avg_mw, numeric: true }, { header: "Entered demand max (MW, operator)", value: (r) => r.entered_demand_peak_mw, numeric: true },
];

const MEASURE_AVG_MAX = <T extends Pick<MonthlyRow, "received_from_grid_avg_mw" | "received_from_grid_max_mw" | "local_generation_avg_mw" | "local_generation_max_mw" | "loadshed_avg_mw" | "loadshed_max_mw" | "loss_avg_mw" | "loss_max_mw" | "entered_demand_avg_mw" | "entered_demand_max_mw">>(): ColumnSpec<T>[] => [
  { header: "Received avg (MW)", value: (r) => r.received_from_grid_avg_mw, numeric: true }, { header: "Received max (MW)", value: (r) => r.received_from_grid_max_mw, numeric: true },
  { header: "Local generation avg (MW)", value: (r) => r.local_generation_avg_mw, numeric: true }, { header: "Local generation max (MW)", value: (r) => r.local_generation_max_mw, numeric: true },
  { header: "Load-shedding avg (MW)", value: (r) => r.loadshed_avg_mw, numeric: true }, { header: "Load-shedding max (MW)", value: (r) => r.loadshed_max_mw, numeric: true },
  { header: "System loss avg (MW)", value: (r) => r.loss_avg_mw, numeric: true }, { header: "System loss max (MW)", value: (r) => r.loss_max_mw, numeric: true },
  { header: "Entered demand avg (MW, operator)", value: (r) => r.entered_demand_avg_mw, numeric: true }, { header: "Entered demand max (MW, operator)", value: (r) => r.entered_demand_max_mw, numeric: true },
];

export const MONTHLY_COLUMNS: readonly ColumnSpec<MonthlyRow>[] = [
  { header: "Code", value: (r) => r.entity_code }, { header: "Name", value: (r) => r.entity_name }, { header: "Month", value: (r) => r.month.slice(0, 7) },
  { header: "Days reporting", value: (r) => r.days_reporting, numeric: true }, { header: "Hours reporting", value: (r) => r.hours_reporting, numeric: true },
  ...demandColumns<MonthlyRow>((r) => r.peak_demand_date),
  ...MEASURE_AVG_MAX<MonthlyRow>(),
];

/** REP-2 whole period: one row per entity; the monthly columns without the month. */
export const PERIOD_COLUMNS: readonly ColumnSpec<PeriodRow>[] = [
  { header: "Code", value: (r) => r.entity_code }, { header: "Name", value: (r) => r.entity_name },
  { header: "Days reporting", value: (r) => r.days_reporting, numeric: true }, { header: "Hours reporting", value: (r) => r.hours_reporting, numeric: true },
  ...demandColumns<PeriodRow>((r) => r.peak_demand_date),
  ...MEASURE_AVG_MAX<PeriodRow>(),
];

/** The TOU report columns for a grain: the period column depends on it (none for a summary). */
export function touColumns(grain: TouGrain): ColumnSpec<TouRow>[] {
  const period: ColumnSpec<TouRow>[] = grain === "DAILY" ? [{ header: "Date", value: (r) => r.period_date }]
    : grain === "MONTHLY" ? [{ header: "Month", value: (r) => r.period_date?.slice(0, 7) }]
      : grain === "HOUR_OF_DAY" ? [{ header: "Hour", value: (r) => (r.hour_of_day === null ? null : hh(r.hour_of_day)) }] : [];
  return [
    { header: "Code", value: (r) => r.entity_code }, { header: "Name", value: (r) => r.entity_name }, ...period,
    { header: "Day type", value: (r) => dayTypeLabel(r.day_type) }, { header: "TOU category", value: (r) => bucketLabel(r.bucket) },
    { header: "Hours", value: (r) => r.hours_count, numeric: true }, { header: "Entries", value: (r) => r.entries_count, numeric: true },
    ...demandColumns<TouRow>(grain === "DAILY" || grain === "HOUR_OF_DAY" ? null : (r) => r.peak_demand_date),
    ...MEASURE_AVG_MAX<TouRow>(),
    { header: "Holiday hours on normal bands", value: (r) => r.holiday_fallback_hours, numeric: true },
  ];
}

export const COMPLETENESS_COLUMNS: readonly ColumnSpec<CompletenessRow>[] = [
  { header: "Code", value: (r) => r.entity_code }, { header: "Name", value: (r) => r.entity_name },
  { header: "Expected periods", value: (r) => r.expected_periods, numeric: true }, { header: "Eligible periods present", value: (r) => r.present_periods, numeric: true },
  { header: "Periods in any status", value: (r) => r.any_status_periods, numeric: true }, { header: "Completeness (%)", value: (r) => r.completeness_pct, numeric: true },
];

export const MISSING_COLUMNS: readonly ColumnSpec<MissingRow>[] = [
  { header: "Date", value: (r) => r.entry_date }, { header: "PBS", value: (r) => r.pbs_code }, { header: "Grid", value: (r) => r.grid_code },
  { header: "Feeder", value: (r) => r.feeder_code }, { header: "Period (min)", value: (r) => r.period_minutes, numeric: true },
  { header: "Periods expected", value: (r) => r.periods_expected, numeric: true }, { header: "Periods present", value: (r) => r.periods_present, numeric: true },
  { header: "Periods missing", value: (r) => r.periods_missing, numeric: true }, { header: "Missing (Asia/Dhaka time)", value: (r) => r.missing_periods_compact },
  { header: "Present in other statuses", value: (r) => r.periods_in_other_statuses, numeric: true },
];

/** REP-2 R-7. The reasons are operators' free text: one cell, newest first, separated by " | " (CSV-guarded like every cell). */
export const LATE_COLUMNS: readonly ColumnSpec<LateRow>[] = [
  { header: "Date", value: (r) => r.entry_date }, { header: "PBS", value: (r) => r.pbs_code }, { header: "PBS name", value: (r) => r.pbs_name },
  { header: "Entries", value: (r) => r.entries, numeric: true }, { header: "Not judged (legacy)", value: (r) => r.entries_not_judged, numeric: true },
  { header: "Late first recordings", value: (r) => r.late_first_recordings, numeric: true }, { header: "Late (%)", value: (r) => r.late_pct, numeric: true },
  { header: "Late edits", value: (r) => r.late_edits, numeric: true }, { header: "Latest late write", value: (r) => r.latest_late_at },
  { header: "Latest late reasons", value: (r) => r.late_reasons.join(" | ") },
];

export const QUALITY_COLUMNS: readonly ColumnSpec<DataQualityRow>[] = [
  { header: "Code", value: (r) => r.entity_code }, { header: "Name", value: (r) => r.entity_name },
  { header: "Expected periods", value: (r) => r.expected_periods, numeric: true }, { header: "Eligible periods present", value: (r) => r.present_periods, numeric: true },
  { header: "Completeness (%)", value: (r) => r.completeness_pct, numeric: true }, { header: "Entries", value: (r) => r.total_entries, numeric: true },
  { header: "Eligible entries", value: (r) => r.eligible_entries, numeric: true },
  { header: "Draft", value: (r) => r.status_counts["DRAFT"] ?? 0, numeric: true }, { header: "Submitted", value: (r) => r.status_counts["SUBMITTED"] ?? 0, numeric: true },
  { header: "Approved", value: (r) => r.status_counts["APPROVED"] ?? 0, numeric: true }, { header: "Corrected", value: (r) => r.status_counts["CORRECTED"] ?? 0, numeric: true },
  { header: "Locked", value: (r) => r.status_counts["LOCKED"] ?? 0, numeric: true },
  { header: "Missing received", value: (r) => r.eligible_null_counts["received"] ?? 0, numeric: true }, { header: "Missing local gen.", value: (r) => r.eligible_null_counts["local"] ?? 0, numeric: true },
  { header: "Missing load-shed", value: (r) => r.eligible_null_counts["loadshed"] ?? 0, numeric: true }, { header: "Missing demand", value: (r) => r.eligible_null_counts["demand"] ?? 0, numeric: true },
  { header: "Missing loss", value: (r) => r.eligible_null_counts["loss"] ?? 0, numeric: true },
  { header: "Revised entries", value: (r) => r.revised_entries, numeric: true },
];

export function rowsToCsv<T>(columns: readonly ColumnSpec<T>[], rows: readonly T[]): string {
  return toCsv(columns.map((c) => c.header), rows.map((r) => columns.map((c) => c.value(r))));
}
