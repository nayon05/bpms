import assert from "node:assert/strict";
import test from "node:test";
import type { BulkEntryItem } from "./entryValidation.ts";
import {
  buildBulkBody, closedReason, countLateItems, isHourOpen, lateHours, lateReasonProblem, MAX_LATE_REASON, MIN_LATE_REASON, opensAtLabel, periodForHour,
  stateOfHour, supportsHourGrid, type PeriodLike,
} from "./operationalTime.ts";

// 11:10 Asia/Dhaka: hours 0-9 are past their grace, hour 10 is inside it, hours 11+ have not ended.
const periods: PeriodLike[] = Array.from({ length: 24 }, (_, h) => ({
  period_number: h + 1, label: `${String(h).padStart(2, "0")}:00`,
  end_at: new Date(Date.UTC(2026, 10, 1, h + 1 - 6, 0)).toISOString(),
  state: h <= 9 ? "ENDED_LATE" : h === 10 ? "ENDED_ON_TIME_WINDOW" : "NOT_ENDED",
}));
const item = (entry_hour: number): BulkEntryItem => ({ feeder_id: 1, entry_date: "2026-11-01", entry_hour, received_from_grid_mw: "1" });

test("hour h is period h+1 and unknown hours or an empty schedule are unknown, never open", () => {
  assert.equal(periodForHour(periods, 0)?.period_number, 1);
  assert.equal(periodForHour(periods, 23)?.period_number, 24);
  assert.equal(periodForHour(periods, 24), undefined);
  assert.equal(stateOfHour([], 5), undefined);
  assert.equal(isHourOpen(undefined), false);                      // no schedule: closed
});

test("an hour is open once it has ended (on time or late) and closed before that", () => {
  assert.equal(isHourOpen(stateOfHour(periods, 9)), true);
  assert.equal(isHourOpen(stateOfHour(periods, 10)), true);        // inside the grace window: open and NOT late
  assert.equal(isHourOpen(stateOfHour(periods, 11)), false);
});

test("late hours are exactly those past their grace window", () => {
  assert.deepEqual(lateHours(periods), [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]);
  assert.deepEqual(lateHours([]), []);
  assert.equal(countLateItems([item(9), item(10), item(11), item(0)], periods), 2);   // hour 10 is on time, 11 is not open
  assert.equal(countLateItems([], periods), 0);
});

test("a late reason must have 10 to 200 meaningful characters after trimming (U-14)", () => {
  assert.deepEqual([MIN_LATE_REASON, MAX_LATE_REASON], [10, 200]);
  for (const bad of ["", "   ", "\n\t "]) assert.match(lateReasonProblem(bad) ?? "", /reason/i);
  assert.match(lateReasonProblem("x".repeat(MIN_LATE_REASON - 1)) ?? "", /too short/);
  assert.match(lateReasonProblem("   " + "x".repeat(MIN_LATE_REASON - 1) + "   ") ?? "", /too short/);   // padding does not count
  assert.equal(lateReasonProblem("x".repeat(MIN_LATE_REASON)), null);                                     // exactly the minimum
  assert.equal(lateReasonProblem("  meter link down  "), null);
  assert.equal(lateReasonProblem("x".repeat(MAX_LATE_REASON)), null);
  assert.match(lateReasonProblem("x".repeat(MAX_LATE_REASON + 1)) ?? "", /too long/);
  assert.equal(lateReasonProblem(" ".repeat(10) + "x".repeat(MAX_LATE_REASON) + " ".repeat(10)), null);   // length is judged after trimming, as on the server
});

test("the bulk body carries a trimmed request-level reason only when there is one", () => {
  const items = [item(3)];
  assert.deepEqual(buildBulkBody(items), { items });
  assert.deepEqual(buildBulkBody(items, ""), { items });
  assert.deepEqual(buildBulkBody(items, "   "), { items });
  assert.deepEqual(buildBulkBody(items, "  link was down "), { items, late_reason: "link was down" });
});

test("only the approved initial profile is drawn as an hour grid", () => {
  const ok = { timezone: "Asia/Dhaka", day_start: "00:00", period_minutes: 60, period_convention: "BEGINNING" };
  assert.equal(supportsHourGrid(ok), true);
  for (const change of [{ timezone: "UTC" }, { day_start: "06:00" }, { period_minutes: 30 }, { period_convention: "ENDING" }]) {
    assert.equal(supportsHourGrid({ ...ok, ...change }), false);
  }
});

test("the opening time is shown in the schedule's timezone, not the browser's", () => {
  assert.equal(opensAtLabel("2026-11-01T05:00:00Z", "Asia/Dhaka"), "11:00");
  assert.equal(opensAtLabel("2026-11-01T05:00:00Z", "UTC"), "05:00");
  assert.equal(opensAtLabel("not a date", "Asia/Dhaka"), "");
  assert.match(closedReason(periodForHour(periods, 11), "Asia/Dhaka") ?? "", /^Opens at 12:00/);   // the 11:00 hour ends at 12:00 Dhaka
  assert.equal(closedReason(periodForHour(periods, 9), "Asia/Dhaka"), null);
  assert.match(closedReason(undefined, "Asia/Dhaka") ?? "", /No schedule/);
});
