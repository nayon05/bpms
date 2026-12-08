import { BUSINESS_TZ } from "./dates.ts";

const DASH = "\u2014";

export function formatMw(value: number | string | null | undefined, digits = 1): string {
  if (value === null || value === undefined || value === "") return DASH;
  const n = typeof value === "string" ? Number(value) : value;
  if (!Number.isFinite(n)) return DASH;
  return n.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

/**
 * Live interval coverage for one accuracy group: the share of scored forecasts WITH bounds whose actual fell inside them.
 * "\u2014" when no scored forecast carried bounds (never "0%", which would claim they all missed); a small sample is labelled.
 */
export function formatIntervalCoverage(g: { n_interval?: number; interval_coverage?: number | null; interval_small_sample?: boolean }): string {
  const n = g.n_interval ?? 0;
  const c = g.interval_coverage;
  if (n <= 0 || c === null || c === undefined || !Number.isFinite(c)) return "\u2014";
  return `${(c * 100).toFixed(1)}% of ${n}${g.interval_small_sample ? " (small sample)" : ""}`;
}

export function formatPct(value: number | string | null | undefined, digits = 1): string {
  const f = formatMw(value, digits);
  return f === DASH ? f : `${f}%`;
}

/** WAPE and similar ratios arrive as fractions (0.05 = 5 %). */
export function formatRatioPct(value: number | null | undefined, digits = 1): string {
  return value === null || value === undefined ? DASH : formatPct(value * 100, digits);
}

export function formatDateTime(iso: string | null | undefined, tz: string = BUSINESS_TZ): string {
  if (!iso) return DASH;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return DASH;
  return new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: tz }).format(d);
}

export function formatDate(day: string | null | undefined, tz: string = BUSINESS_TZ): string {
  if (!day) return DASH;
  const d = new Date(day.length === 10 ? `${day}T00:00:00Z` : day);
  if (Number.isNaN(d.getTime())) return DASH;
  return new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeZone: day.length === 10 ? "UTC" : tz }).format(d);
}

export function formatHourLabel(hour: number): string {
  return `${String(hour).padStart(2, "0")}:00`;
}

export function relativeAge(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return DASH;
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return DASH;
  const s = Math.round((now.getTime() - t) / 1000);
  if (s < -60) return "in the future";
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86_400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86_400)} d ago`;
}

/** 'HOUR_BEGINNING' -> 'Hour beginning'. Short all-caps tokens such as 'OK' are kept as they are. */
export function prettyEnum(value: string): string {
  if (!value.includes("_")) return value;
  const words = value.toLowerCase().split("_").filter(Boolean).join(" ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}
