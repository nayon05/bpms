// CSV import for hourly entries (pure). Turns file text into BulkEntryItem[] for PUT /entries/bulk
// plus a complete list of problems. UX validation only: the server re-validates every row.
// Rules: a blank measure cell means "leave unchanged" (import never clears a value); the file is
// all-or-nothing in the UI (canImport is false when any problem exists); duplicates are errors,
// never "last one wins". Nothing here interprets the hour convention: entry_hour is 0-23 as typed.
import { parseCsv } from "./csvParse.ts";
import { isValidDay } from "./dates.ts";
import {
  isFutureDate, MEASURE_FIELDS, validateHour, validateMw, type BulkEntryItem, type MeasureField,
} from "./entryValidation.ts";
import { toCsv } from "./reports.ts";

export const DEFAULT_MAX_IMPORT_ROWS = 20_000;

export const IMPORT_HEADERS = [
  "feeder_code", "date", "hour", ...MEASURE_FIELDS,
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
  allowDemand: boolean;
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
  items: BulkEntryItem[];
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
  | { kind: "measure"; field: MeasureField };

export function normalizeHeader(raw: string): string {
  return raw.trim().toLowerCase().replace(/[\s-]+/g, "_");
}

function columnFor(name: string): Column | null {
  if (name === "feeder" || name === "feeder_code") return { kind: "feederCode" };
  if (name === "feeder_id") return { kind: "feederId" };
  if (name === "date" || name === "entry_date") return { kind: "date" };
  if (name === "hour" || name === "entry_hour") return { kind: "hour" };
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
  if (!has("hour")) problems.push({ line: header.line, message: "Missing column hour" });
  if (!has("measure")) problems.push({ line: header.line, message: "Missing a value column" });
  if (problems.length > 0) {
    return { items: [], problems, dataRows: rows.length, skippedEmpty: 0, canImport: false };
  }

  const ids = new Set(opts.feeders.map((f) => f.id));
  const firstLine = new Map<string, number>();
  const items: BulkEntryItem[] = [];
  let skippedEmpty = 0;

  for (const record of rows) {
    const { line, cells } = record;
    const before = problems.length;
    const bad = (message: string): void => void problems.push({ line, message });
    if (cells.length > columns.length) {
      bad(`Too many cells (${cells.length}, header has ${columns.length})`);
    }

    const key: { feederId: number | null; date: string; hour: number } = {
      feederId: null, date: "", hour: -1,
    };
    const values: Partial<Record<MeasureField, string>> = {};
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
      } else if (cell !== "") {
        if (col.field === "demand_mw" && !opts.allowDemand) {
          bad("Demand entry is not allowed by the server policy");
          return;
        }
        const r = validateMw(cell);
        if (!r.ok) bad(`${col.field}: ${r.error}`);
        else if (r.value !== null) values[col.field] = r.value;
      }
    });

    const { feederId, date, hour } = key;
    if (feederId !== null && date !== "" && hour >= 0) {
      const id = `${feederId}|${date}|${hour}`;
      const first = firstLine.get(id);
      if (first !== undefined) bad(`Duplicate of line ${first} (same feeder, date and hour)`);
      else firstLine.set(id, line);
    }
    if (problems.length > before) continue;
    if (Object.keys(values).length === 0) {
      skippedEmpty += 1;
      continue;
    }
    if (feederId === null) continue; // unreachable: a missing feeder is already a problem
    items.push({ feeder_id: feederId, entry_date: date, entry_hour: hour, ...values });
  }
  const ok = problems.length === 0 && items.length > 0;
  const dataRows = rows.length;
  return { items: ok ? items : [], problems, dataRows, skippedEmpty, canImport: ok };
}

/** Header-only template so operators start from the exact column names. */
export function importTemplateCsv(): string {
  return toCsv(IMPORT_HEADERS, []);
}
