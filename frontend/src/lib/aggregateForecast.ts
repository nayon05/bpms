// Pure wording of a feeder-based forecast hour (decisions GF-10..GF-15), shared by the Grid, Zone, BREB and PBS screens. The server
// decides every status, attribution and sum; this file never adds values, never fills a missing hour and never derives an interval.
import type { AggExcluded, AggGroupHour, AggMissingFeeder, AggSource, AggStatus } from "../api/types.ts";

export type AggLevel = "Grid" | "Zone" | "BREB" | "PBS";

export const STATUS_LABEL: Record<AggStatus, string> = { COMPLETE: "Complete", PARTIAL: "Partial", MISSING: "Missing" };

interface HourLike {
  status: AggStatus;
  value: string | null;
  available_feeder_count: number;
  total_feeder_count: number;
}

/** A PARTIAL value is always marked as not a total of its level; a MISSING hour has no number (never zero). */
export function aggValueCaption(h: HourLike, level: AggLevel): string {
  if (h.status === "MISSING" || h.value === null) return "No forecast";
  if (h.status === "PARTIAL") return `Partial: ${h.available_feeder_count} of ${h.total_feeder_count} feeders, not a ${level} total`;
  return `${level} total`;
}

export function aggCoverage(h: { available_feeder_count: number; total_feeder_count: number }): string {
  return `${h.available_feeder_count} of ${h.total_feeder_count}`;
}

/** Missing feeders with the PBS each was assigned to in that hour. */
export function aggMissing(missing: AggMissingFeeder[]): string {
  return missing.length === 0 ? "None" : missing.map((f) => `${f.feeder_code} (${f.pbs_code})`).join(", ");
}

/** Each counted feeder value with its PBS: the source of every number in the sum. */
export function aggContributions(sources: AggSource[]): string {
  return sources.length === 0 ? "—" : sources.map((s) => `${s.feeder_code} (${s.pbs_code}) ${s.predicted_mw}`).join(", ");
}

/** A child group's own status and value: "N1 Complete 1001.000", "N2 Missing". */
export function aggBreakdown(groups: AggGroupHour[]): string {
  return groups.length === 0
    ? "—"
    : groups.map((g) => `${g.code} ${STATUS_LABEL[g.status]}${g.forecast_mw === null ? "" : ` ${g.forecast_mw}`}`).join(", ");
}

/** GF-9a: forecasts of feeders without a PBS assignment in that hour; listed, never summed. */
export function aggExcluded(excluded: AggExcluded[]): string {
  return excluded.length === 0 ? "None" : excluded.map((e) => `${e.feeder_code} ${e.predicted_mw}`).join(", ");
}

export function hourLabel(localHour: number): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(localHour)}:00–${pad((localHour + 1) % 24)}:00`;
}
