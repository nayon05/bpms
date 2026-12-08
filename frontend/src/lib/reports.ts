// Pure helpers for the reports screen: query building, column definitions shared by the table AND the CSV export,
// and a CSV writer that is safe to open in a spreadsheet (RFC 4180 quoting + formula-injection guard).
import type { CompletenessRow, DailyRow, DataQualityRow, HourlyRow, MissingRow } from "../api/types.ts";
import { LIMITS } from "../contract/generated.ts";
import type { QueryValue } from "./query.ts";

export type Grain = "HOURLY" | "DAILY";
export type Entity = "pbs" | "grids" | "zones";

/** The export endpoint names entities in the singular; the report endpoints (and this screen) use the plural path names. */
export function exportEntity(entity: Entity): "pbs" | "grid" | "zone" {
  return entity === "grids" ? "grid" : entity === "zones" ? "zone" : "pbs";
}
export type Cell = string | number | null | undefined;

export function maxDaysFor(kind: Grain | "SUMMARY"): number {
  return kind === "HOURLY" ? LIMITS.hourlyReportMaxDays : kind === "DAILY" ? LIMITS.dailyReportMaxDays : LIMITS.summaryReportMaxDays;
}

export interface ReportFilters {
  from: string;
  to: string;
  /** Empty = let the server use its default eligible statuses. */
  statuses: readonly string[];
  grain?: Grain;
  groupBy?: "pbs" | "grid" | "zone";
  pbsId?: number | null;
}

export function reportQuery(f: ReportFilters): Record<string, QueryValue> {
  return { date_from: f.from, date_to: f.to, status: f.statuses.length > 0 ? [...f.statuses] : null, grain: f.grain, group_by: f.groupBy, pbs_id: f.pbsId ?? null };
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
  { header: "Entered demand (MW, unapproved)", value: (r) => r.entered_demand_mw, numeric: true },
  { header: "Feeders reporting", value: (r) => r.feeders_reporting, numeric: true }, { header: "Entries", value: (r) => r.entries_count, numeric: true },
];

export const DAILY_COLUMNS: readonly ColumnSpec<DailyRow>[] = [
  { header: "Code", value: (r) => r.entity_code }, { header: "Name", value: (r) => r.entity_name }, { header: "Date", value: (r) => r.entry_date },
  { header: "Hours reporting", value: (r) => r.hours_reporting, numeric: true },
  { header: "Received avg (MW)", value: (r) => r.received_from_grid_avg_mw, numeric: true }, { header: "Received peak (MW)", value: (r) => r.received_from_grid_peak_mw, numeric: true },
  { header: "Local generation avg (MW)", value: (r) => r.local_generation_avg_mw, numeric: true }, { header: "Local generation peak (MW)", value: (r) => r.local_generation_peak_mw, numeric: true },
  { header: "Load-shedding avg (MW)", value: (r) => r.loadshed_avg_mw, numeric: true }, { header: "Load-shedding peak (MW)", value: (r) => r.loadshed_peak_mw, numeric: true },
  { header: "System loss avg (MW)", value: (r) => r.loss_avg_mw, numeric: true }, { header: "System loss peak (MW)", value: (r) => r.loss_peak_mw, numeric: true },
  { header: "Entered demand avg (MW, unapproved)", value: (r) => r.entered_demand_avg_mw, numeric: true }, { header: "Entered demand peak (MW, unapproved)", value: (r) => r.entered_demand_peak_mw, numeric: true },
];

export const COMPLETENESS_COLUMNS: readonly ColumnSpec<CompletenessRow>[] = [
  { header: "Code", value: (r) => r.entity_code }, { header: "Name", value: (r) => r.entity_name },
  { header: "Expected hours", value: (r) => r.expected_hours, numeric: true }, { header: "Eligible hours present", value: (r) => r.present_hours, numeric: true },
  { header: "Hours in any status", value: (r) => r.any_status_hours, numeric: true }, { header: "Completeness (%)", value: (r) => r.completeness_pct, numeric: true },
];

export const MISSING_COLUMNS: readonly ColumnSpec<MissingRow>[] = [
  { header: "Date", value: (r) => r.entry_date }, { header: "PBS", value: (r) => r.pbs_code }, { header: "Grid", value: (r) => r.grid_code },
  { header: "Feeder", value: (r) => r.feeder_code }, { header: "Hours present", value: (r) => r.hours_present, numeric: true },
  { header: "Hours missing", value: (r) => r.hours_missing, numeric: true }, { header: "Missing hours", value: (r) => r.missing_hours_compact },
  { header: "Present in other statuses", value: (r) => r.hours_in_other_statuses, numeric: true },
];

export const QUALITY_COLUMNS: readonly ColumnSpec<DataQualityRow>[] = [
  { header: "Code", value: (r) => r.entity_code }, { header: "Name", value: (r) => r.entity_name },
  { header: "Expected hours", value: (r) => r.expected_hours, numeric: true }, { header: "Eligible hours present", value: (r) => r.present_hours, numeric: true },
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
