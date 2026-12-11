// Pure URL state of the BREB forecast screen (decision GF-12). The server computes every sum and status; nothing is added here.
import { LIMITS } from "../contract/generated.ts";
import { isValidDay } from "./dates.ts";

export interface BrebForecastParams { targetId: number | null; date: string | null; horizon: number }
export type BrebParamKey = "target" | "date" | "horizon";

function positiveInt(v: string | null): number | null {
  if (v === null || !/^\d+$/.test(v)) return null;
  const n = Number(v);
  return Number.isSafeInteger(n) && n > 0 ? n : null;
}

/** URL state; anything invalid falls back to its default (lead time 1 h, no target/date chosen). */
export function parseBrebForecastParams(p: URLSearchParams): BrebForecastParams {
  const h = positiveInt(p.get("horizon"));
  const date = p.get("date");
  return {
    targetId: positiveInt(p.get("target")),
    date: date !== null && isValidDay(date) ? date : null,
    horizon: h !== null && h <= LIMITS.maxHorizon ? h : 1,
  };
}

export function withBrebParam(p: URLSearchParams, key: BrebParamKey, value: string | number | null): URLSearchParams {
  const next = new URLSearchParams(p);
  if (value === null || value === "") next.delete(key);
  else next.set(key, String(value));
  return next;
}
