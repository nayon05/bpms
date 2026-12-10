// Pure model of the entry grid: rows = feeders, columns = the periods of the operational day (column c = period c + 1; on the
// standard 00:00/60-minute grid that is hour c), one editable measure at a time.
// Unsaved edits live in a small overlay (key -> text) on top of the server data, so a refetch can never silently
// discard or overwrite what the operator typed, and "dirty" is simply "the overlay is not empty".
import {
  emptyCell, isWritableField, type BulkEntryItem, type FeederRow, type GridCell, type MeasureField, MEASURE_FIELDS, MEASUREMENT_FIELDS,
} from "./entryValidation.ts";

/** Columns of the standard grid (and the default before the schedule has loaded). */
export const HOURS = 24;

export function chunk<T>(items: readonly T[], size: number): T[][] {
  if (!Number.isInteger(size) || size < 1) throw new Error("chunk size must be a positive integer");
  const out: T[][] = [];
  for (let i = 0; i < items.length; i += size) out.push(items.slice(i, i + size));
  return out;
}

export interface EntryLike {
  id: number;
  feeder_id: number;
  entry_hour: number | null;
  /** The period's number in its operational day (1-based); absent only in old fixtures, where entry_hour + 1 is used. */
  period_number?: number | null;
  status: string;
  version: number;
  received_from_grid_mw: string | null;
  local_generation_mw: string | null;
  loadshed_mw: string | null;
  demand_mw: string | null;
  loss_mw: string | null;
  /** DEM-1: ENTERED = historical operator-typed demand; DERIVED = computed by the server. Absent only in old fixtures. */
  demand_source?: "ENTERED" | "DERIVED";
}

export interface EntryMeta { id: number; version: number; status: string; hasValue: boolean; demandEntered: boolean }
export interface GridModel {
  feederIds: number[];
  rows: FeederRow[];
  /** Existing entries by `${feederId}:${column}`; absent = no entry yet (editable). */
  meta: Map<string, EntryMeta>;
  /** Number of columns (periods of the operational day). */
  columns: number;
}

/** The grid column of an entry: its period number - 1 (the legacy hour on the standard grid); null when it has neither. */
export function columnOf(e: Pick<EntryLike, "entry_hour" | "period_number">): number | null {
  if (e.period_number !== undefined && e.period_number !== null) return e.period_number - 1;
  return e.entry_hour;
}

export const cellId = (feederId: number, hour: number): string => `${feederId}:${hour}`;

export function buildGridModel(feederIds: readonly number[], entries: readonly EntryLike[], columns: number = HOURS): GridModel {
  const rows: FeederRow[] = feederIds.map((feederId) => {
    const hours: Record<number, GridCell> = {};
    for (let h = 0; h < columns; h++) hours[h] = emptyCell();
    return { feederId, hours };
  });
  const byFeeder = new Map(rows.map((r) => [r.feederId, r]));
  const meta = new Map<string, EntryMeta>();
  for (const e of entries) {
    const row = byFeeder.get(e.feeder_id);
    const col = columnOf(e);
    if (!row || col === null || col < 0 || col >= columns) continue;      // entries of feeders no longer assigned are not shown
    row.hours[col] = {
      received_from_grid_mw: e.received_from_grid_mw ?? "", local_generation_mw: e.local_generation_mw ?? "",
      loadshed_mw: e.loadshed_mw ?? "", demand_mw: e.demand_mw ?? "", loss_mw: e.loss_mw ?? "",
    };
    meta.set(cellId(e.feeder_id, col), {
      id: e.id, version: e.version, status: e.status, hasValue: MEASUREMENT_FIELDS.some((f) => e[f] !== null),
      demandEntered: e.demand_source === "ENTERED",
    });
  }
  return { feederIds: [...feederIds], rows, meta, columns };
}

/** Only a missing entry or a DRAFT can be edited; everything else changes through workflow actions. */
export function isCellEditable(meta: GridModel["meta"], feederId: number, hour: number): boolean {
  const m = meta.get(cellId(feederId, hour));
  return m === undefined || m.status === "DRAFT";
}

