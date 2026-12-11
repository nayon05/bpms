// Pure helpers of the Grid forecast screen (decisions GF-1..GF-15). The server decides every status and sum; this file only reads
// URL state and words what the server sent. It never adds feeder values, never fills a missing hour, and has no daily view (GF-4).
import { LIMITS } from "../contract/generated.ts";
import type { GridForecastHour } from "../api/types.ts";
import { aggContributions, aggCoverage, aggExcluded, aggMissing, aggValueCaption } from "./aggregateForecast.ts";
import { isValidDay } from "./dates.ts";

export interface GridForecastParams { gridId: number | null; targetId: number | null; date: string | null; horizon: number }
export type GridParamKey = "grid" | "target" | "date" | "horizon";

function positiveInt(v: string | null): number | null {
  if (v === null || !/^\d+$/.test(v)) return null;
  const n = Number(v);
  return Number.isSafeInteger(n) && n > 0 ? n : null;
}

/** URL state; anything invalid falls back to its default (lead time 1 h, no grid/target/date chosen). */
export function parseGridForecastParams(p: URLSearchParams): GridForecastParams {
  const h = positiveInt(p.get("horizon"));
  const date = p.get("date");
  return {
    gridId: positiveInt(p.get("grid")),
    targetId: positiveInt(p.get("target")),
    date: date !== null && isValidDay(date) ? date : null,
    horizon: h !== null && h <= LIMITS.maxHorizon ? h : 1,
  };
}

export function withGridParam(p: URLSearchParams, key: GridParamKey, value: string | number | null): URLSearchParams {
  const next = new URLSearchParams(p);
  if (value === null || value === "") next.delete(key);
  else next.set(key, String(value));
  return next;
}

/** How the value column reads: a PARTIAL value is always marked as not a Grid total; a MISSING hour has no number. */
export function gridValueCaption(h: GridForecastHour): string {
  return aggValueCaption({ ...h, value: h.forecast_mw }, "Grid");
}

export function feederCoverage(h: GridForecastHour): string {
  return aggCoverage(h);
}

export function missingFeeders(h: GridForecastHour): string {
  return aggMissing(h.missing_feeders);
}

export function contributions(h: GridForecastHour): string {
  return aggContributions(h.sources);
}

/** GF-9a: forecasts of this Grid's feeders that had no PBS assignment in that hour: shown, never summed. */
export function excludedFeeders(h: GridForecastHour): string {
  return aggExcluded(h.excluded_unassigned);
}
