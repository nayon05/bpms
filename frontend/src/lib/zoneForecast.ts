// Pure helpers of the Zone forecast screen (decisions C6-R, ZF-1..ZF-4; GF revision 2: computed from feeder forecasts). The server
// decides every status and sum; this file only reads URL state and words what the server sent. It never adds values or fills a
// missing hour.
import { LIMITS } from "../contract/generated.ts";
import type { ZoneForecastHour } from "../api/types.ts";
import { aggBreakdown, aggCoverage, aggMissing, aggValueCaption } from "./aggregateForecast.ts";
import { isValidDay } from "./dates.ts";

export interface ZoneForecastParams { zoneId: number | null; targetId: number | null; date: string | null; horizon: number; view: "hourly" | "daily" }

function positiveInt(v: string | null): number | null {
  if (v === null || !/^\d+$/.test(v)) return null;
  const n = Number(v);
  return Number.isSafeInteger(n) && n > 0 ? n : null;
}

/** URL state; anything invalid falls back to its default (lead time 1 h, hourly view, no zone/target/date chosen). */
export function parseZoneForecastParams(p: URLSearchParams): ZoneForecastParams {
  const h = positiveInt(p.get("horizon"));
  const date = p.get("date");
  return {
    zoneId: positiveInt(p.get("zone")),
    targetId: positiveInt(p.get("target")),
    date: date !== null && isValidDay(date) ? date : null,
    horizon: h !== null && h <= LIMITS.maxHorizon ? h : 1,
    view: p.get("view") === "daily" ? "daily" : "hourly",
  };
}

export function withParam(p: URLSearchParams, key: "zone" | "target" | "date" | "horizon" | "view", value: string | number | null): URLSearchParams {
  const next = new URLSearchParams(p);
  if (value === null || value === "") next.delete(key);
  else next.set(key, String(value));
  return next;
}

export { STATUS_LABEL, hourLabel } from "./aggregateForecast.ts";

/** How the value column reads: a PARTIAL value is always marked as not a Zone total; a MISSING hour has no number. */
export function valueCaption(h: ZoneForecastHour): string {
  return aggValueCaption({ ...h, value: h.forecast_mw }, "Zone");
}

export function feederCoverage(h: ZoneForecastHour): string {
  return aggCoverage(h);
}

export function missingList(h: ZoneForecastHour): string {
  return aggMissing(h.missing_feeders);
}

/** Each PBS of the Zone with its own status and value for the hour (GF-15: the PBS values add up to the Zone value). */
export function pbsBreakdown(h: ZoneForecastHour): string {
  return aggBreakdown(h.breakdown);
}
