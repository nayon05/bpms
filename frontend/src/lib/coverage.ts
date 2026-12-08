import type { CoverageStatus, ScheduleCoverage, UnscheduledPbs } from "../api/types.ts";

/**
 * U-7: PBS without a schedule must be visible, never guessed. These helpers only word what the server decided
 * (GET /schedule-coverage); nothing here assigns or defaults a schedule.
 */
export function coverageStatusLabel(status: CoverageStatus | string): string {
  switch (status) {
    case "NEVER_ASSIGNED": return "No schedule ever assigned";
    case "STARTS_LATER": return "Schedule starts later";
    case "ENDED": return "Schedule ended";
    case "GAP": return "Gap between schedules";
    default: return String(status);
  }
}

/** One short sentence for the detail column, using only the dates the server gave. */
export function coverageDetail(item: UnscheduledPbs): string {
  switch (item.status) {
    case "NEVER_ASSIGNED": return "Assign a schedule explicitly; none is applied automatically.";
    case "STARTS_LATER": return item.next_start ? `First schedule starts ${item.next_start}.` : "A schedule starts later.";
    case "ENDED": return item.last_end ? `Last schedule ended ${item.last_end}.` : "The last schedule has ended.";
    case "GAP": return `Previous schedule ended ${item.last_end ?? "earlier"}; the next starts ${item.next_start ?? "later"}.`;
    default: return "";
  }
}

export function coverageKindLabel(kind: ScheduleCoverage["kind"]): string {
  return kind === "TOU" ? "Time-of-use (TOU) schedule" : "Operational schedule";
}

/** "3 of 80 PBS have no operational schedule on 2026-12-04", or the all-clear. Counts are the server's, never recomputed here. */
export function coverageSummary(c: ScheduleCoverage): string {
  const what = c.kind === "TOU" ? "TOU schedule" : "operational schedule";
  if (c.unscheduled_total === 0) return `All ${c.pbs_total} PBS have a ${what} on ${c.as_of}.`;
  return `${c.unscheduled_total} of ${c.pbs_total} PBS have no ${what} on ${c.as_of}.`;
}

/** True when the list was cut by paging (the counts still cover everyone). */
export function coverageTruncated(c: ScheduleCoverage): boolean {
  return c.offset + c.items.length < c.unscheduled_total;
}
