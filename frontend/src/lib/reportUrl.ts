// The Reports screen's filters as URL query parameters (REP-2 R-2), so a filtered report can be bookmarked or sent as a link.
// Unknown or malformed values are ignored and fall back to the defaults; the server validates everything again.
import type { HourRange } from "../components/forms/HourRangeFields.tsx";
import { ENTRY_STATUSES } from "../contract/generated.ts";
import { NO_PLACE, readPlace, writePlace, type Place } from "./place.ts";
import type { QueryValue } from "./query.ts";
import type { Entity, Grain, TouGrain } from "./reports.ts";

export const REPORT_TABS = ["entity", "tou", "completeness", "missing", "quality", "late"] as const;
export type ReportTab = (typeof REPORT_TABS)[number];
export type GroupBy = "pbs" | "grid" | "zone";

export interface ReportState {
  tab: ReportTab;
  range: { from: string; to: string };
  statuses: string[];
  entity: Entity;
  grain: Grain;
  touGrain: TouGrain;
  groupBy: GroupBy;
  place: Place;
  hours: HourRange;
}

const ENTITIES: readonly Entity[] = ["pbs", "grids", "zones", "feeders"];
const GRAINS: readonly Grain[] = ["DAILY", "MONTHLY", "HOURLY", "PERIOD"];
const TOU_GRAINS: readonly TouGrain[] = ["SUMMARY", "DAILY", "MONTHLY", "HOUR_OF_DAY"];
const GROUPS: readonly GroupBy[] = ["pbs", "grid", "zone"];

export function defaultReportState(range: { from: string; to: string }): ReportState {
  return {
    tab: "entity", range, statuses: [], entity: "pbs", grain: "DAILY", touGrain: "SUMMARY", groupBy: "pbs",
    place: NO_PLACE, hours: { from: null, to: null },
  };
}

function oneOf<T extends string>(raw: string | null, allowed: readonly T[], fallback: T): T {
  return (allowed as readonly string[]).includes(raw ?? "") ? (raw as T) : fallback;
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

function hourParam(raw: string | null): number | null {
  return raw !== null && /^\d{1,2}$/.test(raw) && Number(raw) <= 23 ? Number(raw) : null;
}

export function readReportState(params: URLSearchParams, defaults: ReportState): ReportState {
  const from = params.get("from");
  const to = params.get("to");
  const statuses = params.getAll("status").filter((s) => (ENTRY_STATUSES as readonly string[]).includes(s));
  const hourFrom = hourParam(params.get("hour_from"));
  const hourTo = hourParam(params.get("hour_to"));
  return {
    tab: oneOf(params.get("tab"), REPORT_TABS, defaults.tab),
    range: from && to && ISO_DATE.test(from) && ISO_DATE.test(to) ? { from, to } : defaults.range,
    statuses: [...new Set(statuses)],
    entity: oneOf(params.get("entity"), ENTITIES, defaults.entity),
    grain: oneOf(params.get("grain"), GRAINS, defaults.grain),
    touGrain: oneOf(params.get("tou_grain"), TOU_GRAINS, defaults.touGrain),
    groupBy: oneOf(params.get("group_by"), GROUPS, defaults.groupBy),
    place: readPlace(params),
    // "Up to hour" never stands without "Hour" on this screen (the server would read it as that one hour)
    hours: hourFrom === null ? { from: null, to: null } : { from: hourFrom, to: hourTo ?? hourFrom },
  };
}

/** Writes the state into a copy of `params`, keeping unrelated keys (paging). Values equal to the defaults are left out. */
export function writeReportState(params: URLSearchParams, s: ReportState, defaults: ReportState): URLSearchParams {
  const next = writePlace(params, s.place);
  const put = (key: string, value: string, fallback: string) => { if (value === fallback) next.delete(key); else next.set(key, value); };
  put("tab", s.tab, defaults.tab);
  put("entity", s.entity, defaults.entity);
  put("grain", s.grain, defaults.grain);
  put("tou_grain", s.touGrain, defaults.touGrain);
  put("group_by", s.groupBy, defaults.groupBy);
  next.set("from", s.range.from);
  next.set("to", s.range.to);
  next.delete("status");
  for (const st of s.statuses) next.append("status", st);
  if (s.hours.from === null) { next.delete("hour_from"); next.delete("hour_to"); }
  else { next.set("hour_from", String(s.hours.from)); next.set("hour_to", String(s.hours.to ?? s.hours.from)); }
  return next;
}

/** The hour filter as the API names it. */
export function hourQuery(h: HourRange): Record<string, QueryValue> {
  return { hour_from: h.from, hour_to: h.from === null ? null : h.to };
}

export function hasHourWindow(h: HourRange): boolean {
  return h.from !== null;
}