// ---- edit overlay ------------------------------------------------------------------------------------
export type Edits = Readonly<Record<string, string>>;

export const editKey = (feederId: number, hour: number, field: MeasureField): string => `${feederId}:${hour}:${field}`;

export function parseEditKey(key: string): { feederId: number; hour: number; field: MeasureField } | null {
  const [f, h, field] = key.split(":");
  if (f === undefined || h === undefined || field === undefined) return null;
  if (!(MEASURE_FIELDS as readonly string[]).includes(field)) return null;
  return { feederId: Number(f), hour: Number(h), field: field as MeasureField };
}

function originalText(base: readonly FeederRow[], feederId: number, hour: number, field: MeasureField): string {
  return base.find((r) => r.feederId === feederId)?.hours[hour]?.[field] ?? "";
}

/**
 * Record an edit. Typing EXACTLY the original text back removes the edit. A numerically equal but different text
 * ('13' over '13.000') is kept so the input never snaps back while the operator is typing; whether anything is really
 * dirty is decided by buildBulkItems (which compares numerically), not by the size of this overlay.
 */
export function withEdit(edits: Edits, base: readonly FeederRow[], feederId: number, hour: number, field: MeasureField, text: string): Edits {
  if (!isWritableField(field)) return edits;                 // DEM-1: demand is derived by the server, never typed
  const key = editKey(feederId, hour, field);
  const orig = originalText(base, feederId, hour, field);
  const next: Record<string, string> = { ...edits };
  if (text === orig || (text.trim() === "" && orig.trim() === "")) delete next[key];
  else next[key] = text;
  return next;
}

export function revertEdit(edits: Edits, feederId: number, hour: number, field: MeasureField): Edits {
  const next: Record<string, string> = { ...edits };
  delete next[editKey(feederId, hour, field)];
  return next;
}

export function valueAt(base: readonly FeederRow[], edits: Edits, feederId: number, hour: number, field: MeasureField): string {
  return edits[editKey(feederId, hour, field)] ?? originalText(base, feederId, hour, field);
}

export function applyEdits(base: readonly FeederRow[], edits: Edits): FeederRow[] {
  return base.map((row) => {
    const hours: Record<number, GridCell> = {};
    for (const [hKey, cell] of Object.entries(row.hours)) {
      const hour = Number(hKey);
      const next = { ...cell };
      for (const field of MEASURE_FIELDS) {
        const e = edits[editKey(row.feederId, hour, field)];
        if (e !== undefined) next[field] = e;
      }
      hours[hour] = next;
    }
    return { feederId: row.feederId, hours };
  });
}

export const hasEdits = (edits: Edits): boolean => Object.keys(edits).length > 0;

// ---- spreadsheet paste ------------------------------------------------------------------------------------
export interface PasteResult { edits: Edits; applied: number; skipped: number }

/**
 * Paste tab/newline separated text (as copied from a spreadsheet) starting at (row, column) for ONE measure:
 * columns run along the periods, lines run down the feeders. Cells that are read-only or fall outside the grid are
 * skipped and counted, never silently written elsewhere.
 */
export function pasteIntoEdits(
  edits: Edits, base: readonly FeederRow[], meta: GridModel["meta"], start: { row: number; hour: number }, field: MeasureField, text: string,
  columns: number = HOURS,
): PasteResult {
  const lines = text.replace(/\r/g, "").split("\n");
  while (lines.length > 0 && lines[lines.length - 1] === "") lines.pop();
  if (!isWritableField(field)) {                              // DEM-1: nothing can be pasted into the derived demand
    return { edits, applied: 0, skipped: lines.reduce((n, line) => n + line.split("\t").length, 0) };
  }
  let next: Edits = edits;
  let applied = 0;
  let skipped = 0;
  lines.forEach((line, r) => {
    line.split("\t").forEach((raw, c) => {
      const row = base[start.row + r];
      const hour = start.hour + c;
      if (!row || hour >= columns || !isCellEditable(meta, row.feederId, hour)) { skipped++; return; }
      next = withEdit(next, base, row.feederId, hour, field, raw.trim());
      applied++;
    });
  });
  return { edits: next, applied, skipped };
}

