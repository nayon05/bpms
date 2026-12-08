import assert from "node:assert/strict";
import { test } from "node:test";
import { LIMITS } from "../contract/generated.ts";
import { addDays, checkRange, inclusiveDays, isValidDay, todayInTz } from "./dates.ts";

test("today is computed in the business timezone, not UTC", () => {
  const instant = new Date("2026-03-31T20:30:00Z"); // 02:30 on 1 April in Dhaka (UTC+6)
  assert.equal(todayInTz("Asia/Dhaka", instant), "2026-04-01");
  assert.equal(todayInTz("UTC", instant), "2026-03-31");
});

test("day arithmetic is calendar-correct", () => {
  assert.equal(addDays("2026-01-31", 1), "2026-02-01");
  assert.equal(addDays("2024-02-28", 1), "2024-02-29");   // leap year
  assert.equal(addDays("2026-03-01", -1), "2026-02-28");
  assert.equal(inclusiveDays("2026-01-10", "2026-01-10"), 1);
  assert.equal(inclusiveDays("2026-01-01", "2026-01-31"), 31);
  assert.equal(inclusiveDays("2026-01-02", "2026-01-01"), 0);
});

test("date validation", () => {
  assert.equal(isValidDay("2026-02-30"), false);
  assert.equal(isValidDay("2026-2-3"), false);
  assert.equal(isValidDay("2026-02-28"), true);
});

test("range checks use the backend limits from the generated contract", () => {
  assert.equal(checkRange("2026-01-01", "2026-01-31", LIMITS.hourlyReportMaxDays).ok, true);
  const tooLong = checkRange("2026-01-01", "2026-02-01", LIMITS.hourlyReportMaxDays);
  assert.equal(tooLong.ok, false);
  assert.match(tooLong.error ?? "", /At most 31 days/);
  assert.equal(checkRange("2026-02-01", "2026-01-01", 31).ok, false);
  assert.equal(checkRange("nope", "2026-01-01", 31).ok, false);
});
