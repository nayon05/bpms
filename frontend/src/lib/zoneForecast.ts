// Pure helpers of the Zone forecast screen (decisions C6-R, ZF-1..ZF-4). The server decides every status and sum; this file
// only reads URL state and words what the server sent. It never adds PBS values or fills a missing hour.
import { LIMITS } from "../contract/generated.ts";
import type { ZoneForecastHour, ZoneHourStatus } from "../api/types.ts";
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

export const STATUS_LABEL: Record<ZoneHourStatus, string> = {
  COMPLETE: "Complete",
  PARTIAL: "Partial",
  MISSING: "Missing",
};

/** How the value column reads: a PARTIAL value is always marked as not a Zone total; a MISSING hour has no number. */
export function valueCaption(h: ZoneForecastHour): string {
  if (h.status === "MISSING" || h.forecast_mw === null) return "No forecast";
  if (h.status === "PARTIAL") return `Partial: ${h.available_pbs_count} of ${h.total_pbs_count} PBS, not a Zone total`;
  return "Zone total";
}

export function pbsCoverage(h: ZoneForecastHour): string {
  return `${h.available_pbs_count} of ${h.total_pbs_count}`;
}

export function missingList(h: ZoneForecastHour): string {
  return h.missing_pbs.length === 0 ? "None" : h.missing_pbs.map((p) => p.code).join(", ");
}

export function hourLabel(localHour: number): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(localHour)}:00–${pad((localHour + 1) % 24)}:00`;
}
