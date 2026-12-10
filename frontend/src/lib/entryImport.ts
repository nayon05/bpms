// CSV import for hourly entries (pure). Turns file text into bulk items (BulkWireItem[]) for PUT /entries/bulk
// plus a complete list of problems. UX validation only: the server re-validates every row.
// Rules: a blank measure cell means "leave unchanged" (import never clears a value); the file is
// all-or-nothing in the UI (canImport is false when any problem exists); duplicates are errors,
// never "last one wins". A row names its period EITHER by `hour` (0-23, the legacy key: only for a PBS on the 00:00 / 60-minute
// grid) OR by `period_start`, the period's start instant in ISO-8601 with an explicit offset (Task 10 stage 10f, any grid). A
// local clock time alone is refused: on a day that crosses midnight the same time occurs on two calendar dates. The `date` column
// is the operational date in both forms; the server checks the period belongs to it and to the PBS's schedule.
import { parseCsv } from "./csvParse.ts";
import { isValidDay } from "./dates.ts";
import {
  DERIVED_FIELD, isFutureDate, MEASURE_FIELDS, validateHour, WRITABLE_FIELDS, validateMw, type BulkWireItem, type MeasureField,
  type WritableField,
} from "./entryValidation.ts";
import { toCsv } from "./reports.ts";

export const DEFAULT_MAX_IMPORT_ROWS = 20_000;

export const IMPORT_HEADERS = [
  "feeder_code", "date", "hour", ...WRITABLE_FIELDS,
] as const;

const MEASURE_ALIASES: Record<string, MeasureField> = {
  received: "received_from_grid_mw",
  received_from_grid: "received_from_grid_mw",
  local_generation: "local_generation_mw",
  loadshed: "loadshed_mw",
  load_shedding: "loadshed_mw",
  demand: "demand_mw",
  loss: "loss_mw",
  system_loss: "loss_mw",
};

export interface ImportFeeder {
  id: number;
  code: string;
  /** Feeder codes are only unique within a grid; GRID/FEEDER disambiguates. */
  gridCode?: string;
}

const squash = (text: string): string => text.trim().toLowerCase().replace(/\s*\/\s*/g, "/");

/** Resolve a feeder cell: "F1" (must be unambiguous) or "G1/F1". */
export function resolveFeeder(
  cell: string, feeders: readonly ImportFeeder[],
): { id: number } | { error: string } {
  const key = squash(cell);
  if (key === "") return { error: "Feeder is empty" };
  const hits = key.includes("/")
    ? feeders.filter((f) => f.gridCode !== undefined && squash(`${f.gridCode}/${f.code}`) === key)
    : feeders.filter((f) => squash(f.code) === key);
  const [first, second] = hits;
  if (!first) return { error: `Unknown feeder "${cell.trim()}"` };
  if (second) {
    const name = cell.trim();
    return { error: `Feeder "${name}" is ambiguous (several grids); use GRID/FEEDER` };
  }
  return { id: first.id };
}

export interface ImportOptions {
  feeders: readonly ImportFeeder[];
  maxRows?: number;
  tz?: string;
  now?: Date;
}

export interface ImportProblem {
  /** Physical line in the file; null for problems with the file as a whole. */
  line: number | null;
  message: string;
}

export interface ImportReport {
  items: BulkWireItem[];
  problems: ImportProblem[];
  dataRows: number;
  /** Rows with a valid key but no measure values; they are skipped, not sent. */
  skippedEmpty: number;
  canImport: boolean;
}

type Column =
  | { kind: "feederCode" }
  | { kind: "feederId" }
  | { kind: "date" }
  | { kind: "hour" }
  | { kind: "periodStart" }
  | { kind: "measure"; field: MeasureField };

export function normalizeHeader(raw: string): string {
  return raw.trim().toLowerCase().replace(/[\s-]+/g, "_");
}

function columnFor(name: string): Column | null {
  if (name === "feeder" || name === "feeder_code") return { kind: "feederCode" };
  if (name === "feeder_id") return { kind: "feederId" };
  if (name === "date" || name === "entry_date") return { kind: "date" };
  if (name === "hour" || name === "entry_hour") return { kind: "hour" };
  if (name === "period_start" || name === "period_start_at") return { kind: "periodStart" };
  const direct = MEASURE_FIELDS.find((f) => f === name);
  const field = direct ?? MEASURE_ALIASES[name];
  return field ? { kind: "measure", field } : null;
}

const fail = (message: string): ImportReport => ({
  items: [], problems: [{ line: null, message }], dataRows: 0, skippedEmpty: 0, canImport: false,
});

