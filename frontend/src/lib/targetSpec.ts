// Builds the structured target spec (never free text) and describes it for humans. Mirrors app/ml/target.py.
export const MEASURE_COLUMNS = ["received_from_grid_mw", "local_generation_mw", "loadshed_mw", "demand_mw", "loss_mw"] as const;
export type MeasureColumn = (typeof MEASURE_COLUMNS)[number];

export type TargetSpec =
  | { type: "COLUMN"; column: MeasureColumn }
  | { type: "LINEAR"; terms: { column: MeasureColumn; coefficient: number }[] };

export interface TermInput { column: MeasureColumn; coefficient: string }
export type SpecResult = { ok: true; spec: TargetSpec } | { ok: false; error: string };

export function buildTargetSpec(semantics: string, column: string, terms: readonly TermInput[]): SpecResult {
  if (semantics === "MEASURED" || semantics === "OPERATOR_ENTERED") {
    if (!(MEASURE_COLUMNS as readonly string[]).includes(column)) return { ok: false, error: "Choose the measured column" };
    return { ok: true, spec: { type: "COLUMN", column: column as MeasureColumn } };
  }
  if (semantics !== "DERIVED") return { ok: false, error: "Choose how demand is obtained" };
  if (terms.length < 1 || terms.length > MEASURE_COLUMNS.length) return { ok: false, error: "Add between 1 and 4 terms" };
  const seen = new Set<string>();
  const out: { column: MeasureColumn; coefficient: number }[] = [];
  for (const t of terms) {
    if (seen.has(t.column)) return { ok: false, error: `Column used twice: ${t.column}` };
    seen.add(t.column);
    const text = t.coefficient.trim();
    if (!/^-?\d+(\.\d+)?$/.test(text)) return { ok: false, error: `Enter a coefficient for ${t.column}` };
    const c = Number(text);
    if (c === 0 || Math.abs(c) > 1000) return { ok: false, error: "Coefficients must be non-zero and at most 1000 in size" };
    out.push({ column: t.column, coefficient: c });
  }
  return { ok: true, spec: { type: "LINEAR", terms: out } };
}

export function describeSpec(spec: unknown): string {
  const s = spec as TargetSpec | null;
  if (s?.type === "COLUMN") return `${s.column}`;
  if (s?.type === "LINEAR") {
    return s.terms.map((t, i) => {
      const sign = t.coefficient < 0 ? "\u2212" : i === 0 ? "" : "+";
      const mag = Math.abs(t.coefficient);
      return `${sign}${i > 0 ? " " : ""}${mag === 1 ? "" : `${mag} \u00d7 `}${t.column}`.trim();
    }).join(" ");
  }
  return "(unknown)";
}
