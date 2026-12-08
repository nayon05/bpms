// Pure helpers for the forecast dashboard: URL-synced state, deep links, plain-language quality explanations and a
// text summary of the chart (a chart alone is not accessible). No React; verified by node:test.
import { LIMITS } from "../contract/generated.ts";
import { formatDateTime, formatMw } from "./format.ts";
import type { ChartPoint } from "./series.ts";

export type HorizonChoice = "all" | number;
export interface DashboardState { pbsId: number | null; horizon: HorizonChoice }

/** Selectable horizons: 1 .. the backend's maximum (shared contract, not a local constant). */
export function horizonOptions(): number[] {
  return Array.from({ length: LIMITS.maxHorizon }, (_, i) => i + 1);
}

/** Invalid or out-of-range URL values are ignored (never trusted): the dashboard falls back to its defaults. */
export function parseDashboardParams(params: URLSearchParams): DashboardState {
  const pbs = params.get("pbs") ?? "";
  const h = params.get("horizon") ?? "";
  const pbsId = /^\d+$/.test(pbs) && Number(pbs) >= 1 ? Number(pbs) : null;
  const horizon = /^\d+$/.test(h) && Number(h) >= 1 && Number(h) <= LIMITS.maxHorizon ? Number(h) : "all";
  return { pbsId, horizon };
}

/** Switching PBS also resets the horizon: a horizon chosen for one PBS must not silently carry over. */
export function withPbs(params: URLSearchParams, pbsId: number | null): URLSearchParams {
  const next = new URLSearchParams(params);
  if (pbsId === null) next.delete("pbs"); else next.set("pbs", String(pbsId));
  next.delete("horizon");
  return next;
}

export function withHorizon(params: URLSearchParams, horizon: HorizonChoice): URLSearchParams {
  const next = new URLSearchParams(params);
  if (horizon === "all") next.delete("horizon"); else next.set("horizon", String(horizon));
  return next;
}

/** Deep link to a model's evaluation on the Models screen (opens its detail dialog, filtered to the PBS). */
export function modelEvaluationLink(modelId: number, pbsId: number | null): string {
  const q = new URLSearchParams({ model: String(modelId) });
  if (pbsId !== null) q.set("pbs", String(pbsId));
  return `/forecasting/models?${q.toString()}`;
}

/** Meaning of a stored forecast's input-data-quality status (values: FORECAST_QUALITY_STATUSES in the contract). */
export function qualityExplanation(status: string | null | undefined): string {
  switch (status) {
    case null:
    case undefined: return "";
    case "OK": return "The input data had no gaps or delays that the pipeline checks for.";
    case "DEGRADED_COMPLETENESS": return "Some of the most recent hours had no usable value when this forecast was made, so it may be less reliable.";
    case "STALE_INPUT": return "The newest measurement was older than the pipeline allows when this forecast was made, so it may be unreliable.";
    default: return "No explanation is available for this status.";
  }
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
const iso = (t: number) => new Date(t).toISOString();

/**
 * One-paragraph description of what the chart shows. Gaps are counted, never filled: an hour the API returned
 * without a value is a gap, an hour with no actual at all (a future hour) is simply not an actual.
 */
export function chartSummary(points: readonly ChartPoint[]): string {
  if (points.length === 0) return "There is nothing to plot in this window.";
  const first = points[0] as ChartPoint;
  const last = points[points.length - 1] as ChartPoint;
  const actuals = points.filter((p) => p.actual !== null).length;
  const gaps = points.filter((p) => p.actual === null && p.actualStatus !== null).length;
  const fc = points.map((p) => p.forecast).filter((v): v is number => v !== null);
  const parts = [`${plural(points.length, "time point", "time points")} from ${formatDateTime(iso(first.t))} to ${formatDateTime(iso(last.t))}.`];
  const gapClause = gaps === 0 ? "" : gaps === 1 ? "; 1 hour has no actual value and appears as a gap" : `; ${gaps} hours have no actual value and appear as gaps`;
  parts.push(`${plural(actuals, "hour has", "hours have")} an actual value${gapClause}.`);
  if (fc.length > 0) parts.push(`${plural(fc.length, "forecast value", "forecast values")}, between ${formatMw(Math.min(...fc), 2)} MW and ${formatMw(Math.max(...fc), 2)} MW.`);
  else parts.push("There are no forecast values in this window.");
  return parts.join(" ");
}