export function parseEntryImport(text: string, opts: ImportOptions): ImportReport {
  const maxRows = opts.maxRows ?? DEFAULT_MAX_IMPORT_ROWS;
  const parsed = parseCsv(text);
  if (parsed.error) return fail(parsed.error);
  const [header, ...rows] = parsed.records;
  if (!header) return fail("The file is empty");
  if (rows.length > maxRows) return fail(`Too many rows: ${rows.length} (limit ${maxRows})`);

  const problems: ImportProblem[] = [];
  const columns: (Column | null)[] = [];
  const seen = new Set<string>();
  header.cells.forEach((raw, index) => {
    const name = normalizeHeader(raw);
    const col = columnFor(name);
    if (!col) {
      problems.push({ line: header.line, message: `Unknown column "${raw.trim()}"` });
    } else {
      const key = col.kind === "measure" ? col.field : col.kind === "feederId"
        ? "feederCode" : col.kind;
      if (seen.has(key)) {
        problems.push({ line: header.line, message: `Column "${raw.trim()}" appears twice` });
      }
      seen.add(key);
    }
    columns[index] = col;
  });
  const has = (kind: Column["kind"]): boolean => columns.some((c) => c?.kind === kind);
  if (!has("feederCode") && !has("feederId")) {
    problems.push({ line: header.line, message: "Missing column feeder_code (or feeder_id)" });
  }
  if (has("feederCode") && has("feederId")) {
    problems.push({ line: header.line, message: "Use either feeder_code or feeder_id, not both" });
  }
  if (!has("date")) problems.push({ line: header.line, message: "Missing column date" });
  if (!has("hour") && !has("periodStart")) {
    problems.push({ line: header.line, message: "Missing column hour (or period_start)" });
  }
  if (has("hour") && has("periodStart")) {
    problems.push({ line: header.line, message: "Use either hour or period_start, not both" });
  }
  if (!has("measure")) problems.push({ line: header.line, message: "Missing a value column" });
  if (problems.length > 0) {
    return { items: [], problems, dataRows: rows.length, skippedEmpty: 0, canImport: false };
  }

  const ids = new Set(opts.feeders.map((f) => f.id));
  const firstLine = new Map<string, number>();
  const items: BulkWireItem[] = [];
  const now = opts.now ?? new Date();
  let skippedEmpty = 0;

  for (const record of rows) {
    const { line, cells } = record;
    const before = problems.length;
    const bad = (message: string): void => void problems.push({ line, message });
    if (cells.length > columns.length) {
      bad(`Too many cells (${cells.length}, header has ${columns.length})`);
    }

    const key: { feederId: number | null; date: string; hour: number; start: string } = {
      feederId: null, date: "", hour: -1, start: "",
    };
    const values: Partial<Record<WritableField, string>> = {};
    columns.forEach((col, i) => {
      const cell = (cells[i] ?? "").trim();
      if (!col) return;
      if (col.kind === "feederCode") {
        const r = resolveFeeder(cell, opts.feeders);
        if ("error" in r) bad(r.error);
        else key.feederId = r.id;
      } else if (col.kind === "feederId") {
        const id = /^\d+$/.test(cell) ? Number(cell) : NaN;
        if (!ids.has(id)) bad(`Unknown feeder id "${cell}"`);
        else key.feederId = id;
      } else if (col.kind === "date") {
        if (!isValidDay(cell)) bad(`Invalid date "${cell}" (use YYYY-MM-DD)`);
        else if (isFutureDate(cell, opts.tz, opts.now)) bad(`Date ${cell} is in the future`);
        else key.date = cell;
      } else if (col.kind === "hour") {
        const n = /^\d{1,2}$/.test(cell) ? Number(cell) : NaN;
        if (!validateHour(n)) bad(`Invalid hour "${cell}" (0-23)`);
        else key.hour = n;
      } else if (col.kind === "periodStart") {
        const r = parsePeriodStart(cell, now);
        if ("error" in r) bad(r.error);
        else key.start = r.iso;
      } else if (cell !== "") {
        if (col.field === DERIVED_FIELD) {   // DEM-1: recognised so that it is refused, never silently dropped
          bad("Demand is calculated by the server (local generation + received + load shed + loss); leave the demand column blank or remove it");
          return;
        }
        const r = validateMw(cell);
        if (!r.ok) bad(`${col.field}: ${r.error}`);
        else if (r.value !== null) values[col.field] = r.value;
      }
    });

    const { feederId, date, hour, start } = key;
    // A period start is one instant whatever the date column says, so it alone (with the feeder) is the identity.
    const id = start !== "" ? (feederId !== null ? `${feederId}|${start}` : null)
      : feederId !== null && date !== "" && hour >= 0 ? `${feederId}|${date}|${hour}` : null;
    if (id !== null) {
      const first = firstLine.get(id);
      if (first !== undefined) bad(`Duplicate of line ${first} (same feeder and ${start !== "" ? "period" : "date and hour"})`);
      else firstLine.set(id, line);
    }
    if (problems.length > before) continue;
    if (Object.keys(values).length === 0) {
      skippedEmpty += 1;
      continue;
    }
    if (feederId === null) continue; // unreachable: a missing feeder is already a problem
    items.push(start !== ""
      ? { feeder_id: feederId, entry_date: date, period_start_at: start, ...values }
      : { feeder_id: feederId, entry_date: date, entry_hour: hour, ...values });
  }
  const ok = problems.length === 0 && items.length > 0;
  const dataRows = rows.length;
  return { items: ok ? items : [], problems, dataRows, skippedEmpty, canImport: ok };
}

const INSTANT = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?(Z|[+-]\d{2}:\d{2})$/;
const QUARTER_HOUR_MS = 15 * 60_000;

/** A period start: ISO-8601 with an explicit offset, on a 15-minute boundary, not in the future. Returned in UTC ("...Z"). */
export function parsePeriodStart(cell: string, now: Date): { iso: string } | { error: string } {
  const bad = { error: `Invalid period_start "${cell}" (use an ISO time with offset, e.g. 2026-12-10T06:30+06:00)` };
  if (!INSTANT.test(cell)) return bad;
  const d = new Date(cell);
  const t = d.getTime();
  if (Number.isNaN(t)) return bad;
  if (t % QUARTER_HOUR_MS !== 0) return { error: `period_start ${cell} is not the start of a 15, 30 or 60-minute period` };
  if (t > now.getTime()) return { error: `period_start ${cell} is in the future` };
  return { iso: d.toISOString() };
}

/** Header-only template so operators start from the exact column names. */
export function importTemplateCsv(): string {
  return toCsv(IMPORT_HEADERS, []);
}

/** Template for a PBS whose schedule is not the 00:00 / 60-minute grid: periods are named by their start instant. */
export function importPeriodTemplateCsv(): string {
  return toCsv(["feeder_code", "date", "period_start", ...WRITABLE_FIELDS], []);
}
