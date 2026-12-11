// Chart data: merge actuals and forecasts onto one time axis. Gaps stay null (never interpolated or filled).
export interface ActualPointLike {
  ts: string;
  value_mw: number | null;
  status: string;
}
export interface ForecastPointLike {
  horizon_hours: number;
  target_ts: string;
  predicted_mw: string | number;
  /** Present only when the model's own evaluation passed the interval publication rule and intervals are enabled. */
  lower_mw?: string | number | null;
  upper_mw?: string | number | null;
  data_quality_status: string;
}
export interface ChartPoint {
  t: number;
  actual: number | null;
  forecast: number | null;
  /** [lower, upper] in MW for a range band, or null: only a well-formed pair (both finite, lower <= upper) is ever drawn. */
  band: [number, number] | null;
  actualStatus: string | null;
  horizon: number | null;
  forecastQuality: string | null;
}

function toNumber(v: string | number | null | undefined): number | null {
  if (v === null || v === undefined) return null;
  const n = typeof v === "number" ? v : Number(v);
  return Number.isFinite(n) ? n : null;
}

/** A band is drawn only for a complete, ordered pair; anything else (missing, NaN, inverted) is treated as "no interval". */
export function toBand(lower: string | number | null | undefined, upper: string | number | null | undefined): [number, number] | null {
  const lo = toNumber(lower);
  const up = toNumber(upper);
  if (lo === null || up === null || lo > up) return null;
  return [lo, up];
}

/** Table text for the interval of one forecast point: "92.50 to 107.50", or "Not available" (never a made-up range). */
export function intervalLabel(point: Pick<ForecastPointLike, "lower_mw" | "upper_mw">, decimals = 2): string {
  const band = toBand(point.lower_mw, point.upper_mw);
  if (band === null) return "Not available";
  return `${band[0].toFixed(decimals)} to ${band[1].toFixed(decimals)}`;
}

/** Legend/tooltip name for the shaded band, e.g. "80% interval"; falls back to "Interval" when the level is missing or implausible. */
export function intervalLegend(level: string | number | null | undefined): string {
  const n = toNumber(level);
  if (n === null || n < 0.5 || n >= 1) return "Interval";
  return `${Math.round(n * 100)}% interval`;
}

export function hasBand(points: readonly ChartPoint[]): boolean {
  return points.some((p) => p.band !== null);
}

/** GF revision 2: only COMPLETE hours of a PBS forecast are PBS totals, so only they are drawn next to actual totals; a PARTIAL or
 *  MISSING hour is shown in the table with its status, never on the chart. */
export function chartableForecast(
  points: readonly { status: string; horizon_hours: number; target_ts: string; predicted_mw: string | null; data_quality_status: string | null }[],
): ForecastPointLike[] {
  const out: ForecastPointLike[] = [];
  for (const p of points) {
    if (p.status !== "COMPLETE" || p.predicted_mw === null) continue;
    out.push({ horizon_hours: p.horizon_hours, target_ts: p.target_ts, predicted_mw: p.predicted_mw, data_quality_status: p.data_quality_status ?? "" });
  }
  return out;
}

export function mergeActualsAndForecast(
  actuals: readonly ActualPointLike[],
  forecasts: readonly ForecastPointLike[],
): ChartPoint[] {
  const byTime = new Map<number, ChartPoint>();
  const slot = (t: number): ChartPoint => {
    let p = byTime.get(t);
    if (!p) {
      p = { t, actual: null, forecast: null, band: null, actualStatus: null, horizon: null, forecastQuality: null };
      byTime.set(t, p);
    }
    return p;
  };
  for (const a of actuals) {
    const t = Date.parse(a.ts);
    if (Number.isNaN(t)) continue;
    const p = slot(t);
    p.actual = toNumber(a.value_mw);
    p.actualStatus = a.status;
  }
  for (const f of forecasts) {
    const t = Date.parse(f.target_ts);
    if (Number.isNaN(t)) continue;
    const p = slot(t);
    p.forecast = toNumber(f.predicted_mw);
    p.band = toBand(f.lower_mw, f.upper_mw);
    p.horizon = f.horizon_hours;
    p.forecastQuality = f.data_quality_status;
  }
  return [...byTime.values()].sort((x, y) => x.t - y.t);
}

/** Keep only points within `hoursBefore` hours before the forecast origin (and everything after it). */
export function windowAroundOrigin(points: readonly ChartPoint[], originIso: string | null, hoursBefore: number): ChartPoint[] {
  if (!originIso) return [...points];
  const origin = Date.parse(originIso);
  if (Number.isNaN(origin)) return [...points];
  const from = origin - hoursBefore * 3_600_000;
  return points.filter((p) => p.t >= from);
}

export function valueExtent(points: readonly ChartPoint[]): [number, number] | null {
  const vals: number[] = [];
  for (const p of points) {
    if (p.actual !== null) vals.push(p.actual);
    if (p.forecast !== null) vals.push(p.forecast);
    if (p.band !== null) vals.push(p.band[0], p.band[1]);
  }
  if (vals.length === 0) return null;
  return [Math.min(...vals), Math.max(...vals)];
}

export interface Freshness {
  level: "fresh" | "stale" | "unknown";
  label: string;
}

export function forecastFreshness(stale: boolean | null | undefined, availability: string): Freshness {
  if (availability === "NO_ACTIVE_MODEL") return { level: "unknown", label: "No active model" };
  if (availability === "NO_FORECAST_YET") return { level: "unknown", label: "No forecast generated yet" };
  if (stale === true) return { level: "stale", label: "Stale: the latest forecast is older than expected" };
  if (stale === false) return { level: "fresh", label: "Up to date" };
  return { level: "unknown", label: "Freshness unknown" };
}
