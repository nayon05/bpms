// Validation and request-building for the hourly entry grid. Mirrors backend rules as UX hints only:
// NUMERIC(12,3), non-negative, hour 0-23, no future dates. The server re-validates everything.
import { todayInTz } from "./dates.ts";

export const MEASURE_FIELDS = ["received_from_grid_mw", "local_generation_mw", "loadshed_mw", "demand_mw", "loss_mw"] as const;
export type MeasureField = (typeof MEASURE_FIELDS)[number];
/** DEM-1: demand is derived by the server (Local Generation + Received from Grid + Load Shed + Loss; blank when a component
 *  is missing) and is never sent. It is shown read-only. */
export const DERIVED_FIELD = "demand_mw" satisfies MeasureField;
export type WritableField = Exclude<MeasureField, typeof DERIVED_FIELD>;
export type DemandSource = "ENTERED" | "DERIVED";
/** How the derived demand is explained wherever it is shown. */
export const DEMAND_DERIVED_NOTE =
  "Demand is calculated by the server: local generation + received from grid + load shed + loss. It is blank when any of "
  + "them is missing (never counted as zero) and cannot be typed. Values marked \u201centered\u201d are historical demand typed by an "
  + "operator before this rule; correcting any other value of such an entry replaces it with the calculated demand.";
/** Short label of a demand value's origin; null when unknown (old responses). */
export function demandSourceLabel(source: DemandSource | null | undefined): string | null {
  return source === "ENTERED" ? "entered" : source === "DERIVED" ? "calculated" : null;
}
/** The values a client may write (mirrors backend workflow.VALUE_FIELDS). */
export const WRITABLE_FIELDS = MEASURE_FIELDS.filter((f): f is WritableField => f !== DERIVED_FIELD);
export const isWritableField = (f: MeasureField): f is WritableField => f !== DERIVED_FIELD;
/** Fields that make an entry "entered". loss_mw is excluded: new entries default it to 0, so it alone is not a measurement;
 *  demand is derived (mirrors backend workflow.MEASUREMENT_FIELDS). */
export const MEASUREMENT_FIELDS = WRITABLE_FIELDS.filter((f) => f !== "loss_mw");
export type GridCell = Record<MeasureField, string>;
export type MwResult = { ok: true; value: string | null } | { ok: false; error: string };

const MAX_MW = 999_999_999.999;

export function validateMw(input: string): MwResult {
  const text = input.trim();
  if (text === "") return { ok: true, value: null };
  if (!/^\d+(\.\d{1,3})?$/.test(text)) {
    return { ok: false, error: "Use a non-negative number with at most 3 decimals" };
  }
  if (Number(text) > MAX_MW) return { ok: false, error: "Value is too large" };
  return { ok: true, value: text };
}

/** Same value? '13' equals '13.000' (the server returns 3 decimals); empty equals empty. */
export function sameMw(a: string, b: string): boolean {
  const x = a.trim();
  const y = b.trim();
  if (x === "" || y === "") return x === y;
  const rx = validateMw(x);
  const ry = validateMw(y);
  if (rx.ok && ry.ok && rx.value !== null && ry.value !== null) return Number(rx.value) === Number(ry.value);
  return x === y;
}

export function validateHour(hour: number): boolean {
  return Number.isInteger(hour) && hour >= 0 && hour <= 23;
}

export function isFutureDate(day: string, tz?: string, now?: Date): boolean {
  return day > todayInTz(tz, now);
}

export function emptyCell(): GridCell {
  return { received_from_grid_mw: "", local_generation_mw: "", loadshed_mw: "", demand_mw: "", loss_mw: "" };
}

export interface FeederRow {
  feederId: number;
  hours: Record<number, GridCell>;
}

/** What the server receives: a period named by the legacy hour (00:00/60-minute grid only) or by its start instant (any grid). */
export type BulkWireItem = Omit<BulkEntryItem, "entry_hour"> & ({ entry_hour: number } | { period_start_at: string });

/** A grid or import item. In the grid, entry_hour is the COLUMN (period number - 1), which is the legacy hour on the standard
 * grid; `toWireItems` (operationalTime.ts) turns it into what the server receives. */
export interface BulkEntryItem {
  feeder_id: number;
  entry_date: string;
  entry_hour: number;
  received_from_grid_mw?: string | null;
  local_generation_mw?: string | null;
  loadshed_mw?: string | null;
  loss_mw?: string | null;
}

export interface CellError {
  feederId: number;
  hour: number;
  field: MeasureField;
  message: string;
}

export interface BuildResult {
  items: BulkEntryItem[];
  errors: CellError[];
}

/** Only CHANGED cells are sent (PATCH semantics on the server): untouched fields are never overwritten. Demand is never sent
 * (DEM-1: the server derives it and refuses it). */
export function buildBulkItems(
  date: string,
  edited: readonly FeederRow[],
  original: readonly FeederRow[],
  opts: { columns?: number } = {},
): BuildResult {
  const columns = opts.columns ?? 24;
  const originalByFeeder = new Map(original.map((r) => [r.feederId, r.hours]));
  const items: BulkEntryItem[] = [];
  const errors: CellError[] = [];
  for (const row of edited) {
    const before = originalByFeeder.get(row.feederId) ?? {};
    for (const [hourKey, cell] of Object.entries(row.hours)) {
      const hour = Number(hourKey);
      if (!Number.isInteger(hour) || hour < 0 || hour >= columns) continue;
      const base = before[hour] ?? emptyCell();
      const item: BulkEntryItem = { feeder_id: row.feederId, entry_date: date, entry_hour: hour };
      let changed = false;
      for (const field of WRITABLE_FIELDS) {
        if (sameMw(cell[field], base[field])) continue;
        const r = validateMw(cell[field]);
        if (!r.ok) {
          errors.push({ feederId: row.feederId, hour, field, message: r.error });
          continue;
        }
        item[field] = r.value;
        changed = true;
      }
      if (changed) items.push(item);
    }
  }
  return { items, errors };
}
