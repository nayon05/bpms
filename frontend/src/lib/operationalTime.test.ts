import assert from "node:assert/strict";
import test from "node:test";
import type { BulkEntryItem } from "./entryValidation.ts";
import {
  buildBulkBody, closedReason, countLateItems, entryPeriodLabel, isPeriodOpen, isStandardGrid, lateColumns, lateReasonProblem, MAX_LATE_REASON,
  MIN_LATE_REASON, opensAtLabel, periodForColumn, periodRangeLabel, stateOfColumn, supportsGrid, toWireItems, type PeriodLike,
} from "./operationalTime.ts";

// 11:10 Asia/Dhaka: hours 0-9 are past their grace, hour 10 is inside it, hours 11+ have not ended.
const periods: PeriodLike[] = Array.from({ length: 24 }, (_, h) => ({
  period_number: h + 1, label: `${String(h).padStart(2, "0")}:00`,
  start_at: new Date(Date.UTC(2026, 10, 1, h - 6, 0)).toISOString(),
  end_at: new Date(Date.UTC(2026, 10, 1, h + 1 - 6, 0)).toISOString(),
  state: h <= 9 ? "ENDED_LATE" : h === 10 ? "ENDED_ON_TIME_WINDOW" : "NOT_ENDED",
}));
const item = (entry_hour: number): BulkEntryItem => ({ feeder_id: 1, entry_date: "2026-11-01", entry_hour, received_from_grid_mw: "1" });

test("hour h is period h+1 and unknown hours or an empty schedule are unknown, never open", () => {
  assert.equal(periodForColumn(periods, 0)?.period_number, 1);
  assert.equal(periodForColumn(periods, 23)?.period_number, 24);
  assert.equal(periodForColumn(periods, 24), undefined);
  assert.equal(stateOfColumn([], 5), undefined);
  assert.equal(isPeriodOpen(undefined), false);                      // no schedule: closed
});

test("an hour is open once it has ended (on time or late) and closed before that", () => {
  assert.equal(isPeriodOpen(stateOfColumn(periods, 9)), true);
  assert.equal(isPeriodOpen(stateOfColumn(periods, 10)), true);        // inside the grace window: open and NOT late
  assert.equal(isPeriodOpen(stateOfColumn(periods, 11)), false);
});

test("late hours are exactly those past their grace window", () => {
  assert.deepEqual(lateColumns(periods), [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]);
  assert.deepEqual(lateColumns([]), []);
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

test("the grid is drawn for every GATE-1 profile with a complete day, and only the 00:00/60 grid is named by hour", () => {
  const ok = { timezone: "Asia/Dhaka", day_start: "00:00", period_minutes: 60, period_convention: "BEGINNING" };
  assert.equal(supportsGrid(ok, periods), true);
  assert.equal(supportsGrid({ ...ok, period_convention: "ENDING" }, periods), true);
  assert.equal(supportsGrid({ ...ok, day_start: "06:00" }, periods), true);
  const half = Array.from({ length: 48 }, (_, i) => ({ ...periods[0]!, period_number: i + 1 }));
  assert.equal(supportsGrid({ ...ok, period_minutes: 30 }, half), true);
  for (const bad of [{ timezone: "UTC" }, { period_minutes: 45 }, { period_convention: "MIDDLE" }, { period_minutes: 30 }]) {
    assert.equal(supportsGrid({ ...ok, ...bad }, periods), false);        // 24 periods of 30 minutes is not a whole day
  }
  assert.equal(supportsGrid(ok, periods.slice(1)), false);                // an incomplete day freezes the grid
  assert.equal(isStandardGrid(ok), true);
  assert.equal(isStandardGrid({ ...ok, period_convention: "ENDING" }), true);   // ENDING changes labels only (GATE-1)
  assert.equal(isStandardGrid({ ...ok, day_start: "06:00" }), false);
  assert.equal(isStandardGrid({ ...ok, period_minutes: 30 }), false);
});

test("grid items keep their hour on the standard grid and are named by their period start elsewhere", () => {
  assert.deepEqual(toWireItems([item(3)], periods, true), [item(3)]);
  const { entry_hour: _drop, ...rest } = item(3);
  assert.deepEqual(toWireItems([item(3)], periods, false), [{ ...rest, period_start_at: periods[3]!.start_at }]);
  assert.throws(() => toWireItems([item(30)], periods, false), /No period for column 30/);
});

test("superseded periods are closed with their own reason and entries are labelled by their time range", () => {
  assert.match(closedReason({ ...periods[0]!, state: "SUPERSEDED" }, "Asia/Dhaka") ?? "", /next operational schedule/);
  assert.equal(isPeriodOpen("SUPERSEDED"), false);
  assert.equal(periodRangeLabel("2026-11-01T17:00:00Z", "2026-11-01T18:00:00Z", "Asia/Dhaka"), "23:00–24:00");
  assert.equal(entryPeriodLabel({ entry_hour: null, period_start_at: "2026-11-01T20:30:00Z", period_end_at: "2026-11-01T21:00:00Z" }),
    "02:30–03:00");
  assert.equal(entryPeriodLabel({ entry_hour: 5 }), "05:00");
  assert.equal(entryPeriodLabel({ entry_hour: null }), "?");
});

test("the opening time is shown in the schedule's timezone, not the browser's", () => {
  assert.equal(opensAtLabel("2026-11-01T05:00:00Z", "Asia/Dhaka"), "11:00");
  assert.equal(opensAtLabel("2026-11-01T05:00:00Z", "UTC"), "05:00");
  assert.equal(opensAtLabel("not a date", "Asia/Dhaka"), "");
  assert.match(closedReason(periodForColumn(periods, 11), "Asia/Dhaka") ?? "", /^Opens at 12:00/);   // the 11:00 hour ends at 12:00 Dhaka
  assert.equal(closedReason(periodForColumn(periods, 9), "Asia/Dhaka"), null);
  assert.match(closedReason(undefined, "Asia/Dhaka") ?? "", /No schedule/);
});

test("schedule administration: day starts on the period grid and a readable profile description", async () => {
  const { dayStartOptions, describeProfile } = await import("./operationalTime.ts");
  assert.equal(dayStartOptions(60).length, 24);
  assert.deepEqual(dayStartOptions(30).slice(0, 3), ["00:00", "00:30", "01:00"]);
  assert.equal(dayStartOptions(15).length, 96);
  assert.deepEqual(dayStartOptions(45), []);
  assert.match(describeProfile("06:00", 30, "ENDING") ?? "", /^48 periods of 30 minutes a day\. The first is 06:00–06:30 \(labelled 06:30\), the last 05:30–06:00 the next day \(labelled 06:00\)/);
  assert.match(describeProfile("00:00", 60, "BEGINNING") ?? "", /the last 23:00–24:00 \(labelled 23:00\)/);
  assert.match(describeProfile("00:00", 60, "ENDING") ?? "", /first is 00:00–01:00 \(labelled 01:00\).*last 23:00–24:00 \(labelled 24:00\)/);
  assert.equal(describeProfile("06:15", 30, "BEGINNING"), null);          // not on the 30-minute grid
  assert.equal(describeProfile("06:00", 30, "MIDDLE"), null);
});
