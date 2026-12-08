// Parsing of promotion acceptance criteria from form text. Every field is REQUIRED: an empty input must never
// become 0 (the business has not defined defaults). Bounds mirror the backend PromoteRequest schema.
import { LIMITS } from "../contract/generated.ts";

export interface CriteriaForm {
  min_relative_wape_improvement_pct: string;
  max_abs_bias_pct: string;
  min_folds: string;
  min_test_rows: string;
  required_horizons: string;
}
export interface PromoteBody {
  min_relative_wape_improvement_pct: number;
  max_abs_bias_pct: number;
  min_folds: number;
  min_test_rows: number;
  required_horizons: number[];
}
export type CriteriaResult = { ok: true; value: PromoteBody } | { ok: false; errors: Partial<Record<keyof CriteriaForm, string>> };

function num(text: string, opts: { min: number; max?: number; integer?: boolean }): number | string {
  const t = text.trim();
  if (t === "") return "Required";
  if (!/^-?\d+(\.\d+)?$/.test(t)) return "Enter a number";
  const n = Number(t);
  if (opts.integer && !Number.isInteger(n)) return "Enter a whole number";
  if (n < opts.min) return `Must be at least ${opts.min}`;
  if (opts.max !== undefined && n > opts.max) return `Must be at most ${opts.max}`;
  return n;
}

export function parseHorizons(text: string): number[] | string {
  const t = text.trim();
  if (t === "") return "Required";
  const parts = t.split(/[\s,]+/).filter(Boolean);
  const out: number[] = [];
  for (const p of parts) {
    if (!/^\d+$/.test(p)) return "Use whole numbers separated by commas";
    const h = Number(p);
    if (h < 1 || h > LIMITS.maxHorizon) return `Horizons must be between 1 and ${LIMITS.maxHorizon}`;
    if (out.includes(h)) return "Horizons must be unique";
    out.push(h);
  }
  return out;
}

export function parseCriteria(f: CriteriaForm): CriteriaResult {
  const errors: Partial<Record<keyof CriteriaForm, string>> = {};
  const improvement = num(f.min_relative_wape_improvement_pct, { min: -1000, max: 100 });
  const bias = num(f.max_abs_bias_pct, { min: 0, max: 1000 });
  const folds = num(f.min_folds, { min: 1, max: 100, integer: true });
  const rows = num(f.min_test_rows, { min: 1, integer: true });
  const horizons = parseHorizons(f.required_horizons);
  if (typeof improvement === "string") errors.min_relative_wape_improvement_pct = improvement;
  if (typeof bias === "string") errors.max_abs_bias_pct = bias;
  if (typeof folds === "string") errors.min_folds = folds;
  if (typeof rows === "string") errors.min_test_rows = rows;
  if (typeof horizons === "string") errors.required_horizons = horizons;
  if (Object.keys(errors).length > 0) return { ok: false, errors };
  return {
    ok: true,
    value: {
      min_relative_wape_improvement_pct: improvement as number, max_abs_bias_pct: bias as number,
      min_folds: folds as number, min_test_rows: rows as number, required_horizons: horizons as number[],
    },
  };
}