// ---- keyboard navigation ----------------------------------------------------------------------------------
export interface Pos { row: number; col: number }

/** Arrow keys and Enter move between cells (clamped to the grid); other keys return null (browser default). */
export function moveCell(pos: Pos, key: string, rowCount: number, colCount: number): Pos | null {
  const clamp = (v: number, max: number) => Math.max(0, Math.min(v, max - 1));
  switch (key) {
    case "ArrowUp": return { row: clamp(pos.row - 1, rowCount), col: pos.col };
    case "ArrowDown": case "Enter": return { row: clamp(pos.row + 1, rowCount), col: pos.col };
    case "ArrowLeft": return { row: pos.row, col: clamp(pos.col - 1, colCount) };
    case "ArrowRight": return { row: pos.row, col: clamp(pos.col + 1, colCount) };
    default: return null;
  }
}

// ---- saving ---------------------------------------------------------------------------------------------------
export interface BulkResultLike { index: number; outcome: string; entry_id: number | null; error: { code: string; message: string } | null; late?: boolean }
export interface BulkResponseLike { results: BulkResultLike[] }

export interface SaveSummary<T = BulkEntryItem> {
  created: number;
  updated: number;
  unchanged: number;
  /** Written values (created or updated) that were entered after the entry window closed. */
  late: number;
  rejected: { item: T; message: string }[];
}

/** Combine the responses of several chunked requests; result indexes are relative to their own chunk. */
export function mergeBulk<T = BulkEntryItem>(responses: readonly BulkResponseLike[], chunks: readonly (readonly T[])[]): SaveSummary<T> {
  const out: SaveSummary<T> = { created: 0, updated: 0, unchanged: 0, late: 0, rejected: [] };
  responses.forEach((res, ci) => {
    for (const r of res.results) {
      if (r.outcome === "created" || r.outcome === "updated") {
        if (r.outcome === "created") out.created++; else out.updated++;
        if (r.late === true) out.late++;
      } else if (r.outcome === "unchanged") out.unchanged++;
      else {
        const item = chunks[ci]?.[r.index];
        if (item) out.rejected.push({ item, message: r.error?.message ?? "Rejected by the server" });
      }
    }
  });
  return out;
}

/** After a save, keep ONLY the edits of cells the server rejected so the operator can fix and retry them. */
export function editsAfterSave(edits: Edits, rejected: readonly { item: BulkEntryItem }[]): Edits {
  const keep = new Set(rejected.map((r) => cellId(r.item.feeder_id, r.item.entry_hour)));
  const next: Record<string, string> = {};
  for (const [key, text] of Object.entries(edits)) {
    const p = parseEditKey(key);
    if (p && keep.has(cellId(p.feederId, p.hour))) next[key] = text;
  }
  return next;
}

// ---- submitting the day -----------------------------------------------------------------------------------------
export interface SubmissionPlan {
  toSubmit: { id: number; version: number; feederId: number; hour: number }[];
  /** DRAFT entries with no value at all: the server refuses to submit them. */
  skippedEmpty: number;
  /** Entries already past DRAFT. */
  alreadySubmitted: number;
}

export function planSubmissions(entries: readonly EntryLike[]): SubmissionPlan {
  const plan: SubmissionPlan = { toSubmit: [], skippedEmpty: 0, alreadySubmitted: 0 };
  for (const e of entries) {
    if (e.status !== "DRAFT") { plan.alreadySubmitted++; continue; }
    if (!MEASUREMENT_FIELDS.some((f) => e[f] !== null)) { plan.skippedEmpty++; continue; }
    plan.toSubmit.push({ id: e.id, version: e.version, feederId: e.feeder_id, hour: columnOf(e) ?? -1 });
  }
  return plan;
}

/** The overlay without any edit of the given measure. */
export function withoutField(edits: Edits, field: MeasureField): Edits {
  const next: Record<string, string> = {};
  for (const [key, text] of Object.entries(edits)) if (parseEditKey(key)?.field !== field) next[key] = text;
  return next;
}
